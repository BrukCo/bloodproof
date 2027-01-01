"""Certificates and the build gate: proof verification checking."""

import json
import shutil
import sys

import pytest

from bloodproof.cli import main

from conftest import EXAMPLES


@pytest.fixture
def ledger(tmp_path):
    src = tmp_path / "ledger.blood"
    shutil.copy(EXAMPLES / "ledger.blood", src)
    cert = tmp_path / "cert.json"
    assert main(["certify", str(src), "-o", str(cert), "--no-replay"]) == 0
    return src, cert


def check(src, cert, *extra):
    return main(["check", str(src), "--cert", str(cert), *extra])


def test_fresh_certificate_checks(ledger, capsys):
    src, cert = ledger
    assert check(src, cert) == 0
    data = json.loads(cert.read_text())
    assert data["hash"] == "sha512"
    assert data["defs"]["ledger.fee"]["contract"].startswith("sha512:")
    assert len(data["defs"]["ledger.fee"]["contract"]) == len("sha512:") + 128
    assert data["defs"]["ledger.main"]["verdict"] == "trusted"


def test_sha3_is_available_and_recorded(tmp_path):
    src = tmp_path / "ledger.blood"
    shutil.copy(EXAMPLES / "ledger.blood", src)
    cert = tmp_path / "cert.json"
    assert main(["certify", str(src), "-o", str(cert), "--hash", "sha3-512", "--no-replay"]) == 0
    assert json.loads(cert.read_text())["hash"] == "sha3-512"
    assert check(src, cert) == 0


def test_weakened_contract_is_caught_even_though_it_still_proves(ledger, capsys):
    src, cert = ledger
    text = src.read_text().replace("ensures { r => r >= 0 && r == balance - charge(amount) }", "ensures { r => r >= 0 }")
    src.write_text(text)
    assert check(src, cert) == 1
    out = capsys.readouterr().out
    assert "ledger.debit" in out and "contract changed" in out
    # the weaker contract breaks `conserved`, which relied on the stronger one
    assert "ledger.conserved" in out


def test_body_change_with_the_same_contract_passes(ledger, capsys):
    src, cert = ledger
    src.write_text(src.read_text().replace("    amount + fee(amount)\n", "    fee(amount) + amount\n"))
    assert check(src, cert) == 0
    assert "body changed since certified, contract unchanged" in capsys.readouterr().out


def test_edited_trusted_def_must_be_reviewed_again(ledger, capsys):
    src, cert = ledger
    src.write_text(src.read_text().replace("payer=", "PAYER="))
    assert check(src, cert) == 1
    assert "trusted, and its source changed" in capsys.readouterr().out


def test_strict_forbids_trusted(ledger):
    src, cert = ledger
    assert check(src, cert, "--strict") == 1


def test_new_and_removed_defs(ledger, capsys):
    src, cert = ledger
    text = src.read_text()
    text = text.replace("/// What the payer is charged", "fn extra() -> u8 { 1u8 }\n\n/// What the payer is charged")
    src.write_text(text)
    assert check(src, cert) == 1
    assert "never certified" in capsys.readouterr().out
    data = json.loads(cert.read_text())
    data["defs"]["ledger.ghost"] = data["defs"]["ledger.fee"]
    cert.write_text(json.dumps(data))
    src.write_text(text.replace("fn extra() -> u8 { 1u8 }\n\n", ""))
    assert check(src, cert) == 1
    assert "no longer exists" in capsys.readouterr().out


def test_certify_refuses_a_program_with_refused_defs(tmp_path):
    cert = tmp_path / "cert.json"
    assert main(["certify", str(EXAMPLES / "traps.blood"), "-o", str(cert), "--no-replay"]) == 1
    assert not cert.exists()


def test_gate_runs_the_build_only_when_the_check_passes(ledger, tmp_path):
    src, cert = ledger
    marker = tmp_path / "built"
    cmd = [sys.executable, "-c", f"open({str(marker)!r}, 'w').write('ok')"]
    assert main(["gate", str(src), "--cert", str(cert), "--", *cmd]) == 0
    assert marker.exists()
    marker.unlink()
    src.write_text(src.read_text().replace("(amount * 25 + 9999) / 10000", "(amount * 25) / 10000"))
    assert main(["gate", str(src), "--cert", str(cert), "--", *cmd]) == 1
    assert not marker.exists()


def test_prove_exit_codes():
    assert main(["prove", str(EXAMPLES / "ledger.blood"), "--no-replay"]) == 0
    assert main(["prove", str(EXAMPLES / "ledger.blood"), "--strict", "--no-replay"]) == 1
    assert main(["prove", str(EXAMPLES / "requires_gap.blood"), "--no-replay"]) == 1
