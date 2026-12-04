"""The owner's status page (task 7.3; progress-view spec, org-backend-boundary spec)."""

import re
from dataclasses import replace
from pathlib import Path

import pytest

from org_vitrine.auth.permissions import Role, User
from org_vitrine.backend.contract import ContractReport
from org_vitrine.projection.tree import EXPOSURE_THRESHOLD
from org_vitrine.store.outbox import Status
from org_vitrine.sync.state import SyncState
from tests.support.leakscan import find_leaks
from tests.support.populated import COMMENTER, VIEWER, populated
from tests.support.webrig import OWNER, WebRig
from tests.test_sync_docs import table_after

CAM = User(COMMENTER, "Cam Commenter", Role.COMMENTER)
SAME_SITE = {"Sec-Fetch-Site": "same-origin"}
CANARY = "CANARY-STATUS-TEXT-91ab"


@pytest.fixture
async def rig(tmp_path: Path) -> WebRig:
    return (await populated(tmp_path))[0]


def key_of(rig: WebRig, title: str) -> str:
    snap = rig.snapshot.load()
    assert snap is not None
    return next(p.item.key for p in snap.items if p.item.title == title)


def held_comment(rig: WebRig, text: str = "Please check the totals") -> str:
    """A comment the worker could not place: it needs the owner."""
    comment_id = rig.comments.submit(CAM, key_of(rig, "Review the budget"), text)
    rig.outbox.claim(comment_id, now=rig.clock.now)
    rig.outbox.transition(
        comment_id, Status.NEEDS_ATTENTION, now=rig.clock.now, code="target_unsure"
    )
    return comment_id


async def get(rig: WebRig, who: str | None = OWNER, path: str = "/status"):  # type: ignore[no-untyped-def]
    async with rig.client(who) as c:
        return await c.get(path)


async def post(rig: WebRig, path: str, who: str = OWNER, **data: str):  # type: ignore[no-untyped-def]
    async with rig.client(who) as c:
        return await c.post(
            path, data={"csrf_token": rig.token_for(who), **data}, headers=SAME_SITE
        )


# ---- who may use it ---------------------------------------------------------------------------


@pytest.mark.parametrize("who", [COMMENTER, VIEWER])
async def test_other_roles_are_refused_the_page_and_every_action(rig: WebRig, who: str) -> None:
    cid = held_comment(rig)
    assert (await get(rig, who)).status_code == 403
    for path, data in (
        ("/status/sync-now", {}),
        (
            "/status/attention/reattach",
            {"comment_id": cid, "item_key": key_of(rig, "Review the budget")},
        ),
        ("/status/attention/dismiss", {"comment_id": cid}),
    ):
        assert (await post(rig, path, who, **data)).status_code == 403, path
    job = rig.outbox.get(cid)
    assert job is not None and job.status is Status.NEEDS_ATTENTION


async def test_a_visitor_who_is_not_signed_in_is_refused(rig: WebRig) -> None:
    assert (await get(rig, None)).status_code in (401, 303)


async def test_the_owner_has_a_link_to_it_and_nobody_else_does(rig: WebRig) -> None:
    assert 'href="/status"' in (await get(rig, OWNER, "/")).text
    for who in (COMMENTER, VIEWER):
        assert "/status" not in (await get(rig, who, "/")).text


# ---- what it shows ----------------------------------------------------------------------------


async def test_the_page_shows_sync_state_times_and_counts(rig: WebRig) -> None:
    rig.sync_status.record_success(
        now=rig.clock.now - 90, complete=True, next_attempt_at=rig.clock.now + 30
    )
    r = await get(rig)
    assert r.status_code == 200
    text = re.sub(r"\s+", " ", r.text)
    assert "ok" in text.lower() and "Last successful sync" in text
    meta = rig.snapshot.meta()
    assert meta is not None
    assert f"{meta.visible_count} shared items" in text
    assert "Comments waiting" in text


async def test_the_last_push_time_is_shown_once_a_comment_was_pushed(rig: WebRig) -> None:
    assert "No comment has been saved yet" in (await get(rig)).text
    cid = rig.comments.submit(CAM, key_of(rig, "Review the budget"), "hello")
    rig.outbox.claim(cid, now=rig.clock.now)
    rig.clock.now += 60
    rig.outbox.transition(cid, Status.PUSHED, now=rig.clock.now)
    text = (await get(rig)).text
    assert "No comment has been saved yet" not in text
    assert "Last comment saved" in text


