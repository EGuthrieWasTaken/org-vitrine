"""One step of the sync worker: write queued comments, read, reconcile, tidy up.

The write comes first so that the read that follows can show (and confirm) what was just
written. A failure while writing does not skip the read: the page keeps refreshing, and the
write failure is raised afterwards so the worker records the state it leaves (a conflict, an
outside-scope change, a refused token).
"""

from __future__ import annotations

import time
from collections.abc import Callable

from org_vitrine.backend import errors as e
from org_vitrine.store.outbox import Outbox
from org_vitrine.store.snapshot import SnapshotStore
from org_vitrine.sync.comment_writer import CommentWriter
from org_vitrine.sync.read_cycle import CycleResult, ReadCycle

RETENTION_SECONDS = 7 * 24 * 3600  # how long a confirmed outbox row is kept


class SyncStep:
    def __init__(
        self,
        *,
        comments: CommentWriter,
        cycle: ReadCycle,
        outbox: Outbox,
        snapshot: SnapshotStore,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._comments = comments
        self._cycle = cycle
        self._outbox = outbox
        self._snapshot = snapshot
        self._clock = clock

    async def __call__(self) -> CycleResult:
        write_failure: e.BackendError | None = None
        try:
            await self._comments.drain()
        except e.BackendError as exc:
            write_failure = exc
        result = await self._cycle.run()
        self._comments.reconcile(self._snapshot.load())
        self._outbox.purge_confirmed(now=self._clock(), retention_seconds=RETENTION_SECONDS)
        if write_failure is not None:
            raise write_failure
        return result
