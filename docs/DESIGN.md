# BloodProof design

## The rule

Every top-level Blood item is a definition, and every definition gets a verdict. Plain `struct` and `enum` items carry no executable code, and `test` blocks are not part of the built program, so they are not definitions.

Every **claim** needs a proof, as in Rattle. A definition is claimed when:

1. **BloodProof can model it**: it parses inside the subset. Then every trap and every contract in it is an obligation, declared or not;
2. **it declares a contract**: `requires`, `ensures`, `assert`, a `where` predicate, or a `/// proof:` annotation;
3. **it mentions a function that has a `requires`**, so it owes that function's call sites;
4. **a claimed definition calls it**, so that definition's proof rests on it.

A claimed definition BloodProof cannot model (a function with strings or structs that declares a contract, a `type ... where`, an I/O shell that calls a function with a `requires`) is **refused** as `UNSUPPORTED`, unless it carries `/// proof: trusted <reason>`. Its reason names the rule that claims it. A definition nothing claims is `UNCLAIMED`: listed in every report and record, never refused, and never assumed by a proof. `--strict` claims every definition and refuses `trusted` ones, which is Rattle's full rule.

The tool stays fail-closed where it matters. Nothing that carries a claim passes unchecked, and nothing passes in silence. Rule 3 matches names in code BloodProof cannot parse (any identifier equal to the simple name of a function with a `requires`), so it over-approximates. A false match claims too much and refuses, and it never claims too little.

**Why claims, not definitions.** Blood's testing story is graded: `pkg/verify` reports `Proved`, `Bounded`, `Sampled`, `Violated` or `Unknown`. Most real Blood code is outside the subset. On BloodProof's own source, 6 definitions can be modelled and 432 cannot, because that code is mostly structs and strings. Requiring a proof of every definition turns those 432 into `trusted` annotations. An agent, or a hurried human, learns that the annotation is what makes a build pass. Claims keep the annotation for the cases a human must really vouch for: code that promises something, or that proved code depends on.

## Implementation

