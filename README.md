<div align="center">

# 🩸 BloodProof

**Every claim in your Blood code is proved for every input, or it doesn't build.**

A verifier and build gate for the [Blood](https://github.com/anomalyco/blood) programming language, in the spirit of Anthropic's [Rattle](https://github.com/anthropics/rattle).

[![CI](https://github.com/BrukCo/bloodproof/actions/workflows/ci.yml/badge.svg)](https://github.com/BrukCo/bloodproof/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Status: experimental](https://img.shields.io/badge/status-experimental-orange.svg)](#read-this-first)
![Written in Blood 0.0.30](https://img.shields.io/badge/written%20in-Blood%200.0.30-b30000.svg)
![Signatures: ML-DSA-65](https://img.shields.io/badge/signatures-ML--DSA--65-6f42c1.svg)

</div>

---

<a id="read-this-first"></a>

## ⚠️ Read this first

> [!WARNING]
> **BloodProof is an experimental research project. It is not production ready.**
>
> - **Use it at your own risk.** It is provided "as is", without warranty of any kind (see the [MIT licence](LICENSE)).
> - **A "PROVED" verdict is not a guarantee** that your program is correct or secure. BloodProof checks a small subset of Blood, trusts its own model of Blood's semantics, and does not prove what the Blood compiler produces. See [What BloodProof trusts](#what-bloodproof-trusts).
> - **Do not rely on it** for safety-critical, financial, medical or security decisions.
> - **Not affiliated** with the Blood project, Anthropic, or the Rattle project.
> - The signing key in `examples/` exists only for the demo. Never use it to sign anything real.

---

## 🤔 The problem, in one picture

Blood lets you write contracts on functions, but it only checks them fully **at runtime**:

```blood
fn half(x: u64) -> u64 requires x > 0 { x / 2 }

fn risky() -> u64 { half(zero(5u64)) }   // zero(5) returns 0
```

| | What happens |
|---|---|
| 🩸 `blood run` | ✅ builds fine... then 💥 `blood trap: requires_violation`, exit 101 |
| 🛡️ `bloodproof prove` | ❌ **refused before it is built**, with the exact input that breaks it |

```
  ✗ gap.risky       REFUTED     0 of 1 obligation(s) proved
      refuted precondition: `gap.half` requires x > 0
        counterexample: zero(5) = 0
        replay: confirmed: requires_violation in gap.half: x > 0
```

BloodProof proves each function for **every possible input**, not only the ones you thought to test. When it can't, it shows you a counterexample. It then replays that counterexample on an interpreter to show the failure is real.

---

## 🚀 Try it in 2 minutes

BloodProof is written in Blood itself. **You need:**

- **Blood 0.0.30.** `scripts/install-blood.sh` downloads it and checks the release's SHA-256 (Linux arm64/x86_64, macOS arm64).
- **[Z3](https://github.com/Z3Prover/z3)**, the proof engine: `brew install z3` or `apt install z3`.
- **OpenSSL 3.5 or newer**, for ML-DSA signatures and hashes: `brew install openssl` or `apt install openssl`.
- **Clang**, Blood's backend, for `blood build`: on macOS, `xcode-select --install`; on Linux, `apt install clang lld`.

```bash
git clone https://github.com/BrukCo/bloodproof.git
cd bloodproof
sh scripts/install-blood.sh                      # installs to ~/.local/opt/blood-0.0.30
export PATH="$HOME/.local/opt/blood-0.0.30:$PATH"
blood build bloodproof.main -o bin/bloodproof
```

Now run it on the examples:

```bash
bin/bloodproof prove examples/ledger.blood        # ✅ every definition proved
bin/bloodproof prove examples/requires_gap.blood  # ❌ refused, with counterexamples
bin/bloodproof prove examples/traps.blood         # ❌ overflow, division by zero, silent wraps
bin/bloodproof prove examples/control.blood       # ✅ match, loops with invariants, failures
```

That's it. `prove` exits `0` when every claim has its proof, `1` when any is refused, and `2` on a usage error or a missing tool, so it drops straight into CI.

> [!TIP]
> BloodProof finds `z3` and `openssl` on your `PATH`. Point it elsewhere with `BLOODPROOF_Z3=/path/to/z3` or `BLOODPROOF_OPENSSL=/path/to/openssl`. macOS ships LibreSSL as `/usr/bin/openssl`, which has no ML-DSA, and Homebrew's OpenSSL is not on `PATH` by default. If `openssl version` doesn't say `OpenSSL 3.5` or newer, run `export BLOODPROOF_OPENSSL="$(brew --prefix openssl)/bin/openssl"`.

**Check everything CI checks** with one command: `sh scripts/ci.sh`. It builds, runs the test suite, re-checks the signed example, confirms the teaching examples are still refused, and writes a differential record and a run receipt to `bin/evidence/`. It takes a few minutes. To run it on CI's exact toolchain (Ubuntu 26.04, its Z3 and Clang) from any machine with Docker, use `sh scripts/ci-docker.sh`.

### 🤖 With a coding agent

Paste this into your coding agent:

```text
Set up BloodProof from https://github.com/BrukCo/bloodproof and read skills/bloodproof/SKILL.md.
```

The [skill](skills/bloodproof/SKILL.md) works like Blood's own. It covers the loop (`prove --json`, read `verdict`, `verify`, `claimed_because` and the counterexample, then fix), how to fix each verdict, and what an agent must never do to get a build through: add `trusted` to silence a refusal, delete or weaken a contract, or edit a certificate or receipt by hand.

---

## 🎓 Your first proof, step by step

**1. Write an ordinary Blood function** and save it as `discount.blood`:

```blood
namespace shop

fn discount(price: u64, percent: u64) -> u64 {
    price * percent / 100
}
```

**2. Ask BloodProof about it:**

```bash
bin/bloodproof prove discount.blood
```

```
  ✗ shop.discount  REFUTED     1 of 2 obligation(s) proved
      refuted overflow: `*` stays within u64  (discount.blood:4:11)
        counterexample: price = 18446744073709551615, percent = 18446744073709551614
        replay: confirmed: integer_overflow in shop.discount: ... does not fit u64
```

It found an input that crashes your function. Your tests might never have hit it.

**3. Say what the function needs (`requires`) and what it promises (`ensures`):**

```blood
namespace shop

fn discount(price: u64, percent: u64) -> u64
    requires percent <= 100 && price <= 1000000000000
    ensures { r => r <= price }
{
    price * percent / 100
}
```

**4. Prove it again:**

```
  ✓ shop.discount  PROVED      3 obligation(s) proved

1 proved, 0 trusted, 0 unclaimed, 0 refused. Every definition has its proof.
Compiler: agreed. blood 0.0.30 (...) accepts these files and reads all 1 claimed signature(s) as BloodProof does (in a staged copy of the given files).
```

🎉 No overflow, and a discount never exceeds the price, for **every** valid input. It is still plain Blood, and the last line shows the Blood compiler agrees: it accepts the file and reads the contract exactly as BloodProof did. Every caller of `discount` now has to prove that it passes a `percent` of at most 100.

---

## 🧠 How it works

```mermaid
flowchart LR
    A[".blood files"] --> B["Parse every<br/>definition"]
    A --> X["Blood compiler:<br/>accepts the files, reads<br/>the same signatures?"]
    X -- rejects or disagrees --> K
    B --> C["Generate proof<br/>obligations"]
    C --> D{"Z3 solver"}
    D -- proved --> E["✓ PROVED"]
    D -- counterexample --> F["Replay on<br/>interpreter"]
    F --> G["✗ REFUTED<br/>+ real failing input"]
    E --> H["certify<br/>(ML-DSA-65 signed)"]
    H --> I["check / gate<br/>in CI"]
    I -- pass --> J["blood build"]
    I -- fail --> K["build refused"]
    J --> L["run receipt<br/>(binds proof, review,<br/>build and differential records)"]
```

For each function, BloodProof checks:

| ✅ Obligation | 🚫 What it rules out |
|---|---|
| `postcondition` | the `ensures { r => ... }` ever being false |
| `overflow` | `+ - *` leaving the integer type, and signed `MIN / -1` |
| `division_by_zero` | `/` or `%` by zero |
| `lossless_conversion` | `x.to_u8()` and friends **silently wrapping** (Blood doesn't trap on these!) |
| `precondition` | any call breaking the callee's `requires`, for all inputs |
| `assertion` | any `assert` failing |
| `invariant` | a loop invariant (the `assert`s that open the loop body) failing on entry or after a pass |
| `termination` | recursion or a `while` loop that might never end |

**Modular, like Rattle:** each function is proved against the *contracts* of the functions it calls, not their bodies. So contracts matter: if a callee promises too little, BloodProof refuses the caller and tells you which contract to strengthen.

**Checked against the real compiler.** BloodProof parses Blood itself, so `prove` also asks the Blood compiler whether it reads the files the same way. `blood --json check` must accept them, since a verdict about code Blood refuses would describe a program that doesn't exist. `blood --json map` must list the same functions. And every claimed signature (parameters, return type, `fails`, `requires`, `ensures`) must match the compiler's, token for token. If Blood rejects the files or disagrees, the run is refused. Without a compiler, the run is allowed and reported as `Compiler: not checked`. `--no-compiler` skips the check on purpose, and the run reports it the same way.

---

## 📋 Cheat sheet

### Commands

| Command | What it does |
|---|---|
| `bloodproof prove FILES...` | Prove every [claimed](#what-gets-proved) definition, and have the Blood compiler confirm it reads the files the same way. Exit 1 if anything is refused. `--json` for machine output, `--no-compiler` to skip the compiler check (recorded). |
| `bloodproof certify FILES... -o cert.json [--sign KEY]` | Prove, then write a certificate (optionally signed). |
| `bloodproof check FILES... --cert cert.json [--trust KEY.pub]` | Re-prove and compare with the certificate. Your CI gate. |
| `bloodproof gate FILES... --cert cert.json -- <build cmd>` | Run the build **only** if `check` passes. |
| `... --receipt run.json [--sign KEY]` | On `check` or `gate`: write a [run receipt](#evidence-layers) after a passing run. |
| `bloodproof gate ... [--build-dir DIR] -- blood build ...` | Also refuses a build that compiles a source the check never saw. |
| `bloodproof gate ... --differential RECORD -- blood build ...` | Also requires a differential record that matches the build's toolchain and flags. |
| `bloodproof differential FIXTURE [--profile P]... [--record PATH]` | Build a fixture with the real compiler, compare every boundary case with BloodProof's interpreter, and record the result. |
| `bloodproof verify-receipt --receipt run.json [--trust KEY.pub] [FILES...] [--cert C] [--artifact A] [--differential R]` | Check a receipt's signature, and that the files are the ones it records. `--require-complete`, `--require-compiled`, `--require-front-end`. |
| `bloodproof keygen signing.key signing.pub.pem` | Make an ML-DSA-65 key pair. |
| `bloodproof verify-cert --cert cert.json --trust KEY.pub` | Verify a certificate's signature only. |

Add `--strict` to claim every definition and refuse `trusted` ones too: Rattle's full rule.

### Proof annotations

Blood has no syntax for proofs, so they go in `///` doc comments and your file stays valid Blood:

```blood
/// proof: decreases n
fn countdown(n: u64) -> u64 ensures { r => r == 0 } {
    if n == 0 { 0u64 } else { countdown(n - 1) }
}

/// proof: trusted I/O shell: prints the result, no arithmetic of its own
pub fn main() -> u8 needs { std.sys.Stdio } { ... }
```

Loops use two conventions, and both are plain Blood. The `assert`s that open a loop body are its **invariant**. A `while` loop names its **measure** in a `//` comment on the line before it, because Blood doesn't allow `///` inside a function body:

```blood
fn gcd(a: u64, b: u64) -> u64 requires a > 0 || b > 0 ensures { r => r > 0 } {
    let x = a
    let y = b
    // proof: decreases y
    while y > 0 {
        assert x > 0 || y > 0
        let t = x % y
        x = y
        y = t
    }
    x
}
```

BloodProof proves the invariant on entry and after every pass, and after the loop it knows only the invariant, the loop's bounds and what held before the loop. If a proof fails after a loop, the invariant is too weak.

| Annotation | Use it when |
|---|---|
| `/// proof: decreases <expr>` | the function is recursive. The measure must stay ≥ 0 and shrink on every recursive call. |
| `// proof: decreases <expr>` | on the line before a `while` loop. The measure must stay ≥ 0 and shrink on every pass. A `for` loop over a range needs none. |
| `assert`s at the top of a loop body | the loop's invariant: what stays true on every pass. |
| `/// proof: trusted <reason>` | something claims a function BloodProof can't model (I/O, strings, structs...), and a human vouches for it. It is listed in the **trusted base** and pinned by the certificate. |

### Verdicts

| Verdict | Meaning | Build |
|---|---|---|
| ✓ `PROVED` | every obligation holds for every input | ✅ allowed |
| ! `TRUSTED` | no proof, explicitly trusted with a reason | ✅ allowed (❌ with `--strict`) |
| ✗ `REFUTED` | a counterexample exists, replayed on the interpreter | ❌ refused |
| ✗ `UNPROVED` | a proof annotation is missing (e.g. `decreases` on a recursive function or a `while` loop) | ❌ refused |
| ? `UNKNOWN` | the solver timed out (try `--timeout`) | ❌ refused |
| ✗ `UNSUPPORTED` | claimed, but outside what BloodProof can model | ❌ refused |
| · `UNCLAIMED` | outside the subset, makes no claim, and nothing proved depends on it | ✅ allowed, listed (❌ with `--strict`) |

Nothing is skipped in silence: every definition gets a verdict, and every report lists the unclaimed ones.

<a id="what-gets-proved"></a>

### What gets proved

BloodProof proves **claims**, and refuses what it can't check only when a claim rests on it. A definition is claimed when:

1. **BloodProof can model it.** Every trap in it and every contract it declares becomes an obligation, declared or not.
2. **It declares a contract:** `requires`, `ensures`, `assert`, a `type ... where` predicate, or a `/// proof:` annotation.
3. **It calls a function that has a `requires`.** It owes that function's call sites, even when its own body is I/O.
4. **A claimed definition calls it.** The caller's proof rests on it, so it must hold up too.

Everything else (the I/O shell, string handling, the parts of Blood outside the subset) is `UNCLAIMED`. Nothing proved depends on it, so it needs no `trusted` annotation. Each verdict names its reason (`claimed_because` in `--json`). In unmodelled code, rule 3 matches names, so it can claim too much but never too little.

On BloodProof's own source, the default mode proves the 6 definitions it can model and lists 432 as unclaimed: that code is mostly structs and strings. `--strict` refuses those 432, and each would need a `trusted` annotation. The Blood compiler agrees with BloodProof's reading of all of it.

`--json` also gives each verdict in [`pkg/verify`](https://github.com/anomalyco/blood/tree/main/pkg/verify)'s `Proof` vocabulary, for agents that already speak it:

| Verdict | `verify` |
|---|---|
| `PROVED` | `Proved` |
| `REFUTED`, and the replay hits a real trap | `Violated` |
| any other refusal (including a refutation that does not replay) | `Unknown` |
| `TRUSTED`, `UNCLAIMED` | `null`: an assumption or a non-claim is not evidence |

---

## 🔏 Certificates and signing

A passing proof isn't the whole story. If someone weakens an `ensures` to `true`, the proof still passes! A **certificate** pins what a human reviewed:

- **Proved functions** are pinned by their **contract**. You can refactor their bodies freely, as long as the proof still passes.
- **Trusted functions** are pinned by their **entire source**. Any edit has to be reviewed again.
- **Unclaimed definitions** are recorded too. Deleting a certified contract (and its `trusted` note) makes a definition unclaimed, which `prove` accepts. `check` refuses it, because that claim was withdrawn without review.
- **New, removed or changed** definitions fail the check until someone re-certifies them.

Certificates are signed with **ML-DSA-65** (FIPS 204), the NIST post-quantum signature standard, so nobody can quietly regenerate one:

```bash
# once: create a key pair (keep signing.key secret, commit signing.pub.pem)
export BLOODPROOF_KEY_PASSPHRASE='choose-a-strong-passphrase'
bin/bloodproof keygen signing.key signing.pub.pem

# after a review: certify and sign
bin/bloodproof certify src/*.blood -o bloodproof.cert.json --sign signing.key

# in CI: re-prove, compare, and verify the signature
bin/bloodproof check src/*.blood --cert bloodproof.cert.json --trust signing.pub.pem
```

```
  ✓ signature valid: ML-DSA-65 by trusted key sha512:7bffaa30ab3e77c1...
  ✓ ledger.fee        proved, contract matches the certificate
  ✓ ledger.main       trusted, source unchanged since review (I/O shell: ...)
Every definition has its proof, and the certificate matches.
```

BloodProof implements no cryptography itself: every hash, key and signature comes from the `openssl` command (3.5 or newer). Fingerprints are SHA-512 (or SHA3-512), keys are stored encrypted with AES-256 when `BLOODPROOF_KEY_PASSPHRASE` is set, and signatures are bound to the context string `bloodproof-certificate/1`. The details are in [docs/DESIGN.md](docs/DESIGN.md#certificates-and-hashing).

---

<a id="evidence-layers"></a>

## 🧾 Evidence layers

A passing CI run can mean several things. BloodProof keeps each in its own layer, with its own subject, and no layer claims anything about another's:

| Layer | About | Changes when | Where |
|---|---|---|---|
| 🛡️ **Source proof** | the exact source files, for every input, under BloodProof's model of Blood | every run | the receipt's `source_proof` |
| 🧭 **Front end** | the same files: does the Blood compiler accept them, and read every claimed signature as BloodProof does? | every run | the receipt's `front_end` |
| 🔏 **Review** | the certificate: what a reviewer accepted | only on re-certification: **proved refactors keep it** | `bloodproof.cert.json` |
| 🏗️ **Build** | the artifact, the Blood + Clang toolchain, the flags, and the sources it compiles | every build | the receipt's `build` |
| 🔬 **Model against compiler** | a toolchain and its flags: does compiled code do what the model says? | when the toolchain changes | a standalone differential record |
| 🧾 **Receipt** | one run: binds the others by digest | every run | `--receipt run.json` |

Underneath them all is the **verifier identity**: the BloodProof version, the executable's digest, Z3, OpenSSL and the **model revision** (`blood-0.0.30/3`). A test pins the revision to the model's source code, so the recorded revision names exactly one model.

A receipt's claims are its records' own claims, and it cannot be issued from a record that didn't pass:

```bash
# Once per toolchain: measure how it compiles the boundary fixture (release here).
bin/bloodproof differential fixtures/boundaries.blood --profile release --record differential.json

# Every build: prove, compare with the certificate, check the build's sources, cite the record, build.
bin/bloodproof gate src/*.blood --cert bloodproof.cert.json --trust signing.pub.pem \
    --differential differential.json --receipt run.json --sign signing.key \
    -- blood build app.main --release -o bin/app
```

```
Compiled behaviour: differential.json matches this toolchain and flags (profile release).
Running: blood build app.main --release -o bin/app
Receipt written: run.json, signed ML-DSA-65 by sha512:383718a6f46f9448...
  claims: source proof: proved · compiler: agreed · certificate: matched · build: recorded, not proved · build sources: every compiled source was checked · compiled behaviour: differential record matches this toolchain and flags
```

Three properties fall out of the separation:

- **Same certificate, new build.** Two receipts with the same certificate digest saw the same reviewed contracts. A new source or artifact digest means a new build, and the receipt says plainly that no proof covers the artifact.
- **Every compiled file was checked.** `gate` lists every `.blood` file that `blood build` compiles. If any of them doesn't match the bytes of a checked source, it refuses to build.
- **Compiled behaviour has its own boundary.** A differential record is about a toolchain, not your binary. `gate` accepts one only if it was made with the same Blood, the same Clang, the same `BLOOD_*` settings, the same flags and the same model revision.

Downstream, before deploying `bin/app`:

```bash
bin/bloodproof verify-receipt --receipt run.json --trust signing.pub.pem src/*.blood \
    --cert bloodproof.cert.json --artifact bin/app --differential differential.json \
    --require-complete --require-compiled --require-front-end
```

**Why compiled behaviour needs its own layer.** Take [anomalyco/blood#14399](https://github.com/anomalyco/blood/issues/14399). With Apple clang 21, a `--release` Blood build computes `min(i, n) - 1` in a loop as `i - 1`, while `--dev` gets it right. That code indexes a vector, which is outside BloodProof's subset, so no proof was wrong. But a proof about the source says nothing about that binary. `bloodproof differential fixtures/boundaries.blood` builds 50 functions at each profile and checks all 2,714 boundary cases against the interpreter. They cover overflow at every width, wrapping, `MIN / -1`, conversions, contracts, `match`, loops (including the `min(i, k) - 1` loop shape of #14399) and declared failures. On Apple clang 21 they all match under dev, release, opt1 and opt3.

Every record, field and rule is in [docs/DESIGN.md](docs/DESIGN.md#evidence-layers).

### Use it in GitHub Actions

```yaml
jobs:
  proofs:
    runs-on: ubuntu-latest
    container: ubuntu:26.04          # ships z3 and OpenSSL 3.5
    steps:
      - run: apt-get update && apt-get install -y ca-certificates curl git clang lld z3 openssl
      - uses: actions/checkout@v4
      - run: |
          git clone --depth 1 https://github.com/BrukCo/bloodproof /tmp/bloodproof
          sh /tmp/bloodproof/scripts/install-blood.sh /opt/blood
          cd /tmp/bloodproof && /opt/blood/blood build bloodproof.main -o /usr/local/bin/bloodproof
          echo /opt/blood >> "$GITHUB_PATH"
      - run: bloodproof check src/*.blood --cert bloodproof.cert.json --trust signing.pub.pem
      # Or gate the build, and keep a receipt of what was checked and built:
      - run: |
          bloodproof differential /tmp/bloodproof/fixtures/boundaries.blood --profile release --record differential.json
          bloodproof gate src/*.blood --cert bloodproof.cert.json --trust signing.pub.pem \
            --differential differential.json --receipt bloodproof.receipt.json \
            -- blood build app.main --release -o bin/app
      - uses: actions/upload-artifact@v4
        with:
          name: bloodproof-evidence
          path: |
            bloodproof.receipt.json
            differential.json
```

---

## 🧪 The examples

| Example | What you'll see |
|---|---|
| [`ledger.blood`](examples/ledger.blood) | A payments ledger where **every** function is proved: fees round up, balances never go negative, money is conserved. Comes with a signed certificate. |
| [`requires_gap.blood`](examples/requires_gap.blood) | The runtime-only contract gap: `risky` refused, the checked version proved, a function that is safe but refused because its callee's contract is too weak, and an I/O shell that is unclaimed. |
| [`traps.blood`](examples/traps.blood) | Overflow, silent `i64 → u64` wrap, division by zero, `MIN / -1`: each bug refuted next to its proved fix. |
| [`termination.blood`](examples/termination.blood) | Recursion that provably ends (including mutual recursion), and two kinds that don't. |
| [`control.blood`](examples/control.blood) | `match` with guards, a `for` loop and a `while` loop with their invariants, and functions that declare failures, handled with `?`, `??` and `catch`. Everything proved. |

All five are real Blood. `bloodproof prove` has the Blood compiler check each one. `scripts/blood-check.sh` also runs the four that have a `main` through the actual compiler (0.0.30, and 0.0.28 before it) in an isolated Docker image. Blood builds every one of them, and `requires_gap` then traps at runtime, exactly as BloodProof predicted.

---

## 🧩 What BloodProof understands (so far)

| ✅ Supported | ❌ Not yet (unclaimed; refused when claimed, unless marked `trusted`) |
|---|---|
| `u8`...`u64`, `i8`...`i64`, `bool` | structs and enums as values, strings, vectors |
| `let`, reassignment, `+=` and friends | `loop`, `break`, `continue`; `return`, `fail` or `?` inside a loop |
| `if` / `else if` / `else`, early `return` | `match` on enums, structs or strings |
| `match` on integers and bools: literals, `\|`, binders, guards (exhaustive, as Blood requires) | bitwise operators and shifts |
| `for i in a..b` and `a..=b`, `while`, with invariants and `// proof: decreases` | `try` blocks, `catch` on anything but a call |
| `fails { E }`, `fail E {}` and `fail .V`, `?`, `??`, `catch` on a call | errors that carry fields, `std` errors |
| arithmetic, comparisons, `&&` / `\|\|` | generics, methods, closures |
| `assert`, `requires`, `ensures` | effects (`needs`) |
| `.to_u8()` ... `.to_i64()`, `std.u64.MAX` ... | |
| recursion, calls across files, `@overflow(wrap)` | |

---

<a id="what-bloodproof-trusts"></a>

## 🔍 What BloodProof trusts

Be clear-eyed about where a "proved" verdict comes from:

- **The Blood compiler and runtime.** BloodProof proves your *source code*. It does not check the machine code Blood produces (Rattle does; BloodProof doesn't). Differential records test the toolchain on boundary cases, and build records say which toolchain built what, from which sources. Neither is a proof about your binary.
- **Its own model of Blood's semantics.** Trapping arithmetic, truncating division, wrapping conversions, `match`, loops and failures were checked against Blood 0.0.30 (the arithmetic against 0.0.28 too), but the model may be incomplete or go stale as Blood evolves.
- **Its own parser, for function bodies.** The Blood compiler confirms that it accepts the files and reads every claimed signature and the set of definitions as BloodProof does. It doesn't expose bodies, so BloodProof's reading of a body is checked only indirectly, by replay and the differential.
- **The Z3 solver**, as the proof engine, and **OpenSSL** for every hash and signature.
- **The Blood compiler that builds BloodProof itself.** BloodProof is written in Blood, so a compiler bug could affect the verifier too.
- **Everything marked `trusted`.** It is listed in every report.

It proves **nothing about unclaimed code**, which is also listed in every report. No proof depends on it, because anything a claimed definition calls is claimed too.

The test suite gives evidence, not proof, that BloodProof itself is sound. It runs every proved function on thousands of edge-case inputs and requires that none of them fails. That is another reason to treat this as an experiment.

---

## ❓ FAQ

<details>
<summary><b>Do I need Blood installed?</b></summary>

To build BloodProof, which is itself a Blood program, and, at run time, for the compiler check: `prove`, `certify`, `check` and `gate` ask `blood` whether it reads the files as BloodProof does. Without `blood` on the `PATH` (or in `BLOODPROOF_BLOOD`), runs still work with just `z3` and `openssl`, and every report says `Compiler: not checked`.
</details>

<details>
<summary><b>Why was my function refused when it works fine?</b></summary>

Probably a weak callee contract. BloodProof reasons through contracts, not bodies. If the replay line says *"not reproduced: ... Strengthen that callee's `ensures`"*, add a stronger `ensures` to the function being called.
</details>

<details>
<summary><b>It says UNSUPPORTED. What now?</b></summary>

The function uses something BloodProof can't model yet (see the table above), and something claims it. The reason says what: *"it declares a contract"*, *"it mentions `ns.f`, which has a requires"*, or *"`ns.g` calls it"*. Either rewrite that part inside the subset (for example, a `loop` with `break` as a `while` with an invariant and a `decreases` measure), or mark it `/// proof: trusted <reason>` so a human takes responsibility for it. Don't delete the contract to make it go away: a certificate check catches that as a withdrawn claim.
</details>

<details>
<summary><b>How is this related to Rattle?</b></summary>

Rattle is Anthropic's verified language: no definition builds unless its contract is proved, down to an x86 model. BloodProof applies that rule to Blood's existing `requires`/`ensures` contracts, using Z3, for every claim; `--strict` applies it to every definition. It stops at the source code. It is an independent experiment, not part of Rattle.
</details>

<details>
<summary><b>Can I use this at work?</b></summary>

The MIT licence allows it, but **please don't rely on it for anything important**. It's an experimental research prototype. Use it to learn and explore, at your own risk.
</details>

---

## 🗂️ Project layout

```
package.blood     the Blood package: entry point, capabilities, toolchain pin
src/              the model: lexer, parser, vcgen (+ smt), interpreter; report
                  evidence layers: verifier, proof, frontend, certificate, build,
                  differential, receipt (+ evidence, signing, openssl)
                  cli: orchestration only
src/*_tests.blood verdicts, one test per rule (match, loops and failures included),
                  model pin, compiler front end, certificates, signing, receipts,
                  soundness checks, differential (with an injected miscompile)
skills/           bloodproof/SKILL.md: how a coding agent should use BloodProof
examples/         five example programs + a signed certificate and its public key
fixtures/         boundaries.blood: the compiled differential fixture
scripts/          install-blood.sh (pinned Blood toolchain), ci.sh (everything CI checks),
                  ci-docker.sh (ci.sh in CI's container), blood-check.sh (examples in blood-security-lab's image)
docs/DESIGN.md    semantics, soundness argument, crypto choices, evidence layers, limits
```

Run the tests with `blood test`, or everything CI checks with `sh scripts/ci.sh`. Blood caches passing tests; set `BLOOD_NO_VERDICT_CACHE=1` to re-run them all. Before you push a change to the prover, run `sh scripts/ci-docker.sh` too. Tests must hold for any counterexample the solver picks, and different Z3 versions pick different ones.

## 🙏 Background

BloodProof grew out of two earlier experiments: [blood-security-lab](https://github.com/cmdaniel/blood-security-lab), a defensive audit that found Blood's runtime-only contract gap (finding F-LANG-06), and [proof-gap-lab](https://github.com/cmdaniel/proof-gap-lab), which measures where formal verification stops and tests take over, in Python, Rust and Rattle.

**See it in a bigger experiment:** proof-gap-lab's [Blood edition](https://github.com/cmdaniel/proof-gap-lab/tree/main/blood) runs the same seven planted bugs through Blood + BloodProof. It agrees with the Python, Rust and Rattle editions on all 27 deterministic checks. It also proves a hand-written legacy service against the spec, which the other editions cannot do.

## 📄 Licence

Released under the [MIT License](LICENSE). © 2027 cmdaniel.

**Disclaimer:** This is experimental software, provided **"as is", without warranty of any kind**, express or implied. **You use it at your own risk.** The authors are not liable for any damage, loss or incorrect result arising from its use. It is not production ready and not affiliated with the Blood, Rattle or Anthropic projects.
