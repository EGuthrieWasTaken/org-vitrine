"""A renamed item's old address shows the fixed "moved" page (org-sync spec, "Renamed item").

An item's page address comes from its backend id, which changes when the item is renamed or
refiled. The new address shows the item with its comments. The old one is not the plain not-found
page, because a person who followed an old link should be told to look again from the list. Only
keys that were once shown to someone are remembered, so a made-up address is still just "not found".
"""

import re
from pathlib import Path

import pytest

from org_vitrine.sync.state import SyncState
from tests.support.fixtures import TASK_FILE
from tests.support.populated import COMMENTER, VIEWER, populated
from tests.support.sync_rig import Rig
from tests.support.webrig import OWNER, WebRig

OLD = "Write the related work section"
NEW = "Write the related work chapter"
COMMENT = "Please share the draft before Friday."
MOVED = "no longer at this address"


@pytest.fixture
async def both(tmp_path: Path) -> tuple[WebRig, Rig]:
    return await populated(tmp_path)


def key_of(rig: WebRig, title: str) -> str | None:
    snap = rig.snapshot.load()
    assert snap is not None
    return next((p.item.key for p in snap.items if p.item.title == title), None)


async def get(rig: WebRig, path: str, who: str = VIEWER) -> tuple[int, str]:
    async with rig.client(who) as client:
        response = await client.get(path)
    return response.status_code, re.sub(r"Request id: [0-9a-f]+", "Request id: -", response.text)


async def rename(web: WebRig, sync: Rig) -> str:
    """The owner renames the item in Emacs and the next cycle reads it. Returns the old key."""
    old_key = key_of(web, OLD)
    assert old_key is not None
    sync.fake.laptop_edit(TASK_FILE, sync.fake.remote[TASK_FILE].replace(OLD, NEW))
    sync.now += 120
    await sync.cycle.run()
    return old_key


async def test_the_new_address_shows_the_item_with_its_comments(
    both: tuple[WebRig, Rig],
) -> None:
    web, sync = both
    await rename(web, sync)
    new_key = key_of(web, NEW)
    assert new_key is not None and key_of(web, OLD) is None
    status, html = await get(web, f"/items/{new_key}")
    assert status == 200 and NEW in html and COMMENT in html


async def test_the_old_address_shows_the_fixed_moved_page(both: tuple[WebRig, Rig]) -> None:
    web, sync = both
    old_key = await rename(web, sync)
    status, html = await get(web, f"/items/{old_key}")
    assert status == 404 and MOVED in html
    assert OLD not in html and NEW not in html  # the page says nothing about the item


async def test_the_moved_page_is_the_same_for_every_role(both: tuple[WebRig, Rig]) -> None:
    web, sync = both
    old_key = await rename(web, sync)
    pages = {who: await get(web, f"/items/{old_key}", who) for who in (OWNER, VIEWER, COMMENTER)}
    assert len(set(pages.values())) == 1


async def test_an_address_that_never_belonged_to_an_item_is_still_plain_not_found(
    both: tuple[WebRig, Rig],
) -> None:
    web, sync = both
    await rename(web, sync)
    status, html = await get(web, "/items/neverexisted")
    assert status == 404 and MOVED not in html and "nothing at this address" in html


async def test_a_backend_id_is_never_a_remembered_address(both: tuple[WebRig, Rig]) -> None:
    web, _sync = both
    snap = web.snapshot.load()
    assert snap is not None
    backend_id = next(p.backend_id for p in snap.items if p.item.title == OLD)
    status, html = await get(web, f"/items/{backend_id}")
    assert status == 404 and MOVED not in html


async def test_a_remembered_address_survives_a_restart_and_holds_no_private_text(
    both: tuple[WebRig, Rig],
) -> None:
    web, sync = both
    old_key = await rename(web, sync)
    rows = web.db.query("SELECT key FROM published_keys")
    assert old_key in {r["key"] for r in rows}
    columns = {r["name"] for r in web.db.query("PRAGMA table_info(published_keys)")}
    assert columns == {"key", "first_seen"}  # a key and a time: no title, no path, no id


async def test_a_moved_item_refuses_a_comment_like_any_missing_item(
    both: tuple[WebRig, Rig],
) -> None:
    web, sync = both
    old_key = await rename(web, sync)
    data = {"text": "Hello", "csrf_token": web.token_for(COMMENTER)}
    async with web.client(COMMENTER) as client:
        response = await client.post(
            f"/items/{old_key}/comments", data=data, headers={"Sec-Fetch-Site": "same-origin"}
        )
    assert response.status_code == 404
    assert web.db.query("SELECT COUNT(*) AS n FROM outbox WHERE status = 'queued'")[0]["n"] == 0


async def test_a_non_owner_gets_plain_not_found_while_the_backend_does_not_match(
    both: tuple[WebRig, Rig],
) -> None:
    web, sync = both
    old_key = await rename(web, sync)
    web.sync_status.record_failure(
        now=web.clock.now,
        state=SyncState.MISCONFIGURED,
        code="contract_mismatch",
        next_attempt_at=None,
    )
    status, html = await get(web, f"/items/{old_key}", VIEWER)
    assert status == 404 and MOVED not in html and "nothing at this address" in html
