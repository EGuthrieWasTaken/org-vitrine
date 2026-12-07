"""The owner-only settings page (task 6.4, advisor-access spec)."""

import re
from pathlib import Path

import httpx
import pytest

from org_vitrine.auth.permissions import Role
from tests.support.webrig import OWNER, WebRig

SAME_SITE = {"Sec-Fetch-Site": "same-origin"}


@pytest.fixture
def rig(tmp_path: Path) -> WebRig:
    rig = WebRig(tmp_path)
    rig.people.add(
        actor=OWNER, email="cam@example.org", display_name="Cam Commenter", role=Role.COMMENTER
    )
    rig.people.add(
        actor=OWNER, email="vera@example.org", display_name="Vera Viewer", role=Role.VIEWER
    )
    return rig


async def post(rig: WebRig, who: str, path: str, **fields: str) -> httpx.Response:
    data = {"csrf_token": rig.token_for(who), **fields}
    async with rig.client(who) as c:
        return await c.post(path, data=data, headers=SAME_SITE)


def roles(rig: WebRig) -> dict[str, str]:
    return {p.email: p.role.value for p in rig.people.list()}


# ---- who may open it -------------------------------------------------------------------------


async def test_the_owner_sees_the_people_and_the_audit_list(rig: WebRig) -> None:
    async with rig.client(OWNER) as c:
        r = await c.get("/settings")
    assert r.status_code == 200
    for expected in ("cam@example.org", "Cam Commenter", "vera@example.org", "role.add"):
        assert expected in r.text


@pytest.mark.parametrize(
    "who", ["cam@example.org", "vera@example.org", "stranger@example.org", None]
)
async def test_nobody_else_can_open_it(rig: WebRig, who: str | None) -> None:
    async with rig.client(who) as c:
        r = await c.get("/settings")
    assert r.status_code in (401, 403)
    assert "cam@example.org" not in r.text and "vera@example.org" not in r.text


@pytest.mark.parametrize("who", ["cam@example.org", "vera@example.org", "stranger@example.org"])
async def test_nobody_else_can_change_roles(rig: WebRig, who: str) -> None:
    before = roles(rig)
    for path, fields in (
        (
            "/settings/people/add",
            {"email": "x@example.org", "display_name": "X Person", "role": "viewer"},
        ),
        ("/settings/people/role", {"email": "vera@example.org", "role": "commenter"}),
        ("/settings/people/name", {"email": "vera@example.org", "display_name": "Renamed"}),
        ("/settings/people/remove", {"email": "vera@example.org"}),
    ):
        r = await post(rig, who, path, **fields)
        assert r.status_code == 403, path
    assert roles(rig) == before
    assert rig.people.list()[-1].display_name != "Renamed"


async def test_a_post_without_the_token_changes_nothing(rig: WebRig) -> None:
    async with rig.client(OWNER) as c:
        r = await c.post(
            "/settings/people/remove", data={"email": "vera@example.org"}, headers=SAME_SITE
        )
    assert r.status_code == 403
    assert "vera@example.org" in roles(rig)


# ---- adding, changing, removing --------------------------------------------------------------


async def test_the_owner_adds_a_commenter_who_can_then_get_in(rig: WebRig) -> None:
    r = await post(
        rig, OWNER, "/settings/people/add",
        email="Alex@Example.org", display_name="Alex Sample", role="commenter",
    )  # fmt: skip
    assert r.status_code == 303 and r.headers["location"].startswith("/settings")
    user = rig.people.lookup("alex@example.org")
    assert user is not None and (user.role, user.display_name) == (Role.COMMENTER, "Alex Sample")


async def test_a_role_change_is_recorded_with_old_and_new_role_person_and_time(rig: WebRig) -> None:
    rig.clock.now = 1_700_000_000.0
    r = await post(rig, OWNER, "/settings/people/role", email="vera@example.org", role="commenter")
    assert r.status_code == 303
    async with rig.client(OWNER) as c:
        page = (await c.get("/settings")).text
    assert "vera@example.org: viewer -&gt; commenter" in page
    assert "2023-11-14 22:13 UTC" in page


