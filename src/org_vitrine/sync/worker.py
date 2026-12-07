"""The loop that runs read cycles on a schedule and records what happened.

The worker never lets one failure end the loop. A failure is turned into a state and a fixed
code (``classify``) and logged as such; backend text and exception details are not logged, since
they can hold item titles. The last good snapshot is untouched by a failed cycle, so the page
keeps serving it, marked as out of date (``freshness``).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
from collections.abc import Awaitable, Callable

from org_vitrine.store.sync_status import SyncStatusStore
from org_vitrine.sync.read_cycle import CycleResult
from org_vitrine.sync.state import SyncState, classify, delay_for

log = logging.getLogger(__name__)

_MAX_IDLE_WAIT = 5.0


class SyncWorker:
    def __init__(
        self,
        *,
        cycle: Callable[[], Awaitable[CycleResult]],
        status: SyncStatusStore,
        interval: float,
        clock: Callable[[], float] = time.time,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self._cycle = cycle
        self._status = status
        self._interval = interval
        self._clock = clock
        self._rng = rng
        self._wake = asyncio.Event()
        self._stop = asyncio.Event()

    def wake(self) -> None:
        """Ask the loop to look at the schedule now (after a "sync now" request)."""
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    async def run_once(self) -> SyncState:
        started = self._clock()
        try:
            result = await self._cycle()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            found = classify(exc)
            failures = self._status.get(now=started).failures + 1
            delay = delay_for(
                found.state,
                failures,
                self._interval,
                retry_after=found.retry_after,
                rng=self._rng,
            )
            self._status.record_failure(
                now=started,
                state=found.state,
                code=found.code,
                next_attempt_at=None if delay is None else started + delay,
            )
            log.warning("sync_failed state=%s code=%s", found.state.value, found.code)
            return found.state
        self._status.record_success(
            now=started, complete=result.complete, next_attempt_at=started + self._interval
        )
        return SyncState.OK if result.complete else SyncState.LOADING

    async def run_forever(self) -> None:
        while not self._stop.is_set():
            now = self._clock()
            if self._status.due(now=now):
                await self.run_once()
                continue
            self._wake.clear()
            nxt = self._status.get(now=now).next_attempt_at
            wait = _MAX_IDLE_WAIT if nxt is None else min(max(nxt - now, 0.0), _MAX_IDLE_WAIT)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=wait)
