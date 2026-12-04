"""The list and item pages, built from the snapshot (task 7.1, progress-view spec)."""

import re
from dataclasses import replace
from pathlib import Path

import pytest

from org_vitrine.auth.permissions import Role
from org_vitrine.projection.model import ProjectedItem, PublicComment
from org_vitrine.store.snapshot import CacheEntry, SnapshotMeta
from org_vitrine.sync.state import SyncState
from tests.support.fixtures import ARCHIVE_FILE, TASK_FILE, make_backend
from tests.support.leakscan import find_leaks
from tests.support.sync_rig import Rig
from tests.support.webrig import OWNER, WebRig

VIEWER = "vera@example.org"
COMMENTER = "cam@example.org"


async def populated(tmp_path: Path, **settings: str) -> WebRig:
    web = WebRig(tmp_path, **settings)
    web.people.add(actor=OWNER, email=VIEWER, display_name="Vera Viewer", role=Role.VIEWER)
    web.people.add(actor=OWNER, email=COMMENTER, display_name="Cam Commenter", role=Role.COMMENTER)
    sync = Rig(make_backend(), tmp_path, db=web.db)
    sync.now = web.clock.now - 120  # synced two minutes ago
    await sync.cycle.run()
    web.sync_status.record_success(now=sync.now, complete=True, next_attempt_at=sync.now + 60)
    return web


@pytest.fixture
async def rig(tmp_path: Path) -> WebRig:
    return await populated(tmp_path)


async def get(rig: WebRig, path: str, who: str | None = OWNER) -> str:
    async with rig.client(who) as c:
        r = await c.get(path)
    assert r.status_code == 200, (path, r.status_code)
    return r.text


def key_of(rig: WebRig, title: str) -> str:
    snap = rig.snapshot.load()
    assert snap is not None
    return next(p.item.key for p in snap.items if p.item.title == title)


def edit_item(rig: WebRig, title: str, **changes: object) -> None:
    """Change one stored item, as a later read of the backend would have."""
    snap = rig.snapshot.load()
    assert snap is not None
    rows = [
        (
            ARCHIVE_FILE if p.item.archived else TASK_FILE,
            replace(p, item=replace(p.item, **changes)) if p.item.title == title else p,
        )
        for p in snap.items
    ]
    rig.snapshot.replace(meta=snap.meta, rows=rows, cache={})


def section(html: str, heading: str) -> str:
    """The text between an <h2> with this text and the next <h2>."""
    start = html.index(f">{heading}</h2>")
    nxt = html.find("<h2", start + 1)
    return html[start : nxt if nxt != -1 else len(html)]


# ---- what is shown ---------------------------------------------------------------------------


async def test_the_list_shows_visible_items_and_nothing_untagged(rig: WebRig) -> None:
    html = await get(rig, "/", VIEWER)
    for shown in (
        "Research Project Alpha",
        "Another Shared Project",
        "Draft the survey instrument",
    ):
        assert shown in html
    for hidden in ("Private Planning", "Untagged", "CANARY", "Internal budget notes"):
        assert hidden not in html


async def test_every_role_sees_the_same_items(rig: WebRig) -> None:
    def titles(html: str) -> list[str]:
        return re.findall(r'<a href="/items/[0-9a-f]{16}">([^<]+)</a>', html)

    pages = [await get(rig, "/", who) for who in (OWNER, VIEWER, COMMENTER)]
    assert titles(pages[0]) == titles(pages[1]) == titles(pages[2])
    assert titles(pages[0])


async def test_an_open_item_shows_state_and_both_dates_but_no_closed_date(rig: WebRig) -> None:
    html = await get(rig, f"/items/{key_of(rig, 'Draft the survey instrument')}")
    assert "To do" in html and "2026-03-10" in html and "2026-03-14" in html
    assert "Closed" not in html


async def test_a_completed_item_shows_it_is_done_with_the_closed_date(rig: WebRig) -> None:
    html = await get(rig, f"/items/{key_of(rig, 'Pilot the survey')}")
    assert "Done" in html and "2026-02-02" in html


async def test_a_cancelled_child_is_labeled_cancelled_not_done(rig: WebRig) -> None:
    html = await get(rig, f"/items/{key_of(rig, 'Run a second pilot')}")
    assert "Cancelled" in html and "Done" not in html


async def test_effort_is_shown_when_present(rig: WebRig) -> None:
    assert "4:00" in await get(rig, f"/items/{key_of(rig, 'Research Project Alpha')}")


async def test_nesting_uses_visible_parents_only(rig: WebRig) -> None:
    everything = section(await get(rig, "/"), "All items")
    assert everything.index("Draft the survey instrument") > everything.index(
        "Shared work under a private parent"
    )
    item = await get(rig, f"/items/{key_of(rig, 'Draft the survey instrument')}")
    assert "Shared work under a private parent" in item  # its visible parent
    assert "Private Planning" not in item


