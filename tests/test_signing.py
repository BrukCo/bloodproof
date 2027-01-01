"""ML-DSA signed certificates."""

import base64
import json
import os
import shutil
import stat

import pytest

from bloodproof import signing
from bloodproof.cli import main

from conftest import EXAMPLES


@pytest.fixture
def keys(tmp_path, monkeypatch):
    monkeypatch.delenv(signing.PASSPHRASE_ENV, raising=False)
    priv, pub = tmp_path / "k.key", tmp_path / "k.pub"
    assert main(["keygen", str(priv), str(pub)]) == 0
    return priv, pub


@pytest.fixture
def signed(tmp_path, keys):
    priv, pub = keys
    src = tmp_path / "ledger.blood"
    shutil.copy(EXAMPLES / "ledger.blood", src)
    cert = tmp_path / "cert.json"
    assert main(["certify", str(src), "-o", str(cert), "--sign", str(priv), "--no-replay"]) == 0
    return src, cert, pub


def test_keygen_writes_ml_dsa_65_with_private_mode(keys):
    priv, pub = keys
    assert stat.S_IMODE(os.stat(priv).st_mode) == 0o600
    assert type(signing.load_public(str(pub))).__name__ == "MLDSA65PublicKey"
    assert main(["keygen", str(priv), str(pub)]) == 1  # never overwrites a key


def test_signed_certificate_checks_with_the_trusted_key(signed, capsys):
    src, cert, pub = signed
    data = json.loads(cert.read_text())
    assert data["signature"]["alg"] == "ML-DSA-65"
    assert data["signature"]["context"] == "bloodproof-certificate/1"
    assert len(base64.b64decode(data["signature"]["value"])) == 3309
    assert main(["check", str(src), "--cert", str(cert), "--trust", str(pub)]) == 0
    assert "signature valid: ML-DSA-65" in capsys.readouterr().out
    assert main(["verify-cert", "--cert", str(cert), "--trust", str(pub)]) == 0


def test_tampered_certificate_is_rejected(signed, capsys):
    src, cert, pub = signed
    data = json.loads(cert.read_text())
    data["defs"]["ledger.main"]["trusted_reason"] = "rubber-stamped"
    cert.write_text(json.dumps(data))
    assert main(["check", str(src), "--cert", str(cert), "--trust", str(pub)]) == 1
    assert "changed after signing" in capsys.readouterr().out


def test_regenerated_certificate_without_the_key_is_rejected(signed, tmp_path, capsys):
    """The attack signing prevents: edit the code, then re-certify unsigned or with another key."""
    src, cert, pub = signed
    assert main(["certify", str(src), "-o", str(cert), "--no-replay"]) == 0
    assert main(["check", str(src), "--cert", str(cert), "--trust", str(pub)]) == 1
    assert "not signed" in capsys.readouterr().out
    other_priv, other_pub = tmp_path / "o.key", tmp_path / "o.pub"
    assert main(["keygen", str(other_priv), str(other_pub)]) == 0
    assert main(["certify", str(src), "-o", str(cert), "--sign", str(other_priv), "--no-replay"]) == 0
    assert main(["check", str(src), "--cert", str(cert), "--trust", str(pub)]) == 1
    assert "not a trusted key" in capsys.readouterr().out
    assert main(["check", str(src), "--cert", str(cert), "--trust", str(pub), "--trust", str(other_pub)]) == 0


def test_signature_is_bound_to_its_context(signed):
    _, cert, pub = signed
    data = json.loads(cert.read_text())
    data["signature"]["context"] = "something-else"
    with pytest.raises(signing.SignatureError, match="context"):
        signing.verify(data, [signing.load_public(str(pub))])


def test_unsigned_check_still_works_without_trust(signed, capsys):
    src, cert, _ = signed
    assert main(["check", str(src), "--cert", str(cert)]) == 0
    assert "not verified" in capsys.readouterr().out


def test_encrypted_key_needs_its_passphrase(tmp_path, monkeypatch):
    monkeypatch.setenv(signing.PASSPHRASE_ENV, "correct horse")
    priv, pub = tmp_path / "e.key", tmp_path / "e.pub"
    assert main(["keygen", str(priv), str(pub), "--alg", "ML-DSA-87"]) == 0
    assert b"ENCRYPTED" in priv.read_bytes()
    assert type(signing.load_private(str(priv))).__name__ == "MLDSA87PrivateKey"
    monkeypatch.setenv(signing.PASSPHRASE_ENV, "wrong")
    with pytest.raises(signing.SignatureError):
        signing.load_private(str(priv))
