"""Builds the backend clients and the sync step from the settings.

This is the one place outside ``backend`` that creates the write client, so the write token is
read here and nowhere in the web or auth code (``tests/test_write_boundary.py``). Both tokens
share one rate budget (design.md decision 6).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx

from org_vitrine.backend.budget import BudgetedClient, RateBudget
from org_vitrine.backend.client import McpClient
from org_vitrine.backend.contract import ContractReport, Expectations
from org_vitrine.backend.reader import BackendReader
from org_vitrine.backend.writer import BackendWriter
from org_vitrine.projection.keys import Keyer
from org_vitrine.projection.visibility import VisibilityConfig
from org_vitrine.settings import Settings
from org_vitrine.store.outbox import Outbox
from org_vitrine.store.snapshot import SnapshotStore
from org_vitrine.sync.comment_writer import CommentWriter
from org_vitrine.sync.gate import ContractGate
from org_vitrine.sync.read_cycle import CycleResult, ReadCycle
from org_vitrine.sync.step import SyncStep

RESERVED_CALLS_PER_CYCLE = 10  # of the call budget, kept for writes and listings


@dataclass
class SyncParts:
    step: Callable[[], Awaitable[CycleResult]]
    close: Callable[[], Awaitable[None]]


def build_sync(
    settings: Settings,
    *,
    snapshot: SnapshotStore,
    outbox: Outbox,
    keyer: Keyer,
    cfg: VisibilityConfig,
    on_report: Callable[[ContractReport], None],
    transport: httpx.AsyncBaseTransport | None,
    clock: Callable[[], float],
) -> SyncParts:
    budget = RateBudget(settings.backend_rate_limit_per_minute, settings.backend_budget_fraction)
    ro = McpClient(settings.backend_url, settings.backend_token_ro, transport=transport)
    rw = McpClient(settings.backend_url, settings.backend_token_rw, transport=transport)
    reader = BackendReader(BudgetedClient(ro, budget))
    writer = BackendWriter(BudgetedClient(rw, budget))

    cycle = ReadCycle(
        reader=reader,
        writer=writer,
        store=snapshot,
        keyer=keyer,
        cfg=cfg,
        task_file=settings.backend_task_file,
        archive_files=settings.backend_archive_files,
        detail_reads_per_cycle=max(1, budget.budget - RESERVED_CALLS_PER_CYCLE),
        clock=clock,
    )
    comments = CommentWriter(reader=reader, writer=writer, outbox=outbox, cfg=cfg, clock=clock)
    step = SyncStep(comments=comments, cycle=cycle, outbox=outbox, snapshot=snapshot, clock=clock)
    gate = ContractGate(
        step=step,
        reader=reader,
        expect=Expectations(
            shared_tag=settings.advisor_tag,
            hide_tag=settings.advisor_hide_tag,
            keywords=settings.backend_expected_keywords,
            timezone=settings.backend_expected_timezone,
            task_file=settings.backend_task_file,
            archive_files=settings.backend_archive_files,
        ),
        on_report=on_report,
    )

    async def close() -> None:
        await ro.aclose()
        await rw.aclose()

    return SyncParts(step=gate, close=close)
