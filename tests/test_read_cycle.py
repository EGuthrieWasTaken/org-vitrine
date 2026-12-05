"""The read cycle (task 5.2): pull, list, read what changed, write one snapshot."""

from pathlib import Path

import pytest

from org_vitrine.backend import errors as e
from org_vitrine.backend.budget import RateBudget
from tests.support.fake_backend import FakeBackend, parse_org
from tests.support.fixtures import ARCHIVE_FILE, TASK_FILE, make_backend
from tests.support.sync_rig import Rig


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(make_backend(), tmp_path)


async def test_the_first_cycle_builds_the_snapshot(rig: Rig) -> None:
    result = await rig.cycle.run()
    snap = rig.store.load()
    assert snap is not None
    assert result.complete and snap.meta.complete
    assert snap.meta.today == "2026-03-15"
    assert snap.meta.synced_at == 1000
    assert snap.meta.visible_count == 12 and snap.meta.total_count == 18
    assert snap.meta.head and snap.meta.head == result.head
    live = [p for p in snap.items if not p.item.archived]
    assert len(live) == 12


async def test_hidden_and_untagged_live_items_are_not_in_the_snapshot(rig: Rig) -> None:
    await rig.cycle.run()
    joined = " ".join(rig.titles())
    for fragment in ("CANARY-UNTAGGED", "CANARY-HIDDEN", "Private Planning"):
        assert fragment not in joined
    assert "Research Project Alpha" in joined


async def test_parents_come_from_the_visible_tree_only(rig: Rig) -> None:
    await rig.cycle.run()
    snap = rig.store.load()
    assert snap is not None
    by_title = {p.item.title: p.item for p in snap.items if not p.item.archived}
    shared = by_title["Shared work under a private parent"]
    assert shared.parent_key is None
    assert by_title["Draft the survey instrument"].parent_key == shared.key


async def test_the_advisor_comment_is_read_from_the_logbook(rig: Rig) -> None:
    await rig.cycle.run()
    snap = rig.store.load()
    assert snap is not None
    item = next(p.item for p in snap.items if p.item.title == "Write the related work section")
    assert [(c.author, c.role) for c in item.comments] == [("Pat Example", "commenter")]
    assert item.comments[0].lines[0] == "Please share the draft before Friday."
    others = [p.item for p in snap.items if p.item.title != "Write the related work section"]
    assert all(not i.comments for i in others if not i.archived)


async def test_archived_items_appear_only_when_they_are_visible(rig: Rig) -> None:
    await rig.cycle.run()
    snap = rig.store.load()
    assert snap is not None
    archived = [p.item.title for p in snap.items if p.item.archived]
    assert archived == [
        "Collect interview data",
        "Transcribe the interviews",
        "Archived under a renamed parent",
        "Archived with its own tag",
    ]
    assert all(p.item.is_closed for p in snap.items if p.item.archived)


async def test_hidden_archive_items_are_remembered_without_their_content(rig: Rig) -> None:
    await rig.cycle.run()
    cache = rig.store.cache()
    hidden = [k for k, v in cache.items() if not v.visible]
    assert len(hidden) == 2
    assert all(cache[k].payload is None for k in hidden)
    assert all(k[0] == ARCHIVE_FILE for k in hidden)


async def test_untagged_live_items_are_never_listed_or_read(rig: Rig) -> None:
    await rig.cycle.run()
    lists = rig.fake.tool_calls("org_list_items")
    live_lists = [a for a in lists if a.get("file") == TASK_FILE and "limit" not in a]
    assert live_lists and all(a.get("tags") == ["advisor"] for a in live_lists)
    sections, _ = parse_org(rig.fake.local[TASK_FILE], rig.fake.keywords)
    by_id = {s.uid: s.title for s in sections}
    for call in rig.reads():
        if call.get("file") == TASK_FILE:
            title = by_id[str(call["id"])]
            assert "CANARY" not in title and "Private Planning" not in title


async def test_an_unchanged_file_costs_no_item_reads(rig: Rig) -> None:
    await rig.cycle.run()
    first = len(rig.reads())
    assert first > 0
    await rig.cycle.run()
    assert len(rig.reads()) == first


async def test_only_changed_revisions_are_read_again(rig: Rig) -> None:
    await rig.cycle.run()
    before = rig.store.load()
    assert before is not None
    old_revs = {p.backend_id: p.rev for p in before.items}
    count = len(rig.reads())
    text = rig.fake.remote[TASK_FILE].replace("<2026-03-20 Fri>", "<2026-03-21 Sat>")
    rig.fake.laptop_edit(TASK_FILE, text)
    await rig.cycle.run()
    after = rig.store.load()
    assert after is not None
    changed = {p.backend_id for p in after.items if old_revs.get(p.backend_id) != p.rev}
    assert changed
    new_reads = {str(c["id"]) for c in rig.reads()[count:]}
    assert new_reads == changed
    moved = next(p.item for p in after.items if p.item.title == "Write the related work section")
    assert moved.scheduled == "2026-03-21"


