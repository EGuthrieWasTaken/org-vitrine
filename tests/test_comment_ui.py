"""The comment form and thread (task 8.6, advisor-comments spec)."""

import re
from pathlib import Path

import httpx
import pytest

from org_vitrine.auth.permissions import Role
from org_vitrine.store.outbox import Status
from tests.support.leakscan import find_leaks
from tests.support.populated import COMMENTER, VIEWER, populated
from tests.support.routes import api_routes
from tests.support.sync_rig import Rig
from tests.support.webrig import OWNER, WebRig

SAME_SITE = {"Sec-Fetch-Site": "same-origin"}


def key_of(web: WebRig, title: str) -> str:
    snap = web.snapshot.load()
    assert snap is not None
    return next(p.item.key for p in snap.items if p.item.title == title)


async def page(web: WebRig, path: str, who: str) -> httpx.Response:
    async with web.client(who) as c:
        return await c.get(path)


async def send(
    web: WebRig, who: str, key: str, text: str, *, headers: dict[str, str] | None = None
) -> httpx.Response:
    data = {"csrf_token": web.token_for(who), "text": text}
    async with web.client(who) as c:
        return await c.post(f"/items/{key}/comments", data=data, headers=headers or SAME_SITE)


@pytest.fixture
async def both(tmp_path: Path) -> tuple[WebRig, Rig]:
    return await populated(tmp_path)


# ---- the form ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("who", "offered"), [(COMMENTER, True), (OWNER, True), (VIEWER, False)])
async def test_the_form_is_offered_to_commenters_and_the_owner_only(
    both: tuple[WebRig, Rig], who: str, offered: bool
) -> None:
    web, _ = both
    html = (await page(web, f"/items/{key_of(web, 'Review the budget')}", who)).text
    assert ("<textarea" in html) is offered
    assert ('name="csrf_token"' in html) is offered
    if offered:
        assert web.token_for(who) in html


async def test_the_form_is_not_offered_on_an_archived_item(both: tuple[WebRig, Rig]) -> None:
    web, _ = both
    html = (await page(web, f"/items/{key_of(web, 'Collect interview data')}", COMMENTER)).text
    assert "<textarea" not in html and "comments are closed" in html.lower()


async def test_the_form_works_without_script_and_names_its_limits(both: tuple[WebRig, Rig]) -> None:
    web, _ = both
    html = (await page(web, f"/items/{key_of(web, 'Review the budget')}", COMMENTER)).text
    assert "<script" not in html.lower()
    assert 'for="comment-text"' in html and 'id="comment-text"' in html
    assert "2000" in html  # the limit is stated before it is hit


# ---- sending -----------------------------------------------------------------------------------


async def test_sending_a_comment_shows_it_as_pending_to_its_author(
    both: tuple[WebRig, Rig],
) -> None:
    web, _ = both
    key = key_of(web, "Review the budget")
    r = await send(web, COMMENTER, key, "Please share the draft")
    assert r.status_code == 303 and r.headers["location"].startswith(f"/items/{key}")
    html = (await page(web, f"/items/{key}", COMMENTER)).text
    assert "Please share the draft" in html and "Pending" in html
    assert "Cam Commenter" in html
    (job,) = web.outbox.open_jobs()
    assert job.author_email == COMMENTER and job.status is Status.QUEUED


async def test_a_pending_comment_is_not_shown_twice_once_the_file_has_it(
    both: tuple[WebRig, Rig],
) -> None:
    web, sync = both
    key = key_of(web, "Review the budget")
    await send(web, COMMENTER, key, "Please share the draft")
    from org_vitrine.projection.visibility import VisibilityConfig
    from org_vitrine.sync.comment_writer import CommentWriter
    from tests.support.sync_rig import CFG

    writer = CommentWriter(
        reader=sync.reader, writer=sync.writer, outbox=web.outbox, cfg=CFG, clock=lambda: sync.now
    )
    assert isinstance(CFG, VisibilityConfig)
    await writer.drain()
    sync.now += 5
    await sync.cycle.run()  # the read now shows the note, before the outbox row is confirmed
    html = (await page(web, f"/items/{key}", COMMENTER)).text
    assert html.count("Please share the draft") == 1
    writer.reconcile(web.snapshot.load())
    html = (await page(web, f"/items/{key}", COMMENTER)).text
    assert html.count("Please share the draft") == 1 and "Pending" not in html


