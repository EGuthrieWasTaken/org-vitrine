"""Sync states, backoff, freshness and "sync now" (task 5.3)."""

from pathlib import Path

import pytest

from org_vitrine.backend import errors as e
from org_vitrine.store.db import Database
from org_vitrine.store.snapshot import SnapshotMeta
from org_vitrine.store.sync_status import SyncStatusStore
from org_vitrine.sync.freshness import freshness
from org_vitrine.sync.state import SyncState, classify, delay_for

CASES: list[tuple[BaseException, SyncState, str]] = [
    (e.ConflictError("conflict"), SyncState.CONFLICT, "conflict"),
    (e.OutsideScopeError("outside_scope"), SyncState.BEHIND_OUTSIDE_SCOPE, "outside_scope"),
    (e.OutsideScopeCommitsError("outside_scope_commits"), SyncState.UNEXPECTED_CHANGES,
     "outside_scope_commits"),
    (e.DirtyWorktreeError("dirty_worktree"), SyncState.UNEXPECTED_CHANGES, "dirty_worktree"),
    (e.AuthFailedError("auth_failed"), SyncState.AUTH_FAILED, "auth_failed"),
    (e.HostRejectedError("host_rejected"), SyncState.MISCONFIGURED, "host_rejected"),
    (e.NotFoundError("not_found"), SyncState.MISCONFIGURED, "not_found"),
    (e.GitBusyError("git_busy"), SyncState.DEGRADED, "git_busy"),
    (e.TransientError("network"), SyncState.DEGRADED, "network"),
    (e.BackendTimeoutError("timeout"), SyncState.DEGRADED, "timeout"),
    (e.RateLimitedError(3.0), SyncState.DEGRADED, "rate_limited"),
    (e.ProtocolError("bad_list"), SyncState.DEGRADED, "bad_list"),
    (e.ToolError("something_new"), SyncState.DEGRADED, "something_new"),
    (RuntimeError("secret title in here"), SyncState.DEGRADED, "internal"),
]  # fmt: skip


@pytest.mark.parametrize(("exc", "state", "code"), CASES, ids=[type(c[0]).__name__ for c in CASES])
def test_each_failure_maps_to_one_state_and_a_fixed_code(
    exc: BaseException, state: SyncState, code: str
) -> None:
    result = classify(exc)
    assert result.state is state
    assert result.code == code


def test_an_unexpected_exception_never_leaks_its_text_into_the_code() -> None:
    assert "secret" not in classify(RuntimeError("secret title in here")).code


def test_the_state_values_are_the_documented_ones() -> None:
    assert {s.value for s in SyncState} == {
        "ok", "degraded", "conflict", "behind_outside_scope", "unexpected_changes",
        "auth_failed", "misconfigured", "loading",
    }  # fmt: skip


def mid(_: object = None) -> float:
    return 0.5


def test_backoff_doubles_with_each_failure_and_is_capped() -> None:
    delays = [delay_for(SyncState.DEGRADED, n, 60, rng=mid) for n in range(1, 8)]
    assert delays[:4] == [60, 120, 240, 480]
    assert delays[-1] == 900
    assert max(d for d in delays if d is not None) == 900


def test_backoff_is_jittered_within_twenty_percent() -> None:
    low = delay_for(SyncState.DEGRADED, 2, 60, rng=lambda: 0.0)
    high = delay_for(SyncState.DEGRADED, 2, 60, rng=lambda: 1.0)
    assert low == pytest.approx(96) and high == pytest.approx(144)


def test_a_retry_after_from_the_backend_is_a_floor() -> None:
    assert delay_for(SyncState.DEGRADED, 1, 60, retry_after=300, rng=mid) == 300


def test_states_that_need_a_person_poll_slowly_and_misconfiguration_stops() -> None:
    assert delay_for(SyncState.CONFLICT, 1, 60, rng=mid) == 60
    assert delay_for(SyncState.CONFLICT, 9, 60, rng=mid) == 300
    assert delay_for(SyncState.AUTH_FAILED, 9, 60, rng=mid) == 600
    assert delay_for(SyncState.MISCONFIGURED, 1, 60, rng=mid) is None


@pytest.fixture
def status(tmp_path: Path) -> SyncStatusStore:
    return SyncStatusStore(Database(tmp_path / "v.db"))


def test_a_new_store_starts_in_loading(status: SyncStatusStore) -> None:
    s = status.get(now=100)
    assert s.state is SyncState.LOADING
    assert s.last_success_at is None and s.failures == 0


def test_a_success_resets_failures_and_schedules_the_next_cycle(status: SyncStatusStore) -> None:
    status.record_failure(now=100, state=SyncState.DEGRADED, code="network", next_attempt_at=160)
    status.record_success(now=200, complete=True, next_attempt_at=260)
    s = status.get(now=200)
    assert s.state is SyncState.OK
    assert (s.failures, s.last_error_code, s.last_success_at, s.next_attempt_at) == (
        0,
        None,
        200,
        260,
    )


def test_an_incomplete_success_is_loading(status: SyncStatusStore) -> None:
    status.record_success(now=100, complete=False, next_attempt_at=160)
    s = status.get(now=100)
    assert s.state is SyncState.LOADING and s.last_success_at == 100


