# BloodProof design

## The rule

Every top-level Blood item is a definition, and every definition needs a proof, as in Rattle. Functions inside the modelled subset get their obligations proved. Anything else (a function with strings or loops, a `type ... where`, an `impl`) is still recorded and **refused** as `UNSUPPORTED`, unless it carries `/// proof: trusted <reason>`. Plain `struct` and `enum` items carry no executable code, and `test` blocks are not part of the built program, so none of them carries an obligation. The tool is fail-closed: nothing it cannot model passes in silence.

## Implementation

BloodProof is a Blood program (`package.blood`, toolchain 0.0.30). It has its own lexer and parser for the subset it models, so it reads `.blood` files without calling the compiler. Two external tools do the work that must not be hand-rolled:

| Tool | Used for | Found via |
|---|---|---|
| [Z3](https://github.com/Z3Prover/z3) (4.13 or newer) | proving obligations, finding counterexamples | `BLOODPROOF_Z3`, else `z3` on `PATH` |
| OpenSSL (3.5 or newer) | SHA-512 / SHA3-512 fingerprints, ML-DSA key generation, signing and verification | `BLOODPROOF_OPENSSL`, else `openssl` on `PATH` |

Both run as subprocesses through `std.sys.Process`, with inputs passed as files in a private (mode 0700) scratch directory that is removed afterwards. A missing tool is a usage error (exit 2), never a pass.

**One solver run per program.** `vcgen.blood` turns each function into SMT-LIB 2 text. Every intermediate value is bound to a fresh constant by an equation (`|t:N|`, `|c:N|` for call results), so terms stay small and linear in the size of the function. Each function's facts sit inside `(push 1)` / `(pop 1)`, and each obligation inside a nested scope that asserts its negation, followed by `(check-sat)` and `(get-value ...)` for the counterexample. Markers printed with `(echo ...)` tie every answer back to its obligation, and `smt.blood` parses Z3's S-expression output. `sat` means refuted, `unsat` proved, anything else `UNKNOWN`.

## Semantics

BloodProof encodes Blood 0.0.28 semantics (re-checked unchanged on 0.0.30), checked against the compiler in blood-security-lab's pinned image:

| Construct | Blood | Encoding |
|---|---|---|
| `+ - *`, unary `-` | trap on overflow | mathematical integers, plus an obligation that the result fits the type |
| the same under `@overflow(wrap)` | wraps | reduction modulo 2^n (two's complement for signed types), no obligation |
| `/`, `%` | truncate toward zero; trap on zero and on signed `MIN / -1`, even under wrap | truncating division over `|a| / |b|`, with both obligations |
| `x.to_T()` | wraps silently | modulo reduction, plus a `lossless_conversion` obligation |
| `requires`, `ensures`, `assert` | runtime checks (traps) | obligations, proved for every input |

Mathematical integers with range obligations are exact for trapping arithmetic: if no operation overflows, the machine result equals the mathematical one. A function's parameters are assumed to lie in their types' ranges.

## Modular verification

Each function is verified on its own. A call `f(args)` contributes:

1. the obligation `requires_f(args)` on the current path;
2. a fresh result `f(args)`, an **uninterpreted function** application, so equal calls give equal results;
3. the facts `range(f(args))` and `requires_f(args) ⇒ ensures_f(args, f(args))`.

The facts are sound because, once the whole program is proved, every function terminates without trapping on inputs that satisfy its `requires`, and returns a value that satisfies its `ensures`. This is why a single refused definition refuses the program: the proofs of its callers assume its contract.

Paths are handled by symbolic execution. Each obligation is guarded by the path condition and by "has not returned yet". `if` branches are merged with `If(c, a, b)`, and an early `return` sets a symbolic returned flag. `&&` and `||` guard their right-hand side, so `b > 0 && a / b > 1` is safe.

## Termination

A function in a recursive strongly connected component of the call graph needs `/// proof: decreases <expr>`. At every call inside the component, the callee's measure on the arguments must be `>= 0` and strictly less than the caller's measure on its parameters. This is well-founded on the naturals. Without termination, modular reasoning is unsound: `fn spin(n) ensures { r => r == 42 } { spin(n) }` would be "proved".

Contracts may call other functions, through those functions' contracts, but not back into their own component. Otherwise `ensures { r => r == f(x) + 1 }` would assume a contradiction.

This proves that recursion ends. It does not prove that it fits on the stack: blood-security-lab's F-LANG-05 (deep recursion ends in SIGSEGV) is outside what BloodProof checks.

## Counterexamples and replay

When Z3 refutes an obligation, BloodProof reads the model's parameter values and the values of the calls involved. It then runs the function on those inputs in `interp.blood`, which implements Blood's runtime semantics independently of the Z3 encoding:

- **confirmed**: the expected trap (or silent wrap) happens. The bug is real;
- **not reproduced**: the code runs clean, so the refutation comes from a callee contract that promises less than its code does. The fix is to strengthen the callee's `ensures`, not the caller.

The Rattle edition of proof-gap-lab used the same check: every refused theorem was replayed on Rattle's interpreter.

## Soundness evidence

- `src/soundness_tests.blood` runs every proved function from the examples on 3000 inputs each (a seeded SplitMix64 generator, biased to type boundaries). Each run must finish without a trap or a silent wrap, and satisfy its `ensures`, which the interpreter checks at runtime as Blood does.
- `src/vcgen_tests.blood` holds one small program per rule, with a negative case beside each positive one. `src/examples_tests.blood` and `src/cli_tests.blood` pin the verdicts of the examples, the certificate checks and every signing path.
- `blood test` runs all of them; CI runs them on Ubuntu 26.04 with the distribution's Z3 and OpenSSL.
- `scripts/blood-check.sh` confirms that every example is valid Blood and behaves as the model predicts, including the runtime trap in `requires_gap`.

This is evidence, not a proof of BloodProof itself: the encoding is trusted, as Rattle trusts its front end.

## Certificates and hashing

A certificate maps each definition to its verdict, its contract fingerprint and its source fingerprint:

- proved definitions are checked against the **contract** fingerprint. Bodies may change while their proofs still pass; changed contracts must be re-reviewed;
- trusted definitions are checked against the **source** fingerprint.

Fingerprints are computed over the token stream (kind and text of each token), so whitespace and `//` comments do not matter, but `///` doc comments do, because proof annotations live there.

**Hash choice.** SHA-512 by default; SHA3-512 with `--hash sha3-512`. Both give 256-bit collision resistance, which stays strong against quantum search. The algorithm is configurable and recorded in each certificate (`"hash": "sha512"`, and a `sha512:` prefix on every fingerprint), so a future algorithm can be added without breaking the format.

**Signatures: ML-DSA-65.** Fingerprints guard against accidental drift, but they do not prove who certified the program: anyone who can edit the code can also regenerate an unsigned certificate. `certify --sign` adds an ML-DSA signature, and `check --trust` / `gate --trust` require one from a trusted public key.

| Choice | Value | Why |
|---|---|---|
| Algorithm | ML-DSA-65 (FIPS 204, NIST category 3) by default; ML-DSA-44 and ML-DSA-87 selectable | the NIST post-quantum signature standard; 65 balances strength and size |
| Implementation | the `openssl` command, 3.5 or newer (`genpkey`, `pkeyutl -rawin`, `dgst`) | maintained and audited; Blood's own crypto packages have no ML-DSA and no audit, and BloodProof hand-rolls nothing |
| Message | canonical JSON of the certificate without `signature` (sorted keys, no whitespace, UTF-8) | stable across tools and re-serialisation |
| Context | `bloodproof-certificate/1` (FIPS 204 context string) | domain separation: a signature cannot be replayed for another purpose |
| Key identity | SHA-512 of the raw public key, stored as `key_id` | selects the trusted key; the algorithm is also recorded, never guessed |
| Keys | PKCS#8 PEM private key, created with mode 0600 and never overwritten; encrypted with AES-256-CBC (PBES2, PBKDF2-HMAC-SHA256) under `BLOODPROOF_KEY_PASSPHRASE` when set; SPKI PEM public key | standard formats that other tools can read |
| Passphrase | read by OpenSSL from the environment (`-pass env:` / `-passin env:`), never on a command line | keeps it out of process listings; an encrypted key without the variable fails instead of prompting |

Costs: a signature is 3,309 bytes and a public key 1,952 bytes, against 64 and 32 for Ed25519. That is negligible for a file signed once per certification. Signing and verification take milliseconds.

Pure ML-DSA, not a hybrid with Ed25519: no verifier of these certificates needs a classical signature, and a hybrid would add a second key to manage for no interoperability gain. If one is ever needed, the `alg` field allows a composite scheme to be added without a format break.

**Example key.** `examples/ledger.cert.json` is signed with a key whose private half is kept outside the repository (encrypted, passphrase in the maintainer's keychain). `examples/ledger.pub.pem` is its public half, and CI verifies the signature.

## Limits and next steps

- The subset: no loops (they would need loop invariants), `match`, structs, enums, strings, vectors, generics, effects or failures. Loops with `/// proof: invariant` annotations and structs of scalars are the natural next steps.
- Non-linear arithmetic can make Z3 return `unknown`. That is reported as `UNKNOWN` and refused; `--timeout` raises the per-obligation limit.
- It proves the source only. It does not prove the Blood compiler's output, unlike Rattle's compiled-proof tier.
