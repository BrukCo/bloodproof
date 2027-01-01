"""Command line: prove, certify, check, gate."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

import z3

from . import __version__, certificate, signing
from .lexer import LexError
from .parser import parse_file
from .report import json_report, text_report
from .vcgen import DefResult, Program, verify

SOLVER = f"z3 {z3.get_version_string()}"


def _run(files: list[str], timeout_ms: int) -> tuple[Program, list[DefResult]]:
    modules = []
    for f in files:
        try:
            modules.append(parse_file(f))
        except (LexError, OSError) as err:
            raise SystemExit(f"bloodproof: {f}: {err}")
    return verify(modules, timeout_ms)


def _failed(results: list[DefResult], strict: bool) -> bool:
    return any(not r.ok or (strict and r.verdict == "trusted") for r in results)


def cmd_prove(a) -> int:
    program, results = _run(a.files, a.timeout)
    if a.json:
        print(json.dumps(json_report(program, results, not a.no_replay), indent=2))
    else:
        print(text_report(program, results, not a.no_replay))
        if _failed(results, a.strict):
            print("Build refused: not every definition has its proof.")
    return 1 if _failed(results, a.strict) else 0


def cmd_certify(a) -> int:
    program, results = _run(a.files, a.timeout)
    print(text_report(program, results, not a.no_replay))
    if _failed(results, a.strict):
        print(f"Not certified: fix the refused definitions first. {a.output} was not written.")
        return 1
    cert = certificate.build(results, SOLVER, a.hash)
    signed_by = ""
    if a.sign:
        try:
            cert = signing.sign(cert, signing.load_private(a.sign))
        except (OSError, signing.SignatureError) as err:
            print(f"bloodproof: {err}. {a.output} was not written.")
            return 1
        signed_by = f", signed {cert['signature']['alg']} by {cert['signature']['key_id'][:23]}..."
    certificate.write(a.output, cert)
    print(f"Certified {len(results)} definition(s) into {a.output} ({a.hash}{signed_by}).")
    return 0


def _trusted_keys(paths: list[str]) -> list:
    return [signing.load_public(p) for p in paths]


def _signature_line(cert: dict, trust: list[str]) -> tuple[bool, str]:
    """Verify the signature if trusted keys were given."""
    if not trust:
        if "signature" in cert:
            return True, "signature present, not verified (pass --trust <key.pub> to require it)"
        return True, "unsigned"
    try:
        kid = signing.verify(cert, _trusted_keys(trust))
    except (OSError, ValueError, signing.SignatureError) as err:
        return False, f"signature rejected: {err}"
    return True, f"signature valid: {cert['signature']['alg']} by trusted key {kid[:23]}..."


def _check(a) -> bool:
    try:
        cert = certificate.load(a.cert)
    except (OSError, ValueError) as err:
        print(f"bloodproof: {err}")
        return False
    sig_ok, sig_msg = _signature_line(cert, a.trust)
    _, results = _run(a.files, a.timeout)
    lines = certificate.check(results, cert, allow_trusted=not a.strict)
    width = max((len(l.qualname) for l in lines), default=10)
    print(f"BloodProof check against {a.cert} ({cert['hash']}, certified by {cert.get('tool')})")
    print(f"  {'✓' if sig_ok else '✗'} {sig_msg}")
    print()
    for l in lines:
        print(f"  {'✓' if l.ok else '✗'} {l.qualname:<{width}}  {l.message}")
    ok = sig_ok and all(l.ok for l in lines)
    print()
    print("Every definition has its proof, and the certificate matches." if ok else "Check failed.")
    return ok


def cmd_check(a) -> int:
    return 0 if _check(a) else 1


def cmd_keygen(a) -> int:
    try:
        kid = signing.keygen(a.private, a.public, a.alg)
    except (OSError, signing.SignatureError) as err:
        print(f"bloodproof: {err}")
        return 1
    encrypted = "encrypted with $" + signing.PASSPHRASE_ENV if signing._passphrase() else "NOT encrypted (set $" + signing.PASSPHRASE_ENV + " to encrypt it)"
    print(f"{a.alg} key pair written: {a.private} (mode 0600, {encrypted}) and {a.public}")
    print(f"key id {kid}")
    print("Keep the private key out of version control; commit the public key.")
    return 0


def cmd_verify_cert(a) -> int:
    try:
        cert = certificate.load(a.cert)
    except (OSError, ValueError) as err:
        print(f"bloodproof: {err}")
        return 1
    ok, msg = _signature_line(cert, a.trust)
    print(f"{a.cert}: {msg}")
    return 0 if ok else 1


def cmd_gate(a) -> int:
    if not a.command:
        print("bloodproof gate: give the build command after `--`")
        return 2
    if not _check(a):
        print("Build refused: " + " ".join(a.command) + " was not run.")
        return 1
    print("Running: " + " ".join(a.command))
    return subprocess.call(a.command)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command: list[str] = []
    if "--" in argv:
        k = argv.index("--")
        argv, command = argv[:k], argv[k + 1 :]

    p = argparse.ArgumentParser(
        prog="bloodproof",
        description="Every Blood definition carries its proof: verify, certify and gate builds.",
    )
    p.add_argument("--version", action="version", version=f"bloodproof {__version__} ({SOLVER})")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("files", nargs="+", help=".blood files, verified together")
        sp.add_argument("--timeout", type=int, default=10000, help="solver timeout per obligation, in ms")
        sp.add_argument("--strict", action="store_true", help="refuse trusted definitions too")

    sp = sub.add_parser("prove", help="prove every definition; exit 1 if any is refused")
    common(sp)
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--no-replay", action="store_true", help="do not replay counterexamples")
    sp.set_defaults(fn=cmd_prove)

    sp = sub.add_parser("certify", help="prove, then write a certificate pinning each contract")
    common(sp)
    sp.add_argument("-o", "--output", default="bloodproof.cert.json")
    sp.add_argument("--hash", choices=sorted(certificate.HASHES), default=certificate.DEFAULT_HASH)
    sp.add_argument("--sign", metavar="KEY", help="sign the certificate with this ML-DSA private key (PEM)")
    sp.add_argument("--no-replay", action="store_true")
    sp.set_defaults(fn=cmd_certify)

    def trust(sp):
        sp.add_argument("--cert", default="bloodproof.cert.json")
        sp.add_argument(
            "--trust", action="append", default=[], metavar="KEY.pub",
            help="require a valid signature by this ML-DSA public key (repeatable)",
        )

    sp = sub.add_parser("check", help="re-prove and compare with a certificate (CI gate)")
    common(sp)
    trust(sp)
    sp.set_defaults(fn=cmd_check)

    sp = sub.add_parser("gate", help="run a build command only if `check` passes: gate ... -- blood build app.main")
    common(sp)
    trust(sp)
    sp.set_defaults(fn=cmd_gate)

    sp = sub.add_parser("keygen", help="create an ML-DSA key pair for signing certificates")
    sp.add_argument("private", help="private key path (PEM, written with mode 0600)")
    sp.add_argument("public", help="public key path (PEM)")
    sp.add_argument("--alg", choices=sorted(signing.ALGORITHMS), default=signing.DEFAULT_ALG)
    sp.set_defaults(fn=cmd_keygen)

    sp = sub.add_parser("verify-cert", help="verify a certificate's signature only")
    trust(sp)
    sp.set_defaults(fn=cmd_verify_cert)

    a = p.parse_args(argv)
    a.command = command
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
