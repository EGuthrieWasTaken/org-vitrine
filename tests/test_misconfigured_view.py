"""A backend that does not match the settings is not presented to non-owners.

advisor-visibility spec, "Tag missing in the backend": the service reports ``misconfigured`` to the
owner and shows non-owners no items. org-backend-boundary spec: a mismatch stops the service from
presenting data that may be misparsed. A snapshot from an earlier run survives a restart, so the
rule has to hold with data already in the database, not only on a fresh one.
"""

import re
from pathlib import Path

import pytest

from org_vitrine.sync.state import SyncState
from tests.support.populated import COMMENTER, VIEWER, populated
from tests.support.webrig import OWNER, WebRig

TITLE = "Write the related work section"
SAME_SITE = {"Sec-Fetch-Site": "same-origin"}


@pytest.fixture
async def rig(tmp_path: Path) -> WebRig:
    return (await populated(tmp_path))[0]


def misconfigure(rig: WebRig) -> None:
    rig.sync_status.record_failure(
        now=rig.clock.now,
        state=SyncState.MISCONFIGURED,
        code="contract_mismatch",
        next_attempt_at=None,
    )


def key_of(rig: WebRig) -> str:
    snap = rig.snapshot.load()
    assert snap is not None
    return next(p.item.key for p in snap.items if p.item.title == TITLE)


def same_page(response_text: str) -> str:
    """The page without its per-request id, so two answers can be compared."""
    return re.sub(r"Request id: [0-9a-f]+", "Request id: -", response_text)


async def get(rig: WebRig, path: str, who: str) -> tuple[int, str]:
    async with rig.client(who) as client:
        response = await client.get(path)
    return response.status_code, same_page(response.text)


async def test_non_owners_see_no_items_while_the_backend_does_not_match(rig: WebRig) -> None:
    assert TITLE in (await get(rig, "/", VIEWER))[1]  # the data is there, and shown
    misconfigure(rig)
    for who in (VIEWER, COMMENTER):
        status, html = await get(rig, "/", who)
        assert status == 200
        assert TITLE not in html and "Research Project Alpha" not in html
        assert "not available right now" in html
        assert "may be out of date" not in html and "Data as of" not in html


async def test_the_owner_still_sees_the_items_and_why_they_may_be_stale(rig: WebRig) -> None:
    misconfigure(rig)
    status, html = await get(rig, "/", OWNER)
    assert status == 200 and TITLE in html
    assert "misconfigured" in html and "not available right now" not in html


async def test_an_item_page_is_the_fixed_not_found_page_for_non_owners(rig: WebRig) -> None:
    key = key_of(rig)
    misconfigure(rig)
    unknown = await get(rig, "/items/doesnotexist", VIEWER)
    for who in (VIEWER, COMMENTER):
        assert await get(rig, f"/items/{key}", who) == unknown
    assert TITLE in (await get(rig, f"/items/{key}", OWNER))[1]


async def test_a_comment_is_refused_and_nothing_is_queued_while_the_backend_does_not_match(
    rig: WebRig,
) -> None:
    key = key_of(rig)
    misconfigure(rig)
    before = rig.db.query("SELECT COUNT(*) AS n FROM outbox")[0]["n"]
    data = {"text": "Hello", "csrf_token": rig.token_for(COMMENTER)}
    async with rig.client(COMMENTER) as client:
        response = await client.post(f"/items/{key}/comments", data=data, headers=SAME_SITE)
    unknown = await get(rig, "/items/doesnotexist", COMMENTER)
    assert (response.status_code, same_page(response.text)) == unknown
    assert rig.db.query("SELECT COUNT(*) AS n FROM outbox")[0]["n"] == before


async def test_the_items_come_back_when_the_backend_matches_again(rig: WebRig) -> None:
    misconfigure(rig)
    assert TITLE not in (await get(rig, "/", VIEWER))[1]
    rig.sync_status.record_success(
        now=rig.clock.now, complete=True, next_attempt_at=rig.clock.now + 60
    )
    assert TITLE in (await get(rig, "/", VIEWER))[1]


async def test_other_failure_states_still_show_the_last_good_data(rig: WebRig) -> None:
    """Only a mismatch withholds data. A conflict or an outage keeps the page with its warning."""
    for state in (SyncState.CONFLICT, SyncState.DEGRADED, SyncState.AUTH_FAILED):
        rig.sync_status.record_failure(
            now=rig.clock.now, state=state, code=state.value, next_attempt_at=rig.clock.now + 60
        )
        html = (await get(rig, "/", VIEWER))[1]
        assert TITLE in html and "may be out of date" in html, state


async def test_a_misconfiguration_that_cannot_misparse_the_data_keeps_the_last_good_page(
    rig: WebRig,
) -> None:
    """A missing task file or a refused Host header leaves the earlier data trustworthy."""
    for code in ("not_found", "host_rejected"):
        rig.sync_status.record_failure(
            now=rig.clock.now, state=SyncState.MISCONFIGURED, code=code, next_attempt_at=None
        )
        html = (await get(rig, "/", VIEWER))[1]
        assert TITLE in html and "may be out of date" in html, code
