"""Minimum fetch (task 5.4): private strings never reach the database or the logs.

The service lists live items with the shared tag, so untagged items are never requested. A few
strings still cross the wire (ancestor titles of visible items, children under the hide tag,
every archived item's title, properties). They are consumed at the adapter and must not be
stored or logged. This test runs a whole sync and then searches every byte the service wrote.
"""

import logging
from pathlib import Path

import pytest

from tests.support.fixtures import CANARIES, make_backend
from tests.support.sync_rig import Rig

# Strings that must not appear in the database files or in any log line, beyond the canaries.
PRIVATE_EXTRA = [
    "Private Planning",  # an untagged ancestor of a visible item
    "Former Project Name",  # an archived item's recorded original location (visible item)
    "Orphaned Heading",  # same, for another visible archived item
    "ARCHIVE_OLPATH",
    "ARCHIVE_ITAGS",
    "canarytag",  # a tag off the owner's allow-list
]


def forbidden() -> list[str]:
    return [*CANARIES.values(), *PRIVATE_EXTRA]


def database_text(base: Path) -> str:
    """Every byte of the database and its write-ahead log, as text."""
    chunks = [p.read_bytes() for p in sorted(base.parent.glob(base.name + "*"))]
    return b"\n".join(chunks).decode("utf-8", errors="ignore").lower()


def found_in(text: str) -> list[str]:
    lowered = text.lower()
    return [s for s in forbidden() if s.lower() in lowered]


def test_the_scan_finds_a_planted_string(tmp_path: Path) -> None:
    path = tmp_path / "x.db"
    path.write_bytes(b"...stuff CANARY-UNTAGGED-TITLE-2 stuff...")
    assert found_in(database_text(path)) == ["CANARY-UNTAGGED-TITLE-2"]


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(make_backend(), tmp_path)


async def full_sync_with_a_change(rig: Rig) -> None:
    await rig.cycle.run()
    text = rig.fake.remote["inbox.org"].replace("<2026-03-20 Fri>", "<2026-03-21 Sat>")
    rig.fake.laptop_edit("inbox.org", text)
    rig.now += 60
    await rig.cycle.run()
    rig.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")


async def test_no_private_string_is_in_the_database(rig: Rig, tmp_path: Path) -> None:
    await full_sync_with_a_change(rig)
    assert found_in(database_text(tmp_path / "v.db")) == []


async def test_the_database_does_hold_what_the_page_needs(rig: Rig, tmp_path: Path) -> None:
    await full_sync_with_a_change(rig)
    text = database_text(tmp_path / "v.db")
    assert "research project alpha" in text
    assert "pat example" in text  # the advisor comment's author


async def test_no_log_line_has_a_private_string_a_title_or_a_backend_id(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        await full_sync_with_a_change(rig)
        rig.fake.fail_next("org_list_items", "http_503")
        rig.now += 60
        with pytest.raises(Exception, match="backend error"):
            await rig.cycle.run()
    text = "\n".join(f"{r.name} {r.getMessage()}" for r in caplog.records)
    assert text  # something was logged, so the check below means something
    assert found_in(text) == []
    for title in ("Research Project Alpha", "Write the related work", "Pat Example"):
        assert title.lower() not in text.lower()
    snap = rig.store.load()
    assert snap is not None
    for p in snap.items:
        assert p.backend_id not in text


async def test_hidden_archive_entries_hold_no_content(rig: Rig) -> None:
    await rig.cycle.run()
    rows = rig.db.query("SELECT visible, data FROM rev_cache WHERE visible = 0")
    assert rows and all(r["data"] is None for r in rows)
