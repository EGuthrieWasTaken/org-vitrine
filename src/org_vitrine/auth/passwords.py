"""Password rules and hashing for the app-managed accounts provider.

Length matters more than composition (design.md decision 3): at least 12 characters, no
required mix of character kinds, and no password found in a bundled list of common ones or equal
to the account's email. A password is stored only as an argon2id hash with its own salt, and it
never appears in a message, a log line or the audit list.
"""

from __future__ import annotations

import secrets
import unicodedata
from functools import lru_cache
from pathlib import Path

from argon2 import PasswordHasher as Argon2
from argon2 import Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_DATA = Path(__file__).resolve().parent.parent / "data"

MIN_LENGTH = 12
#: Hashing cost grows with input length, so an enormous password is refused before it is hashed.
MAX_LENGTH = 1024


class PasswordPolicyError(ValueError):
    """The password was refused. The message is fixed text that never contains the password."""


def _normal(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


@lru_cache(maxsize=1)
def common_passwords() -> frozenset[str]:
    """The bundled list: lower case, one entry per line."""
    text = (_DATA / "common_passwords.txt").read_text("utf-8")
    return frozenset(line for line in text.splitlines() if line)


def check_policy(password: str, email: str) -> None:
    """Raise ``PasswordPolicyError`` unless the password is acceptable for this account."""
    text = _normal(password)
    if len(text) > MAX_LENGTH:
        raise PasswordPolicyError(f"Use at most {MAX_LENGTH} characters.")
    if len(text) < MIN_LENGTH:
        raise PasswordPolicyError(f"Use at least {MIN_LENGTH} characters.")
    folded = text.casefold()
    if folded == _normal(email).strip().casefold():
        raise PasswordPolicyError("The password cannot be your email address.")
    if folded in common_passwords():
        raise PasswordPolicyError("That password is too common. Choose another.")


class Passwords:
    """argon2id hashing. The cost is the library's default (RFC 9106's lower-memory profile)."""

    def __init__(self, hasher: Argon2 | None = None) -> None:
        self._hasher = hasher or Argon2(type=Type.ID)
        # A hash of something nobody knows, made with the same cost, so that checking an account
        # that does not exist takes as long as checking one that does.
        self._decoy = self._hasher.hash(secrets.token_urlsafe(24))

    def hash(self, password: str) -> str:
        return self._hasher.hash(_normal(password))

    def verify(self, stored: str, password: str) -> bool:
        try:
            return bool(self._hasher.verify(stored, _normal(password)))
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def burn(self, password: str) -> bool:
        """Do the work of a check against a hash nobody can match. Always False."""
        self.verify(self._decoy, password)
        return False

    def needs_rehash(self, stored: str) -> bool:
        try:
            return bool(self._hasher.check_needs_rehash(stored))
        except InvalidHashError:
            return True
