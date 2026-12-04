"""The snapshot the web layer reads, and the revision cache the sync worker reads.

``replace`` writes everything in one transaction, so a page never sees half a cycle and a failed
cycle leaves the previous snapshot in place. Rows hold the projected item (``codec``) and a few
internal keys; there is no column for a body, a property, a path or a line number.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from org_vitrine.projection import codec
from org_vitrine.projection.model import ProjectedItem
from org_vitrine.store.db import Database


@dataclass(frozen=True)
class SnapshotMeta:
    synced_at: int
    head: str | None
    today: str | None
    visible_count: int
    total_count: int | None
    complete: bool


@dataclass(frozen=True)
class Snapshot:
    meta: SnapshotMeta
    items: tuple[ProjectedItem, ...]


@dataclass(frozen=True)
class CacheEntry:
    """What the last read of one item produced, keyed by its revision.

    A hidden entry (``visible`` false) records only that the revision was seen and is not
    shown, so it is not read again. It never holds content.
    """

    rev: str
    visible: bool
    payload: dict[str, Any] | None


class SnapshotStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    def meta(self) -> SnapshotMeta | None:
        row = self._db.one("SELECT * FROM snapshot_meta WHERE id = 1")
        if row is None:
            return None
        return SnapshotMeta(
            synced_at=row["synced_at"],
            head=row["head"],
            today=row["today"],
            visible_count=row["visible_count"],
            total_count=row["total_count"],
            complete=bool(row["complete"]),
        )

    def load(self) -> Snapshot | None:
        meta = self.meta()
        if meta is None:
            return None
        rows = self._db.query(
            "SELECT backend_id, rev, created, match_key, olpath_key, data "
            "FROM snapshot_items ORDER BY position"
        )
        items = tuple(
            ProjectedItem(
                item=codec.item_from_json(r["data"]),
                backend_id=r["backend_id"],
                rev=r["rev"],
                created=r["created"],
                match_key=r["match_key"],
                olpath_key=r["olpath_key"],
            )
            for r in rows
        )
        return Snapshot(meta, items)

    def find(self, key: str) -> tuple[str, ProjectedItem] | None:
        """One stored item by its public key, with the file it lives in."""
        r = self._db.one(
            "SELECT file, backend_id, rev, created, match_key, olpath_key, data "
            "FROM snapshot_items WHERE key = ?",
            (key,),
        )
        if r is None:
            return None
        return r["file"], ProjectedItem(
            item=codec.item_from_json(r["data"]),
            backend_id=r["backend_id"],
            rev=r["rev"],
            created=r["created"],
            match_key=r["match_key"],
            olpath_key=r["olpath_key"],
        )

    def was_published(self, key: str) -> bool:
        """True when this public key once belonged to an item that was shown to someone."""
        return (
            self._db.one("SELECT 1 AS found FROM published_keys WHERE key = ?", (key,)) is not None
        )

    def cache(self) -> dict[tuple[str, str], CacheEntry]:
        out: dict[tuple[str, str], CacheEntry] = {}
        for r in self._db.query("SELECT file, backend_id, rev, visible, data FROM rev_cache"):
            payload = json.loads(r["data"]) if r["data"] is not None else None
            out[(r["file"], r["backend_id"])] = CacheEntry(r["rev"], bool(r["visible"]), payload)
        return out

    def replace(
        self,
        *,
        meta: SnapshotMeta,
        rows: Sequence[tuple[str, ProjectedItem]],
        cache: Mapping[tuple[str, str], CacheEntry],
    ) -> None:
        for entry in cache.values():
            if not entry.visible and entry.payload is not None:
                raise ValueError("a hidden cache entry must not hold content")
        with self._db.transaction():
            self._db.execute("DELETE FROM snapshot_items")
            for position, (file, p) in enumerate(rows):
                self._db.execute(
                    "INSERT INTO snapshot_items (file, backend_id, key, rev, position, "
                    "parent_key, archived, created, match_key, olpath_key, data) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        file,
                        p.backend_id,
                        p.item.key,
                        p.rev,
                        position,
                        p.item.parent_key,
                        int(p.item.archived),
                        p.created,
                        p.match_key,
                        p.olpath_key,
                        codec.item_to_json(p.item),
                    ),
                )
            self._db.execute(
                "INSERT OR IGNORE INTO published_keys (key, first_seen) "
                "SELECT key, ? FROM snapshot_items",
                (meta.synced_at,),
            )
            self._db.execute("DELETE FROM rev_cache")
            for (file, backend_id), entry in cache.items():
                self._db.execute(
                    "INSERT INTO rev_cache (file, backend_id, rev, visible, data) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        file,
                        backend_id,
                        entry.rev,
                        int(entry.visible),
                        None
                        if entry.payload is None
                        else json.dumps(entry.payload, ensure_ascii=False, sort_keys=True),
                    ),
                )
            self._db.execute(
                "INSERT INTO snapshot_meta (id, synced_at, head, today, visible_count, "
                "total_count, complete) VALUES (1, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET synced_at = excluded.synced_at, "
                "head = excluded.head, today = excluded.today, "
                "visible_count = excluded.visible_count, total_count = excluded.total_count, "
                "complete = excluded.complete",
                (
                    meta.synced_at,
                    meta.head,
                    meta.today,
                    meta.visible_count,
                    meta.total_count,
                    int(meta.complete),
                ),
            )