async def test_progress_counts_visible_live_and_archived_children(rig: WebRig) -> None:
    html = await get(rig, f"/items/{key_of(rig, 'Research Project Alpha')}")
    # 6 live children with a keyword (2 closed) + 2 archived children (both closed); the hidden
    # child and its grandchild are not counted and not mentioned.
    assert "4 of 8 complete" in html
    assert "Internal budget notes" not in html


async def test_overdue_items_are_grouped_at_the_top_in_date_order(rig: WebRig) -> None:
    html = await get(rig, "/")
    overdue = section(html, "Overdue")
    order = [
        overdue.index(t)
        for t in ("Draft the survey instrument", "Review the budget", "Collect reviewer feedback")
    ]
    assert order == sorted(order)
    assert html.index(">Overdue</h2>") < html.index(">All items</h2>")
    assert "Write the related work section" not in overdue  # scheduled in the future
    assert "Outline the paper" not in overdue  # closed


async def test_a_closed_item_is_never_overdue_whatever_its_deadline(rig: WebRig) -> None:
    edit_item(rig, "Outline the paper", deadline="2026-03-01")
    html = await get(rig, "/")
    assert "Outline the paper" in section(html, "All items")
    assert "Outline the paper" not in section(html, "Overdue")


async def test_overdue_does_not_change_with_the_host_clock(rig: WebRig) -> None:
    before = section(await get(rig, "/"), "Overdue")
    rig.clock.now += 20 * 365 * 86400  # a host clock twenty years ahead
    after = section(await get(rig, "/"), "Overdue")
    assert after == before


async def test_the_overdue_mark_uses_the_backend_date_not_the_host_clock(rig: WebRig) -> None:
    html = await get(rig, "/")
    assert "2026-03-15" in html  # the backend's today is shown as the reference date
    assert 'class="overdue"' in html


async def test_archived_work_has_its_own_read_only_section(rig: WebRig) -> None:
    html = await get(rig, "/")
    archived = section(html, "Completed and archived")
    for title in (
        "Collect interview data",
        "Transcribe the interviews",
        "Archived with its own tag",
    ):
        assert title in archived
    assert "Archived private item" not in html and "Former Project Name" not in html


async def test_an_archived_item_with_a_renamed_parent_is_in_the_flat_list(rig: WebRig) -> None:
    archived = section(await get(rig, "/"), "Completed and archived")
    flat = archived[archived.index("Other archived work") :]
    assert "Archived under a renamed parent" in flat
    assert "Collect interview data" not in flat  # that one sits under its project


async def test_an_archived_item_page_says_comments_are_closed(rig: WebRig) -> None:
    html = await get(rig, f"/items/{key_of(rig, 'Collect interview data')}", COMMENTER)
    assert "Archived" in html and "comments are closed" in html.lower()
    assert "<textarea" not in html


async def test_unfamiliar_states_show_their_keyword(rig: WebRig) -> None:
    snap = rig.snapshot.load()
    assert snap is not None
    odd = snap.items[0]
    item = replace(odd.item, state="FROBNICATE", is_open=True)
    rig.snapshot.replace(
        meta=snap.meta,
        rows=[("inbox.org", ProjectedItem(item, odd.backend_id, odd.rev, None, None, None))],
        cache={},
    )
    assert "FROBNICATE" in await get(rig, "/")


# ---- empty and loading -----------------------------------------------------------------------


async def test_nothing_shared_yet_is_said_plainly(rig: WebRig) -> None:
    meta = rig.snapshot.meta()
    assert meta is not None
    rig.snapshot.replace(meta=meta, rows=[], cache={})
    html = await get(rig, "/", VIEWER)
    assert "Nothing has been shared yet" in html


async def test_before_the_first_sync_the_page_says_it_is_loading(tmp_path: Path) -> None:
    web = WebRig(tmp_path)
    html = await get(web, "/")
    assert "still loading" in html.lower() and "Nothing has been shared yet" not in html


async def test_a_partial_snapshot_says_it_is_still_loading(rig: WebRig) -> None:
    snap = rig.snapshot.load()
    assert snap is not None
    meta = SnapshotMeta(snap.meta.synced_at, "x", "2026-03-15", 1, 1, False)
    rig.snapshot.replace(meta=meta, rows=[("inbox.org", snap.items[0])], cache={})
    assert "still loading" in (await get(rig, "/")).lower()


# ---- freshness -------------------------------------------------------------------------------


async def test_a_healthy_page_shows_the_time_and_no_warning(rig: WebRig) -> None:
    html = await get(rig, "/", VIEWER)
    assert "Data as of" in html and "UTC" in html
    assert "may be out of date" not in html


async def test_an_old_sync_warns_everyone_with_fixed_text(rig: WebRig) -> None:
    rig.clock.now += 3600
    for who in (OWNER, VIEWER, COMMENTER):
        html = await get(rig, "/", who)
        assert "may be out of date" in html


