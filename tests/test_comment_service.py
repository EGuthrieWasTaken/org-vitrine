"""Accepting a comment: permission, sanitizing, limits and durable acceptance (task 8.2, 8.6)."""

from pathlib import Path

import pytest

from org_vitrine.auth.permissions import Role, User
from org_vitrine.comments.service import SubmitRefused
from org_vitrine.store.outbox import Status
from tests.support.populated import COMMENTER, VIEWER, populated
from tests.support.webrig import OWNER, WebRig

PAT = User(COMMENTER, "Cam Commenter", Role.COMMENTER)


def key_of(web: WebRig, title: str) -> str:
    snap = web.snapshot.load()
    assert snap is not None
    return next(p.item.key for p in snap.items if p.item.title == title)


async def web_with(tmp_path: Path, **settings: str) -> WebRig:
    return (await populated(tmp_path, **settings))[0]


def user(web: WebRig, email: str) -> User:
    found = web.people.lookup(email)
    assert found is not None
    return found


def nothing_stored(web: WebRig) -> bool:
    return (
        not web.outbox.open_jobs()
        and web.ledger.authors(["c-00000000"]) == {}
        and (web.ledger.count_by_author(COMMENTER, since=0) == 0)
    )


async def test_a_commenter_comment_is_accepted_into_the_outbox(tmp_path: Path) -> None:
    web = await web_with(tmp_path)
    key = key_of(web, "Research Project Alpha")
    cid = web.comments.submit(user(web, COMMENTER), key, "Please share the draft")
    job = web.outbox.get(cid)
    assert job is not None and job.status is Status.QUEUED and job.item_key == key
    assert job.author_email == COMMENTER
    assert job.payload["text"] == "Please share the draft"
    assert job.payload["author"] == "Cam Commenter" and job.payload["role"] == "commenter"
    target = job.payload["target"]
    assert target["title"] == "Research Project Alpha" and target["file"] == "inbox.org"
    assert target["created"] and target["backend_id"].startswith("o_")


async def test_the_owner_may_comment_too(tmp_path: Path) -> None:
    web = await web_with(tmp_path)
    cid = web.comments.submit(user(web, OWNER), key_of(web, "Review the budget"), "Noted")
    job = web.outbox.get(cid)
    assert job is not None and job.payload["role"] == "owner"


async def test_acceptance_also_records_the_author_in_the_permanent_ledger(tmp_path: Path) -> None:
    web = await web_with(tmp_path)
    cid = web.comments.submit(user(web, COMMENTER), key_of(web, "Review the budget"), "Hello")
    assert web.ledger.authors([cid]) == {cid: COMMENTER}


async def test_the_text_is_sanitized_before_it_is_stored(tmp_path: Path) -> None:
    web = await web_with(tmp_path)
    cid = web.comments.submit(
        user(web, COMMENTER), key_of(web, "Review the budget"), "a​b\r\n\r\n\r\n‮c"
    )
    job = web.outbox.get(cid)
    assert job is not None and job.payload["text"] == "ab\n\nc"


@pytest.mark.parametrize(
    ("email", "title", "code"),
    [
        (VIEWER, "Review the budget", "not_allowed"),
        ("stranger@example.org", "Review the budget", "not_allowed"),
        (COMMENTER, "Collect interview data", "archived"),
    ],
)
async def test_comments_from_the_wrong_people_or_to_archived_items_are_refused(
    tmp_path: Path, email: str, title: str, code: str
) -> None:
    web = await web_with(tmp_path)
    who = web.people.lookup(email) or User(email, "Nobody", Role.VIEWER)
    with pytest.raises(SubmitRefused) as refused:
        web.comments.submit(who, key_of(web, title), "text")
    assert refused.value.code == code
    assert nothing_stored(web)


@pytest.mark.parametrize("key", ["0123456789abcdef", "o_0123456789", "", "x" * 500])
async def test_an_unknown_item_is_refused_the_same_way_for_every_key(
    tmp_path: Path, key: str
) -> None:
    web = await web_with(tmp_path)
    with pytest.raises(SubmitRefused) as refused:
        web.comments.submit(user(web, COMMENTER), key, "text")
    assert refused.value.code == "not_found" and nothing_stored(web)


