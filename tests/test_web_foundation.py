"""Fixed pages, request ids, headers, roles and forgery checks (tasks 6.1, 6.3, 6.5, 7.2)."""

import logging
import re
from pathlib import Path
from typing import Annotated

import httpx
import pytest
from fastapi import Depends
from pydantic import BaseModel

from org_vitrine.auth.permissions import Action, Role, User
from org_vitrine.web.deps import require, require_post, verify_csrf, verify_same_origin
from tests.support.routes import api_routes
from tests.support.webrig import IDENTITY_HEADER, OWNER, FakeProvider, WebRig

CANARY = "CANARY-UNTAGGED-TITLE-1"


class Body(BaseModel):
    n: int


@pytest.fixture
def rig(tmp_path: Path) -> WebRig:
    rig = WebRig(tmp_path)
    app = rig.app

    @app.get("/_t/any")
    async def any_user(user: Annotated[User, Depends(require(None))]) -> dict[str, str]:
        return {"who": user.email, "role": user.role.value}

    @app.get("/_t/owner")
    async def owner_only(
        user: Annotated[User, Depends(require(Action.MANAGE_ROLES))],
    ) -> dict[str, str]:
        return {"who": user.email}

    @app.post("/_t/post")
    async def post_route(
        user: Annotated[User, Depends(require_post(Action.COMMENT))],
    ) -> dict[str, str]:
        return {"posted_by": user.email}

    @app.get("/_t/boom")
    async def boom(user: Annotated[User, Depends(require(None))]) -> None:
        raise RuntimeError(f"{CANARY} exploded in /srv/org/inbox.org line 12 o_0123456789")

    @app.get("/_t/validated")
    async def validated(n: int, user: Annotated[User, Depends(require(None))]) -> dict[str, int]:
        return {"n": n}

    rig.people.add(
        actor=OWNER, email="viewer@example.org", display_name="Vera Viewer", role=Role.VIEWER
    )
    rig.people.add(
        actor=OWNER,
        email="commenter@example.org",
        display_name="Cam Commenter",
        role=Role.COMMENTER,
    )
    return rig


def body_without_id(text: str) -> str:
    return re.sub(r"Request id: [0-9a-f]{12}", "Request id: X", text)


# ---- request ids and headers -----------------------------------------------------------------


async def test_every_response_has_a_server_made_request_id(rig: WebRig) -> None:
    async with rig.client(OWNER) as c:
        a = await c.get("/_t/any", headers={"X-Request-ID": "attacker-chosen"})
        b = await c.get("/_t/any")
    assert re.fullmatch(r"[0-9a-f]{12}", a.headers["x-request-id"])
    assert a.headers["x-request-id"] != "attacker-chosen"
    assert a.headers["x-request-id"] != b.headers["x-request-id"]


async def test_security_headers_are_on_pages_errors_and_static_files(rig: WebRig) -> None:
    async with rig.client() as c:
        responses = [await c.get("/_t/any"), await c.get("/nope"), await c.get("/static/app.css")]
    for r in responses:
        assert r.headers["x-content-type-options"] == "nosniff"
        csp = r.headers["content-security-policy"]
        for part in (
            "default-src 'none'",
            "frame-ancestors 'none'",
            "form-action 'self'",
            "base-uri 'none'",
        ):
            assert part in csp
        assert "script-src" not in csp and "unsafe-inline" not in csp
        assert r.headers["referrer-policy"] == "no-referrer"
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["cache-control"] == "no-store"


async def test_the_health_endpoint_still_works_without_a_login(rig: WebRig) -> None:
    async with rig.client() as c:
        r = await c.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


# ---- default deny, roles, refusals -----------------------------------------------------------


async def test_no_identity_is_a_fixed_401_page(rig: WebRig) -> None:
    async with rig.client() as c:
        r = await c.get("/_t/any")
    assert r.status_code == 401 and "Sign in needed" in r.text
    assert re.search(r"Request id: [0-9a-f]{12}", r.text)


async def test_a_verified_person_with_no_role_gets_the_fixed_refusal(rig: WebRig) -> None:
    async with rig.client("stranger@example.org") as c:
        r = await c.get("/_t/any")
    assert r.status_code == 403 and "You do not have access" in r.text
    assert "stranger" not in r.text and "example.org" not in r.text


async def test_the_owner_comes_from_configuration_with_an_empty_table(tmp_path: Path) -> None:
    fresh = WebRig(tmp_path)

    @fresh.app.get("/_t/any")
    async def any_user(user: Annotated[User, Depends(require(None))]) -> dict[str, str]:
        return {"role": user.role.value}

    async with fresh.client(OWNER) as c:
        assert (await c.get("/_t/any")).json() == {"role": "owner"}