async def test_a_held_comment_tells_its_author_it_is_waiting_for_the_owner(
    both: tuple[WebRig, Rig],
) -> None:
    web, _ = both
    key = key_of(web, "Review the budget")
    await send(web, COMMENTER, key, "Held text")
    (job,) = web.outbox.open_jobs()
    web.outbox.claim(job.comment_id, now=1)
    web.outbox.transition(job.comment_id, Status.NEEDS_ATTENTION, now=2, code="target_unsure")
    html = (await page(web, f"/items/{key}", COMMENTER)).text
    assert "Held text" in html and "waiting for the owner" in html.lower()
    assert "target_unsure" not in html  # the code is for the owner only


@pytest.mark.parametrize(
    ("text", "expected", "kept"),
    [
        ("   ", "write something", None),
        ("x" * 2001, "too long", "x" * 2001),
        ("\n".join("a" * 31), "too many lines", "a\na\na\na"),
    ],
)
async def test_a_refused_comment_gets_a_plain_message_and_keeps_its_text(
    both: tuple[WebRig, Rig], text: str, expected: str, kept: str | None
) -> None:
    web, _ = both
    key = key_of(web, "Review the budget")
    r = await send(web, COMMENTER, key, text)
    assert r.status_code == 400 and expected in r.text.lower()
    assert "<textarea" in r.text
    if kept:
        assert kept in r.text  # the form keeps what the person wrote
    assert not web.outbox.open_jobs()


async def test_a_limit_reached_is_explained_in_fixed_words(tmp_path: Path) -> None:
    web, _ = await populated(tmp_path, COMMENT_RATE_PER_HOUR="1")
    key = key_of(web, "Review the budget")
    assert (await send(web, COMMENTER, key, "one")).status_code == 303
    r = await send(web, COMMENTER, key, "two")
    assert r.status_code == 400 and "try again later" in r.text.lower()
    assert len(web.outbox.open_jobs()) == 1


async def test_the_comment_text_is_escaped_everywhere_it_is_shown(both: tuple[WebRig, Rig]) -> None:
    web, _ = both
    key = key_of(web, "Review the budget")
    nasty = "<script>alert(1)</script> [x](javascript:alert(1)) <b>bold</b>"
    await send(web, COMMENTER, key, nasty)
    html = (await page(web, f"/items/{key}", COMMENTER)).text
    assert "<script>alert" not in html and "<b>bold</b>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    refused = await send(web, COMMENTER, key, nasty + "x" * 2001)
    assert "<script>alert" not in refused.text  # the kept draft is escaped too


# ---- who may send ------------------------------------------------------------------------------


async def test_a_viewer_cannot_send(both: tuple[WebRig, Rig]) -> None:
    web, _ = both
    r = await send(web, VIEWER, key_of(web, "Review the budget"), "hello")
    assert r.status_code == 403 and not web.outbox.open_jobs()


async def test_a_stranger_cannot_send(both: tuple[WebRig, Rig]) -> None:
    web, _ = both
    r = await send(web, "stranger@example.org", key_of(web, "Review the budget"), "hello")
    assert r.status_code == 403 and not web.outbox.open_jobs()


async def test_an_archived_item_refuses_comments(both: tuple[WebRig, Rig]) -> None:
    web, _ = both
    r = await send(web, COMMENTER, key_of(web, "Collect interview data"), "hello")
    assert r.status_code == 400 and "closed" in r.text.lower() and not web.outbox.open_jobs()


@pytest.mark.parametrize("key", ["0123456789abcdef", "o_0123456789", "x" * 300])
async def test_an_unknown_item_gets_the_fixed_not_found_page(
    both: tuple[WebRig, Rig], key: str
) -> None:
    web, _ = both
    r = await send(web, COMMENTER, key, "hello")
    assert r.status_code == 404 and not web.outbox.open_jobs()


