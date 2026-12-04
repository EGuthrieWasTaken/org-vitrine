"""Server-side sessions (app-managed accounts spec, "Sessions are server-side and revocable").

The cookie holds a random identifier; the database holds only its SHA-256, so reading the
database does not give anyone a working session. A session ends after an idle time, after an
absolute time, at logout, and when the person's role is removed or their credentials are reset.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Callable

from org_vitrine.store.db import Database

_ID = re.compile(r"[A-Za-z0-9_-]{20,100}")
#: Last-seen time is rewritten at most this often, so a busy page is not a write per request.
TOUCH_EVERY_SECONDS = 60


def _hash(identifier: str) -> str:
    return hashlib.sha256(identifier.encode()).hexdigest()


class SessionStore:
    def __init__(
        self,
        db: Database,
        *,
        clock: Callable[[], float],
        idle_seconds: int,
        max_seconds: int,
    ) -> None:
        self._db = db
        self._clock = clock
        self._idle = idle_seconds
        self._max = max_seconds

    def create(self, email: str) -> str:
        """Start a session. The identifier is new every time, so one set earlier is useless."""
        identifier = secrets.token_urlsafe(32)
        now = int(self._clock())
        self._db.execute(
            "INSERT INTO sessions (id_hash, email, created_at, last_seen_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (_hash(identifier), email.strip().lower(), now, now, now + self._max),
        )
        return identifier

    def lookup(self, identifier: str) -> str | None:
        """The email of a live session, or None. A found session counts as used now."""
        if not _ID.fullmatch(identifier) or not identifier.isascii():
            return None
        key = _hash(identifier)
        row = self._db.one(
            "SELECT email, last_seen_at, expires_at FROM sessions WHERE id_hash = ?", (key,)
        )
        if row is None:
            return None
        now = int(self._clock())
        if now >= row["expires_at"] or now - row["last_seen_at"] >= self._idle:
            self._db.execute("DELETE FROM sessions WHERE id_hash = ?", (key,))
            return None
        if now - row["last_seen_at"] >= TOUCH_EVERY_SECONDS:
            self._db.execute("UPDATE sessions SET last_seen_at = ? WHERE id_hash = ?", (now, key))
        return str(row["email"])

    def revoke(self, identifier: str) -> bool:
        if not _ID.fullmatch(identifier) or not identifier.isascii():
            return False
        return self._db.execute("DELETE FROM sessions WHERE id_hash = ?", (_hash(identifier),)) > 0

    def revoke_all(self, email: str) -> int:
        return self._db.execute("DELETE FROM sessions WHERE email = ?", (email.strip().lower(),))

    def purge_expired(self) -> int:
        now = int(self._clock())
        return self._db.execute(
            "DELETE FROM sessions WHERE expires_at <= ? OR last_seen_at <= ?",
            (now, now - self._idle),
        )