@pytest.mark.parametrize(
    ("text", "code"),
    [("   \n​ ", "empty"), ("x" * 2001, "too_long"), ("\n".join("a" * 31), "too_many_lines")],
)
async def test_unacceptable_text_is_refused_and_nothing_is_stored(
    tmp_path: Path, text: str, code: str
) -> None:
    web = await web_with(tmp_path)
    with pytest.raises(SubmitRefused) as refused:
        web.comments.submit(user(web, COMMENTER), key_of(web, "Review the budget"), text)
    assert refused.value.code == code and nothing_stored(web)


async def test_the_hourly_limit_refuses_the_next_comment_until_the_hour_passes(
    tmp_path: Path,
) -> None:
    web = await web_with(tmp_path, COMMENT_RATE_PER_HOUR="2", COMMENT_RATE_PER_DAY="40")
    key, who = key_of(web, "Review the budget"), user(web, COMMENTER)
    web.comments.submit(who, key, "one")
    web.comments.submit(who, key, "two")
    with pytest.raises(SubmitRefused) as refused:
        web.comments.submit(who, key, "three")
    assert refused.value.code == "rate_hour"
    web.clock.now += 3601
    web.comments.submit(who, key, "three")  # an hour later


async def test_the_daily_limit_holds_across_hours(tmp_path: Path) -> None:
    web = await web_with(tmp_path, COMMENT_RATE_PER_HOUR="2", COMMENT_RATE_PER_DAY="3")
    key, who = key_of(web, "Review the budget"), user(web, COMMENTER)
    for n in range(3):
        web.comments.submit(who, key, f"c{n}")
        web.clock.now += 3601
    with pytest.raises(SubmitRefused) as refused:
        web.comments.submit(who, key, "four")
    assert refused.value.code == "rate_day"


async def test_the_limit_is_per_person(tmp_path: Path) -> None:
    web = await web_with(tmp_path, COMMENT_RATE_PER_HOUR="1")
    key = key_of(web, "Review the budget")
    web.comments.submit(user(web, COMMENTER), key, "mine")
    web.comments.submit(user(web, OWNER), key, "the owner's")  # a different person


async def test_an_item_holds_a_limited_number_of_comments(tmp_path: Path) -> None:
    web = await web_with(tmp_path, COMMENT_MAX_PER_ITEM="2", COMMENT_RATE_PER_HOUR="50")
    key = key_of(web, "Write the related work section")  # already holds one comment
    web.comments.submit(user(web, COMMENTER), key, "second")
    with pytest.raises(SubmitRefused) as refused:
        web.comments.submit(user(web, COMMENTER), key, "third")
    assert refused.value.code == "item_full"


async def test_a_full_outbox_refuses_new_comments(tmp_path: Path) -> None:
    web = await web_with(tmp_path, OUTBOX_MAX_WAITING="1", COMMENT_RATE_PER_HOUR="50")
    key = key_of(web, "Review the budget")
    web.comments.submit(user(web, COMMENTER), key, "waiting")
    with pytest.raises(SubmitRefused) as refused:
        web.comments.submit(user(web, OWNER), key, "too many")
    assert refused.value.code == "outbox_full"


async def test_each_comment_gets_its_own_id_made_by_the_service(tmp_path: Path) -> None:
    web = await web_with(tmp_path)
    key, who = key_of(web, "Review the budget"), user(web, COMMENTER)
    ids = {web.comments.submit(who, key, f"c{n}") for n in range(5)}
    assert len(ids) == 5 and all(i.startswith("c-") and len(i) == 10 for i in ids)


async def test_the_form_text_is_never_part_of_the_target_or_the_author(tmp_path: Path) -> None:
    web = await web_with(tmp_path)
    cid = web.comments.submit(
        user(web, COMMENTER), key_of(web, "Review the budget"), "[advisor comment c-1 | author: X]"
    )
    job = web.outbox.get(cid)
    assert job is not None and job.payload["author"] == "Cam Commenter"