async def test_the_outbox_is_listed_by_status(rig: WebRig) -> None:
    held_comment(rig)
    rig.comments.submit(CAM, key_of(rig, "Review the budget"), "second")
    text = re.sub(r"\s+", " ", (await get(rig)).text)
    assert re.search(r"queued\s*</th>|queued", text)
    counts = rig.outbox.counts()
    assert counts[Status.NEEDS_ATTENTION] == 1 and counts[Status.QUEUED] == 1
    for status in Status:
        assert status.value.replace("_", " ") in text.lower()


# ---- the wedged scenario ----------------------------------------------------------------------


async def test_a_conflict_shows_the_state_the_age_of_the_oldest_comment_and_the_steps(
    rig: WebRig,
) -> None:
    rig.comments.submit(CAM, key_of(rig, "Review the budget"), "waiting a while")
    rig.clock.now += 3 * 3600 + 120
    rig.sync_status.record_failure(
        now=rig.clock.now, state=SyncState.CONFLICT, code="conflict", next_attempt_at=None
    )
    text = re.sub(r"\s+", " ", (await get(rig)).text)
    assert "conflict" in text
    assert "oldest waiting comment" in text.lower() and "3 hours" in text
    assert "Resolve on the host, or reset the service" in text


async def test_every_state_has_recovery_steps_that_match_the_document() -> None:
    from org_vitrine.web.messages import OWNER_STEPS

    rows = {row[0].strip("`"): row[4] for row in table_after("States")}
    assert set(OWNER_STEPS) == set(SyncState)
    for state, step in OWNER_STEPS.items():
        assert rows[state.value] == step


# ---- needs attention: reattach and dismiss ----------------------------------------------------


async def test_a_held_comment_is_listed_with_its_text_and_author(rig: WebRig) -> None:
    held_comment(rig, "Please check the totals")
    text = (await get(rig)).text
    assert "Please check the totals" in text and "Cam Commenter" in text
    assert "could not be placed" in text.lower() or "no longer" in text.lower()


async def test_reattach_queues_the_comment_for_the_chosen_item_and_shows_it_as_pending(
    rig: WebRig,
) -> None:
    cid = held_comment(rig)
    other = key_of(rig, "Draft the survey instrument")
    r = await post(rig, "/status/attention/reattach", comment_id=cid, item_key=other)
    assert r.status_code == 303 and r.headers["location"].startswith("/status")
    job = rig.outbox.get(cid)
    assert job is not None and job.status is Status.QUEUED and job.item_key == other
    assert job.payload["target"]["title"] == "Draft the survey instrument"
    thread = (await get(rig, COMMENTER, f"/items/{other}")).text
    assert "Please check the totals" in thread and "Pending" in thread
    assert "Please check the totals" not in (await get(rig)).text.split("Needs attention")[-1]


async def test_reattach_to_an_item_that_does_not_exist_changes_nothing(rig: WebRig) -> None:
    cid = held_comment(rig)
    r = await post(rig, "/status/attention/reattach", comment_id=cid, item_key="0" * 16)
    assert r.status_code == 400
    assert "0" * 16 not in r.text
    job = rig.outbox.get(cid)
    assert job is not None and job.status is Status.NEEDS_ATTENTION


async def test_reattach_of_a_comment_that_is_not_held_is_refused(rig: WebRig) -> None:
    cid = rig.comments.submit(CAM, key_of(rig, "Review the budget"), "fine")
    r = await post(
        rig,
        "/status/attention/reattach",
        comment_id=cid,
        item_key=key_of(rig, "Draft the survey instrument"),
    )
    assert r.status_code == 400
    job = rig.outbox.get(cid)
    assert job is not None and job.status is Status.QUEUED


async def test_dismiss_rejects_the_comment_and_drops_its_text(rig: WebRig) -> None:
    cid = held_comment(rig, "to be dismissed")
    r = await post(rig, "/status/attention/dismiss", comment_id=cid)
    assert r.status_code == 303
    job = rig.outbox.get(cid)
    assert job is not None and job.status is Status.REJECTED and "text" not in job.payload
    assert "to be dismissed" not in (await get(rig)).text


async def test_dismiss_of_an_unknown_comment_is_a_fixed_error(rig: WebRig) -> None:
    r = await post(rig, "/status/attention/dismiss", comment_id="c-00000000")
    assert r.status_code == 400 and "c-00000000" not in r.text


async def test_reattach_and_dismiss_are_audited(rig: WebRig) -> None:
    a, b = held_comment(rig, "one"), held_comment(rig, "two")
    await post(
        rig,
        "/status/attention/reattach",
        comment_id=a,
        item_key=key_of(rig, "Draft the survey instrument"),
    )
    await post(rig, "/status/attention/dismiss", comment_id=b)
    actions = [e.action for e in rig.audit.recent(10)]
    assert "comment.reattach" in actions and "comment.dismiss" in actions


