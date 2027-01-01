---
name: bloodproof
description: Prove Blood contracts with BloodProof, and act on its verdicts, certificates and receipts. Use when a task adds or changes `requires`, `ensures`, `assert` or a `/// proof:` annotation in `.blood` code, touches a `bloodproof.cert.json`, a run receipt or a differential record, or when CI reports a BloodProof refusal.
---

# BloodProof

BloodProof proves Blood contracts for every input with Z3, and replays each counterexample on an interpreter. It complements Blood: Blood checks `requires`, `ensures` and `assert` at runtime, and `blood test` samples inputs. BloodProof proves the contracts before the build, or refuses the build with an input that breaks them.

> Experimental. A `PROVED` verdict is about the source, under BloodProof's model of Blood 0.0.30. It says nothing about the compiled binary.

- **Inner loop:** edit, `bloodproof prove FILES... --json`, read it, fix, repeat.
- **Finish:** `bloodproof check FILES... --cert bloodproof.cert.json` if the project has a certificate; `blood test` as usual.
- **Setup:** `blood build bloodproof.main -o bin/bloodproof` in this repo; needs `z3` and OpenSSL 3.5+ (`BLOODPROOF_Z3`, `BLOODPROOF_OPENSSL` override the `PATH` lookup).

## What is claimed

A definition owes a proof when:
1. BloodProof can model it. Then every trap and contract in it is an obligation.
2. It declares a contract (`requires`, `ensures`, `assert`, `type ... where`) or a `/// proof:` annotation.
3. It calls a function that has a `requires`.
4. A claimed definition calls it.

Anything else is `UNCLAIMED`: listed, never refused. `--strict` claims every definition and refuses `trusted` ones.

**The subset:** `u8`..`u64`, `i8`..`i64` and `bool` parameters and results; `let`, reassignment, `+=`; `if`/`else`; early `return`; arithmetic, comparisons, `&&`, `||`; `assert`; `.to_u8()`..`.to_i64()`; `std.u64.MAX` and friends; `@overflow(wrap)`; calls and recursion (with `/// proof: decreases <expr>`).

**Outside it:** strings, structs, enums, vectors, `match`, loops, `try`/`catch`, `fail`, `needs`/`fails`/`provide`, methods, generics, closures, bitwise operators.

## Reading `prove --json`

`{ "ok": bool, "defs": [...] }`. Each def has:

| Field | Meaning |
|---|---|
| `verdict` | `proved`, `refuted`, `unproved`, `unknown`, `unsupported`, `trusted`, `unclaimed` |
| `verify` | the verdict in `pkg/verify`'s `Proof` vocabulary: `Proved`; `Violated` (a replay hit a real trap); `Unknown`; `null` for trusted or unclaimed |
| `claimed_because` | which rule claims it; `null` when unclaimed |
| `reason` | why it is trusted, unsupported or unclaimed |
| `obligations[]` | `kind`, `property`, `line`, `col`, `status`, `missing_proof`, `counterexample`, `inputs`, `replay` |

Exit codes: `0` every claim has its proof, `1` refused, `2` usage error or missing tool.

## Fixing each verdict

| Verdict | What it means | Do this |
|---|---|---|
| `refuted`, replay `confirmed: ...` | that input really traps, or breaks the `ensures` | Fix the code, or add a `requires` that excludes the input (its callers then owe it). |
| `refuted`, replay `this input first hits ...` | the input reaches a different trap first | Fix that trap first. |
| `refuted`, replay `not reproduced ... Strengthen that callee's ensures` | the code is fine; a callee promises too little | Strengthen the callee's `ensures`, not the caller. |
| `refuted`, replay `the input breaks ...'s own requires` | run for real, the counterexample fails the function's own `requires`. Usually the `requires` calls a function whose `ensures` allows results its code never returns | Strengthen that callee's `ensures`. |
| `unproved` (`missing_proof: true`) | recursion without a measure | Add `/// proof: decreases <expr>` (stays ≥ 0, shrinks on every recursive call). |
| `unknown` | solver timeout | Raise `--timeout MS`, or add an `assert` as a stepping stone (it is proved, then used as a fact). |
| `unsupported` | claimed, but outside the subset; `reason` says why it is claimed | Move the arithmetic into a subset function with a contract and keep the rest as an I/O shell, or rewrite it inside the subset (a loop as recursion). Otherwise ask a human for `/// proof: trusted <reason>`. |
| `unclaimed` | no claim, and nothing proved depends on it | Nothing. If it should guarantee something, give it a contract. |
| `trusted` | a human vouches for it | Leave it. An edit to it needs a new review. |

## Never, to get a build through

- Never add `/// proof: trusted` to silence a refusal. It is a human's statement, not a fix.
- Never delete or weaken a `requires`, `ensures` or `assert` just to pass. `check` reports a deleted certified contract as `claim-withdrawn`, and a changed one as `contract-changed`.
- Never run `certify` to make CI green. A certificate records a human review. If `check` reports `never-certified`, `contract-changed`, `claim-withdrawn`, `trusted-source-changed` or `removed`, report it and let a human re-certify.
- Never edit a certificate, receipt or differential record by hand. They are signed with ML-DSA; edits are rejected.
- Never use `examples/*.key` or print `BLOODPROOF_KEY_PASSPHRASE`. Private keys (`*.key`) are not committed.

## Certificates, gates and receipts

| Task | Command |
|---|---|
| CI gate | `bloodproof check FILES... --cert C --trust KEY.pub [--receipt run.json]` |
| Build only if the check passes, from checked sources only | `bloodproof gate FILES... --cert C [--trust K] [--build-dir D] -- blood build ...` |
| Measure a toolchain once | `bloodproof differential fixtures/boundaries.blood --profile release --record D.json` |
| Cite that record at build time | `gate ... --differential D.json -- blood build ... --release` |
| Check a receipt downstream | `bloodproof verify-receipt --receipt run.json --trust K [FILES...] [--cert C] [--artifact A]` |

A receipt keeps the layers apart: source proof (`proved`), certificate (`matched`), build (`recorded, not proved`), build sources, compiled behaviour. Report them with those words. Don't describe a build as "proved".

More: `README.md`, and `docs/DESIGN.md` for the semantics and the soundness argument.
