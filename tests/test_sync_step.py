"""One worker step: write queued comments, read, reconcile, tidy (design.md decision 9)."""

from pathlib import Path

import pytest

from org_vitrine.backend import errors as e
from org_vitrine.store.outbox import Status
from org_vitrine.store.sync_status import SyncStatusStore
from org_vitrine.sync.state import SyncState
from org_vitrine.sync.step import RETENTION_SECONDS, SyncStep
from org_vitrine.sync.worker import SyncWorker
from tests.test_comment_writer import Harness


@pytest.fixture
async def h(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    await harness.read()
    return harness


def step_for(h: Harness) -> SyncStep:
    return SyncStep(
        comments=h.cw,
        cycle=h.rig.cycle,
        outbox=h.outbox,
        snapshot=h.rig.store,
        clock=lambda: h.rig.now,
    )


async def test_a_step_writes_then_reads_and_confirms_in_one_pass(h: Harness) -> None:
    cid = h.submit("Task one")
    result = await step_for(h)()
    assert result.complete
    assert h.status(cid) is Status.CONFIRMED
    snap = h.rig.store.load()
    assert snap is not None
    item = next(p.item for p in snap.items if p.item.title == "Task one")
    assert [c.comment_id for c in item.comments] == [cid]


async def test_a_failed_write_does_not_stop_the_page_from_refreshing(h: Harness) -> None:
    cid = h.submit("Task one")
    before = h.rig.store.meta()
    h.rig.now += 60
    h.fake.fail_next("git_pull", "conflict")  # only the first pull (the writer's) fails
    with pytest.raises(e.ConflictError):
        await step_for(h)()
    after = h.rig.store.meta()
    assert before is not None and after is not None and after.synced_at > before.synced_at
    assert h.status(cid) is Status.QUEUED


async def test_the_worker_records_the_state_a_failed_write_leaves(h: Harness) -> None:
    h.submit("Task one")
    status = SyncStatusStore(h.rig.db)
    worker = SyncWorker(
        cycle=step_for(h), status=status, interval=60, clock=lambda: h.rig.now, rng=lambda: 0.5
    )
    h.fake.fail_next("git_pull", "conflict")
    assert await worker.run_once() is SyncState.CONFLICT
    assert status.get(now=h.rig.now).last_error_code == "conflict"
    h.rig.now += 1000
    assert await worker.run_once() is SyncState.OK  # the next step writes it


async def test_confirmed_rows_are_dropped_after_the_retention_period(h: Harness) -> None:
    cid = h.submit("Task one")
    step = step_for(h)
    await step()
    assert h.outbox.get(cid) is not None
    h.rig.now += RETENTION_SECONDS + 10
    await step()
    assert h.outbox.get(cid) is None
    assert h.ledger.authors([cid])  # the ledger is permanent