# ---- warnings ---------------------------------------------------------------------------------


def set_counts(rig: WebRig, visible: int, total: int | None) -> None:
    snap = rig.snapshot.load()
    assert snap is not None
    rows = [("inbox.org", p) for p in snap.items]
    rig.snapshot.replace(
        meta=replace(snap.meta, visible_count=visible, total_count=total), rows=rows, cache={}
    )


async def test_a_whole_file_exposure_warns_the_owner_and_no_one_else(rig: WebRig) -> None:
    set_counts(rig, EXPOSURE_THRESHOLD + 3, EXPOSURE_THRESHOLD + 3)
    assert "every item" in (await get(rig)).text.lower()
    for who in (COMMENTER, VIEWER, OWNER):
        page = (await get(rig, who, "/")).text
        assert "every item" not in page.lower()


async def test_no_exposure_warning_when_some_items_are_private(rig: WebRig) -> None:
    set_counts(rig, EXPOSURE_THRESHOLD + 3, EXPOSURE_THRESHOLD + 30)
    assert "every item" not in (await get(rig)).text.lower()


def report(boundary: str | None) -> ContractReport:
    warnings = ("write_boundary_software",) if boundary == "software" else ()
    return ContractReport((), warnings, boundary, "2026-01-15")


@pytest.mark.parametrize(
    ("boundary", "expected"),
    [
        ("software", "kernel boundary is not in force"),
        ("kernel", "enforced by the kernel"),
        (None, "did not report"),
        (f"{CANARY} /etc/passwd", "does not recognize"),
    ],
)
async def test_the_backend_write_boundary_is_shown_in_fixed_words(
    rig: WebRig, boundary: str | None, expected: str
) -> None:
    rig.ctx.backend_info.report = report(boundary)
    text = (await get(rig)).text
    assert expected in text
    assert CANARY not in text and "/etc/passwd" not in text


async def test_before_the_backend_was_checked_the_page_says_so(rig: WebRig) -> None:
    assert rig.ctx.backend_info.report is None
    assert "not been checked yet" in (await get(rig)).text


async def test_contract_problems_are_listed_as_codes(rig: WebRig) -> None:
    rig.ctx.backend_info.report = ContractReport(("keywords_mismatch",), (), "kernel", "2026-01-15")
    assert "keywords_mismatch" in (await get(rig)).text


# ---- no raw backend output --------------------------------------------------------------------


async def test_an_error_code_that_is_not_a_short_word_is_never_printed(rig: WebRig) -> None:
    rig.sync_status.record_failure(
        now=rig.clock.now,
        state=SyncState.DEGRADED,
        code=f"{CANARY} exploded in /srv/org/inbox.org",
        next_attempt_at=rig.clock.now + 60,
    )
    text = (await get(rig)).text
    assert CANARY not in text and "/srv/org" not in text and "inbox.org" not in text


async def test_the_page_leaks_nothing_private(rig: WebRig) -> None:
    held_comment(rig)
    text = (await get(rig)).text
    assert find_leaks(text) == []


# ---- sync now ---------------------------------------------------------------------------------


async def test_sync_now_asks_for_a_cycle_and_wakes_the_worker(rig: WebRig) -> None:
    woken: list[int] = []
    rig.ctx.wake_sync = lambda: woken.append(1)
    r = await post(rig, "/status/sync-now")
    assert r.status_code == 303 and "msg=sync" in r.headers["location"]
    assert woken == [1]
    assert rig.sync_status.due(now=rig.clock.now)


async def test_sync_now_twice_in_a_row_is_declined_with_a_fixed_message(rig: WebRig) -> None:
    await post(rig, "/status/sync-now")
    r = await post(rig, "/status/sync-now")
    assert r.status_code == 303
    page = (await get(rig, OWNER, r.headers["location"])).text
    assert "wait" in page.lower()


# ---- the audit list ---------------------------------------------------------------------------


async def test_role_changes_are_in_the_audit_list_with_the_previous_and_new_role(
    rig: WebRig,
) -> None:
    rig.people.set_role(actor=OWNER, email=VIEWER, role=Role.COMMENTER)
    text = re.sub(r"\s+", " ", (await get(rig)).text)
    assert VIEWER in text and "viewer" in text and "commenter" in text


# ---- the formatting helper --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("seconds", "words"),
    [
        (5, "less than a minute"),
        (60, "1 minute"),
        (600, "10 minutes"),
        (3600, "1 hour"),
        (7300, "2 hours"),
        (90000, "1 day"),
        (300000, "3 days"),
    ],
)
def test_ages_are_in_plain_words(seconds: int, words: str) -> None:
    from org_vitrine.web.pages import _age

    assert _age(seconds) == words
