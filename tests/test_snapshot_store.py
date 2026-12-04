"""Reading and replacing the snapshot (design.md decision 6)."""

from pathlib import Path

import pytest

from org_vitrine.projection.model import ProjectedItem, PublicItem
from org_vitrine.store.db import Database
from org_vitrine.store.snapshot import CacheEntry, SnapshotMeta, SnapshotStore


@pytest.fixture
def store(tmp_path: Path) -> SnapshotStore:
    return SnapshotStore(Database(tmp_path / "v.db"))


def projected(n: int, *, archived: bool = False, parent: str | None = None) -> ProjectedItem:
    item = PublicItem(
        key=f"key{n:013d}",
        title=f"Title {n}",
        state="TODO",
        is_open=True,
        is_closed=False,
        tags=(),
        scheduled=None,
        deadline=None,
        closed=None,
        effort=None,
        parent_key=parent,
        archived=archived,
    )
    return ProjectedItem(item, f"o_{n:010d}", f"rev{n}", None, f"m{n:015d}", None)


def meta(at: int = 100, *, complete: bool = True) -> SnapshotMeta:
    return SnapshotMeta(
        synced_at=at, head="abc123", today="2026-03-15", visible_count=2, total_count=5,
        complete=complete,
    )  # fmt: skip


def test_an_empty_store_has_no_snapshot(store: SnapshotStore) -> None:
    assert store.load() is None
    assert store.meta() is None


def test_what_was_written_is_read_back_in_order(store: SnapshotStore) -> None:
    rows = [("inbox.org", projected(1)), ("inbox.org", projected(2, parent="key" + "1".zfill(13)))]
    store.replace(meta=meta(), rows=rows, cache={})
    snap = store.load()
    assert snap is not None
    assert snap.meta == meta()
    assert [p.item.title for p in snap.items] == ["Title 1", "Title 2"]
    assert [p.backend_id for p in snap.items] == ["o_0000000001", "o_0000000002"]
    assert snap.items[0] == rows[0][1]


def test_replacing_drops_items_that_are_gone(store: SnapshotStore) -> None:
    store.replace(
        meta=meta(1), rows=[("inbox.org", projected(1)), ("inbox.org", projected(2))], cache={}
    )
    store.replace(meta=meta(2), rows=[("inbox.org", projected(2))], cache={})
    snap = store.load()
    assert snap is not None
    assert [p.item.title for p in snap.items] == ["Title 2"]


def test_the_same_backend_id_in_two_files_is_two_items(store: SnapshotStore) -> None:
    a = projected(1)
    b = ProjectedItem(
        PublicItem(**{**a.item.__dict__, "key": "other" + "0" * 11}),
        a.backend_id, a.rev, None, None, None,
    )  # fmt: skip
    store.replace(meta=meta(), rows=[("inbox.org", a), ("archive/x", b)], cache={})
    snap = store.load()
    assert snap is not None and len(snap.items) == 2


def test_the_cache_is_replaced_with_the_entries_given(store: SnapshotStore) -> None:
    store.replace(
        meta=meta(),
        rows=[],
        cache={
            ("f", "o_1"): CacheEntry("r1", True, {"comments": []}),
            ("f", "o_2"): CacheEntry("r2", False, None),
        },
    )
    got = store.cache()
    assert got[("f", "o_1")] == CacheEntry("r1", True, {"comments": []})
    assert got[("f", "o_2")] == CacheEntry("r2", False, None)
    store.replace(meta=meta(2), rows=[], cache={("f", "o_1"): CacheEntry("r1b", True, {"x": 1})})
    assert list(store.cache()) == [("f", "o_1")]
    assert store.cache()[("f", "o_1")].rev == "r1b"


def test_a_hidden_cache_entry_cannot_hold_content(store: SnapshotStore) -> None:
    with pytest.raises(ValueError, match="hidden"):
        store.replace(meta=meta(), rows=[], cache={("f", "o_1"): CacheEntry("r", False, {"x": 1})})


def test_a_failed_replace_leaves_the_old_snapshot(store: SnapshotStore) -> None:
    store.replace(meta=meta(1), rows=[("inbox.org", projected(1))], cache={})
    duplicate = projected(2)
    with pytest.raises(Exception):  # noqa: B017 - sqlite raises IntegrityError on the duplicate key
        store.replace(
            meta=meta(2), rows=[("inbox.org", duplicate), ("inbox.org", duplicate)], cache={}
        )
    snap = store.load()
    assert snap is not None
    assert snap.meta.synced_at == 1
    assert [p.item.title for p in snap.items] == ["Title 1"]


def test_partial_snapshots_are_marked_incomplete(store: SnapshotStore) -> None:
    store.replace(meta=meta(complete=False), rows=[], cache={})
    got = store.meta()
    assert got is not None and got.complete is False
