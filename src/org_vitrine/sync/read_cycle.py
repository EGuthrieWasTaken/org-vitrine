"""One read cycle: pull, list, read what changed, write one snapshot (design.md decision 6).

Fetch the minimum. Live items are listed with the shared tag, so untagged items never come back
(a visible item's ancestor titles do, and so do the children of a visible heading that carry the
hide tag; both are dropped at the adapter and only one-way keys survive). Archive files are
listed whole, because an archived item's visibility depends on a property that only
``org_get_item`` returns; those reads are cached by revision, so an archived item is read once.

Nothing is written until the whole cycle has succeeded, then everything is written in one
transaction. A failure at any point raises and leaves the previous snapshot and cache as they
were, so the page degrades to "as of <time>" instead of to an error.

``git_pull`` uses the read-write token and so goes through the writer; it is the only write-side
call this module makes.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from org_vitrine.backend import errors as e
from org_vitrine.backend.models import ItemDetail, RawItem
from org_vitrine.backend.reader import BackendReader
from org_vitrine.backend.writer import BackendWriter
from org_vitrine.comments.format import extract_comments
from org_vitrine.projection import codec
from org_vitrine.projection.keys import Keyer
from org_vitrine.projection.model import ProjectedItem, PublicComment
from org_vitrine.projection.projector import project_archived, project_live
from org_vitrine.projection.visibility import VisibilityConfig
from org_vitrine.store.snapshot import CacheEntry, SnapshotMeta, SnapshotStore

log = logging.getLogger(__name__)

_HEAD_KEYS = ("head", "commit", "sha", "revision")


@dataclass(frozen=True)
class CycleResult:
    synced_at: int
    head: str | None
    complete: bool
    visible: int
    total: int | None
    detail_reads: int


def _head(result: dict[str, Any]) -> str | None:
    for key in _HEAD_KEYS:
        value = result.get(key)
        if isinstance(value, str) and value:
            return value[:12]
    return None


class _Budget:
    """How many item reads this cycle may still make."""

    def __init__(self, limit: int) -> None:
        self.left = limit
        self.used = 0
        self.skipped = False

    def take(self) -> bool:
        if self.left <= 0:
            self.skipped = True
            return False
        self.left -= 1
        self.used += 1
        return True


class ReadCycle:
    def __init__(
        self,
        *,
        reader: BackendReader,
        writer: BackendWriter,
        store: SnapshotStore,
        keyer: Keyer,
        cfg: VisibilityConfig,
        task_file: str,
        archive_files: Sequence[str],
        detail_reads_per_cycle: int,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if detail_reads_per_cycle < 1:
            raise ValueError("a cycle must be allowed at least one item read")
        self._reader = reader
        self._writer = writer
        self._store = store
        self._keyer = keyer
        self._cfg = cfg
        self._task_file = task_file
        self._archive_files = tuple(archive_files)
        self._reads = detail_reads_per_cycle
        self._clock = clock

    async def run(self) -> CycleResult:
        head = await self._pull()
        old = self._store.cache()
        new_cache: dict[tuple[str, str], CacheEntry] = {}
        budget = _Budget(self._reads)

        listing = await self._reader.list_items(file=self._task_file, tags=[self._cfg.shared_tag])
        total = await self._reader.count_items(file=self._task_file)
        live = project_live(listing.items, file=self._task_file, keyer=self._keyer, cfg=self._cfg)
        rows: list[tuple[str, ProjectedItem]] = []
        for projected in live:
            rows.append(
                (self._task_file, await self._with_comments(projected, old, new_cache, budget))
            )

        for archive_file in self._archive_files:
            for projected in await self._archive(archive_file, old, new_cache, budget):
                rows.append((archive_file, projected))

        complete = not budget.skipped
        meta = SnapshotMeta(
            synced_at=int(self._clock()),
            head=head,
            today=listing.today,
            visible_count=len(live),
            total_count=total,
            complete=complete,
        )
        self._store.replace(meta=meta, rows=rows, cache=new_cache)
        log.info("read_cycle visible=%d reads=%d complete=%s", len(live), budget.used, complete)
        return CycleResult(meta.synced_at, head, complete, len(live), total, budget.used)

    # ---- pull --------------------------------------------------------------------------------

    async def _pull(self) -> str | None:
        try:
            result = await self._writer.git_pull()
        except e.DivergedError:
            # An unpushed commit of the service's own: replay it on top of the owner's changes.
            result = await self._writer.git_pull("rebase")
        head = _head(result)
        if head is None:
            try:
                head = _head(await self._reader.git_status())
            except e.BackendError:
                head = None
        return head

    async def _get_item(self, item_id: str, file: str) -> ItemDetail:
        try:
            return await self._reader.get_item(item_id, file=file)
        except e.NotFoundError as exc:
            # Listed a moment ago and gone now: the clone moved under us (a host-side pull or
            # a refile). Try again next cycle; it is not a configuration problem.
            raise e.TransientError("item_changed_during_read") from exc

    # ---- live items --------------------------------------------------------------------------

    async def _with_comments(
        self,
        projected: ProjectedItem,
        old: dict[tuple[str, str], CacheEntry],
        new_cache: dict[tuple[str, str], CacheEntry],
        budget: _Budget,
    ) -> ProjectedItem:
        key = (self._task_file, projected.backend_id)
        cached = old.get(key)
        if cached and cached.visible and projected.rev and cached.rev == projected.rev:
            new_cache[key] = cached
            return _replace_comments(projected, _cached_comments(cached))
        if not budget.take():
            # Out of reads this cycle: show the last known comments and read the item next time.
            stale = _cached_comments(cached) if cached and cached.visible else ()
            if cached and cached.visible:
                new_cache[key] = cached
            return _replace_comments(projected, stale)
        detail = await self._get_item(projected.backend_id, self._task_file)
        comments = extract_comments(detail.notes)
        new_cache[key] = CacheEntry(
            projected.rev, True, {"comments": json.loads(codec.comments_to_json(comments))}
        )
        return _replace_comments(projected, comments)

    # ---- archived items ----------------------------------------------------------------------

    async def _archive(
        self,
        archive_file: str,
        old: dict[tuple[str, str], CacheEntry],
        new_cache: dict[tuple[str, str], CacheEntry],
        budget: _Budget,
    ) -> list[ProjectedItem]:
        try:
            listing = await self._reader.list_items(file=archive_file)
        except e.NotFoundError:
            return []  # nothing has been archived yet
        out: list[ProjectedItem] = []
        for raw in listing.items:
            key = (archive_file, raw.id)
            cached = old.get(key)
            if cached and raw.rev and cached.rev == raw.rev:
                new_cache[key] = cached
                if cached.visible and cached.payload:
                    out.append(codec.projected_from_json(cached.payload["projected"]))
                continue
            if not budget.take():
                continue  # unknown visibility: not shown until it has been read
            projected = await self._read_archived(archive_file, raw)
            if projected is None:
                new_cache[key] = CacheEntry(raw.rev, False, None)
            else:
                new_cache[key] = CacheEntry(
                    raw.rev, True, {"projected": codec.projected_to_json(projected)}
                )
                out.append(projected)
        return out

    async def _read_archived(self, archive_file: str, raw: RawItem) -> ProjectedItem | None:
        detail = await self._get_item(raw.id, archive_file)
        found = project_archived([detail.item], file=archive_file, keyer=self._keyer, cfg=self._cfg)
        if not found:
            return None
        return _replace_comments(found[0], extract_comments(detail.notes))


def _cached_comments(entry: CacheEntry) -> tuple[PublicComment, ...]:
    payload = entry.payload or {}
    return codec.comments_from_json(json.dumps(payload.get("comments", [])))


def _replace_comments(projected: ProjectedItem, comments: Sequence[PublicComment]) -> ProjectedItem:
    item = dataclasses.replace(projected.item, comments=tuple(comments))
    return dataclasses.replace(projected, item=item)
