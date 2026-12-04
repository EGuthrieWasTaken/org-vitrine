"""App-managed accounts: invitations, passwords, the second factor, login and recovery.

This is the whole of the provider's logic with no web in it, so it can be tested directly. The
pages in ``web/accounts_pages.py`` and the cookie reading in ``auth/accounts_provider.py`` sit on
top. Nothing here sends email: an invitation is a link the owner hands over.

What it promises (app-managed-accounts spec):

* an account exists only from an owner-issued, single-use, expiring invitation;
* a password is stored as an argon2id hash, and a secret for the second factor only encrypted;
* every failed login looks the same, takes about as long, and is counted for the name that was
  tried, whether or not such an account exists;
* a session ends when the person's role is removed or their credentials are reset.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from org_vitrine.auth import totp
from org_vitrine.auth.invitations import Invitation, InvitationStore
from org_vitrine.auth.passwords import MAX_LENGTH, PasswordPolicyError, Passwords, check_policy
from org_vitrine.auth.people import PeopleError, PeopleStore
from org_vitrine.auth.permissions import Role
from org_vitrine.auth.secretbox import SecretBox
from org_vitrine.auth.sessions import SessionStore
from org_vitrine.auth.throttle import ACCOUNT, ADDRESS, Throttle
from org_vitrine.settings import EMAIL_RE, Settings
from org_vitrine.store.audit import AuditLog
from org_vitrine.store.db import Database

log = logging.getLogger(__name__)

ISSUER = "Task progress"
HOUSEKEEPING_EVERY_SECONDS = 3600
MAX_EMAIL = 254
NOT_AN_EMAIL = "(not an email address)"


class AcceptError(ValueError):
    """The password form was refused. The message is fixed text, safe to show."""


class InvitationInvalid(Exception):
    """The link is unknown, used, expired, or its person is gone. Always the same page."""


@dataclass(frozen=True)
class Enrollment:
    """What the person needs to set up their authenticator app."""

    email: str
    secret: str
    uri: str


@dataclass(frozen=True)
class Accepted:
    """The outcome of setting a password: a code is still needed, or the person is signed in."""

    enrollment: Enrollment | None = None
    session: str | None = None


@dataclass(frozen=True)
class LoginResult:
    status: Literal["ok", "failed", "wait"]
    session: str | None = None
    wait_seconds: int = 0


class AccountService:
    def __init__(
        self,
        *,
        settings: Settings,
        db: Database,
        audit: AuditLog,
        people: PeopleStore,
        clock: Callable[[], float],
        passwords: Passwords | None = None,
    ) -> None:
        self._settings = settings
        self._db = db
        self._audit = audit
        self._people = people
        self._clock = clock
        self.passwords = passwords or Passwords()
        self.require_totp = settings.accounts_require_totp
        self._box = SecretBox(settings.secret_key)
        self.invitations = InvitationStore(
            db, audit=audit, clock=clock, ttl_seconds=settings.accounts_invite_ttl_hours * 3600
        )
        self.sessions = SessionStore(
            db,
            clock=clock,
            idle_seconds=settings.accounts_session_idle_hours * 3600,
            max_seconds=settings.accounts_session_max_days * 86400,
        )
        self.throttle = Throttle(db, clock=clock)
        self._last_housekeeping = 0.0
        people.on_remove(self.forget)

    # ---- invitations -----------------------------------------------------------------------

    def link_for(self, token: str) -> str:
        base = (self._settings.public_base_url or "").rstrip("/")
        return f"{base}/accept/{token}"

    def invite(self, *, actor: str, email: str, display_name: str, role: Role) -> str:
        """Put a new person on the list and issue their invitation. Returns the secret token."""
        with self._db.transaction():
            self._people.add(actor=actor, email=email, display_name=display_name, role=role)
            return self.invitations.issue(
                actor=actor, email=email, role=role, display_name=display_name
            )

    def reissue(self, *, actor: str, email: str) -> str:
        """Start the person over: the old password, code secret and sessions stop working."""
        key = email.strip().lower()
        user = self._people.lookup(key)
        if user is None:
            raise PeopleError("There is no such person.")
        with self._db.transaction():
            self._reset(actor, key)
            return self.invitations.issue(
                actor=actor, email=key, role=user.role, display_name=user.display_name
            )

    def _reset(self, actor: str, email: str) -> None:
        now = self._clock()
        had = self._db.execute("DELETE FROM credentials WHERE email = ?", (email,))
        ended = self.sessions.revoke_all(email)
        if had:
            self._audit.record(
                now=now, actor=actor, action="credentials.reset", detail=f"{email}: reset"
            )
        if ended:
            self._audit.record(
                now=now,
                actor=actor,
                action="session.revoke",
                detail=f"{email}: {ended} ended",
            )

    def forget(self, email: str) -> None:
        """Called when a person's role is removed: no account, no session, no open invitation."""
        key = email.strip().lower()
        with self._db.transaction():
            self._reset("system", key)
            self.invitations.forget(key)

    def open_invitation(self, token: str) -> Invitation | None:
        found = self.invitations.peek(token)
        if found is None or self._people.lookup(found.email) is None:
            return None
        return found

    # ---- accepting an invitation -----------------------------------------------------------

    def _require_invitation(self, token: str) -> Invitation:
        found = self.open_invitation(token)
        if found is None:
            raise InvitationInvalid
        return found

    def set_password(self, token: str, password: str, confirm: str) -> Accepted:
        invitation = self._require_invitation(token)
        if password != confirm:
            raise AcceptError("The two passwords are not the same.")
        try:
            check_policy(password, invitation.email)
        except PasswordPolicyError as exc:
            raise AcceptError(str(exc)) from None
        stored = self.passwords.hash(password)
        now = int(self._clock())
        secret = totp.new_secret() if self.require_totp else None
        sealed = self._box.seal(secret, context=invitation.email) if secret else None
        with self._db.transaction():
            self._db.execute(
                "INSERT INTO credentials (email, password_hash, totp_secret_enc, totp_confirmed, "
                "totp_last_step, created_at, updated_at) VALUES (?, ?, ?, ?, NULL, ?, ?) "
                "ON CONFLICT (email) DO UPDATE SET password_hash = excluded.password_hash, "
                "totp_secret_enc = excluded.totp_secret_enc, "
                "totp_confirmed = excluded.totp_confirmed, totp_last_step = NULL, "
                "updated_at = excluded.updated_at",
                (invitation.email, stored, sealed, 0 if secret else 1, now, now),
            )
            if secret is None:
                if self.invitations.consume(token) is None:
                    raise InvitationInvalid
                return Accepted(session=self._start_session(invitation.email, None, "enrolled"))
        assert secret is not None
        return Accepted(enrollment=self._enrollment(invitation.email, secret))

    def _enrollment(self, email: str, secret: str) -> Enrollment:
        return Enrollment(email, secret, totp.provisioning_uri(email, secret, issuer=ISSUER))

    def pending_enrollment(self, token: str) -> Enrollment | None:
        """The secret to show again while the person has not yet entered a code."""
        invitation = self.open_invitation(token)
        if invitation is None:
            return None
        row = self._db.one(
            "SELECT totp_secret_enc FROM credentials WHERE email = ? AND totp_confirmed = 0",
            (invitation.email,),
        )
        if row is None or not row["totp_secret_enc"]:
            return None
        secret = self._box.open(row["totp_secret_enc"], context=invitation.email)
        return None if secret is None else self._enrollment(invitation.email, secret)

    def confirm_code(self, token: str, code: str) -> str | None:
        """Finish enrollment. A session id when the code is right, None when it is not."""
        invitation = self._require_invitation(token)
        pending = self.pending_enrollment(token)
        if pending is None:
            raise InvitationInvalid
        step = totp.verify(pending.secret, code, now=self._clock(), last_step=None)
        if step is None:
            return None
        with self._db.transaction():
            if self.invitations.consume(token) is None:
                raise InvitationInvalid
            self._db.execute(
                "UPDATE credentials SET totp_confirmed = 1, totp_last_step = ?, updated_at = ? "
                "WHERE email = ?",
                (step, int(self._clock()), invitation.email),
            )
            return self._start_session(invitation.email, None, "enrolled")

    # ---- logging in ------------------------------------------------------------------------

    def _start_session(self, email: str, previous: str | None, how: str) -> str:
        if previous:
            self.sessions.revoke(previous)
        session = self.sessions.create(email)
        self._audit.record(
            now=self._clock(), actor=email, action="login.success", detail=f"signed in ({how})"
        )
        return session

    def login(
        self,
        *,
        email: str,
        password: str,
        code: str,
        address: str,
        previous_session: str | None,
    ) -> LoginResult:
        self._housekeeping()
        name = email.strip().lower()
        valid = len(name) <= MAX_EMAIL and bool(EMAIL_RE.fullmatch(name))
        tried = name[:MAX_EMAIL] if valid else NOT_AN_EMAIL
        # The delay comes first and covers unknown emails too, so it says nothing about them.
        wait = max(
            self.throttle.wait_for(ACCOUNT, name[:MAX_EMAIL]),
            self.throttle.wait_for(ADDRESS, address),
        )
        if wait:
            return LoginResult("wait", wait_seconds=wait)

        row = (
            self._db.one(
                "SELECT password_hash, totp_secret_enc, totp_confirmed, totp_last_step "
                "FROM credentials WHERE email = ?",
                (name,),
            )
            if valid
            else None
        )
        text = password[: MAX_LENGTH + 1]
        # Always one hash's worth of work, whether or not the account exists.
        known = row is not None and self.passwords.verify(row["password_hash"], text)
        if row is None:
            self.passwords.burn(text)
        step = self._second_factor(name, row, code) if known and row is not None else None
        if known and row is not None and (step is not None or not self.require_totp):
            self.throttle.record_success(ACCOUNT, name)
            return LoginResult("ok", self._start_session(name, previous_session, "password"))

        self._failed(tried, name, address)
        return LoginResult("failed")

    def _housekeeping(self) -> None:
        """Once an hour, as logins arrive, drop ended sessions and throttle rows gone quiet."""
        now = self._clock()
        if now - self._last_housekeeping < HOUSEKEEPING_EVERY_SECONDS:
            return
        self._last_housekeeping = now
        self.sessions.purge_expired()
        self.throttle.purge()

    def _second_factor(self, email: str, row: sqlite3.Row, code: str) -> int | None:
        """The accepted step, or None. Not asked for when the deployment has it switched off."""
        if not self.require_totp:
            return 0
        sealed = row["totp_secret_enc"]
        if not row["totp_confirmed"] or not isinstance(sealed, str):
            return None
        secret = self._box.open(sealed, context=email)
        if secret is None:
            return None
        step = totp.verify(secret, code, now=self._clock(), last_step=row["totp_last_step"])
        if step is None:
            return None
        # Take the step only if nobody else has since: two logins with one code cannot both win.
        taken = self._db.execute(
            "UPDATE credentials SET totp_last_step = ? WHERE email = ? "
            "AND (totp_last_step IS NULL OR totp_last_step < ?)",
            (step, email, step),
        )
        return step if taken == 1 else None

    def _failed(self, tried: str, name: str, address: str) -> None:
        now = self._clock()
        self._audit.record(
            now=now, actor=tried, action="login.failure", detail="password or code did not match"
        )
        began = self.throttle.record_failure(ACCOUNT, name[:MAX_EMAIL])
        self.throttle.record_failure(ADDRESS, address)
        if began:
            self._audit.record(
                now=now,
                actor=tried,
                action="login.blocked",
                detail="too many failures; further attempts are delayed",
            )

    def logout(self, session: str) -> None:
        email = self.sessions.lookup(session)
        if self.sessions.revoke(session) and email is not None:
            self._audit.record(now=self._clock(), actor=email, action="logout", detail="signed out")