async def test_role_permissions_on_a_route(rig: WebRig) -> None:
    async with (
        rig.client("viewer@example.org") as v,
        rig.client("commenter@example.org") as m,
        rig.client(OWNER) as o,
    ):
        assert (await v.get("/_t/any")).status_code == 200
        assert (await v.get("/_t/owner")).status_code == 403
        assert (await m.get("/_t/owner")).status_code == 403
        assert (await o.get("/_t/owner")).status_code == 200


async def test_a_refused_role_and_a_missing_role_see_the_same_page(rig: WebRig) -> None:
    async with rig.client("commenter@example.org") as m, rig.client("stranger@example.org") as s:
        insufficient = await m.get("/_t/owner")
        none = await s.get("/_t/owner")
    assert insufficient.status_code == none.status_code == 403
    assert body_without_id(insufficient.text) == body_without_id(none.text)


async def test_removing_a_role_takes_effect_on_the_next_request(rig: WebRig) -> None:
    async with rig.client("commenter@example.org") as c:
        assert (await c.get("/_t/any")).status_code == 200
        rig.people.remove(actor=OWNER, email="commenter@example.org")
        assert (await c.get("/_t/any")).status_code == 403


async def test_a_role_change_takes_effect_on_the_next_request(rig: WebRig) -> None:
    async with rig.client("viewer@example.org") as c:
        assert (await c.get("/_t/owner")).status_code == 403
        rig.people.set_role(actor=OWNER, email="viewer@example.org", role=Role.COMMENTER)
        assert (await c.get("/_t/any")).json()["role"] == "commenter"


async def test_the_same_roles_get_the_same_refusals_under_either_provider(tmp_path: Path) -> None:
    results = []
    for index, provider in enumerate((FakeProvider("access"), FakeProvider("accounts", None))):
        rig = WebRig(tmp_path / f"p{index}", provider=provider)
        rig.people.add(actor=OWNER, email="v@example.org", display_name="Vera", role=Role.VIEWER)

        @rig.app.get("/_t/owner")
        async def owner_only(
            user: Annotated[User, Depends(require(Action.MANAGE_ROLES))],
        ) -> dict[str, str]:
            return {"who": user.email}

        outcome = []
        for who in (None, "stranger@example.org", "v@example.org", OWNER):
            async with rig.client(who) as c:
                r = await c.get("/_t/owner")
            outcome.append((r.status_code, body_without_id(r.text) if r.status_code != 200 else ""))
        results.append(outcome)
    assert results[0] == results[1]
    assert [s for s, _ in results[0]] == [401, 403, 403, 200]


async def test_an_unauthenticated_get_goes_to_the_login_page_when_the_provider_has_one(
    tmp_path: Path,
) -> None:
    rig = WebRig(tmp_path, provider=FakeProvider("accounts", "/login"))

    @rig.app.get("/_t/any")
    async def any_user(user: Annotated[User, Depends(require(None))]) -> dict[str, str]:
        return {}

    async with rig.client() as c:
        r = await c.get("/_t/any")
    assert r.status_code == 303 and r.headers["location"] == "/login"


# ---- errors reveal nothing -------------------------------------------------------------------


async def test_unknown_addresses_get_the_fixed_not_found_page(rig: WebRig) -> None:
    async with rig.client(OWNER) as c:
        r = await c.get("/items/o_0123456789/secret-file.org")
    assert r.status_code == 404 and "Page not found" in r.text
    assert "o_0123456789" not in r.text and "secret-file" not in r.text