async def test_a_new_comment_shows_after_the_next_cycle(rig: Rig) -> None:
    await rig.cycle.run()
    note = (
        "- Note taken on [2026-03-05 Thu 09:00] \\\\\n"
        "  [advisor comment c-ffeeddcc | author: Sam Sample | role: viewer]\n"
        "  > A second comment.\n"
    )
    text = rig.fake.remote[TASK_FILE].replace(
        "** WAIT Collect reviewer feedback\n",
        "** WAIT Collect reviewer feedback\n:LOGBOOK:\n" + note + ":END:\n",
    )
    rig.fake.laptop_edit(TASK_FILE, text)
    await rig.cycle.run()
    snap = rig.store.load()
    assert snap is not None
    item = next(p.item for p in snap.items if p.item.title == "Collect reviewer feedback")
    assert [c.comment_id for c in item.comments] == ["c-ffeeddcc"]


async def test_items_that_leave_the_file_leave_the_snapshot_and_the_cache(rig: Rig) -> None:
    await rig.cycle.run()
    text = rig.fake.remote[TASK_FILE]
    start = text.index("* Another Shared Project")
    end = text.index("* Untagged Project")
    rig.fake.laptop_edit(TASK_FILE, text[:start] + text[end:])
    await rig.cycle.run()
    assert "Another Shared Project" not in rig.titles()
    assert "Review the budget" not in rig.titles()
    snap = rig.store.load()
    assert snap is not None
    live_ids = {p.backend_id for p in snap.items if not p.item.archived}
    assert {k[1] for k in rig.store.cache() if k[0] == TASK_FILE} == live_ids


async def test_the_pull_result_decides_nothing_but_a_failed_pull_stops_the_cycle(rig: Rig) -> None:
    await rig.cycle.run()
    before = rig.store.meta()
    rig.now += 60
    rig.fake.fail_next("git_pull", "outside_scope")
    with pytest.raises(e.OutsideScopeError):
        await rig.cycle.run()
    assert rig.store.meta() == before


async def test_a_diverged_pull_is_retried_with_rebase(rig: Rig) -> None:
    rig.fake.fail_next("git_pull", "diverged")
    await rig.cycle.run()
    strategies = [c.get("strategy") for c in rig.fake.tool_calls("git_pull")]
    assert strategies == ["ff-only", "rebase"]


async def test_a_backend_outage_leaves_the_last_snapshot_in_place(rig: Rig) -> None:
    await rig.cycle.run()
    before = rig.store.load()
    rig.now += 60
    rig.fake.fail_next("org_list_items", "http_503")
    with pytest.raises(e.TransientError):
        await rig.cycle.run()
    assert rig.store.load() == before


async def test_an_outage_in_the_middle_of_reading_changes_nothing(rig: Rig) -> None:
    await rig.cycle.run()
    before = rig.store.load()
    cache_before = rig.store.cache()
    text = rig.fake.remote[TASK_FILE].replace("<2026-03-20 Fri>", "<2026-03-21 Sat>")
    rig.fake.laptop_edit(TASK_FILE, text)
    rig.fake.fail_next("org_get_item", "http_500")
    rig.now += 60
    with pytest.raises(e.TransientError):
        await rig.cycle.run()
    assert rig.store.load() == before
    assert rig.store.cache() == cache_before
    await rig.cycle.run()  # and the next cycle recovers
    after = rig.store.load()
    assert before is not None and after is not None
    assert after.meta.synced_at > before.meta.synced_at
    moved = next(p.item for p in after.items if p.item.title == "Write the related work section")
    assert moved.scheduled == "2026-03-21"


def big_file(count: int) -> str:
    lines = ["#+TODO: TODO NEXT WAIT | DONE CANCELLED", "* Big project :advisor:"]
    lines += [f"** TODO Task {n:04d}" for n in range(count)]
    return "\n".join(lines) + "\n"


async def test_a_cold_start_with_300_items_stays_within_the_budget_and_loads_progressively(
    tmp_path: Path,
) -> None:
    fake = FakeBackend({TASK_FILE: big_file(300), ARCHIVE_FILE: "#+TITLE: archive\n"})
    rig = Rig(fake, tmp_path, reads=RateBudget(600, 0.5).budget - 10)
    first = await rig.cycle.run()
    assert rig.sleeps == []  # never had to wait for the rate budget
    assert not first.complete
    snap = rig.store.load()
    assert snap is not None and not snap.meta.complete
    assert sum(1 for p in snap.items if not p.item.archived) == 301  # the whole list is shown
    calls = fake.http_calls
    assert calls <= rig.budget.budget
    rig.now += 60
    second = await rig.cycle.run()
    assert second.complete
    meta = rig.store.meta()
    assert meta is not None and meta.complete
    # the second cycle read only what the first had not
    assert second.detail_reads == 301 - first.detail_reads


async def test_an_item_that_vanishes_between_list_and_read_is_a_transient_failure(
    rig: Rig,
) -> None:
    rig.fake.fail_next("org_get_item", "not_found")
    with pytest.raises(e.TransientError):
        await rig.cycle.run()
    assert rig.store.load() is None


async def test_a_missing_task_file_is_not_hidden(rig: Rig) -> None:
    rig.fake.fail_next("org_list_items", "not_found")
    with pytest.raises(e.NotFoundError):
        await rig.cycle.run()
