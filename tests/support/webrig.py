"""A whole web app on a temporary database, with a fake identity provider."""

from __future__ import annotations

from pathlib import Path

import httpx
from argon2 import PasswordHasher as Argon2
from fastapi import FastAPI
from starlette.requests import Request

from org_vitrine.app import create_app
from org_vitrine.auth.accounts import AccountService
from org_vitrine.auth.accounts_provider import AccountsProvider
from org_vitrine.auth.csrf import CsrfProtector
from org_vitrine.auth.passwords import Passwords
from org_vitrine.auth.people import PeopleStore
from org_vitrine.comments.service import CommentService
from org_vitrine.projection.keys import Keyer
from org_vitrine.projection.visibility import VisibilityConfig
from org_vitrine.settings import Settings, load_settings
from org_vitrine.store.audit import AuditLog
from org_vitrine.store.db import Database
from org_vitrine.store.ledger import CommentLedger
from org_vitrine.store.outbox import Outbox
from org_vitrine.store.snapshot import SnapshotStore
from org_vitrine.store.sync_status import SyncStatusStore
from org_vitrine.web.context import AppContext
from tests.support.raws import CLOSED, KNOWN

OWNER = "owner@example.org"
SECRET = "k" * 40
IDENTITY_HEADER = "x-test-identity"
CHEAP_HASH = Argon2(time_cost=1, memory_cost=8, parallelism=1)


def env(**extra: str) -> dict[str, str]:
    base = {
        "OWNER_EMAIL": OWNER,
        "ACCESS_TEAM_DOMAIN": "team.cloudflareaccess.com",
        "ACCESS_AUD": "aud-tag-example",
        "BACKEND_URL": "http://org-backend.test:8080",
        "BACKEND_TOKEN_RO": "ro-token-" + "a" * 24,
        "BACKEND_TOKEN_RW": "rw-token-" + "b" * 24,
        "BACKEND_EXPECTED_KEYWORDS": "TODO,NEXT,WAIT,|,DONE,CANCELLED",
        "BACKEND_EXPECTED_TIMEZONE": "Etc/UTC",
        "SECRET_KEY": SECRET,
    }
    base.update(extra)
    return base


class FakeProvider:
    """Reads the person from a test-only header. Stands in for either real provider."""

    def __init__(self, name: str = "fake", login_path: str | None = None) -> None:
        self.name = name
        self.login_path = login_path

    async def identify(self, request: Request) -> str | None:
        value = request.headers.get(IDENTITY_HEADER)
        return value.strip().lower() if value else None


class Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class WebRig:
    def __init__(
        self,
        tmp_path: Path,
        *,
        provider: object | None = None,
        accounts: bool = False,
        **settings: str,
    ) -> None:
        if accounts:
            settings = {
                "AUTH_PROVIDER": "accounts",
                "PUBLIC_BASE_URL": "https://testserver",
            } | settings
        self.settings: Settings = load_settings(env(**settings))
        self.clock = Clock()
        self.db = Database(tmp_path / "v.db")
        self.audit = AuditLog(self.db)
        self.people = PeopleStore(
            self.db, owner_email=self.settings.owner_email, audit=self.audit, clock=self.clock
        )
        self.accounts: AccountService | None = None
        if accounts:
            self.accounts = AccountService(
                settings=self.settings,
                db=self.db,
                audit=self.audit,
                people=self.people,
                clock=self.clock,
                passwords=Passwords(CHEAP_HASH),
            )
            provider = AccountsProvider(self.accounts.sessions)
        self.provider = provider or FakeProvider()
        self.csrf = CsrfProtector(self.settings.secret_key)
        self.snapshot = SnapshotStore(self.db)
        self.sync_status = SyncStatusStore(self.db)
        self.ledger = CommentLedger(self.db)
        self.outbox = Outbox(self.db)
        self.comments = CommentService(
            settings=self.settings,
            db=self.db,
            snapshot=self.snapshot,
            outbox=self.outbox,
            ledger=self.ledger,
            clock=self.clock,
        )
        self.ctx = AppContext(
            settings=self.settings,
            db=self.db,
            provider=self.provider,  # type: ignore[arg-type]
            people=self.people,
            audit=self.audit,
            csrf=self.csrf,
            snapshot=self.snapshot,
            sync_status=self.sync_status,
            ledger=self.ledger,
            outbox=self.outbox,
            comments=self.comments,
            keyer=Keyer(self.settings.secret_key),
            visibility=VisibilityConfig("advisor", "noadvisor", (), CLOSED, KNOWN),
            clock=self.clock,
            accounts=self.accounts,
        )
        self.app: FastAPI = create_app(self.ctx)

    def client(self, email: str | None = None, **kw: object) -> httpx.AsyncClient:
        headers: dict[str, str] = {}
        if email and self.accounts is not None:
            # signed in the way the provider knows: a live session for this address
            headers["Cookie"] = f"__Host-session={self.accounts.sessions.create(email)}"
        elif email:
            headers[IDENTITY_HEADER] = email
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
        return httpx.AsyncClient(
            transport=transport,
            base_url="https://testserver",
            headers=headers,
            **kw,  # type: ignore[arg-type]
        )

    def token_for(self, email: str) -> str:
        return self.csrf.token(email)
