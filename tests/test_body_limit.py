"""A request body over the limit is refused with a fixed page before anything reads it all."""

from pathlib import Path

import pytest

from org_vitrine.web.limits import MAX_BODY_BYTES
from tests.support.populated import COMMENTER, populated
from tests.support.webrig import OWNER, WebRig

SAME_SITE = {"Sec-Fetch-Site": "same-origin"}


@pytest.fixture
async def rig(tmp_path: Path) -> WebRig:
    return (await populated(tmp_path))[0]


def key_of(rig: WebRig, title: str) -> str:
    snap = rig.snapshot.load()
    assert snap is not None
    return next(p.item.key for p in snap.items if p.item.title == title)


async def test_an_oversized_form_is_refused_with_the_fixed_page_and_nothing_is_queued(
    rig: WebRig,
) -> None:
    key = key_of(rig, "Review the budget")
    async with rig.client(COMMENTER) as c:
        r = await c.post(
            f"/items/{key}/comments",
            data={"csrf_token": rig.token_for(COMMENTER), "text": "x" * (MAX_BODY_BYTES + 1)},
            headers=SAME_SITE,
        )
    assert r.status_code == 413 and "too large" in r.text.lower()
    assert r.headers["x-request-id"] in r.text
    assert rig.outbox.waiting_count() == 0


async def test_a_declared_length_over_the_limit_is_refused_even_if_the_body_is_short(
    rig: WebRig,
) -> None:
    async with rig.client(OWNER) as c:
        r = await c.post(
            "/status/sync-now",
            content=b"csrf_token=x",
            headers={
                **SAME_SITE,
                "Content-Type": "application/x-www-form-urlencoded",
                "Content-Length": str(MAX_BODY_BYTES * 10),
            },
        )
    assert r.status_code == 413


async def test_a_streamed_body_without_a_length_is_cut_off_at_the_limit(rig: WebRig) -> None:
    async def chunks():  # type: ignore[no-untyped-def]
        for _ in range(MAX_BODY_BYTES // 1000 + 5):
            yield b"a=" + b"x" * 998 + b"&"

    async with rig.client(OWNER) as c:
        r = await c.post(
            "/status/sync-now",
            content=chunks(),
            headers={**SAME_SITE, "Content-Type": "application/x-www-form-urlencoded"},
        )
    assert r.status_code == 413


async def test_a_form_under_the_cap_is_judged_by_the_comment_rules_not_the_cap(
    rig: WebRig,
) -> None:
    key = key_of(rig, "Review the budget")
    async with rig.client(COMMENTER) as c:
        fits = await c.post(
            f"/items/{key}/comments",
            data={"csrf_token": rig.token_for(COMMENTER), "text": "x" * 1900},
            headers=SAME_SITE,
        )
        long = await c.post(
            f"/items/{key}/comments",
            data={"csrf_token": rig.token_for(COMMENTER), "text": "x" * 19_000},
            headers=SAME_SITE,
        )
    assert fits.status_code == 303
    assert long.status_code == 400 and "too long" in long.text.lower()


def test_the_limit_leaves_room_for_the_longest_comment_even_when_percent_encoded() -> None:
    from org_vitrine.web.views import RAW_TEXT_LIMIT

    assert MAX_BODY_BYTES >= RAW_TEXT_LIMIT * 9
