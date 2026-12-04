"""Builds the running service from its settings (design.md decisions 1, 6, 9 and 11).

``build_runtime`` creates the database, the identity provider, the backend clients (one shared
rate budget for both tokens), the sync step and its worker, the application context and the
web application. The worker runs for as long as the application's lifespan does.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx
from fastapi import FastAPI

from org_vitrine.app import create_app
from org_vitrine.auth.accounts import AccountService
from org_vitrine.auth.csrf import CsrfProtector
from org_vitrine.auth.factory import build_provider
from org_vitrine.auth.people import PeopleStore
from org_vitrine.comments.service import CommentService
from org_vitrine.projection.keys import Keyer
from org_vitrine.projection.visibility import VisibilityConfig
from org_vitrine.settings import Settings
from org_vitrine.store.audit import AuditLog
from org_vitrine.store.db import Database
from org_vitrine.store.ledger import CommentLedger
from org_vitrine.store.outbox import Outbox
from org_vitrine.store.snapshot import SnapshotStore
from org_vitrine.store.sync_status import SyncStatusStore
from org_vitrine.sync.assemble import build_sync
from org_vitrine.sync.worker import SyncWorker
from org_vitrine.web.context import AppContext

log = logging.getLogger(__name__)

DB_NAME = "org-vitrine.db"
SHUTDOWN_GRACE_SECONDS = 5.0


@dataclass
class Runtime:
    ctx: AppContext
    app: FastAPI
    worker: SyncWorker
    _closers: list[Callable[[], Awaitable[None]]] = field(default_factory=list)

    async def close_clients(self) -> None:
        """Closes the network clients. Safe to call twice."""
        closers, self._closers = self._closers, []
        for close in reversed(closers):
            with contextlib.suppress(Exception):
                await close()

    async def aclose(self) -> None:
        await self.close_clients()
        self.ctx.db.close()


def build_runtime(
    settings: Settings,
    *,
    backend_transport: httpx.AsyncBaseTransport | None = None,
    nudge_seconds: float = 1.0,
    clock: Callable[[], float] = time.time,
) -> Runtime:
    db = Database(settings.data_dir / DB_NAME)
    audit = AuditLog(db)
    people = PeopleStore(db, owner_email=settings.owner_email, audit=audit, clock=clock)
    access_http = httpx.AsyncClient(timeout=10.0, follow_redirects=False)
    accounts = (
        AccountService(settings=settings, db=db, audit=audit, people=people, clock=clock)
        if settings.auth_provider == "accounts"
        else None
    )
    provider = build_provider(settings, http=access_http, accounts=accounts)

    keyer = Keyer(settings.secret_key)
    cfg = VisibilityConfig.from_settings(settings)
    snapshot = SnapshotStore(db)
    sync_status = SyncStatusStore(db)
    outbox = Outbox(db)
    ledger = CommentLedger(db)

    ctx = AppContext(
        settings=settings,
        db=db,
        provider=provider,
        people=people,
        audit=audit,
        csrf=CsrfProtector(settings.secret_key),
        snapshot=snapshot,
        sync_status=sync_status,
        ledger=ledger,
        outbox=outbox,
        comments=CommentService(
            settings=settings,
            db=db,
            snapshot=snapshot,
            outbox=outbox,
            ledger=ledger,
            clock=clock,
        ),
        keyer=keyer,
        visibility=cfg,
        clock=clock,
        nudge_seconds=nudge_seconds,
        accounts=accounts,
    )

    parts = build_sync(
        settings,
        snapshot=snapshot,
        outbox=outbox,
        keyer=keyer,
        cfg=cfg,
        on_report=lambda report: setattr(ctx.backend_info, "report", report),
        transport=backend_transport,
        clock=clock,
    )
    worker = SyncWorker(
        cycle=parts.step, status=sync_status, interval=settings.sync_interval_seconds, clock=clock
    )
    ctx.wake_sync = worker.wake

    runtime = Runtime(ctx=ctx, app=FastAPI(), worker=worker)
    runtime._closers = [access_http.aclose, parts.close]

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        outbox.recover(now=clock())  # comments that were being written when the last run ended
        # A start is a request for a cycle: the stored schedule belongs to the last run, and the
        # startup check has to run before anything the last run read is trusted again.
        sync_status.request_start(now=clock())
        task = asyncio.create_task(worker.run_forever(), name="sync-worker")
        try:
            yield
        finally:
            worker.stop()
            try:
                await asyncio.wait_for(task, SHUTDOWN_GRACE_SECONDS)
            except (TimeoutError, asyncio.CancelledError):
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            await runtime.close_clients()  # the database stays open for the caller to close

    runtime.app = create_app(ctx, lifespan=lifespan)
    return runtime
