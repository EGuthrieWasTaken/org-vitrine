"""The worker that runs cycles and records what happened (task 5.3)."""

import asyncio
from pathlib import Path

import pytest

from org_vitrine.backend import errors as e
from org_vitrine.store.sync_status import SyncStatusStore
from org_vitrine.sync.read_cycle import CycleResult
from org_vitrine.sync.state import SyncState, classify
from org_vitrine.sync.worker import SyncWorker
from tests.support.fixtures import TASK_FILE, make_backend
from tests.support.sync_rig import Rig


def make_worker(rig: Rig, **kwargs: object) -> tuple[SyncWorker, SyncStatusStore]:
    status = SyncStatusStore(rig.db)
    worker = SyncWorker(
        cycle=rig.cycle.run, status=status, interval=60, clock=lambda: rig.now, rng=lambda: 0.5,
        **kwargs,  # type: ignore[arg-type]
    )  # fmt: skip
    return worker, status


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(make_backend(), tmp_path)


async def test_a_good_cycle_leaves_the_service_ok(rig: Rig) -> None:
    worker, status = make_worker(rig)
    assert await worker.run_once() is SyncState.OK
    s = status.get(now=rig.now)
    assert (s.state, s.failures, s.last_success_at, s.next_attempt_at) == (
        SyncState.OK,
        0,
        1000,
        1060,
    )
    assert rig.store.meta() is not None


async def test_a_partial_cold_start_says_loading(tmp_path: Path) -> None:
    rig = Rig(make_backend(), tmp_path, reads=2)
    worker, status = make_worker(rig)
    assert await worker.run_once() is SyncState.LOADING
    rig.now += 60
    await worker.run_once()
    rig.now += 60
    await worker.run_once()
    assert status.get(now=rig.now).state in (SyncState.LOADING, SyncState.OK)
    for _ in range(12):
        rig.now += 60
        await worker.run_once()
    assert status.get(now=rig.now).state is SyncState.OK


async def failing(rig: Rig, tool: str, code: str) -> tuple[SyncState, SyncStatusStore]:
    worker, status = make_worker(rig)
    await worker.run_once()
    before = rig.store.load()
    rig.now += 60
    rig.fake.fail_next(tool, code)
    state = await worker.run_once()
    assert rig.store.load() == before  # never loses the snapshot
    return state, status


async def test_a_real_conflict_is_reported_and_the_snapshot_survives(rig: Rig) -> None:
    state, status = await failing(rig, "git_pull", "conflict")
    s = status.get(now=rig.now)
    assert state is SyncState.CONFLICT and s.last_error_code == "conflict"
    assert s.last_success_at == 1000  # the last good sync is still the one before


async def test_an_outside_scope_change_is_reported(rig: Rig) -> None:
    state, _ = await failing(rig, "git_pull", "outside_scope")
    assert state is SyncState.BEHIND_OUTSIDE_SCOPE


async def test_a_backend_outage_is_degraded_with_backoff(rig: Rig) -> None:
    state, status = await failing(rig, "org_list_items", "http_503")
    s = status.get(now=rig.now)
    assert state is SyncState.DEGRADED and s.failures == 1
    assert s.next_attempt_at == rig.now + 60
    rig.fake.fail_next("org_list_items", "http_503")
    rig.now += 60
    worker, _ = make_worker(rig)
    await worker.run_once()
    assert status.get(now=rig.now).next_attempt_at == rig.now + 120


async def test_a_revoked_token_is_auth_failed_and_recovers_when_fixed(rig: Rig) -> None:
    worker, status = make_worker(rig)
    await worker.run_once()
    good = rig.fake.rw_token
    rig.fake.rw_token = "revoked-" + "x" * 24
    rig.now += 60
    assert await worker.run_once() is SyncState.AUTH_FAILED
    rig.fake.rw_token = good
    rig.now += 600
    assert await worker.run_once() is SyncState.OK
    assert status.get(now=rig.now).failures == 0


async def test_a_wrong_host_stops_automatic_retries_but_sync_now_tries_again(rig: Rig) -> None:
    rig.fake.public_hostname = "somewhere-else.example"
    worker, status = make_worker(rig)
    assert await worker.run_once() is SyncState.MISCONFIGURED
    assert not status.due(now=rig.now + 100_000)
    rig.fake.public_hostname = None
    assert status.request_sync(now=rig.now + 100_000)
    rig.now += 100_000
    assert status.due(now=rig.now)
    assert await worker.run_once() is SyncState.OK


async def test_the_recorded_code_never_carries_backend_text(rig: Rig) -> None:
    worker, status = make_worker(rig)
    rig.fake.fail_next("org_list_items", "Private Title With Spaces!")
    await worker.run_once()
    assert status.get(now=rig.now).last_error_code == "unknown"


async def test_an_unexpected_exception_does_not_kill_the_worker(tmp_path: Path) -> None:
    rig = Rig(make_backend(), tmp_path)

    async def boom() -> CycleResult:
        raise RuntimeError("Private Planning title")

    status = SyncStatusStore(rig.db)
    worker = SyncWorker(cycle=boom, status=status, interval=60, clock=lambda: rig.now)
    assert await worker.run_once() is SyncState.DEGRADED
    assert status.get(now=rig.now).last_error_code == "internal"


async def test_failures_are_logged_without_backend_text(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    worker, _ = make_worker(rig)
    rig.fake.fail_next("org_list_items", "http_503")
    with caplog.at_level("DEBUG"):
        await worker.run_once()
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "sync_failed" in text and "state=degraded" in text and "code=http_503" in text
    assert "Traceback" not in caplog.text


async def test_the_loop_runs_a_cycle_then_waits_until_asked(rig: Rig) -> None:
    ran = asyncio.Queue[int]()
    count = 0

    async def cycle() -> CycleResult:
        nonlocal count
        count += 1
        ran.put_nowait(count)
        return CycleResult(int(rig.now), None, True, 0, None, 0)

    status = SyncStatusStore(rig.db)
    worker = SyncWorker(cycle=cycle, status=status, interval=3600, clock=lambda: rig.now)
    task = asyncio.create_task(worker.run_forever())
    assert await asyncio.wait_for(ran.get(), 2) == 1
    await asyncio.sleep(0.05)
    assert count == 1  # not due for an hour
    assert status.request_sync(now=rig.now + 100)
    rig.now += 100
    worker.wake()
    assert await asyncio.wait_for(ran.get(), 2) == 2
    worker.stop()
    await asyncio.wait_for(task, 2)


async def test_stop_ends_a_waiting_loop(rig: Rig) -> None:
    async def cycle() -> CycleResult:
        return CycleResult(int(rig.now), None, True, 0, None, 0)

    worker = SyncWorker(
        cycle=cycle, status=SyncStatusStore(rig.db), interval=3600, clock=lambda: rig.now
    )
    task = asyncio.create_task(worker.run_forever())
    await asyncio.sleep(0.05)
    worker.stop()
    await asyncio.wait_for(task, 2)


def test_classification_of_a_fake_tool_code_matches_the_error_table() -> None:
    assert classify(e.from_code("conflict")).state is SyncState.CONFLICT
    assert TASK_FILE  # keeps the import used for fixtures