async def test_a_request_without_the_forgery_token_is_refused(both: tuple[WebRig, Rig]) -> None:
    web, _ = both
    key = key_of(web, "Review the budget")
    async with web.client(COMMENTER) as c:
        no_token = await c.post(f"/items/{key}/comments", data={"text": "x"}, headers=SAME_SITE)
        wrong = await c.post(
            f"/items/{key}/comments", data={"text": "x", "csrf_token": "0" * 64}, headers=SAME_SITE
        )
        other_user = await c.post(
            f"/items/{key}/comments",
            data={"text": "x", "csrf_token": web.token_for(OWNER)},
            headers=SAME_SITE,
        )
        cross = await c.post(
            f"/items/{key}/comments",
            data={"text": "x", "csrf_token": web.token_for(COMMENTER)},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        bare = await c.post(
            f"/items/{key}/comments",
            data={"text": "x", "csrf_token": web.token_for(COMMENTER)},
        )
    assert [r.status_code for r in (no_token, wrong, other_user, cross, bare)] == [403] * 5
    assert not web.outbox.open_jobs()


async def test_the_form_cannot_choose_the_author_the_role_or_the_target(
    both: tuple[WebRig, Rig],
) -> None:
    web, _ = both
    key = key_of(web, "Review the budget")
    data = {
        "csrf_token": web.token_for(COMMENTER),
        "text": "hello",
        "author": "The Owner",
        "role": "owner",
        "item": key_of(web, "Research Project Alpha"),
        "comment_id": "c-deadbeef",
    }
    async with web.client(COMMENTER) as c:
        r = await c.post(f"/items/{key}/comments", data=data, headers=SAME_SITE)
    assert r.status_code == 303
    (job,) = web.outbox.open_jobs()
    assert job.comment_id != "c-deadbeef" and job.item_key == key
    assert job.payload["author"] == "Cam Commenter" and job.payload["role"] == "commenter"


# ---- who sees pending comments ---------------------------------------------------------------


async def test_in_a_shared_thread_everyone_sees_a_pending_comment(both: tuple[WebRig, Rig]) -> None:
    web, _ = both
    key = key_of(web, "Review the budget")
    await send(web, COMMENTER, key, "visible to all")
    for who in (VIEWER, OWNER, COMMENTER):
        assert "visible to all" in (await page(web, f"/items/{key}", who)).text


async def test_in_an_own_thread_only_the_author_and_the_owner_see_it(tmp_path: Path) -> None:
    web, _ = await populated(tmp_path, COMMENT_THREAD_SCOPE="own")
    web.people.add(actor=OWNER, email="sam@example.org", display_name="Sam", role=Role.COMMENTER)
    key = key_of(web, "Review the budget")
    await send(web, COMMENTER, key, "private to cam")
    assert "private to cam" in (await page(web, f"/items/{key}", COMMENTER)).text
    assert "private to cam" in (await page(web, f"/items/{key}", OWNER)).text
    assert "private to cam" not in (await page(web, f"/items/{key}", "sam@example.org")).text
    assert "private to cam" not in (await page(web, f"/items/{key}", VIEWER)).text


# ---- nothing else is writable ----------------------------------------------------------------


async def test_there_is_no_way_to_edit_delete_or_change_anything_else(
    both: tuple[WebRig, Rig],
) -> None:
    web, _ = both
    routes = [(r.path, sorted(r.methods)) for r in api_routes(web.app)]
    post_paths = {path for path, methods in routes if "POST" in methods}
    assert {p for p in post_paths if p.startswith("/items")} == {"/items/{key}/comments"}
    for _path, methods in routes:
        assert not set(methods) & {"PUT", "PATCH", "DELETE"}
    html = (await page(web, f"/items/{key_of(web, 'Write the related work section')}", OWNER)).text
    assert not re.search(r"(?i)\b(edit|delete|remove)\b", html.split("Comments")[1])


async def test_pages_with_a_thread_leak_nothing(both: tuple[WebRig, Rig]) -> None:
    web, _ = both
    key = key_of(web, "Write the related work section")
    await send(web, COMMENTER, key, "hello")
    for who in (OWNER, COMMENTER, VIEWER):
        assert find_leaks((await page(web, f"/items/{key}", who)).text) == []


async def test_a_renamed_commenter_still_sees_their_own_comments_in_an_own_thread(
    tmp_path: Path,
) -> None:
    from org_vitrine.sync.comment_writer import CommentWriter
    from org_vitrine.sync.step import SyncStep
    from tests.support.sync_rig import CFG

    web, sync = await populated(tmp_path, COMMENT_THREAD_SCOPE="own")
    key = key_of(web, "Review the budget")
    await send(web, COMMENTER, key, "written before the rename")
    writer = CommentWriter(
        reader=sync.reader, writer=sync.writer, outbox=web.outbox, cfg=CFG, clock=lambda: sync.now
    )
    step = SyncStep(
        comments=writer, cycle=sync.cycle, outbox=web.outbox, snapshot=web.snapshot,
        clock=lambda: sync.now,
    )  # fmt: skip
    sync.now += 5
    await step()
    web.people.set_display_name(actor=OWNER, email=COMMENTER, display_name="Cam Renamed")
    html = (await page(web, f"/items/{key}", COMMENTER)).text
    assert "written before the rename" in html  # attributed by email, not by name
    assert "Cam Commenter" in html  # the file still names the author as it was written
