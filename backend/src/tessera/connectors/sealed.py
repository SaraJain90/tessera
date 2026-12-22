"""Logins the API can lock but never unlock (docs/decisions/0016).

The API receives a Drive login when an admin connects Drive, but it must never be able to read
saved logins (docs/decisions/0013). So it locks each one with the worker's public key, and only
the worker holds the private key that opens it.

A sealed login is a random Fernet key wrapped with RSA-OAEP, then the payload encrypted with that
Fernet key. RSA alone could only hold a few hundred bytes.
"""

import json
import struct
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

OAEP = padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)


class CannotOpen(Exception):
    """Locked with another public key, damaged, or no private key configured."""


def new_key_pair() -> tuple[str, str]:
    """(public PEM, private PEM) as single lines, ready for an .env file."""
    private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    public_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    private_pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return one_line(public_pem.decode()), one_line(private_pem.decode())


def one_line(pem: str) -> str:
    return pem.strip().replace("\n", "\\n")


def from_line(pem: str) -> bytes:
    return pem.replace("\\n", "\n").encode()


def seal(public_pem: str, payload: dict[str, Any]) -> bytes:
    public = serialization.load_pem_public_key(from_line(public_pem))
    assert isinstance(public, rsa.RSAPublicKey)
    key = Fernet.generate_key()
    wrapped = public.encrypt(key, OAEP)
    body = Fernet(key).encrypt(json.dumps(payload).encode())
    return struct.pack(">H", len(wrapped)) + wrapped + body


def open_sealed(private_pem: str | None, blob: bytes) -> dict[str, Any]:
    if not private_pem:
        raise CannotOpen("TESSERA_CONNECT_PRIVATE_KEY is not set")
    try:
        private = serialization.load_pem_private_key(from_line(private_pem), password=None)
        assert isinstance(private, rsa.RSAPrivateKey)
        (size,) = struct.unpack(">H", blob[:2])
        key = private.decrypt(blob[2 : 2 + size], OAEP)
        return json.loads(Fernet(key).decrypt(blob[2 + size :]))
    except (ValueError, InvalidToken, struct.error, AssertionError) as e:
        raise CannotOpen("this login was locked with another key") from e