async def test_an_internal_error_is_a_fixed_page_with_no_exception_text(
    rig: WebRig, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        async with rig.client(OWNER) as c:
            r = await c.get("/_t/boom")
    assert r.status_code == 500 and "Something went wrong" in r.text
    rid = r.headers["x-request-id"]
    assert rid in r.text
    for leaked in (CANARY, "inbox.org", "o_0123456789", "RuntimeError", "exploded"):
        assert leaked not in r.text
        assert leaked not in caplog.text or leaked == "RuntimeError"
    assert f"unhandled_error id={rid} type=RuntimeError" in caplog.text
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" in r.headers


async def test_a_bad_request_page_does_not_echo_what_was_sent(rig: WebRig) -> None:
    async with rig.client(OWNER) as c:
        r = await c.get("/_t/validated", params={"n": "CANARY-UNTAGGED-TITLE-2"})
    assert r.status_code == 400 and "CANARY" not in r.text


async def test_a_wrong_method_is_a_fixed_page(rig: WebRig) -> None:
    async with rig.client(OWNER) as c:
        r = await c.put("/_t/any")
    assert r.status_code == 400 and "Request not understood" in r.text


# ---- forgery protection ----------------------------------------------------------------------


def form(rig: WebRig, email: str, **extra: str) -> dict[str, str]:
    return {"csrf_token": rig.token_for(email), **extra}


SAME_SITE = {"Sec-Fetch-Site": "same-origin"}


async def post(
    c: httpx.AsyncClient, data: dict[str, str] | None, headers: dict[str, str]
) -> httpx.Response:
    return await c.post("/_t/post", data=data or {}, headers=headers)


async def test_a_post_with_token_and_same_origin_works(rig: WebRig) -> None:
    async with rig.client("commenter@example.org") as c:
        r = await post(c, form(rig, "commenter@example.org"), SAME_SITE)
    assert r.status_code == 200 and r.json() == {"posted_by": "commenter@example.org"}


async def test_a_post_with_an_origin_header_works_too(rig: WebRig) -> None:
    async with rig.client("commenter@example.org") as c:
        r = await post(c, form(rig, "commenter@example.org"), {"Origin": "https://testserver"})
    assert r.status_code == 200


async def test_a_post_without_the_token_is_refused(rig: WebRig) -> None:
    async with rig.client("commenter@example.org") as c:
        r = await post(c, {}, SAME_SITE)
    assert r.status_code == 403 and "Request not verified" in r.text


async def test_a_post_with_someone_elses_token_is_refused(rig: WebRig) -> None:
    async with rig.client("commenter@example.org") as c:
        r = await post(c, form(rig, "viewer@example.org"), SAME_SITE)
    assert r.status_code == 403 and "Request not verified" in r.text


async def test_a_cross_site_post_with_a_valid_token_is_refused(rig: WebRig) -> None:
    async with rig.client("commenter@example.org") as c:
        for headers in (
            {"Sec-Fetch-Site": "cross-site"},
            {"Origin": "https://evil.example"},
            {"Origin": "null"},
            {},
        ):
            r = await post(c, form(rig, "commenter@example.org"), headers)
            assert r.status_code == 403, headers
            assert "Request not verified" in r.text


async def test_a_json_post_is_refused_because_it_has_no_form_token(rig: WebRig) -> None:
    async with rig.client("commenter@example.org") as c:
        r = await c.post(
            "/_t/post",
            json={"csrf_token": rig.token_for("commenter@example.org")},
            headers=SAME_SITE,
        )
    assert r.status_code == 403


async def test_a_viewer_cannot_post_even_with_a_valid_token(rig: WebRig) -> None:
    async with rig.client("viewer@example.org") as c:
        r = await post(c, form(rig, "viewer@example.org"), SAME_SITE)
    assert r.status_code == 403 and "You do not have access" in r.text


async def test_an_unauthenticated_post_is_refused(rig: WebRig) -> None:
    async with rig.client() as c:
        r = await post(c, {"csrf_token": "x"}, SAME_SITE)
    assert r.status_code == 401


def calls_of(dependant: object) -> set[object]:
    found = {getattr(dependant, "call", None)}
    for sub in getattr(dependant, "dependencies", []):
        found |= calls_of(sub)
    return found


#: The only routes a person may POST to before they are signed in. They cannot have an
#: identity-bound token, so each must at least check that the request came from this site.
PRE_LOGIN_FORMS = {"/login", "/accept/{token}", "/accept/{token}/confirm"}


def unprotected_routes(app: object) -> list[str]:
    unprotected = []
    routes = api_routes(app)  # type: ignore[arg-type]
    assert len(routes) > 5  # the included routers were found, not silently skipped
    for route in routes:
        if not route.methods - {"GET", "HEAD", "OPTIONS"}:
            continue
        found = calls_of(route.dependant)
        ok = (verify_same_origin if route.path in PRE_LOGIN_FORMS else verify_csrf) in found
        if not ok:
            unprotected.append(f"{sorted(route.methods)} {route.path}")
    return unprotected


def test_every_route_that_changes_state_checks_for_forgery(rig: WebRig) -> None:
    """Fails if a route that is not a GET lacks the forgery check (design.md decision 3)."""
    assert unprotected_routes(rig.app) == []


def test_every_route_of_the_accounts_provider_checks_for_forgery(tmp_path: Path) -> None:
    accounts = WebRig(tmp_path, accounts=True)
    paths = {r.path for r in api_routes(accounts.app)}
    assert paths >= PRE_LOGIN_FORMS  # the pre-login forms were found, so they were checked
    assert unprotected_routes(accounts.app) == []


def test_a_pre_login_form_is_only_exempt_by_name(rig: WebRig) -> None:
    """The exemption is a short list of paths; a new POST route is not covered by it."""
    assert {"/login", "/accept/{token}", "/accept/{token}/confirm"} == PRE_LOGIN_FORMS
    assert not PRE_LOGIN_FORMS & {r.path for r in api_routes(rig.app)}  # none under Access


def test_the_identity_header_name_is_only_a_test_device() -> None:
    assert IDENTITY_HEADER.startswith("x-test")