async def test_the_owner_can_rename_and_remove(rig: WebRig) -> None:
    await post(rig, OWNER, "/settings/people/name", email="vera@example.org", display_name="Vera V")
    assert rig.people.lookup("vera@example.org").display_name == "Vera V"  # type: ignore[union-attr]
    await post(rig, OWNER, "/settings/people/remove", email="vera@example.org")
    assert rig.people.lookup("vera@example.org") is None


async def test_the_owner_may_choose_their_own_display_name(rig: WebRig) -> None:
    await post(rig, OWNER, "/settings/people/name", email=OWNER, display_name="Ethan Example")
    user = rig.people.lookup(OWNER)
    assert user is not None and user.display_name == "Ethan Example"


# ---- refusals --------------------------------------------------------------------------------


async def test_an_unsafe_display_name_is_rejected_and_nothing_is_saved(rig: WebRig) -> None:
    r = await post(
        rig, OWNER, "/settings/people/add",
        email="alex@example.org", display_name="Alex] role: owner | x", role="viewer",
    )  # fmt: skip
    assert r.status_code == 400
    assert "cannot contain square brackets" in r.text
    assert rig.people.lookup("alex@example.org") is None


async def test_a_duplicate_display_name_is_refused(rig: WebRig) -> None:
    r = await post(
        rig, OWNER, "/settings/people/add",
        email="alex@example.org", display_name="cam commenter", role="viewer",
    )  # fmt: skip
    assert r.status_code == 400 and "already used" in r.text
    assert rig.people.lookup("alex@example.org") is None


async def test_the_owner_cannot_remove_or_demote_themselves(rig: WebRig) -> None:
    r1 = await post(rig, OWNER, "/settings/people/remove", email=OWNER)
    r2 = await post(rig, OWNER, "/settings/people/role", email=OWNER, role="viewer")
    assert r1.status_code == r2.status_code == 400
    assert "cannot be changed" in r1.text and "cannot be changed" in r2.text
    user = rig.people.lookup(OWNER)
    assert user is not None and user.role is Role.OWNER


async def test_the_owner_role_cannot_be_given_to_anyone_else(rig: WebRig) -> None:
    r = await post(rig, OWNER, "/settings/people/role", email="vera@example.org", role="owner")
    assert r.status_code == 400
    assert roles(rig)["vera@example.org"] == "viewer"


async def test_an_unknown_role_name_is_refused(rig: WebRig) -> None:
    r = await post(rig, OWNER, "/settings/people/role", email="vera@example.org", role="admin")
    assert r.status_code == 400
    assert roles(rig)["vera@example.org"] == "viewer"


async def test_changing_someone_who_is_gone_is_refused_with_fixed_text(rig: WebRig) -> None:
    r = await post(rig, OWNER, "/settings/people/remove", email="nobody@example.org")
    assert r.status_code == 400 and "no such person" in r.text


# ---- the page itself -------------------------------------------------------------------------


async def test_names_are_escaped_not_interpreted(rig: WebRig) -> None:
    rig.people.add(actor=OWNER, email="x@example.org", display_name="<b>Bold</b>", role=Role.VIEWER)
    async with rig.client(OWNER) as c:
        page = (await c.get("/settings")).text
    assert "&lt;b&gt;Bold&lt;/b&gt;" in page and "<b>Bold</b>" not in page


async def test_every_form_carries_a_forgery_token_for_the_owner(rig: WebRig) -> None:
    async with rig.client(OWNER) as c:
        page = (await c.get("/settings")).text
    forms = page.count("<form")
    tokens = re.findall(r'name="csrf_token" value="([0-9a-f]{64})"', page)
    assert forms >= 5 and len(tokens) == forms
    assert set(tokens) == {rig.token_for(OWNER)}


async def test_the_page_needs_no_script(rig: WebRig) -> None:
    async with rig.client(OWNER) as c:
        page = (await c.get("/settings")).text
    assert "<script" not in page.lower() and "javascript:" not in page.lower()


async def test_the_audit_list_is_newest_first_and_limited(rig: WebRig) -> None:
    for n in range(60):
        rig.audit.record(
            now=2_000_000 + n, actor=OWNER, action="test.event", detail=f"event-{n:02d}"
        )
    async with rig.client(OWNER) as c:
        page = (await c.get("/settings")).text
    assert page.index("event-59") < page.index("event-58")
    assert "event-05" not in page and "event-10" in page