async def test_a_failed_cycle_warns_but_only_the_owner_sees_why(rig: WebRig) -> None:
    rig.sync_status.record_failure(
        now=rig.clock.now,
        state=SyncState.CONFLICT,
        code="conflict",
        next_attempt_at=rig.clock.now + 60,
    )
    owner = await get(rig, "/", OWNER)
    viewer = await get(rig, "/", VIEWER)
    assert "may be out of date" in owner and "may be out of date" in viewer
    assert "conflict" in owner.lower()
    assert "conflict" not in viewer.lower() and "git" not in viewer.lower()


# ---- comments, escaping, leaks ---------------------------------------------------------------


async def test_comments_are_shown_on_the_item_with_the_author_from_the_marker(rig: WebRig) -> None:
    html = await get(rig, f"/items/{key_of(rig, 'Write the related work section')}", VIEWER)
    assert "Pat Example" in html and "Please share the draft before Friday." in html
    assert "untrusted text" not in html  # the fixed statement is not part of the comment


async def test_comment_text_is_escaped_never_markup(rig: WebRig) -> None:
    snap = rig.snapshot.load()
    assert snap is not None
    first = snap.items[0]
    nasty = PublicComment(
        "c-00000001",
        "<i>Eve</i>",
        "commenter",
        None,
        ("<script>alert(1)</script>", "[x](http://example.org/x)"),
    )
    item = replace(first.item, comments=(nasty,))
    rig.snapshot.replace(
        meta=snap.meta,
        rows=[("inbox.org", ProjectedItem(item, first.backend_id, first.rev, None, None, None))],
        cache={},
    )
    html = await get(rig, f"/items/{item.key}", OWNER)
    assert "<script>alert" not in html and "&lt;script&gt;" in html
    assert "<i>Eve</i>" not in html and "&lt;i&gt;Eve" in html
    assert 'href="http://example.org/x"' not in html


@pytest.mark.parametrize("who", [OWNER, VIEWER, COMMENTER])
async def test_no_canary_and_no_backend_id_on_any_page(rig: WebRig, who: str) -> None:
    snap = rig.snapshot.load()
    assert snap is not None
    pages = [await get(rig, "/", who)]
    pages += [await get(rig, f"/items/{p.item.key}", who) for p in snap.items]
    for html in pages:
        assert find_leaks(html) == []


async def test_links_use_public_keys_not_backend_ids(rig: WebRig) -> None:
    html = await get(rig, "/")
    links = re.findall(r'href="(/items/[^"]+)"', html)
    assert links and all(re.fullmatch(r"/items/[0-9a-f]{16}", link) for link in links)


async def test_the_unknown_key_and_a_backend_id_both_get_the_same_not_found_page(
    rig: WebRig,
) -> None:
    snap = rig.snapshot.load()
    assert snap is not None
    async with rig.client(VIEWER) as c:
        unknown = await c.get("/items/0123456789abcdef")
        raw = await c.get(f"/items/{snap.items[0].backend_id}")
        junk = await c.get("/items/%00%2e%2e")
    assert unknown.status_code == raw.status_code == junk.status_code == 404
    strip = lambda t: re.sub(r"Request id: [0-9a-f]{12}", "", t)  # noqa: E731
    assert strip(unknown.text) == strip(raw.text) == strip(junk.text)


async def test_pages_need_a_role(rig: WebRig) -> None:
    async with rig.client("stranger@example.org") as c:
        assert (await c.get("/")).status_code == 403
        assert (await c.get("/items/0123456789abcdef")).status_code == 403
    async with rig.client() as c:
        assert (await c.get("/")).status_code == 401


async def test_the_pages_need_no_script_and_send_the_security_headers(rig: WebRig) -> None:
    async with rig.client(VIEWER) as c:
        r = await c.get("/")
    assert "<script" not in r.text.lower()
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_the_cache_entry_type_is_importable() -> None:
    assert CacheEntry("r", False, None).payload is None


# ---- who sees which comments (settings reach the page) ---------------------------------------


async def test_viewers_see_the_item_but_no_comments_when_the_setting_says_so(
    tmp_path: Path,
) -> None:
    web = await populated(tmp_path, VIEWER_SEES_COMMENTS="false")
    page = f"/items/{key_of(web, 'Write the related work section')}"
    html = await get(web, page, VIEWER)
    assert "Write the related work section" in html
    assert "Please share the draft" not in html and "Comments" not in html
    assert "no comments" not in html.lower()  # not even the fact that there are none
    assert "Please share the draft" in await get(web, page, COMMENTER)


async def test_in_own_scope_a_commenter_sees_only_comments_the_ledger_gives_them(
    tmp_path: Path,
) -> None:
    web = await populated(tmp_path, COMMENT_THREAD_SCOPE="own")
    page = f"/items/{key_of(web, 'Write the related work section')}"
    assert "Please share the draft" not in await get(web, page, COMMENTER)
    web.ledger.record("c-0a1b2c3d", COMMENTER, "k", now=1)
    assert "Please share the draft" in await get(web, page, COMMENTER)
    assert "Please share the draft" not in await get(web, page, VIEWER)
    assert "Please share the draft" in await get(web, page, OWNER)