BloodProof is a Blood program (`package.blood`, toolchain 0.0.30). It has its own lexer and parser for the subset it models. It asks the Blood compiler to confirm that reading ([the front end](#front-end)), but every verdict comes from BloodProof's own model. External tools do the work that must not be hand-rolled:

| Tool | Used for | Found via |
|---|---|---|
| [Z3](https://github.com/Z3Prover/z3) (4.13 or newer) | proving obligations, finding counterexamples | `BLOODPROOF_Z3`, else `z3` on `PATH` |
| OpenSSL (3.5 or newer) | SHA-512 / SHA3-512 fingerprints and file digests, ML-DSA key generation, signing and verification | `BLOODPROOF_OPENSSL`, else `openssl` on `PATH` |
| Blood (0.0.30) and its Clang backend | the front end (`blood --json check`, `map`, `show`); `differential`: building the fixture harness; `gate` records their identity in the build record | `BLOODPROOF_BLOOD`, else `blood` on `PATH`; Blood's own `BLOOD_CC`, else `clang` |

They run as subprocesses through `std.sys.Process`, with inputs passed as files in a private (mode 0700) scratch directory that is removed afterwards. A missing Z3 or OpenSSL is a usage error (exit 2), never a pass. A missing Blood leaves the front end `not checked`, and every report and receipt says so.

**One solver run per program.** `vcgen.blood` turns each function into SMT-LIB 2 text. Every intermediate value is bound to a fresh constant by an equation (`|t:N|`, `|c:N|` for call results), so terms stay small and linear in the size of the function. Each function's facts sit inside `(push 1)` / `(pop 1)`, and each obligation inside a nested scope that asserts its negation, followed by `(check-sat)` and `(get-value ...)` for the counterexample. Markers printed with `(echo ...)` tie every answer back to its obligation, and `smt.blood` parses Z3's S-expression output. `sat` means refuted, `unsat` proved, anything else `UNKNOWN`.

## Semantics

BloodProof encodes Blood 0.0.28 semantics (re-checked unchanged on 0.0.30), checked against the compiler in blood-security-lab's pinned image. `match`, loops and failures were checked on 0.0.30:

| Construct | Blood | Encoding |
|---|---|---|
| `+ - *`, unary `-` | trap on overflow | mathematical integers, plus an obligation that the result fits the type |
| the same under `@overflow(wrap)` | wraps | reduction modulo 2^n (two's complement for signed types), no obligation |
| `/`, `%` | truncate toward zero; trap on zero and on signed `MIN / -1`, even under wrap | truncating division over `|a| / |b|`, with both obligations |
| `x.to_T()` | wraps silently | modulo reduction, plus a `lossless_conversion` obligation |
| `requires`, `ensures`, `assert` | runtime checks (traps) | obligations, proved for every input |
| `match` on an integer or `bool` | arms in order, the first match wins; guards; binders; must be exhaustive | an `if` chain over the scrutinee, bound once. Each arm knows that the arms before it did not match. A binder is scoped to its own guard and body. A `match` without `_`, an unguarded binder, or both `true` and `false` is refused, as Blood refuses it |
| `for i in a..b`, `a..=b` | bounds evaluated once; a reversed range runs zero times; `..=MAX` does not overflow | [an invariant](#loops), with the counter as a mathematical integer |
| `while c { ... }` | may not end | [an invariant and a measure](#loops) |
| `fail`, `fails`, `?`, `??`, `catch` | a declared error ends the function; `ensures` is not checked on that path | [a failure flag and an error code](#failures) |

Mathematical integers with range obligations are exact for trapping arithmetic: if no operation overflows, the machine result equals the mathematical one. A function's parameters are assumed to lie in their types' ranges.

## Modular verification

Each function is verified on its own. A call `f(args)` contributes:

1. the obligation `requires_f(args)` on the current path;
2. a fresh result `f(args)`, an **uninterpreted function** application, so equal calls give equal results;
3. the facts `range(f(args))` and `happens_f(args) ⇒ ensures_f(args, f(args))`, where `happens_f(args)` says that the call can happen at all: every argument is in its type's range, `requires_f(args)` holds and, in a recursion, the measure went down.

`happens_f` matters because facts carry no path condition. Without the range, `if x >= 10 { id(x - 10) } else { x - 5 }` would give `id(x - 10) == x - 10 >= 0`, so `x >= 10` in the other branch too, and its overflow would be "proved". Without the measure, `ensures { r => false }` on a recursive function would prove itself.

An obligation uses only the facts recorded before it. What is known after a loop rests on the invariant's obligations and on the loop ending, so it must not help to prove them.

The facts are sound because, once every claim is proved, every claimed function terminates without trapping on inputs that satisfy its `requires`, and returns a value that satisfies its `ensures`. This is why a single refused definition refuses the program: the proofs of its callers assume its contract. It is also why claim rule 4 exists. A callee of a claimed function is itself claimed, so no proof ever rests on an unclaimed definition. Trusted definitions are the stated exception: their callers' proofs assume them.

Paths are handled by symbolic execution. Each obligation is guarded by the path condition and by "has not returned yet". `if` branches are merged with `If(c, a, b)`, and an early `return` sets a symbolic returned flag. `&&` and `||` guard their right-hand side, so `b > 0 && a / b > 1` is safe.

## Termination

A function in a recursive strongly connected component of the call graph needs `/// proof: decreases <expr>`. At every call inside the component, the callee's measure on the arguments must be `>= 0` and strictly less than the caller's measure on its parameters. This is well-founded on the naturals. Without termination, modular reasoning is unsound: `fn spin(n) ensures { r => r == 42 } { spin(n) }` would be "proved".

Contracts may call other functions, through those functions' contracts, but not back into their own component. Otherwise `ensures { r => r == f(x) + 1 }` would assume a contradiction.

This proves that recursion ends. It does not prove that it fits on the stack: blood-security-lab's F-LANG-05 (deep recursion ends in SIGSEGV) is outside what BloodProof checks.

## Loops

A loop is verified with an invariant, as in Dafny or Why3, but written in plain Blood: the `assert`s that open the loop body. For `for i in a..b` (and `a..=b`), BloodProof:

1. evaluates `a` and `b` once, and proves the invariant on entry, with `i = a` (even when the range is empty, since it is also what is known after the loop);
2. gives every variable the body assigns a fresh value within its type's range, and `i` a fresh value between `a` and the range's end, then assumes the invariant. This stands for an arbitrary pass;
3. runs the body once symbolically with `i` below the end, checks every obligation in it, and proves the invariant again with `i + 1`;
4. continues after the loop from a fresh state in which the counter is at the end and the invariant holds.

A reversed range (`5..3`) runs zero times, and `..=MAX` does not overflow its counter. Both hold in Blood 0.0.30, and the encoding respects them because the counter is a mathematical integer bounded by the end, not a machine integer.

`while c { ... }` is the same, except that `c` is evaluated at the head of each pass, with its own obligations, and the state after the loop is one where the invariant holds and `c` is false. A `while` loop also needs a measure: `// proof: decreases <expr>`, a plain comment on the line before the loop, because Blood refuses `///` inside a body. The measure must be `>= 0` at the head of a pass and smaller after it. Without a measure, the loop is `UNPROVED` with a missing-annotation obligation. A `for` loop over a range always ends, so it needs none. Loops nest, and each has its own invariant.

After a loop, BloodProof knows only three things: what held before it about variables the loop does not assign, the invariant, and the exit condition. When a proof fails after a loop, the replay usually does not reproduce it, because the counterexample is a loop state the code never reaches. The report then says that the invariant is too weak.

Not supported: `loop`, `break`, `continue`, and `return`, `fail` or `?` inside a loop body.

## Failures

A function that declares `fails { E, ... }` ends in one of two ways: with a value, or with an error. BloodProof models an error as a path flag plus an error code. The code is the index of the error's tag among every error the program declares: `ns.E` for a struct, `ns.E.V` for an enum variant.

- `fail E {}`, `fail E.V` and `fail .V` end the function with that error. It must be listed in `fails` and carry no fields.
- `ensures` is checked on returns only. Blood does not check it on the failure path, and neither does BloodProof.
- A call to a fallible function gives an uninterpreted result as before, plus an uninterpreted `fails` flag and `error` code for that call. The code is one of the callee's declared errors. The callee's `ensures` is assumed only when it did not fail.
- The caller must handle the call, as Blood requires. `f(x)?` passes the failure on, so the caller must declare it. `f(x) ?? d` replaces it with `d`. `f(x) catch { E.V => ..., _ => ... }` picks an arm by error, and must cover every error `f` declares. An unhandled call is refused.

`catch` is supported only directly on a call. On a larger expression, Blood's `catch` catches only the `?` and `fail` inside it, a distinction that is easy to get wrong in a model. `try` blocks are not supported.

The interpreter returns a failure as a result (`fail <tag>`), not a trap. The differential harness prints failures the same way, so for the fixture's fallible functions the comparison with the compiled program covers failures too, tags included.

## Counterexamples and replay

When Z3 refutes an obligation, BloodProof reads the model's parameter values and the values of the calls involved. It then runs the function on those inputs in `interp.blood`, which implements Blood's runtime semantics independently of the Z3 encoding:

- **confirmed**: the expected trap (or silent wrap) happens. The bug is real;
- **not reproduced**: the code runs clean, so the refutation comes from a callee contract that promises less than its code does. The fix is to strengthen the callee's `ensures`, not the caller.

**In `pkg/verify`'s vocabulary.** Blood's own verification library reports a `Proof`: `Proved`, `Bounded`, `Sampled`, `Violated` or `Unknown`. `prove --json` gives each verdict in that vocabulary too (`verify`), so an agent that already reads `pkg/verify` results reads BloodProof's the same way. `PROVED` is `Proved`. A refutation is `Violated` only when the replay runs an input that meets the `requires` into a real trap (`confirmed`, or `this input first hits`). Otherwise, and for every other refusal, it is `Unknown`. `TRUSTED` and `UNCLAIMED` map to `null`, because an assumption and a non-claim are not evidence either way. BloodProof never reports `Bounded` or `Sampled`: its answers are for every input or none.

**For agents.** `skills/bloodproof/SKILL.md` follows the format of Blood's own skill. It gives the loop, how to fix each verdict from the JSON, and the moves that would game the gate: adding `trusted`, deleting contracts, running `certify` to turn CI green, and editing signed records. When CI checks a signed certificate with `--trust`, it catches those moves anyway, because the agent holds no signing key. The skill tells an agent not to try them.

The Rattle edition of proof-gap-lab used the same check: every refused theorem was replayed on Rattle's interpreter.

## Soundness evidence

- `src/soundness_tests.blood` runs every proved function from the examples on 3000 inputs each (a seeded SplitMix64 generator, biased to type boundaries). Each run must finish without a trap or a silent wrap, and satisfy its `ensures`, which the interpreter checks at runtime as Blood does.
- `src/vcgen_tests.blood` and `src/subset_tests.blood` (`match`, loops, failures) hold one small program per rule, with a negative case beside each positive one. `src/frontend_tests.blood` covers agreement, disagreement and rejection by the compiler. `src/examples_tests.blood` and `src/cli_tests.blood` pin the verdicts of the examples, the certificate checks and every signing path.
- `blood test` runs all of them. CI runs `scripts/ci.sh` (tests, proof gate, refused examples, differential record, run receipt) on Ubuntu 26.04 with the distribution's Z3, OpenSSL and Clang. `scripts/ci-docker.sh` runs the same job locally in that container.
- A test must not depend on which counterexample the solver returns: Z3 versions differ, and a model that one version picks can be unreachable on another. A test that replays a counterexample constrains the inputs (through `requires`) so that every model reaches the failure.
- `scripts/blood-check.sh` confirms that every example is valid Blood and behaves as the model predicts, including the runtime trap in `requires_gap`.
- `bloodproof differential fixtures/boundaries.blood` checks the interpreter, the oracle for replay and for the soundness tests, against what the real compiler builds, at each optimisation profile. See [the differential fixture](#model-against-compiler-the-differential-fixture).
- `src/verifier_tests.blood` pins the model revision to the model's source, so a verdict's recorded revision names one model.

This is evidence, not a proof of BloodProof itself: the encoding is trusted, as Rattle trusts its front end.

## Certificates and hashing

A certificate maps each definition to its verdict, its contract fingerprint and its source fingerprint:

- proved definitions are checked against the **contract** fingerprint. Bodies may change while their proofs still pass; changed contracts must be re-reviewed;
- trusted definitions are checked against the **source** fingerprint;
- unclaimed definitions are recorded as `unclaimed`. Deleting a contract (and its `trusted` note) is the cheapest way out of a proof, and `prove` accepts the result. `check` does not: a definition certified with any other verdict that is now unclaimed fails as `claim-withdrawn`, until a reviewer re-certifies it.

Fingerprints are computed over the token stream (kind and text of each token), so whitespace and `//` comments do not matter. `///` doc comments and `// proof:` comments do, because proof annotations live there.

**Hash choice.** SHA-512 by default; SHA3-512 with `--hash sha3-512`. Both give 256-bit collision resistance, which stays strong against quantum search. The algorithm is configurable and recorded in each certificate (`"hash": "sha512"`, and a `sha512:` prefix on every fingerprint), so a future algorithm can be added without breaking the format.

**Signatures: ML-DSA-65.** Fingerprints guard against accidental drift, but they do not prove who certified the program: anyone who can edit the code can also regenerate an unsigned certificate. `certify --sign` adds an ML-DSA signature, and `check --trust` / `gate --trust` require one from a trusted public key.

| Choice | Value | Why |
|---|---|---|
| Algorithm | ML-DSA-65 (FIPS 204, NIST category 3) by default; ML-DSA-44 and ML-DSA-87 selectable | the NIST post-quantum signature standard; 65 balances strength and size |
| Implementation | the `openssl` command, 3.5 or newer (`genpkey`, `pkeyutl -rawin`, `dgst`) | maintained and audited; Blood's own crypto packages have no ML-DSA and no audit, and BloodProof hand-rolls nothing |
| Message | canonical JSON of the certificate without `signature` (sorted keys, no whitespace, UTF-8) | stable across tools and re-serialisation |
| Context | one FIPS 204 context string per document kind: `bloodproof-certificate/1`, `bloodproof-differential/1`, `bloodproof-receipt/1` | domain separation: a signature over one kind of document never verifies as another |
| Key identity | SHA-512 of the raw public key, stored as `key_id` | selects the trusted key; the algorithm is also recorded, never guessed |
| Keys | PKCS#8 PEM private key, created with mode 0600 and never overwritten; encrypted with AES-256-CBC (PBES2, PBKDF2-HMAC-SHA256) under `BLOODPROOF_KEY_PASSPHRASE` when set; SPKI PEM public key | standard formats that other tools can read |
| Passphrase | read by OpenSSL from the environment (`-pass env:` / `-passin env:`), never on a command line | keeps it out of process listings; an encrypted key without the variable fails instead of prompting |

Costs: a signature is 3,309 bytes and a public key 1,952 bytes, against 64 and 32 for Ed25519. That is negligible for a file signed once per certification. Signing and verification take milliseconds.

Pure ML-DSA, not a hybrid with Ed25519: no verifier of these certificates needs a classical signature, and a hybrid would add a second key to manage for no interoperability gain. If one is ever needed, the `alg` field allows a composite scheme to be added without a format break.

**Example key.** `examples/ledger.cert.json` is signed with a key whose private half is kept outside the repository (encrypted, passphrase in the maintainer's keychain). `examples/ledger.pub.pem` is its public half, and CI verifies the signature.

## Evidence layers

A green CI run can mean several different things: the source was proved, a reviewer accepted the contracts, something was built, the compiler behaves as the model says. BloodProof keeps each in its own layer. Every layer has one **subject**, produces one **record**, and that record states its own **claim** and **scope**. No layer claims anything about another layer's subject.

| Layer | Subject | Record | Module | Leaves the run as |
|---|---|---|---|---|
| Verifier and model | BloodProof itself: version, model revision, executable, Z3, OpenSSL | `VerifierIdentity` | `verifier.blood` | part of every receipt and differential record |
| Source proof | the source files (exact bytes), under the model | `ProofRecord` | `proof.blood` (proof by `vcgen.blood`) | the receipt's `source_proof` |
| Front end | the same files, as the Blood compiler reads them | `FrontEnd` | `frontend.blood` | the receipt's `front_end` |
| Review | the certificate: what a reviewer accepted | `ReviewRecord` | `certificate.blood` | the certificate file, and the receipt's `review` |
| Build | the artifact, its toolchain and flags, the sources it compiles | `BuildRecord` | `build.blood` | the receipt's `build` |
| Model against compiler | a toolchain, its flags, a fixture, and the model | differential record | `differential.blood` | a standalone `bloodproof-differential/1` file |
| Receipt | one run: binds the others by digest | run receipt | `receipt.blood` | a `bloodproof-receipt/1` file |

`evidence.blood` holds the shared vocabulary (file digests), `signing.blood` the one signing scheme with a context per document kind, and `cli.blood` only orchestrates: it asks each layer for its record and hands them to the receipt.

Three rules hold the layers apart:

1. **One subject per record.** A proof record is about source bytes, never about a binary. A build record says what was built, never that it works. A differential record is about a toolchain and the model, never about an artifact.
2. **Claims are computed, not written.** A receipt's `claims` are the `claim` of each record it binds. The receipt module refuses to issue a receipt from a record that did not show what it must (a refused proof, a front end the compiler rejected or disagreed with, an unmatched certificate, a rejected signature, a build that compiles unchecked sources, compiled evidence without a build). So a receipt cannot claim more than its records show, whichever command asks for it.
3. **Each layer changes on its own clock.** The certificate changes only on re-certification, so proved refactors keep it. Differential records change with the toolchain. Receipts change every run. An unchanged certificate digest across two receipts means the same reviewed contracts. A new source or artifact digest means a new build, and the receipt says no proof covers it.

### Verifier and model

Every verdict rests on BloodProof's model of Blood: the subset the parser accepts, the SMT encoding, and the interpreter that replays counterexamples and judges the differential fixture. The model has a **revision**, `blood-<release>/<n>`: the Blood release it was checked against, and a counter.

The revision is pinned to the model's source. `model_pin()` is the SHA-512 of the model files (`ast`, `lexer`, `parser`, `vcgen`, `interp`), ignoring blank lines and whole-line comments, and `src/verifier_tests.blood` recomputes it. Any change to what the model means fails that test until the revision is bumped and the pin updated. A recorded revision therefore names exactly one model.

Receipts and differential records carry the revision; certificates do not. A new model must not undo a reviewer's acceptance of a contract, but it does change what a run's verdict rests on, and it voids differential records made under the old one.

The verifier identity also records the digest of the running executable (from `argv[0]`, searched on `PATH`), and the Z3 and OpenSSL versions.

### Source proof

The proof is `vcgen`'s. The proof record adds what the proof is about but does not itself carry: the exact bytes of the files it read. Certificates fingerprint token streams, so that comments and layout do not force a re-review. Proof records digest bytes, so that they name one input. The record lists each definition's verdict, the counts (proved, trusted, unclaimed, refused), and `--strict`. Its claim is `proved` when no claim was refused (and, under `--strict`, nothing was trusted). Its scope says that unclaimed definitions are listed, not proved.

### Front end

BloodProof reads Blood with its own lexer and parser. If that reading drifts from the compiler's, a proof could be about code that Blood refuses, or about a contract that Blood reads differently. So the front-end layer asks the compiler about the same files:

1. `blood --json check`: Blood accepts them. Names resolve, types check, every `match` is exhaustive, every `fail` is declared the way Blood wants it. If not, the state is `rejected`, with the first diagnostic.
2. `blood --json map --names --all`: the compiler and BloodProof see the same functions and refinement types, in both directions.
3. `blood --json map --sig --all`, plus `blood --json show --sig` for private definitions, which `map --sig` leaves out. For every claimed function whose signature BloodProof modelled, and every claimed refinement type, the tokens from `(` (or `=`) to the end must be BloodProof's, token for token: parameters, return type, `fails`, `requires`, `ensures`. Comments and layout do not count. A changed operator, literal or type does.

The files are checked in their own package when they all lie under one package's `src`. Otherwise (`examples/`, for instance) they are checked in a temporary package that holds copies of exactly those files.

The record's claim is `agreed`, `disagreed`, `rejected` or `not checked`. A disagreement or a rejection refuses `prove`, `certify`, `check` and `gate`, exactly as a refused proof does. `not checked` (no `blood` found, or `--no-compiler`) is allowed, and the report, the JSON and the receipt all say so. `verify-receipt --require-front-end` accepts only `agreed`.

The check covers what the compiler exposes: whether it accepts the files, the set of definitions, and their signatures. Blood 0.0.30 has no way to export a function body (`blood show --expanded` only expands `@derive`). So BloodProof's reading of bodies is checked only indirectly, by replay, the soundness tests and the differential. The compiler never decides a verdict. It can only refuse a run whose reading it does not share. It costs three or four compiler calls per run, about 0.15 s on the examples.

### Review

The certificate is described [above](#certificates-and-hashing). For one run, the review record holds the certificate file's byte digest, its signature status (`verified`, `present, not verified`, `unsigned` or `rejected`), the key id that verified it, and each definition's status from the comparison: `contract-match`, `body-changed` (proved, contract unchanged), `trusted-source-match`, `unclaimed-match`, or a failure code (`claim-withdrawn` among them). Its claim is `matched` when every definition passed and the signature was not rejected.

### Build

`gate` runs the build only when the check passes, and the build layer records what it did:

| Field | What |
|---|---|
| `command`, `dir`, `exit` | the build command, the directory it ran in (`--build-dir`), its exit code |
| `profile`, `opt`, `lto`, `target`, `codegen_flags` | for a `blood build` command: `dev`, `release` or `default` (no flag), and the flags that change code generation. `--pgo` is left out of `codegen_flags`: its profile belongs to one program, not to the toolchain |
| `toolchain` | `blood --version`; the backend compiler (`BLOOD_CC`, else `clang`), its version and host target; `BLOOD_CC`, `BLOOD_CPU`, `BLOOD_DEV_BACKEND`, `BLOOD_DEV_CC` when set |
| `sources` | the `.blood` files the build compiles, each with its digest and whether it was checked |
| `artifact` | the built file (`--artifact`, else the build command's `-o`) and its byte digest |

**The source set** closes the gap between "these files were proved" and "this artifact was built". For a `blood build` of a package, BloodProof reads the build directory's `package.blood`, lists every `.blood` file under its `src`, and marks each one checked when a proved source has exactly its bytes. Matching by bytes, not paths, means it does not matter where the check and the build ran from. If any compiled source was not checked, the gate refuses before the build runs: that is the same rule as everywhere else in BloodProof, applied to files. Trusted definitions are fine; unchecked files are not. When the set cannot be determined (the command is not a `blood build`, or the directory holds a workspace), the record says `not determined` and why, and `verify-receipt --require-complete` will not accept it.

The build record's claim is always `recorded, not proved`. Nothing in BloodProof checks the artifact's machine code.

**Digests identify, they do not reproduce.** Blood 0.0.30 builds are not always bit-for-bit reproducible on macOS (two `--release` builds of the same source can differ), so a rebuild may get a new artifact digest. A build record names one build.

### Model against compiler: the differential fixture

Replay and the soundness tests check the prover against BloodProof's own interpreter. Both assume that the interpreter is what Blood does. The compiler can break that assumption even where the source model is right. [anomalyco/blood#14399](https://github.com/anomalyco/blood/issues/14399) is an example: with Apple clang 21 on macOS arm64, a `--release` build (and a build with no profile flag) computes `std.num.min(i, n) - 1` in a loop as `i - 1`, while `--dev` and `--opt 1` are right. That code indexes a vector, outside the subset, so no proof was wrong. But a proof about the source says nothing about that binary, and the same could happen inside the subset.

This layer measures that gap for one toolchain. Its subject is the toolchain and the model, never an artifact, so it has its own document:

1. **The fixture** is a Blood file of functions inside the subset, with integer or `bool` parameters and results, one namespace, no `main`. Any error a function raises is declared in the fixture and carries no fields. [`fixtures/boundaries.blood`](../fixtures/boundaries.blood) has 50 functions. They cover trapping `+ - *` and unary `-` at every width, the same under `@overflow(wrap)`, and `/` and `%` signed and unsigned (including `MIN / -1` under wrap). They also cover every kind of conversion, signed and unsigned comparisons, early `return`, `requires`, `ensures`, `assert` and short-circuit guards. Then come `match` with literals, guards and binders, `for` and `while` loops, and failures handled with `?`, `??` and `catch`. The `min(i, n) - 1` shape of #14399 appears twice, without and with its loop. Neither reproduces that bug, which needs the vector.
2. **Cases.** Each parameter takes its type's boundary values: MIN, MIN+1, -2^(n/2), -2, -1, 0, 1, 2, 2^(n/2), MAX-1, MAX (signed); 0, 1, 2, 2^(n/2), 2^(n-1), MAX-1, MAX (unsigned). Every combination runs, up to 512 per function: 2,714 cases for the shipped fixture, 427 of them traps.
3. **Expected outcomes** come from the interpreter: a value, a failure with its tag, or a trap kind and the function it happens in. Cases that exceed the interpreter's step or depth limits are left out.
4. **The harness** is the fixture plus a generated `main` that reads `name arg...` lines from a file and prints one result per line. A function that can fail is called through a generated `bp_show_<name>`, which catches each declared error and prints `fail <tag>`. Inputs arrive at run time, so Clang cannot fold the cases into constants. It is built with `blood build` and each profile's flags, in a private scratch package.
5. **Comparison.** Expected returns run in one process. Each expected trap runs in its own, because a trap ends the process, and the `blood trap: <kind> in <pkg>:<function>` line must name the same kind and function. If the batch fails, every case is re-run alone to name the one that differs.

`bloodproof differential FIXTURE --profile ... --record PATH [--sign KEY]` writes the **differential record** (`bloodproof-differential/1`): its `subject` (toolchain identity and fixture digest), the verifier identity (with the model revision), and for each profile its flags, case counts, claim (`matched`, `differs` or `not checked`) and every difference. `--json` prints it. Profiles are `dev`, `release`, `default` (no flag), `opt0`...`opt3`, `opts` and `optz`; `dev` and `release` by default.

**Citing a record.** `gate --differential RECORD` cites a record for the build's compiled behaviour. Before the build runs, the gate requires that the record was made under this verifier's model revision; that its toolchain identity equals this environment's (Blood version, backend version, host target, and the `BLOOD_*` variables); that it has a profile whose flags are exactly the build's `codegen_flags` (no flags means `default`, not `release`); and that this profile matched. Otherwise the gate refuses. One record serves every build with the same toolchain and flags, which is what its subject says it should.

A record is a measurement anyone can repeat, not a human's acceptance, so an unsigned record may be cited. The receipt records its signature status. With `--trust`, a signed record must verify; a rejected signature refuses the gate.

A match is evidence about this Blood, this Clang, these flags and these cases, nothing more. A difference means compiled code does not do what the proofs assume: do not trust compiled results from that toolchain and profile until it is explained. The test suite injects a miscompile (a `blood` wrapper that changes one answer) and requires the differential to catch it.

### Run receipts

`check --receipt PATH` and `gate --receipt PATH` issue a `bloodproof-receipt/1` file after a passing run, and only then. It binds:

| Section | Record | Present |
|---|---|---|
| `verifier` | `VerifierIdentity` | always |
| `source_proof` | `ProofRecord`: each source's path and byte digest, verdicts, counts | always |
| `front_end` | `FrontEnd`: the compiler's version, where it checked the files, how many signatures it compared, and every finding | always |
| `review` | `ReviewRecord`: the certificate's byte digest and signing key id, signature status, each definition's status | always |
| `build` | `BuildRecord` | `gate` |
| `compiled_behavior` | the cited differential record's path, digest, key id, signature status, matched profile and subject | `gate --differential` |
| `claims` | each record's claim: `source_proof`, `front_end`, `certificate`, `certificate_signature`, `build`, `build_sources`, `compiled_behavior` | always |
| `ci` | on GitHub Actions: repository, commit, ref, workflow, run id and attempt | on CI |
| `created`, `hash` | RFC 3339 time; the certificate's digest algorithm | always |

Each section carries its record's own `claim` and `scope`. The receipt is signed (optionally, `--sign`) under `bloodproof-receipt/1`.

`verify-receipt` is the downstream check. It verifies the signature, then re-digests what it is given and compares with the records: the source files (all of them, and only them), `--cert`, `--artifact` and `--differential`. `--require-complete` requires that every compiled source was checked; `--require-compiled` requires a cited differential record; `--require-front-end` requires that the compiler agreed with BloodProof's reading of the sources. So a deploy step can insist that the artifact it ships is the one a passing, signed run built, from sources that were all proved, with a toolchain whose compiled behaviour was measured.

What a receipt does **not** say: that the artifact is correct. The proof covers the sources under the model; the build record says this artifact was built from exactly those sources with this toolchain; the differential record says this toolchain compiles the fixture's cases the way the model says. None of them checks the artifact's machine code.

## Limits and next steps

- The subset: no structs or enums as values, strings, vectors, generics, methods, closures, effects, `loop`/`break`/`continue`, early exits from a loop, `try` blocks, `catch` on anything but a call, or errors that carry fields. Structs of scalars are the natural next step.
- Loop invariants are written, not inferred. A loop without one is still checked, but nothing is known after it about what it assigns.
- The front end compares what the compiler exposes (acceptance, the set of definitions, signatures), not bodies.
- Claim rule 3 matches names, not resolved calls, in code BloodProof cannot parse. It errs towards claiming, so an unrelated local that shares a name with a function that has a `requires` makes its definition claimed.
- Non-linear arithmetic can make Z3 return `unknown`. That is reported as `UNKNOWN` and refused; `--timeout` raises the per-obligation limit.
- It proves the source only. It does not prove the Blood compiler's output, unlike Rattle's compiled-proof tier. The differential layer samples compiled behaviour on boundary cases of the same constructs; it is a test, not a proof, and it is about the toolchain, not the artifact.
- The source set is read from a package's `package.blood`; workspace builds are recorded as `not determined`.
