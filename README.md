<div align="center">

# 🩸 BloodProof

**Every Blood function carries its proof, or it doesn't build.**

A verifier and build gate for the [Blood](https://github.com/anomalyco/blood) programming language, in the spirit of Anthropic's [Rattle](https://github.com/anthropics/rattle).

[![CI](https://github.com/BrukCo/bloodproof/actions/workflows/ci.yml/badge.svg)](https://github.com/BrukCo/bloodproof/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Status: experimental](https://img.shields.io/badge/status-experimental-orange.svg)](#read-this-first)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![Signatures: ML-DSA-65](https://img.shields.io/badge/signatures-ML--DSA--65-6f42c1.svg)

</div>

---

<a id="read-this-first"></a>

## ⚠️ Read this first

> [!WARNING]
> **BloodProof is an experimental research project. It is not production ready.**
>
> - **Use it at your own risk.** It is provided "as is", without warranty of any kind (see the [MIT licence](LICENSE)).
> - **A "PROVED" verdict is not a guarantee** that your program is correct or secure. BloodProof checks a small subset of Blood, trusts its own model of Blood's semantics, and does not check what the Blood compiler produces. See [What BloodProof trusts](#what-bloodproof-trusts).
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

**You need:** Python 3.11+ and [uv](https://docs.astral.sh/uv/). You don't need Blood installed.

```bash
git clone https://github.com/BrukCo/bloodproof.git
cd bloodproof
uv sync
```

Now run it on the examples:

```bash
uv run bloodproof prove examples/ledger.blood        # ✅ every definition proved
uv run bloodproof prove examples/requires_gap.blood  # ❌ refused, with counterexamples
uv run bloodproof prove examples/traps.blood         # ❌ overflow, division by zero, silent wraps
```

That's it. `prove` exits `0` when every definition has its proof and `1` when any is refused, so it drops straight into CI.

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
uv run bloodproof prove discount.blood
```

```
  ✗ shop.discount  REFUTED     1 of 2 obligation(s) proved
      refuted overflow: `*` stays within u64  (discount.blood:4:11)
        counterexample: price = 18446744073709551615, percent = 18446744073709551615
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

1 proved, 0 trusted, 0 refused. Every definition has its proof.
```

🎉 No overflow, and a discount never exceeds the price, for **every** valid input. It is still plain Blood, so `blood` compiles it unchanged. Every caller of `discount` now has to prove that it passes a `percent` of at most 100.

---

## 🧠 How it works

```mermaid
flowchart LR
    A[".blood files"] --> B["Parse every<br/>definition"]
    B --> C["Generate proof<br/>obligations"]
    C --> D{"Z3 solver"}
    D -- proved --> E["✓ PROVED"]
    D -- counterexample --> F["Replay on<br/>interpreter"]
    F --> G["✗ REFUTED<br/>+ real failing input"]
    E --> H["certify<br/>(ML-DSA-65 signed)"]
    H --> I["check / gate<br/>in CI"]
    I -- pass --> J["blood build"]
    I -- fail --> K["build refused"]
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
| `termination` | recursion that might never end |

**Modular, like Rattle:** each function is proved against the *contracts* of the functions it calls, not their bodies. So contracts matter: if a callee promises too little, BloodProof refuses the caller and tells you which contract to strengthen.

---

## 📋 Cheat sheet

### Commands

| Command | What it does |
|---|---|
| `bloodproof prove FILES...` | Prove every definition. Exit 1 if any is refused. `--json` for machine output. |
| `bloodproof certify FILES... -o cert.json [--sign KEY]` | Prove, then write a certificate (optionally signed). |
| `bloodproof check FILES... --cert cert.json [--trust KEY.pub]` | Re-prove and compare with the certificate. Your CI gate. |
| `bloodproof gate FILES... --cert cert.json -- <build cmd>` | Run the build **only** if `check` passes. |
| `bloodproof keygen signing.key signing.pub.pem` | Make an ML-DSA-65 key pair. |
| `bloodproof verify-cert --cert cert.json --trust KEY.pub` | Verify a certificate's signature only. |

Add `--strict` to refuse `trusted` definitions too.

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

| Annotation | Use it when |
|---|---|
| `/// proof: decreases <expr>` | the function is recursive. The measure must stay ≥ 0 and shrink on every recursive call. |
| `/// proof: trusted <reason>` | BloodProof can't model the function (I/O, strings, loops...). It is listed in the **trusted base** and pinned by the certificate. |

### Verdicts

| Verdict | Meaning | Build |
|---|---|---|
| ✓ `PROVED` | every obligation holds for every input | ✅ allowed |
| ! `TRUSTED` | no proof, explicitly trusted with a reason | ✅ allowed (❌ with `--strict`) |
| ✗ `REFUTED` | a counterexample exists, replayed on the interpreter | ❌ refused |
| ✗ `UNPROVED` | a proof annotation is missing (e.g. `decreases`) | ❌ refused |
| ? `UNKNOWN` | the solver timed out (try `--timeout`) | ❌ refused |
| ✗ `UNSUPPORTED` | outside what BloodProof can model | ❌ refused |

Nothing is ever skipped in silence: if BloodProof can't check something, it refuses it.

---

## 🔏 Certificates and signing

A passing proof isn't the whole story. If someone weakens an `ensures` to `true`, the proof still passes! A **certificate** pins what a human reviewed:

- **Proved functions** are pinned by their **contract**. You can refactor their bodies freely, as long as the proof still passes.
- **Trusted functions** are pinned by their **entire source**. Any edit has to be reviewed again.
- **New, removed or changed** definitions fail the check until someone re-certifies them.

Certificates are signed with **ML-DSA-65** (FIPS 204), the NIST post-quantum signature standard, so nobody can quietly regenerate one:

```bash
# once: create a key pair (keep signing.key secret, commit signing.pub.pem)
export BLOODPROOF_KEY_PASSPHRASE='choose-a-strong-passphrase'
uv run bloodproof keygen signing.key signing.pub.pem

# after a review: certify and sign
uv run bloodproof certify src/*.blood -o bloodproof.cert.json --sign signing.key

# in CI: re-prove, compare, and verify the signature
uv run bloodproof check src/*.blood --cert bloodproof.cert.json --trust signing.pub.pem
```

```
  ✓ signature valid: ML-DSA-65 by trusted key sha512:7bffaa30ab3e77c1...
  ✓ ledger.fee        proved, contract matches the certificate
  ✓ ledger.main       trusted, source unchanged since review (I/O shell: ...)
Every definition has its proof, and the certificate matches.
```

BloodProof uses the well-tested [`cryptography`](https://cryptography.io) package (backed by OpenSSL) and implements no cryptography itself. Fingerprints are SHA-512 (or SHA3-512). The details are in [docs/DESIGN.md](docs/DESIGN.md#certificates-and-hashing).

### Use it in GitHub Actions

```yaml
- uses: astral-sh/setup-uv@v5
- run: uvx --from git+https://github.com/BrukCo/bloodproof bloodproof check src/*.blood --cert bloodproof.cert.json --trust signing.pub.pem
```

---

## 🧪 The examples

| Example | What you'll see |
|---|---|
| [`ledger.blood`](examples/ledger.blood) | A payments ledger where **every** function is proved: fees round up, balances never go negative, money is conserved. Comes with a signed certificate. |
| [`requires_gap.blood`](examples/requires_gap.blood) | The runtime-only contract gap: `risky` refused, the checked version proved, and a function that is safe but refused because its callee's contract is too weak. |
| [`traps.blood`](examples/traps.blood) | Overflow, silent `i64 → u64` wrap, division by zero, `MIN / -1`: each bug refuted next to its proved fix. |
| [`termination.blood`](examples/termination.blood) | Recursion that provably ends (including mutual recursion), and two kinds that don't. |

All four are real Blood. `scripts/blood-check.sh` runs them through the actual Blood compiler (0.0.30, and 0.0.28 before it) in an isolated Docker image. Blood builds every one of them, and `requires_gap` then traps at runtime, exactly as BloodProof predicted.

---

## 🧩 What BloodProof understands (so far)

| ✅ Supported | ❌ Not yet (refused, or mark `trusted`) |
|---|---|
| `u8`...`u64`, `i8`...`i64`, `bool` | structs, enums, strings, vectors |
| `let`, reassignment, `+=` and friends | loops (use recursion + `decreases`) |
| `if` / `else if` / `else`, early `return` | `match` |
| arithmetic, comparisons, `&&` / `\|\|` | bitwise operators and shifts |
| `assert`, `requires`, `ensures` | generics, methods, closures |
| `.to_u8()` ... `.to_i64()`, `std.u64.MAX` ... | effects (`needs`), failures (`fails`, `?`) |
| recursion, calls across files, `@overflow(wrap)` | |

---

<a id="what-bloodproof-trusts"></a>

## 🔍 What BloodProof trusts

Be clear-eyed about where a "proved" verdict comes from:

- **The Blood compiler and runtime.** BloodProof proves your *source code*. It does not check the machine code Blood produces (Rattle does; BloodProof doesn't).
- **Its own model of Blood's semantics.** Trapping arithmetic, truncating division and wrapping conversions were checked against Blood 0.0.28 and 0.0.30, but the model may be incomplete or go stale as Blood evolves.
- **The Z3 solver**, as the proof engine.
- **Everything marked `trusted`.** It is listed in every report.

The test suite gives evidence, not proof, that BloodProof itself is sound. It runs every proved function on thousands of edge-case inputs and requires that none of them fails. That is another reason to treat this as an experiment.

---

## ❓ FAQ

<details>
<summary><b>Do I need Blood installed?</b></summary>

No. BloodProof reads `.blood` files by itself. You only need Blood (or the Docker image) to run `scripts/blood-check.sh` or to build your program.
</details>

<details>
<summary><b>Why was my function refused when it works fine?</b></summary>

Probably a weak callee contract. BloodProof reasons through contracts, not bodies. If the replay line says *"not reproduced: ... Strengthen that callee's `ensures`"*, add a stronger `ensures` to the function being called.
</details>

<details>
<summary><b>It says UNSUPPORTED. What now?</b></summary>

The function uses something BloodProof can't model yet (see the table above). Either rewrite that part inside the subset (for example, a loop as recursion with `decreases`), or mark it `/// proof: trusted <reason>` so a human takes responsibility for it.
</details>

<details>
<summary><b>How is this related to Rattle?</b></summary>

Rattle is Anthropic's verified language: no definition builds unless its contract is proved, down to an x86 model. BloodProof borrows that rule and applies it to Blood's existing `requires`/`ensures` contracts, using Z3. It stops at the source code. It is an independent experiment, not part of Rattle.
</details>

<details>
<summary><b>Can I use this at work?</b></summary>

The MIT licence allows it, but **please don't rely on it for anything important**. It's an experimental research prototype. Use it to learn and explore, at your own risk.
</details>

---

## 🗂️ Project layout

```
src/bloodproof/   lexer, parser, verifier (vcgen), interpreter, certificates, ML-DSA signing, CLI
examples/         four example programs + a signed certificate and its public key
tests/            verdicts, one test per rule, certificates, signing, soundness checks
scripts/          blood-check.sh: run the examples on the real Blood compiler
docs/DESIGN.md    semantics, soundness argument, crypto choices, limits
```

Run the tests with `uv run pytest`.

## 🙏 Background

BloodProof grew out of two earlier experiments: [blood-security-lab](https://github.com/cmdaniel/blood-security-lab), a defensive audit that found Blood's runtime-only contract gap (finding F-LANG-06), and [proof-gap-lab](https://github.com/cmdaniel/proof-gap-lab), which measures where formal verification stops and tests take over, in Python, Rust and Rattle.

**See it in a bigger experiment:** proof-gap-lab's [Blood edition](https://github.com/cmdaniel/proof-gap-lab/tree/main/blood) runs the same seven planted bugs through Blood + BloodProof. It agrees with the Python, Rust and Rattle editions on all 27 deterministic checks. It also proves a hand-written legacy service against the spec, which the other editions cannot do.

## 📄 Licence

Released under the [MIT License](LICENSE). © 2027 cmdaniel.

**Disclaimer:** This is experimental software, provided **"as is", without warranty of any kind**, express or implied. **You use it at your own risk.** The authors are not liable for any damage, loss or incorrect result arising from its use. It is not production ready and not affiliated with the Blood, Rattle or Anthropic projects.
