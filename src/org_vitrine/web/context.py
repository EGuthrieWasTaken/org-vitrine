"""Everything a request handler may use, built once at startup."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from org_vitrine.auth.accounts import AccountService
from org_vitrine.auth.csrf import CsrfProtector
from org_vitrine.auth.identity import IdentityProvider
from org_vitrine.auth.people import PeopleStore
from org_vitrine.backend.contract import ContractReport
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


@dataclass
class BackendInfo:
    """What the startup contract check found. Filled in by the sync worker, shown to the owner."""

    report: ContractReport | None = None


@dataclass
class AppContext:
    settings: Settings
    db: Database
    provider: IdentityProvider
    people: PeopleStore
    audit: AuditLog
    csrf: CsrfProtector
    snapshot: SnapshotStore
    sync_status: SyncStatusStore
    ledger: CommentLedger
    outbox: Outbox
    comments: CommentService
    keyer: Keyer
    visibility: VisibilityConfig
    clock: Callable[[], float] = field(default=time.time)
    backend_info: BackendInfo = field(default_factory=BackendInfo)
    #: Seconds to wait before writing a newly accepted comment (the worker also polls).
    nudge_seconds: float = 1.0
    #: Wakes the sync worker; a no-op until the runtime installs the real one.
    wake_sync: Callable[[], None] = field(default=lambda: None)
    #: The app-managed accounts service; None under the Access provider.
    accounts: AccountService | None = None
