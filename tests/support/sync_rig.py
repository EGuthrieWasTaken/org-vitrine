"""A read cycle wired to the in-process fake backend and a temporary database."""

from pathlib import Path

import httpx

from org_vitrine.backend.budget import BudgetedClient, RateBudget
from org_vitrine.backend.client import McpClient
from org_vitrine.backend.reader import BackendReader
from org_vitrine.backend.writer import BackendWriter
from org_vitrine.projection.keys import Keyer
from org_vitrine.projection.visibility import VisibilityConfig
from org_vitrine.store.db import Database
from org_vitrine.store.snapshot import SnapshotStore
from org_vitrine.sync.read_cycle import ReadCycle
from tests.support.fake_backend import FakeBackend
from tests.support.fixtures import ARCHIVE_FILE, TASK_FILE
from tests.support.raws import CLOSED, KNOWN

CFG = VisibilityConfig("advisor", "noadvisor", ("research",), CLOSED, KNOWN)
SECRET = "k" * 40


class Rig:
    def __init__(
        self, fake: FakeBackend, tmp_path: Path, *, reads: int = 250, db: Database | None = None
    ) -> None:
        self.fake = fake
        self.sleeps: list[float] = []
        self.now = 1000.0

        async def sleep(seconds: float) -> None:
            self.sleeps.append(seconds)
            self.now += seconds

        self.budget = RateBudget(600, 0.5, clock=lambda: self.now, sleep=sleep)
        transport = httpx.ASGITransport(app=fake.app)

        def client(token: str) -> BudgetedClient:
            return BudgetedClient(
                McpClient("http://org-backend.test:8080", token, transport=transport), self.budget
            )

        self.db = db or Database(tmp_path / "v.db")
        self.store = SnapshotStore(self.db)
        self.reader = BackendReader(client(fake.ro_token))
        self.writer = BackendWriter(client(fake.rw_token))
        self.cycle = ReadCycle(
            reader=self.reader,
            writer=self.writer,
            store=self.store,
            keyer=Keyer(SECRET),
            cfg=CFG,
            task_file=TASK_FILE,
            archive_files=(ARCHIVE_FILE,),
            detail_reads_per_cycle=reads,
            clock=lambda: self.now,
        )

    def titles(self) -> list[str]:
        snap = self.store.load()
        assert snap is not None
        return [p.item.title for p in snap.items]

    def reads(self) -> list[dict[str, object]]:
        return self.fake.tool_calls("org_get_item")