def test_a_failure_keeps_the_last_success_time(status: SyncStatusStore) -> None:
    status.record_success(now=100, complete=True, next_attempt_at=160)
    status.record_failure(now=170, state=SyncState.CONFLICT, code="conflict", next_attempt_at=230)
    s = status.get(now=170)
    assert (s.state, s.last_success_at, s.failures) == (SyncState.CONFLICT, 100, 1)
    status.record_failure(now=230, state=SyncState.CONFLICT, code="conflict", next_attempt_at=290)
    assert status.get(now=230).failures == 2


def test_since_changes_only_when_the_state_changes(status: SyncStatusStore) -> None:
    status.record_failure(now=100, state=SyncState.DEGRADED, code="network", next_attempt_at=160)
    status.record_failure(now=160, state=SyncState.DEGRADED, code="timeout", next_attempt_at=280)
    assert status.get(now=160).since == 100
    status.record_failure(now=280, state=SyncState.CONFLICT, code="conflict", next_attempt_at=340)
    assert status.get(now=280).since == 280


def test_state_survives_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "v.db"
    first = SyncStatusStore(Database(path))
    first.record_failure(
        now=100, state=SyncState.AUTH_FAILED, code="auth_failed", next_attempt_at=700
    )
    second = SyncStatusStore(Database(path))
    assert second.get(now=100).state is SyncState.AUTH_FAILED


def test_a_cycle_is_due_when_its_time_comes_or_when_asked_for(status: SyncStatusStore) -> None:
    assert status.due(now=0)  # never ran
    status.record_success(now=100, complete=True, next_attempt_at=160)
    assert not status.due(now=159)
    assert status.due(now=160)


def test_a_start_makes_the_next_cycle_due_whatever_state_the_last_run_left(
    status: SyncStatusStore,
) -> None:
    for state, next_at in ((SyncState.OK, 160), (SyncState.AUTH_FAILED, 700), (None, None)):
        if state is None:
            status.record_failure(
                now=100,
                state=SyncState.MISCONFIGURED,
                code="contract_mismatch",
                next_attempt_at=None,
            )
        elif state is SyncState.OK:
            status.record_success(now=100, complete=True, next_attempt_at=next_at or 0)
        else:
            status.record_failure(now=100, state=state, code="auth_failed", next_attempt_at=next_at)
        before = status.get(now=101)
        assert not status.due(now=101)
        status.request_start(now=101)
        assert status.due(now=101)
        after = status.get(now=101)
        assert (after.state, after.since, after.failures, after.last_error_code) == (
            before.state,
            before.since,
            before.failures,
            before.last_error_code,
        )


def test_a_start_does_not_use_up_the_sync_now_allowance(status: SyncStatusStore) -> None:
    status.record_success(now=100, complete=True, next_attempt_at=160)
    status.request_start(now=101)
    assert status.request_sync(now=101)  # a person's request right after a start is not refused


def test_a_start_on_a_new_database_changes_nothing(status: SyncStatusStore) -> None:
    status.request_start(now=5)
    assert status.due(now=5) and status.get(now=5).state is SyncState.LOADING


def test_misconfigured_is_not_retried_on_its_own_but_sync_now_retries(
    status: SyncStatusStore,
) -> None:
    status.record_failure(
        now=100, state=SyncState.MISCONFIGURED, code="host_rejected", next_attempt_at=None
    )
    assert not status.due(now=10_000)
    assert status.request_sync(now=10_000)
    assert status.due(now=10_000)


def test_sync_now_is_rate_limited_and_cleared_by_the_next_attempt(status: SyncStatusStore) -> None:
    status.record_success(now=100, complete=True, next_attempt_at=160)
    assert status.request_sync(now=110)
    assert status.due(now=110)
    assert not status.request_sync(now=120)  # too soon after the last request
    status.record_success(now=125, complete=True, next_attempt_at=185)
    assert not status.due(now=130)
    assert status.request_sync(now=145)  # allowed again after the minimum gap


def freshness_meta(at: int) -> SnapshotMeta:
    return SnapshotMeta(at, "abc", "2026-03-15", 1, 1, True)


def test_a_recent_good_sync_is_fresh() -> None:
    f = freshness(now=1000, meta=freshness_meta(900), state=SyncState.OK, stale_after=300)
    assert f.as_of == 900 and not f.may_be_out_of_date and not f.loading


def test_an_old_sync_may_be_out_of_date() -> None:
    f = freshness(now=1301, meta=freshness_meta(1000), state=SyncState.OK, stale_after=300)
    assert f.may_be_out_of_date


def test_a_failed_last_cycle_may_be_out_of_date_even_if_recent() -> None:
    for state in (SyncState.DEGRADED, SyncState.CONFLICT, SyncState.AUTH_FAILED):
        f = freshness(now=1000, meta=freshness_meta(990), state=state, stale_after=300)
        assert f.may_be_out_of_date, state


def test_no_snapshot_yet_is_loading_not_stale() -> None:
    f = freshness(now=1000, meta=None, state=SyncState.LOADING, stale_after=300)
    assert f.loading and f.as_of is None


def test_a_partial_snapshot_is_loading() -> None:
    meta = SnapshotMeta(900, "abc", None, 1, None, False)
    f = freshness(now=1000, meta=meta, state=SyncState.LOADING, stale_after=300)
    assert f.loading and f.as_of == 900 and not f.may_be_out_of_date
