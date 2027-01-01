# BloodProof

**Every Blood definition carries its proof.** BloodProof is a verifier and build gate for the [Blood](https://github.com/anomalyco/blood) language, built on the model of [Rattle](https://github.com/anthropics/rattle), Anthropic's verified language: each function states a contract, a solver proves it for every input, and a program in which any definition lacks a proof is refused before it is built.

> Research prototype. Not affiliated with the Blood or Rattle projects. BloodProof checks a subset of Blood (integers, booleans, functions, recursion); everything outside it is refused or must be explicitly trusted, never skipped in silence.

## Why

[blood-security-lab](https://github.com/cmdaniel/blood-security-lab) found that Blood's `requires` contracts are proved at build time only when an argument is a literal (finding F-LANG-06). Anything else builds, then traps at runtime:

```blood
fn half(x: u64) -> u64 requires x > 0 ensures { r => r < x } { x / 2 }
fn risky() -> u64 { half(zero(5u64)) }     // zero(5) is 0 at runtime
```

| | `blood run` (0.0.28) | `bloodproof prove` |
|---|---|---|
| `risky` | builds, then `blood trap: requires_violation`, exit 101 | **refused before the build**: `counterexample: zero(5) = 0`, replay confirms `requires_violation in gap.half` |

Rattle closes this gap by design: no definition builds unless its contract is proved. BloodProof brings the same rule to Blood, on top of the real Blood syntax (`requires`, `ensures { r => ... }`), so annotated files still compile unchanged with `blood`.

## Rattle, Blood and BloodProof

| | Rattle | Blood | Blood + BloodProof |
|---|---|---|---|
| Contracts in the language | `requires` / `ensures` | `requires` / `ensures` | the same Blood contracts |
| When a contract is checked | build time, for every input | build time for literals only, otherwise at runtime (trap) | build time, for every input |
| A definition with no proof | refused | builds | refused, unless marked `trusted` |
| Overflow and division | proved absent | runtime trap | proved absent |
| Integer conversions | proved | silent wrap | proved lossless |
| Termination | `#[total]` | not checked | `/// proof: decreases` measure |
| Proof checker | AnTT | — | Z3 |
| Reaches the machine code | yes, down to an x86 model | — | no: proves the source (see [trusted base](#what-bloodproof-trusts)) |

## Quick start

```bash
uv sync
uv run bloodproof prove examples/ledger.blood            # prove every definition
uv run bloodproof keygen signing.key signing.pub.pem    # ML-DSA-65 key pair (keep signing.key private)
uv run bloodproof certify examples/ledger.blood -o ledger.cert.json --sign signing.key
uv run bloodproof check examples/ledger.blood --cert examples/ledger.cert.json --trust examples/ledger.pub.pem
uv run bloodproof gate examples/ledger.blood --cert examples/ledger.cert.json --trust examples/ledger.pub.pem -- blood run examples/ledger.blood
```

`prove` exits 1 if any definition is refused. `gate` runs the build command only if `check` passes, so a refusal stops the build, as in Rattle.

## What each definition must prove

For every `fn`, BloodProof generates these obligations and discharges each one with Z3, for **every** input allowed by the function's `requires`:

| Obligation | What it rules out |
|---|---|
| `postcondition` | the `ensures { r => ... }` failing |
| `overflow` | `+ - *` and unary `-` leaving the type; signed `MIN / -1` |
| `division_by_zero` | `/` or `%` by zero (also under `@overflow(wrap)`, as in Blood) |
| `lossless_conversion` | `x.to_u8()` and friends wrapping silently (Blood does not trap on these) |
| `precondition` | any call breaking the callee's `requires`, for all inputs, not only literals |
| `assertion` | any `assert` failing |
| `termination` | recursion (direct or mutual) that may not end |

Verification is **modular**, as in Rattle: a call is reasoned about through the callee's contract, not its body. A function whose callee promises too little is refused even if it is safe at runtime, and BloodProof says so (see `gap.halve_one` below). The contracts themselves are checked too: a division in a `requires` must be safe, and a contract may not call back into its own function.

## Proof annotations

Blood has no syntax for proofs, so annotations live in `///` doc comments and the file stays valid Blood:

```blood
/// proof: decreases n
fn countdown(n: u64) -> u64 ensures { r => r == 0 } {
    if n == 0 { 0u64 } else { countdown(n - 1) }
}

/// proof: trusted I/O shell: prints the result, no arithmetic of its own
pub fn main() -> u8 needs { std.sys.Stdio } { ... }
```

- `decreases <expr>`: an integer measure that stays non-negative and goes down on every recursive call. Without it, a function could "prove" any `ensures` by calling itself forever.
- `trusted <reason>`: no proof; the definition is listed in the trusted base, and its source is pinned by the certificate. `--strict` refuses trusted definitions.

## Verdicts

| Verdict | Meaning | Build |
|---|---|---|
| `PROVED` | every obligation proved | allowed |
| `TRUSTED` | explicitly trusted, with a reason | allowed (refused with `--strict`) |
| `REFUTED` | an obligation is false; BloodProof shows a counterexample and **replays it** on an interpreter with Blood's runtime semantics | refused |
| `UNPROVED` | a proof annotation is missing (a `decreases` measure) | refused |
| `UNKNOWN` | the solver timed out | refused |
| `UNSUPPORTED` | outside the subset BloodProof models (strings, loops, effects, ...) | refused |

## Proof verification checking: certificates

A green proof run is not enough: if someone weakens an `ensures` to `true`, the proof still passes. `certify` writes a certificate that pins what a reviewer accepted, and `check` (the CI gate) enforces it:

- a **proved** definition is pinned by its **contract** (signature, `requires`, `ensures`, `decreases`). Its body may change freely while the proof still passes: that is what modular verification buys. A changed contract fails the check until it is re-reviewed and re-certified;
- a **trusted** definition has no proof, so it is pinned by its **whole source**. Any edit fails the check;
- a definition that is new, removed or no longer provable fails the check.

```
$ bloodproof check examples/ledger.blood --cert examples/ledger.cert.json --trust examples/ledger.pub.pem
  ✓ signature valid: ML-DSA-65 by trusted key sha512:7bffaa30ab3e77c1...

  ✓ ledger.fee        proved, contract matches the certificate
  ...
  ✓ ledger.main       trusted, source unchanged since review (I/O shell: ...)
Every definition has its proof, and the certificate matches.
```

Fingerprints are SHA-512 by default (`--hash sha3-512` is also available). The algorithm is recorded in the certificate.

### Signed certificates (ML-DSA-65)

Fingerprints catch accidental drift, but anyone who can edit the code could also regenerate the certificate. A signature closes that gap: `certify --sign` signs the certificate with **ML-DSA-65** (FIPS 204, the NIST post-quantum signature standard), and `check --trust key.pub` (or `gate --trust`) accepts it only if a trusted key signed it. An unsigned, re-signed, or edited certificate is rejected.

- Signing uses the `cryptography` package, backed by OpenSSL; BloodProof implements no cryptography itself.
- The signature covers the canonical JSON of the certificate and carries the FIPS 204 context string `bloodproof-certificate/1`, so it cannot be replayed for anything else.
- The algorithm is recorded in the signature. ML-DSA-44 and ML-DSA-87 are available with `keygen --alg`.
- `keygen` writes the private key with mode 0600, encrypted when `BLOODPROOF_KEY_PASSPHRASE` is set. Commit the public key only.

`examples/ledger.cert.json` is signed by the key in `examples/ledger.pub.pem`, and CI checks the signature.

## Examples

| File | Shows |
|---|---|
| [`examples/ledger.blood`](examples/ledger.blood) | a payments ledger, every definition proved: fees rounded up, no overdraft, money conserved. Certified in `ledger.cert.json` |
| [`examples/requires_gap.blood`](examples/requires_gap.blood) | F-LANG-06: `risky` refused; the checked variant `safe_half` proved; `halve_one` safe at runtime but refused, because its callee's contract promises too little |
| [`examples/traps.blood`](examples/traps.blood) | overflow, silent `i64` to `u64` wrap, division by zero, `MIN / -1`, each refuted next to a proved fix; `@overflow(wrap)` accepted as an explicit opt-out |
| [`examples/termination.blood`](examples/termination.blood) | recursion with a measure (including `sum_to`'s closed form and mutual recursion) proved; no measure, or a measure that does not decrease, refused |

Output for `requires_gap.blood`:

```
  ✓ gap.half        PROVED      2 obligation(s) proved
  ✓ gap.zero        PROVED      2 obligation(s) proved
  ✗ gap.risky       REFUTED     0 of 1 obligation(s) proved
      refuted precondition: `gap.half` requires x > 0  (examples/requires_gap.blood:19:21)
        counterexample: zero(5) = 0
        replay: confirmed: requires_violation in gap.half: x > 0
  ✓ gap.safe_half   PROVED      1 obligation(s) proved
  ✓ gap.one         PROVED      0 obligation(s) proved
  ✗ gap.halve_one   REFUTED     0 of 1 obligation(s) proved
      refuted precondition: `gap.half` requires x > 0  (examples/requires_gap.blood:32:25)
        counterexample: one() = 0
        replay: not reproduced: the code runs clean on this input, so the failure comes from a
        callee contract that promises less than its code does. Strengthen that callee's `ensures`
  ! gap.main        TRUSTED     not proved: I/O shell: ...
```

### Cross-check with the real Blood compiler

Every example is valid Blood. `scripts/blood-check.sh` builds and runs them with blood 0.0.28 in the pinned, network-isolated image from blood-security-lab:

```
ledger.blood         exit=0    payer=399750 payee=100000 fee=250 conserved
requires_gap.blood   exit=101  blood trap: requires_violation in script:gap.half at requires_gap.blood:10
termination.blood    exit=0    0 55 even
traps.blood          exit=0    42 0 3 -3 18446744073709551587 18446744073709551615
```

Blood accepts all four files. It catches nothing in them before running, and it builds `requires_gap`, which then traps. It also prints the silent wrap `(-1).to_u64() = 18446744073709551615` in `traps` without complaint. BloodProof refuses every one of these before the build.

## What BloodProof models

Functions over `u8`..`u64`, `i8`..`i64` and `bool`; `let`, reassignment and `+=`-style updates; `if`/`else if`/`else` as statements and expressions; early `return`; `assert`; `&&`/`||` with short-circuit; arithmetic, comparisons; `.to_<int>()` conversions; `std.<int>.MAX`/`MIN`; calls and recursion across every file given on the command line; `@overflow(wrap)`.

Not yet (refused as `UNSUPPORTED`, or mark the definition `trusted`): loops (use recursion with `decreases`), `match`, structs, enums, strings, vectors, generics, methods, effects (`needs`), failures (`fails`, `?`), bitwise operators and shifts.

## What BloodProof trusts

- **Blood's compiler and runtime.** BloodProof proves the source. Unlike Rattle, it does not follow the code down to the machine: a Blood compiler bug is not caught here (that is the compiler verification gap measured in [proof-gap-lab](https://github.com/cmdaniel/proof-gap-lab)).
- **Its own model of Blood semantics**: trapping arithmetic, truncating division, wrapping conversions. These were checked against blood 0.0.28, and the interpreter replays every counterexample against the same model. The soundness tests also run every proved function on thousands of inputs, biased to type boundaries, and require that none fails.
- **Z3**, as the proof checker.
- **Trusted definitions**, listed in every report and pinned by the certificate.

## Layout

| Path | Contents |
|---|---|
| `src/bloodproof/lexer.py`, `parser.py`, `ast.py` | Blood source to definitions; every top-level item becomes a definition that needs a proof |
| `src/bloodproof/vcgen.py` | the obligations, modular verification with Z3 |
| `src/bloodproof/interp.py` | the interpreter with Blood's runtime semantics, used to replay counterexamples |
| `src/bloodproof/certificate.py` | certificates, fingerprints and `check` |
| `src/bloodproof/signing.py` | ML-DSA-65 key generation, signing and verification of certificates |
| `src/bloodproof/cli.py`, `report.py` | `prove`, `certify`, `check`, `gate` |
| `examples/` | the four examples and the ledger's certificate |
| `tests/` | verdicts for every example, one rule per unit test, certificates and gate, differential soundness tests |
| `scripts/blood-check.sh` | runs the examples with the real Blood compiler |
| `docs/DESIGN.md` | semantics, soundness argument, limits |

## Licence

MIT
