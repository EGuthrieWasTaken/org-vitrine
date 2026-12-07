"""Single-use invitations (app-managed accounts spec, "Accounts are created by invitation only").

The owner issues an invitation for one email and one role. The link carries a random secret that
is shown once; only its SHA-256 is stored, so the database cannot be turned back into a working
link. An invitation expires, can be used once, and is replaced by a newer one for the same person.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass

from org_vitrine.auth.permissions import Role
from org_vitrine.store.audit import AuditLog
from org_vitrine.store.db import Database

_TOKEN = re.compile(r"[A-Za-z0-9_-]{20,100}")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _well_formed(token: str) -> bool:
    return bool(_TOKEN.fullmatch(token)) and token.isascii()


@dataclass(frozen=True)
class Invitation:
    email: str
    role: Role
    display_name: str
    issued_by: str
    expires_at: int


@dataclass(frozen=True)
class PendingInvitation:
    email: str
    role: Role
    expires_at: int


class InvitationStore:
    def __init__(
        self, db: Database, *, audit: AuditLog, clock: Callable[[], float], ttl_seconds: int
    ) -> None:
        self._db = db
        self._audit = audit
        self._clock = clock
        self._ttl = ttl_seconds

    def issue(self, *, actor: str, email: str, role: Role, display_name: str) -> str:
        """Make an invitation and return its secret. The secret exists nowhere else."""
        key = email.strip().lower()
        token = secrets.token_urlsafe(32)
        now = int(self._clock())
        with self._db.transaction():
            # Only the newest link for a person works, so a reissue ends the one that was sent.
            self._db.execute("DELETE FROM invitations WHERE email = ? AND used_at IS NULL", (key,))
            self._db.execute(
                "INSERT INTO invitations (token_hash, email, role, display_name, issued_by, "
                "created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (_hash(token), key, role.value, display_name, actor, now, now + self._ttl),
            )
            self._audit.record(
                now=now, actor=actor, action="invitation.issue", detail=f"{key}: {role.value}"
            )
        return token

    def _open(self, token: str) -> Invitation | None:
        if not _well_formed(token):
            return None
        row = self._db.one(
            "SELECT email, role, display_name, issued_by, expires_at FROM invitations "
            "WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
            (_hash(token), int(self._clock())),
        )
        if row is None:
            return None
        return Invitation(
            row["email"], Role(row["role"]), row["display_name"] or "", row["issued_by"],
            row["expires_at"],
        )  # fmt: skip

    def peek(self, token: str) -> Invitation | None:
        """The invitation for a link that is still good, without using it."""
        return self._open(token)

    def consume(self, token: str) -> Invitation | None:
        """Use the invitation. Returns it once; every later call (or caller) gets None."""
        if not _well_formed(token):
            return None
        now = int(self._clock())
        with self._db.transaction():
            found = self._open(token)
            if found is None:
                return None
            changed = self._db.execute(
                "UPDATE invitations SET used_at = ? WHERE token_hash = ? AND used_at IS NULL",
                (now, _hash(token)),
            )
            if changed != 1:
                return None
            self._audit.record(
                now=now, actor=found.email, action="invitation.use", detail=f"{found.email}"
            )
            return found

    def forget(self, email: str) -> None:
        """Drop a person's unused invitations (their role was removed or their account reset)."""
        self._db.execute(
            "DELETE FROM invitations WHERE email = ? AND used_at IS NULL", (email.strip().lower(),)
        )

    def pending(self) -> list[PendingInvitation]:
        rows = self._db.query(
            "SELECT email, role, expires_at FROM invitations "
            "WHERE used_at IS NULL AND expires_at > ? ORDER BY created_at",
            (int(self._clock()),),
        )
        return [PendingInvitation(r["email"], Role(r["role"]), r["expires_at"]) for r in rows]
