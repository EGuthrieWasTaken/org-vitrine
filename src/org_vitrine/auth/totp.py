"""Time-based one-time codes (RFC 6238) with the standard library only.

Thirty-second steps, six digits, SHA-1: what every authenticator app accepts. One step of
tolerance each way covers a slow clock. A step is accepted once: the caller stores the step of
the last accepted code and passes it back, and a code for that step or an earlier one is refused.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
from urllib.parse import quote

STEP_SECONDS = 30
DIGITS = 6
TOLERANCE_STEPS = 1
_CODE = re.compile(r"[0-9]{6}")


def step_of(at: float) -> int:
    return int(at // STEP_SECONDS)


def code_for(secret: bytes, counter: int, *, digits: int = DIGITS, algorithm: str = "sha1") -> str:
    """The code for one counter value (RFC 4226 section 5.3, with RFC 6238's other hashes)."""
    digest = hmac.new(secret, struct.pack(">Q", counter), getattr(hashlib, algorithm)).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**digits).zfill(digits)


def new_secret() -> str:
    """A random 160-bit secret as base32 without padding, the form authenticator apps take."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _decode(secret: str) -> bytes:
    return base64.b32decode(secret + "=" * (-len(secret) % 8))


def verify(secret: str, code: str, *, now: float, last_step: int | None) -> int | None:
    """The step the code belongs to, or None. Spaces in the middle of the code are ignored."""
    text = "".join(code.split()) if len(code) <= 16 else ""
    if not _CODE.fullmatch(text) or not text.isascii():
        return None
    key = _decode(secret)
    current = step_of(now)
    matched: int | None = None
    for step in range(current - TOLERANCE_STEPS, current + TOLERANCE_STEPS + 1):
        # every step is compared, so the time taken does not say which one matched
        if hmac.compare_digest(code_for(key, step), text) and matched is None:
            matched = step
    if matched is None or (last_step is not None and matched <= last_step):
        return None
    return matched


def provisioning_uri(email: str, secret: str, *, issuer: str) -> str:
    """The ``otpauth`` address an authenticator app reads from a QR code or accepts typed in."""
    label = quote(f"{issuer}:{email}", safe=":")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}"
        f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}"
    )
