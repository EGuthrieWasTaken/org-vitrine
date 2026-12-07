"""Encrypts a small secret for storage (the shared secret of the second factor).

AES-256-GCM with a key derived from the service's ``SECRET_KEY``. The account's email is bound
in as associated data, so a value copied from one account's row into another's does not open.
"""

from __future__ import annotations

import base64
import binascii
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_INFO = b"org-vitrine/secretbox/v1"
_NONCE = 12


class SecretBox:
    def __init__(self, secret_key: str) -> None:
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_INFO).derive(
            secret_key.encode()
        )
        self._aead = AESGCM(key)

    def seal(self, plaintext: str, *, context: str) -> str:
        nonce = os.urandom(_NONCE)
        sealed = self._aead.encrypt(nonce, plaintext.encode(), context.encode())
        return base64.urlsafe_b64encode(nonce + sealed).decode()

    def open(self, token: str, *, context: str) -> str | None:
        try:
            raw = base64.urlsafe_b64decode(token.encode())
            if len(raw) <= _NONCE:
                return None
            plain = self._aead.decrypt(raw[:_NONCE], raw[_NONCE:], context.encode())
            return plain.decode()
        except (InvalidTag, binascii.Error, ValueError, UnicodeError):
            return None
