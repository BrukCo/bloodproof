"""Proof certificates: which definitions were proved, against which contract.

A green proof run is not enough on its own. If someone weakens an `ensures`
to `true`, the proof still passes, and the program still builds. The
certificate pins what a reviewer accepted:

* a proved definition is pinned by its contract (signature, `requires`,
  `ensures`, `decreases`). Its body may change freely as long as the proof
  still passes: that is the point of modular verification. A changed
  contract must be re-reviewed and re-certified;
* a trusted definition has no proof, so it is pinned by its whole source.
  Any edit to it must be reviewed again.

Fingerprints use SHA-512 by default (SHA3-512 on request). The algorithm is
recorded in the certificate, so it can be changed without a format break.
Fingerprints alone prove integrity against accidental drift, not
authenticity: anyone who can edit the code can also rewrite the certificate.
For authenticity, sign it with ML-DSA (`certify --sign`, see signing.py) and
verify with `check --trust`.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from . import __version__
from .ast import Def
from .lexer import Token
from .vcgen import DefResult

FORMAT = "bloodproof-certificate/1"
HASHES = {"sha512": "sha512", "sha3-512": "sha3_512"}
DEFAULT_HASH = "sha512"


def _canon(tokens: list[Token]) -> str:
    return "\x1f".join(f"{t.kind}:{t.text}" for t in tokens)


def digest(alg: str, tag: str, tokens: list[Token]) -> str:
    h = hashlib.new(HASHES[alg])
    h.update(f"bloodproof/{tag}\x00".encode())
    h.update(_canon(tokens).encode())
    return f"{alg}:{h.hexdigest()}"


def contract_hash(d: Def, alg: str) -> str:
    return digest(alg, "contract", d.contract_tokens)


def source_hash(d: Def, alg: str) -> str:
    return digest(alg, "source", d.item_tokens)


def build(results: list[DefResult], solver: str, alg: str = DEFAULT_HASH) -> dict:
    defs = {}
    for r in results:
        d = r.d
        entry = {
            "file": d.file,
            "line": d.line,
            "verdict": r.verdict,
            "contract": contract_hash(d, alg),
            "source": source_hash(d, alg),
            "callees": r.callees,
        }
        if r.verdict == "trusted":
            entry["trusted_reason"] = r.reason
        else:
            entry["obligations"] = [
                {"kind": ob.kind, "line": ob.line, "status": ob.status, "property": ob.message}
                for ob in r.obligations
            ]
        defs[d.qualname] = entry
    return {
        "format": FORMAT,
        "tool": f"bloodproof {__version__}",
        "solver": solver,
        "hash": alg,
        "defs": defs,
    }


def write(path: str, cert: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(cert, fh, indent=2, sort_keys=False)
        fh.write("\n")


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        cert = json.load(fh)
    if cert.get("format") != FORMAT:
        raise ValueError(f"{path}: not a {FORMAT} file")
    if cert.get("hash") not in HASHES:
        raise ValueError(f"{path}: unknown hash algorithm {cert.get('hash')!r}")
    return cert


@dataclass
class CheckLine:
    qualname: str
    ok: bool
    message: str


def check(results: list[DefResult], cert: dict, allow_trusted: bool = True) -> list[CheckLine]:
    """Compare a fresh proof run with a certificate."""
    alg = cert["hash"]
    entries: dict = cert["defs"]
    lines: list[CheckLine] = []
    seen = set()
    for r in results:
        q = r.d.qualname
        seen.add(q)
        entry = entries.get(q)
        if entry is None:
            lines.append(CheckLine(q, False, f"no certificate entry: {r.verdict}, never certified"))
            continue
        if r.verdict == "trusted":
            if not allow_trusted:
                lines.append(CheckLine(q, False, "trusted, and --strict forbids trusted definitions"))
            elif entry.get("verdict") != "trusted":
                lines.append(CheckLine(q, False, f"now trusted, but certified as {entry.get('verdict')}"))
            elif entry.get("source") != source_hash(r.d, alg):
                lines.append(CheckLine(q, False, "trusted, and its source changed since it was reviewed"))
            else:
                lines.append(CheckLine(q, True, f"trusted, source unchanged since review ({r.reason})"))
            continue
        if r.verdict != "proved":
            lines.append(CheckLine(q, False, f"{r.verdict}: the proof no longer goes through"))
        elif entry.get("contract") != contract_hash(r.d, alg):
            lines.append(CheckLine(q, False, "proved, but its contract changed since it was certified"))
        elif entry.get("source") != source_hash(r.d, alg):
            lines.append(CheckLine(q, True, "proved; body changed since certified, contract unchanged"))
        else:
            lines.append(CheckLine(q, True, "proved, contract matches the certificate"))
    for q in entries:
        if q not in seen:
            lines.append(CheckLine(q, False, "certified, but the definition no longer exists"))
    return lines
