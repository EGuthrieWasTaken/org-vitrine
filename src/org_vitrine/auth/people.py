"""The role table: who may see the page, under what name, and every change to it.

The owner is defined by configuration (``OWNER_EMAIL``), not by a row: the service always has
exactly one owner who cannot be removed or demoted from the settings page, so a mistake there
cannot lock everyone out. A row for the owner's email may exist only to hold a chosen display
name; it never changes the role.

Display names are written into the org file as the comment author, so they are validated
strictly (design.md decision 4): 1 to 40 characters, no control, format or bracket characters,
no pipe, unique without regard to case or accent composition.
"""

from __future__ import annotations

import sqlite3
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

from org_vitrine.auth.permissions import Role, User
from org_vitrine.settings import EMAIL_RE
from org_vitrine.store.audit import AuditLog
from org_vitrine.store.db import Database

OWNER_FALLBACK_NAME = "Owner"
MAX_NAME = 40
_FORBIDDEN = frozenset("[]|")
_ASSIGNABLE = frozenset({Role.COMMENTER, Role.VIEWER})


class PeopleError(ValueError):
    """A change to the role table was refused. The message is fixed text, safe to show."""


class DisplayNameError(PeopleError):
    pass


class ProtectedOwnerError(PeopleError):
    pass


def validate_display_name(raw: str) -> str:
    """Return the name as it will be stored, or raise ``DisplayNameError``."""
    text = unicodedata.normalize("NFC", raw)
    for ch in text:
        unsafe = unicodedata.category(ch).startswith("C") or ch in _FORBIDDEN
        if unsafe or (ch.isspace() and ch != " "):
            raise DisplayNameError(
                "A name cannot contain square brackets, a vertical bar or hidden characters."
            )
    name = " ".join(part for part in text.split(" ") if part)
    if not 1 <= len(name) <= MAX_NAME:
        raise DisplayNameError(f"A name must be between 1 and {MAX_NAME} characters long.")
    return name


def _fold(name: str) -> str:
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", name).casefold())


def _email(raw: str) -> str:
    email = raw.strip().lower()
    if not EMAIL_RE.fullmatch(email):
        raise PeopleError("Enter a valid email address.")
    return email


@dataclass(frozen=True)
class Person:
    email: str
    display_name: str
    role: Role


class PeopleStore:
    def __init__(
        self,
        db: Database,
        *,
        owner_email: str,
        audit: AuditLog,
        clock: Callable[[], float],
    ) -> None:
        self._db = db
        self._owner = owner_email.strip().lower()
        self._audit = audit
        self._clock = clock
        self._on_remove: list[Callable[[str], None]] = []

    def on_remove(self, callback: Callable[[str], None]) -> None:
        """Call ``callback(email)`` after a person's row is removed (accounts end sessions)."""
        self._on_remove.append(callback)

    # ---- reading ---------------------------------------------------------------------------

    def lookup(self, email: str) -> User | None:
        """The user for a verified email, or None (no access). Runs on every request."""
        key = email.strip().lower()
        if not key:
            return None
        row = self._db.one("SELECT display_name, role FROM users WHERE email = ?", (key,))
        if key == self._owner:
            name = row["display_name"] if row else OWNER_FALLBACK_NAME
            return User(key, name, Role.OWNER)
        if row is None:
            return None
        return User(key, row["display_name"], Role(row["role"]))

    def list(self) -> list[Person]:
        rows = self._db.query("SELECT email, display_name, role FROM users ORDER BY display_name")
        return [Person(r["email"], r["display_name"], Role(r["role"])) for r in rows]

    # ---- changing --------------------------------------------------------------------------

    def _check_name_free(self, name: str, *, except_email: str | None = None) -> None:
        taken = {_fold(OWNER_FALLBACK_NAME)} if except_email != self._owner else set()
        for row in self._db.query("SELECT email, display_name FROM users"):
            if row["email"] != except_email:
                taken.add(_fold(row["display_name"]))
        if _fold(name) in taken:
            raise DisplayNameError("That name is already used by someone else.")

    def _guard_owner(self, email: str) -> None:
        if email == self._owner:
            raise ProtectedOwnerError(
                "The owner is set in the configuration and cannot be changed here."
            )

    def add(self, *, actor: str, email: str, display_name: str, role: Role) -> None:
        key = _email(email)
        self._guard_owner(key)
        if role not in _ASSIGNABLE:
            raise PeopleError("Choose the role commenter or viewer.")
        name = validate_display_name(display_name)
        with self._db.transaction():
            if self._db.one("SELECT 1 FROM users WHERE email = ?", (key,)):
                raise PeopleError("That person is already on the list.")
            self._check_name_free(name)
            now = int(self._clock())
            try:
                self._db.execute(
                    "INSERT INTO users (email, display_name, role, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (key, name, role.value, now, now),
                )
            except sqlite3.IntegrityError:
                raise DisplayNameError("That name is already used by someone else.") from None
            self._audit.record(
                now=now, actor=actor, action="role.add", detail=f"{key}: none -> {role.value}"
            )

    def _existing(self, key: str) -> sqlite3.Row:
        row = self._db.one("SELECT display_name, role FROM users WHERE email = ?", (key,))
        if row is None:
            raise PeopleError("There is no such person.")
        return row

    def set_role(self, *, actor: str, email: str, role: Role) -> None:
        key = _email(email)
        self._guard_owner(key)
        if role not in _ASSIGNABLE:
            raise PeopleError("Choose the role commenter or viewer.")
        with self._db.transaction():
            old = self._existing(key)
            now = int(self._clock())
            self._db.execute(
                "UPDATE users SET role = ?, updated_at = ? WHERE email = ?", (role.value, now, key)
            )
            self._audit.record(
                now=now,
                actor=actor,
                action="role.change",
                detail=f"{key}: {old['role']} -> {role.value}",
            )

    def set_display_name(self, *, actor: str, email: str, display_name: str) -> None:
        key = _email(email)
        name = validate_display_name(display_name)
        with self._db.transaction():
            now = int(self._clock())
            if key == self._owner:
                old_name = self._owner_name()
                self._check_name_free(name, except_email=key)
                self._db.execute(
                    "INSERT INTO users (email, display_name, role, created_at, updated_at) "
                    "VALUES (?, ?, 'owner', ?, ?) ON CONFLICT (email) DO UPDATE SET "
                    "display_name = excluded.display_name, updated_at = excluded.updated_at",
                    (key, name, now, now),
                )
            else:
                old_name = str(self._existing(key)["display_name"])
                self._check_name_free(name, except_email=key)
                self._db.execute(
                    "UPDATE users SET display_name = ?, updated_at = ? WHERE email = ?",
                    (name, now, key),
                )
            self._audit.record(
                now=now, actor=actor, action="name.change", detail=f"{key}: {old_name} -> {name}"
            )

    def _owner_name(self) -> str:
        row = self._db.one("SELECT display_name FROM users WHERE email = ?", (self._owner,))
        return str(row["display_name"]) if row else OWNER_FALLBACK_NAME

    def remove(self, *, actor: str, email: str) -> None:
        key = _email(email)
        self._guard_owner(key)
        with self._db.transaction():
            old = self._existing(key)
            now = int(self._clock())
            self._db.execute("DELETE FROM users WHERE email = ?", (key,))
            self._audit.record(
                now=now, actor=actor, action="role.remove", detail=f"{key}: {old['role']} -> none"
            )
        for callback in self._on_remove:
            callback(key)
