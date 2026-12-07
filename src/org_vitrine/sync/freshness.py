"""How current the page is, in words a page can say (progress-view spec, design decision 6)."""

from __future__ import annotations

from dataclasses import dataclass

from org_vitrine.store.snapshot import SnapshotMeta
from org_vitrine.sync.state import FAILURE_STATES, SyncState


@dataclass(frozen=True)
class Freshness:
    as_of: int | None
    may_be_out_of_date: bool
    loading: bool


def freshness(
    *, now: float, meta: SnapshotMeta | None, state: SyncState, stale_after: int
) -> Freshness:
    """Every page shows ``as_of``. It says the data may be out of date when the last good sync
    is older than ``stale_after`` seconds or the last cycle failed. Only the owner is told why."""
    if meta is None:
        return Freshness(as_of=None, may_be_out_of_date=False, loading=True)
    stale = now - meta.synced_at > stale_after or state in FAILURE_STATES
    return Freshness(as_of=meta.synced_at, may_be_out_of_date=stale, loading=not meta.complete)
