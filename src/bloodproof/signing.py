"""Signed certificates: ML-DSA (FIPS 204), ML-DSA-65 by default.

A certificate's fingerprints catch accidental drift. A signature adds
authenticity: `check --trust key.pub` accepts a certificate only if it was
signed by a key you trust, so someone who edits the code cannot also quietly
regenerate the certificate.

* Algorithm: ML-DSA-65 (NIST security category 3), through the `cryptography`
  package, backed by OpenSSL. No cryptography is implemented here.
  ML-DSA-44 and ML-DSA-87 can be chosen with `--sig-alg`; the algorithm is
  recorded in each signature, so verifiers never guess it.
* Message: the certificate without its `signature` field, serialised as
  canonical JSON (sorted keys, no whitespace, UTF-8).
* Context: the FIPS 204 context string `bloodproof-certificate/1`, so a
  signature over a certificate cannot be replayed as a signature over
  anything else made with the same key.
* Keys: PKCS#8 PEM private keys, encrypted with a passphrase taken from
  BLOODPROOF_KEY_PASSPHRASE when it is set, and written with mode 0600;
  SubjectPublicKeyInfo PEM public keys.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import mldsa

CONTEXT = b"bloodproof-certificate/1"
PASSPHRASE_ENV = "BLOODPROOF_KEY_PASSPHRASE"
DEFAULT_ALG = "ML-DSA-65"
ALGORITHMS = {
    "ML-DSA-44": (mldsa.MLDSA44PrivateKey, mldsa.MLDSA44PublicKey),
    "ML-DSA-65": (mldsa.MLDSA65PrivateKey, mldsa.MLDSA65PublicKey),
    "ML-DSA-87": (mldsa.MLDSA87PrivateKey, mldsa.MLDSA87PublicKey),
}


class SignatureError(Exception):
    pass


def _alg_of(key) -> str:
    for name, (priv, pub) in ALGORITHMS.items():
        if isinstance(key, (priv, pub)):
            return name
    raise SignatureError(f"not an ML-DSA key: {type(key).__name__}")


def canonical(cert: dict) -> bytes:
    body = {k: v for k, v in cert.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def key_id(public_key) -> str:
    raw = public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return "sha512:" + hashlib.sha512(raw).hexdigest()


def _passphrase() -> bytes | None:
    value = os.environ.get(PASSPHRASE_ENV)
    return value.encode("utf-8") if value else None


def keygen(private_path: str, public_path: str, alg: str = DEFAULT_ALG) -> str:
    if alg not in ALGORITHMS:
        raise SignatureError(f"unknown algorithm {alg}")
    for path in (private_path, public_path):
        if os.path.exists(path):
            raise SignatureError(f"{path} exists; refusing to overwrite a key")
    key = ALGORITHMS[alg][0].generate()
    pw = _passphrase()
    encryption = serialization.BestAvailableEncryption(pw) if pw else serialization.NoEncryption()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, encryption)
    fd = os.open(private_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(pem)
    with open(public_path, "wb") as fh:
        fh.write(key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    return key_id(key.public_key())


def load_private(path: str):
    with open(path, "rb") as fh:
        data = fh.read()
    try:
        key = serialization.load_pem_private_key(data, _passphrase())
    except (TypeError, ValueError) as err:
        raise SignatureError(f"{path}: cannot load the private key ({err}); set {PASSPHRASE_ENV} if it is encrypted")
    _alg_of(key)
    return key


def load_public(path: str):
    with open(path, "rb") as fh:
        key = serialization.load_pem_public_key(fh.read())
    _alg_of(key)
    return key


def sign(cert: dict, private_key) -> dict:
    """Return the certificate with a `signature` field added."""
    signed = {k: v for k, v in cert.items() if k != "signature"}
    value = private_key.sign(canonical(signed), CONTEXT)
    signed["signature"] = {
        "alg": _alg_of(private_key),
        "context": CONTEXT.decode(),
        "key_id": key_id(private_key.public_key()),
        "value": base64.b64encode(value).decode("ascii"),
    }
    return signed


def verify(cert: dict, trusted: list) -> str:
    """Check the certificate's signature against trusted public keys.

    Returns the key id that verified it; raises SignatureError otherwise.
    """
    sig = cert.get("signature")
    if not isinstance(sig, dict):
        raise SignatureError("the certificate is not signed")
    if sig.get("alg") not in ALGORITHMS:
        raise SignatureError(f"unsupported signature algorithm {sig.get('alg')!r}")
    if sig.get("context") != CONTEXT.decode():
        raise SignatureError(f"unexpected signature context {sig.get('context')!r}")
    candidates = [k for k in trusted if key_id(k) == sig.get("key_id")]
    if not candidates:
        raise SignatureError(f"signed by {str(sig.get('key_id'))[:23]}..., which is not a trusted key")
    key = candidates[0]
    if _alg_of(key) != sig["alg"]:
        raise SignatureError(f"the trusted key is {_alg_of(key)}, the signature claims {sig['alg']}")
    try:
        value = base64.b64decode(sig.get("value", ""), validate=True)
        key.verify(value, canonical(cert), CONTEXT)
    except (InvalidSignature, ValueError):
        raise SignatureError("the signature does not match the certificate: it was changed after signing")
    return key_id(key)
