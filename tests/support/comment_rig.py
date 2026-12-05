"""A service, a read cycle and a comment writer wired to the in-process fake backend.

Shared by the writer tests and the abuse tests. Like the fake, it encodes the *assumed* backend
contract (see implementation-notes.md).
"""

from __future__ import annotations

from pathlib import Path

from org_vitrine.auth.permissions import Role, User
from org_vitrine.comments.service import CommentService
from org_vitrine.projection.visibility import VisibilityConfig
from org_vitrine.store.ledger import CommentLedger
from org_vitrine.store.outbox import Outbox, Status
from org_vitrine.sync.comment_writer import CommentWriter
from tests.support.fake_backend import FakeBackend
from tests.support.fixtures import TASK_FILE
from tests.support.raws import CLOSED, KNOWN
from tests.support.sync_rig import Rig
from tests.support.webrig import env

ORG = """#+TITLE: Writer fixture
#+TODO: TODO NEXT WAIT | DONE CANCELLED
* Project A :advisor:
:PROPERTIES:
:CREATED: [2026-01-05 Mon]
:END:
** TODO Task one
:PROPERTIES:
:CREATED: [2026-02-01 Sun]
:END:
** TODO Task two
:PROPERTIES:
:CREATED: [2026-02-02 Mon]
:END:
* Project B :advisor:
:PROPERTIES:
:CREATED: [2026-01-06 Tue]
:END:
* Private heading
"""
CAM = User("cam@example.org", "Cam Commenter", Role.COMMENTER)
CFG = VisibilityConfig("advisor", "noadvisor", (), CLOSED, KNOWN)


class Harness:
    def __init__(self, tmp_path: Path, org: str = ORG) -> None:
        from org_vitrine.settings import load_settings

        self.fake = FakeBackend({TASK_FILE: org})
        self.rig = Rig(self.fake, tmp_path)
        self.outbox = Outbox(self.rig.db)
        self.ledger = CommentLedger(self.rig.db)
        self.service = CommentService(
            settings=load_settings(env()),
            db=self.rig.db,
            snapshot=self.rig.store,
            outbox=self.outbox,
            ledger=self.ledger,
            clock=lambda: self.rig.now,
        )
        self.cw = self.new_writer()

    def new_writer(self, **kw: object) -> CommentWriter:
        return CommentWriter(
            reader=kw.get("reader", self.rig.reader),  # type: ignore[arg-type]
            writer=kw.get("writer", self.rig.writer),  # type: ignore[arg-type]
            outbox=kw.get("outbox", Outbox(self.rig.db)),  # type: ignore[arg-type]
            cfg=CFG,
            clock=lambda: self.rig.now,
        )

    async def read(self) -> None:
        await self.rig.cycle.run()

    def key(self, title: str) -> str:
        snap = self.rig.store.load()
        assert snap is not None
        return next(p.item.key for p in snap.items if p.item.title == title)

    def submit(self, title: str, text: str = "Please share the draft") -> str:
        return self.service.submit(CAM, self.key(title), text)

    @property
    def remote(self) -> str:
        return self.fake.remote[TASK_FILE]

    def status(self, comment_id: str) -> Status:
        job = Outbox(self.rig.db).get(comment_id)
        assert job is not None
        return job.status

    def code(self, comment_id: str) -> str | None:
        job = Outbox(self.rig.db).get(comment_id)
        assert job is not None
        return job.last_error_code

    async def settle(self) -> None:
        """One more pass as the worker makes it: write what is queued, read, reconcile."""
        await self.cw.drain()
        await self.read()
        self.cw.reconcile(self.rig.store.load())
