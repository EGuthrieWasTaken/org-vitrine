"""The app-managed accounts provider on a temporary database, for service and web tests."""

from __future__ import annotations

import base64
from pathlib import Path

from argon2 import PasswordHasher as Argon2

from org_vitrine.auth.accounts import AccountService
from org_vitrine.auth.passwords import Passwords
from org_vitrine.auth.people import PeopleStore
from org_vitrine.auth.totp import code_for, step_of
from org_vitrine.settings import Settings, load_settings
from org_vitrine.store.audit import AuditLog
from org_vitrine.store.db import Database
from tests.support.webrig import OWNER, Clock, env

PUBLIC = "https://vitrine.example.org"
CHEAP = Argon2(time_cost=1, memory_cost=8, parallelism=1)
GOOD_PASSWORD = "purple otters bake bread"
OTHER_PASSWORD = "seven green bicycles"


def accounts_env(**extra: str) -> dict[str, str]:
    base = env(AUTH_PROVIDER="accounts", PUBLIC_BASE_URL=PUBLIC)
    del base["ACCESS_TEAM_DOMAIN"]
    del base["ACCESS_AUD"]
    base.update(extra)
    return base


def code_now(secret: str, clock: Clock, offset: int = 0) -> str:
    """The code an authenticator would show for this secret at the clock's time."""
    raw = base64.b32decode(secret + "=" * (-len(secret) % 8))
    return code_for(raw, step_of(clock.now) + offset)


class Harness:
    def __init__(self, tmp_path: Path, **settings: str) -> None:
        self.settings: Settings = load_settings(accounts_env(**settings))
        self.clock = Clock(2_000_000.0)
        self.db = Database(tmp_path / "acc.db")
        self.audit = AuditLog(self.db)
        self.people = PeopleStore(
            self.db, owner_email=self.settings.owner_email, audit=self.audit, clock=self.clock
        )
        self.service = AccountService(
            settings=self.settings,
            db=self.db,
            audit=self.audit,
            people=self.people,
            clock=self.clock,
            passwords=Passwords(CHEAP),
        )

    def invite(self, email: str = "advisor@example.org", name: str = "Ada Advisor") -> str:
        from org_vitrine.auth.permissions import Role

        return self.service.invite(actor=OWNER, email=email, display_name=name, role=Role.COMMENTER)

    def enrolled(
        self,
        email: str = "advisor@example.org",
        password: str = GOOD_PASSWORD,
        name: str = "Ada Advisor",
    ) -> str | None:
        """Invite, set a password and (if needed) confirm a code. Returns the TOTP secret."""
        token = self.invite(email, name)
        accepted = self.service.set_password(token, password, password)
        if accepted.enrollment is None:
            return None
        secret = accepted.enrollment.secret
        assert self.service.confirm_code(token, code_now(secret, self.clock)) is not None
        self.clock.now += 31  # the enrollment code is spent; the next login needs a later one
        return secret
