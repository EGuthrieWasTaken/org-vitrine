"""The sync state row: what the last cycle did, and when the next one is due."""

from __future__ import annotations

from dataclasses import dataclass, replace

from org_vitrine.store.db import Database
from org_vitrine.sync.state import FAILURE_STATES, SYNC_NOW_MIN_GAP_SECONDS, SyncState


@dataclass(frozen=True)
class SyncStatus:
    state: SyncState
    since: int
    last_attempt_at: int | None
    last_success_at: int | None
    last_error_code: str | None
    failures: int
    next_attempt_at: int | None
    sync_requested_at: int | None


class SyncStatusStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    def _row(self) -> SyncStatus | None:
        r = self._db.one("SELECT * FROM sync_state WHERE id = 1")
        if r is None:
            return None
        return SyncStatus(
            state=SyncState(r["state"]),
            since=r["since"],
            last_attempt_at=r["last_attempt_at"],
            last_success_at=r["last_success_at"],
            last_error_code=r["last_error_code"],
            failures=r["failures"],
            next_attempt_at=r["next_attempt_at"],
            sync_requested_at=r["sync_requested_at"],
        )

    def get(self, *, now: float) -> SyncStatus:
        found = self._row()
        if found is not None:
            return found
        return SyncStatus(SyncState.LOADING, int(now), None, None, None, 0, None, None)

    def _save(self, status: SyncStatus) -> None:
        self._db.execute(
            "INSERT INTO sync_state (id, state, since, last_attempt_at, last_success_at, "
            "last_error_code, failures, next_attempt_at, sync_requested_at) "
            "VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET state = excluded.state, since = excluded.since, "
            "last_attempt_at = excluded.last_attempt_at, "
            "last_success_at = excluded.last_success_at, "
            "last_error_code = excluded.last_error_code, failures = excluded.failures, "
            "next_attempt_at = excluded.next_attempt_at, "
            "sync_requested_at = excluded.sync_requested_at",
            (
                status.state.value,
                status.since,
                status.last_attempt_at,
                status.last_success_at,
                status.last_error_code,
                status.failures,
                status.next_attempt_at,
                status.sync_requested_at,
            ),
        )

    def record_success(self, *, now: float, complete: bool, next_attempt_at: float) -> None:
        with self._db.transaction():
            old = self.get(now=now)
            state = SyncState.OK if complete else SyncState.LOADING
            self._save(
                SyncStatus(
                    state=state,
                    since=old.since if old.state is state else int(now),
                    last_attempt_at=int(now),
                    last_success_at=int(now),
                    last_error_code=None,
                    failures=0,
                    next_attempt_at=int(next_attempt_at),
                    sync_requested_at=old.sync_requested_at,
                )
            )

    def record_failure(
        self, *, now: float, state: SyncState, code: str, next_attempt_at: float | None
    ) -> None:
        with self._db.transaction():
            old = self.get(now=now)
            self._save(
                SyncStatus(
                    state=state,
                    since=old.since if old.state is state else int(now),
                    last_attempt_at=int(now),
                    last_success_at=old.last_success_at,
                    last_error_code=code,
                    failures=old.failures + 1,
                    next_attempt_at=None if next_attempt_at is None else int(next_attempt_at),
                    sync_requested_at=old.sync_requested_at,
                )
            )

    def request_start(self, *, now: float) -> None:
        """Make the next cycle due now, whatever the last run left behind.

        The stored schedule belongs to the run that wrote it; a restart is a reason to look again,
        even from a state that is never retried on its own. Nothing else about the state changes,
        and a person's "sync now" allowance is not used up.
        """
        with self._db.transaction():
            old = self._row()
            if old is not None:
                self._save(replace(old, next_attempt_at=int(now)))

    def request_sync(self, *, now: float, min_gap: int = SYNC_NOW_MIN_GAP_SECONDS) -> bool:
        """Ask for a cycle now. Refused when the last request was less than ``min_gap`` ago."""
        with self._db.transaction():
            old = self.get(now=now)
            if old.sync_requested_at is not None and now - old.sync_requested_at < min_gap:
                return False
            self._save(
                SyncStatus(
                    state=old.state,
                    since=old.since,
                    last_attempt_at=old.last_attempt_at,
                    last_success_at=old.last_success_at,
                    last_error_code=old.last_error_code,
                    failures=old.failures,
                    next_attempt_at=old.next_attempt_at,
                    sync_requested_at=int(now),
                )
            )
            return True

    def nudge(self, *, now: float, delay: float) -> None:
        """Bring the next cycle forward to ``now + delay``, for example after a comment arrives.

        A worker that is backing off from a failure keeps its delay: the nudge must not turn a
        conflict or an outage into a retry storm. It never moves a cycle later.
        """
        with self._db.transaction():
            old = self._row()
            if old is None or old.state in FAILURE_STATES:
                return
            soon = int(now + delay)
            if old.next_attempt_at is not None and old.next_attempt_at <= soon:
                return
            self._save(
                SyncStatus(
                    state=old.state,
                    since=old.since,
                    last_attempt_at=old.last_attempt_at,
                    last_success_at=old.last_success_at,
                    last_error_code=old.last_error_code,
                    failures=old.failures,
                    next_attempt_at=soon,
                    sync_requested_at=old.sync_requested_at,
                )
            )

    def due(self, *, now: float) -> bool:
        s = self._row()
        if s is None or s.last_attempt_at is None:
            return True
        if s.sync_requested_at is not None and s.sync_requested_at > s.last_attempt_at:
            return True
        return s.next_attempt_at is not None and now >= s.next_attempt_at
