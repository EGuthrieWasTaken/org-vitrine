"""Login, invitation and logout pages of the accounts provider (tasks 6.6 to 6.9, 7.x).

Scenarios come from the app-managed-accounts spec; the "same roles and protections" ones also
run against the other provider in ``test_provider_selection.py``.
"""

from __future__ import annotations

import contextlib
import logging
import re
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from org_vitrine.auth.permissions import Role
from tests.support.accounts_rig import GOOD_PASSWORD, OTHER_PASSWORD, code_now
from tests.support.webrig import OWNER, WebRig

SAME_SITE = {"Sec-Fetch-Site": "same-origin"}
EMAIL = "advisor@example.org"
RID = re.compile(r"Request id: [0-9a-f]+")


@pytest.fixture
def rig(tmp_path: Path) -> WebRig:
    return WebRig(tmp_path, accounts=True)


@pytest.fixture
def no_totp(tmp_path: Path) -> WebRig:
    return WebRig(tmp_path, accounts=True, ACCOUNTS_REQUIRE_TOTP="false")


def service(rig: WebRig):  # type: ignore[no-untyped-def]
    assert rig.accounts is not None
    return rig.accounts


def anonymous(rig: WebRig, **kw: object) -> httpx.AsyncClient:
    return rig.client(**kw)


def same_page(text: str) -> str:
    return RID.sub("Request id: -", text)


async def post(c: httpx.AsyncClient, path: str, data: dict[str, str], **headers: str):  # type: ignore[no-untyped-def]
    return await c.post(path, data=data, headers={**SAME_SITE, **headers})


@contextlib.asynccontextmanager
async def signed_in(
    rig: WebRig, secret: str | None, email: str = EMAIL
) -> AsyncIterator[httpx.AsyncClient]:
    """A client with a live session, made by the real login form."""
    async with anonymous(rig) as c:
        code = code_now(secret, rig.clock) if secret else ""
        r = await post(c, "/login", {"email": email, "password": GOOD_PASSWORD, "code": code})
        assert r.status_code == 303, r.text
        yield c


def enrol(rig: WebRig, email: str = EMAIL, name: str = "Ada Advisor") -> str | None:
    token = service(rig).invite(actor=OWNER, email=email, display_name=name, role=Role.COMMENTER)
    accepted = service(rig).set_password(token, GOOD_PASSWORD, GOOD_PASSWORD)
    if accepted.enrollment is None:
        return None
    secret = accepted.enrollment.secret
    service(rig).confirm_code(token, code_now(secret, rig.clock))
    rig.clock.now += 31
    return secret


# ---- the pages ---------------------------------------------------------------------------


async def test_the_login_page_has_a_form_and_no_way_to_register(rig: WebRig) -> None:
    async with anonymous(rig) as c:
        r = await c.get("/login")
    assert r.status_code == 200
    for field in ('name="email"', 'name="password"', 'name="code"', 'type="password"'):
        assert field in r.text
    assert 'autocomplete="current-password"' in r.text
    lowered = r.text.lower()
    assert (
        "register" not in lowered
        and "sign up" not in lowered
        and "create an account" not in lowered
    )


async def test_the_login_page_without_the_second_factor_has_no_code_field(
    no_totp: WebRig,
) -> None:
    async with anonymous(no_totp) as c:
        r = await c.get("/login")
    assert 'name="code"' not in r.text


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/register"), ("GET", "/signup"), ("POST", "/register"), ("POST", "/signup"),
     ("POST", "/accounts"), ("GET", "/accept"), ("POST", "/accept"), ("PUT", "/login"),
     ("POST", "/settings/accounts/create")],
)  # fmt: skip
async def test_there_is_no_self_registration(rig: WebRig, method: str, path: str) -> None:
    async with anonymous(rig) as c:
        r = await c.request(method, path, data={"email": "me@example.org"}, headers=SAME_SITE)
    assert r.status_code in (400, 401, 404, 405)
    assert "me@example.org" not in r.text
    assert rig.db.query("SELECT 1 FROM credentials") == []
    assert rig.db.query("SELECT 1 FROM users") == []


async def test_an_unauthenticated_page_request_goes_to_the_login_page(rig: WebRig) -> None:
    async with anonymous(rig) as c:
        r = await c.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login"


async def test_an_unauthenticated_post_is_refused_not_redirected(rig: WebRig) -> None:
    async with anonymous(rig) as c:
        r = await post(c, "/settings/people/add", {"email": "x@example.org"})
    assert r.status_code == 401


async def test_a_cloudflare_access_assertion_is_ignored_under_this_provider(rig: WebRig) -> None:
    """advisor-access spec, "Accounts provider": Access assertions are ignored."""
    headers = {
        "Cf-Access-Jwt-Assertion": "a.b.c",
        "Cf-Access-Authenticated-User-Email": OWNER,
    }
    async with anonymous(rig) as c:
        page = await c.get("/", headers=headers)
        write = await post(c, "/settings/people/add", {"email": "x@example.org"}, **headers)
    assert page.status_code == 303 and page.headers["location"] == "/login"
    assert write.status_code == 401


# ---- accepting an invitation -------------------------------------------------------------


def invite_link(rig: WebRig) -> str:
    token = service(rig).invite(
        actor=OWNER, email=EMAIL, display_name="Ada Advisor", role=Role.COMMENTER
    )
    return f"/accept/{token}"


async def test_an_open_link_shows_the_email_and_a_password_form(rig: WebRig) -> None:
    path = invite_link(rig)
    async with anonymous(rig) as c:
        r = await c.get(path)
    assert r.status_code == 200 and EMAIL in r.text
    for field in ('name="password"', 'name="confirm"', 'autocomplete="new-password"'):
        assert field in r.text
    assert "at least 12" in r.text


async def test_a_link_that_cannot_be_used_gives_the_same_page_for_every_reason(
    rig: WebRig,
) -> None:
    used = invite_link(rig)
    token = used.rsplit("/", 1)[1]
    service(rig).invitations.consume(token)
    expired_token = service(rig).reissue(actor=OWNER, email=EMAIL)
    rig.clock.now += 73 * 3600
    async with anonymous(rig) as c:
        pages = [await c.get(p) for p in (used, f"/accept/{expired_token}", "/accept/" + "x" * 43)]
    assert {r.status_code for r in pages} == {404}
    assert len({same_page(r.text) for r in pages}) == 1
    assert "invitation" in pages[0].text.lower()
    assert EMAIL not in pages[0].text


async def test_setting_a_password_shows_the_secret_and_the_provisioning_address(
    rig: WebRig,
) -> None:
    path = invite_link(rig)
    async with anonymous(rig) as c:
        r = await post(c, path, {"password": GOOD_PASSWORD, "confirm": GOOD_PASSWORD})
    assert r.status_code == 200
    secret = service(rig).pending_enrollment(path.rsplit("/", 1)[1]).secret  # type: ignore[union-attr]
    assert secret in r.text and "otpauth://totp/" in r.text and 'name="code"' in r.text
    assert "Set-Cookie" not in r.headers or "session" not in r.headers.get("set-cookie", "")


async def test_a_weak_password_shows_the_reason_and_creates_nothing(rig: WebRig) -> None:
    path = invite_link(rig)
    async with anonymous(rig) as c:
        r = await post(c, path, {"password": "password1234", "confirm": "password1234"})
    assert r.status_code == 400 and "too common" in r.text
    assert "password1234" not in r.text
    assert rig.db.query("SELECT 1 FROM credentials") == []


async def test_a_wrong_code_at_enrollment_asks_again_and_shows_the_secret_again(
    rig: WebRig,
) -> None:
    path = invite_link(rig)
    async with anonymous(rig) as c:
        await post(c, path, {"password": GOOD_PASSWORD, "confirm": GOOD_PASSWORD})
        r = await post(c, path + "/confirm", {"code": "000000"})
    assert r.status_code == 400 and "did not match" in r.text and 'name="code"' in r.text
    secret = service(rig).pending_enrollment(path.rsplit("/", 1)[1]).secret  # type: ignore[union-attr]
    assert secret in r.text


async def test_a_right_code_finishes_enrollment_and_signs_the_person_in(rig: WebRig) -> None:
    path = invite_link(rig)
    token = path.rsplit("/", 1)[1]
    async with anonymous(rig) as c:
        await post(c, path, {"password": GOOD_PASSWORD, "confirm": GOOD_PASSWORD})
        secret = service(rig).pending_enrollment(token).secret  # type: ignore[union-attr]
        r = await post(c, path + "/confirm", {"code": code_now(secret, rig.clock)})
        assert r.status_code == 303 and r.headers["location"] == "/"
        page = await c.get("/")
        assert page.status_code == 200
        again = await c.get(path)  # the link is used up
    assert again.status_code == 404


async def test_with_the_second_factor_off_setting_a_password_signs_the_person_in(
    no_totp: WebRig,
) -> None:
    path = invite_link(no_totp)
    async with anonymous(no_totp) as c:
        r = await post(c, path, {"password": GOOD_PASSWORD, "confirm": GOOD_PASSWORD})
        assert r.status_code == 303
        assert (await c.get("/")).status_code == 200


async def test_the_pre_login_forms_need_proof_that_they_come_from_this_site(
    rig: WebRig,
) -> None:
    path = invite_link(rig)
    async with anonymous(rig) as c:
        for target, data in (
            ("/login", {"email": EMAIL, "password": "x", "code": ""}),
            (path, {"password": GOOD_PASSWORD, "confirm": GOOD_PASSWORD}),
            (path + "/confirm", {"code": "123456"}),
        ):
            for headers in (
                {},
                {"Sec-Fetch-Site": "cross-site"},
                {"Origin": "https://evil.example"},
            ):
                r = await c.post(target, data=data, headers=headers)
                assert r.status_code == 403 and "Request not verified" in r.text, (target, headers)
    assert rig.db.query("SELECT 1 FROM credentials") == []


# ---- logging in --------------------------------------------------------------------------


async def test_the_session_cookie_is_host_prefixed_secure_httponly_and_lax(rig: WebRig) -> None:
    secret = enrol(rig)
    async with anonymous(rig) as c:
        r = await post(
            c,
            "/login",
            {"email": EMAIL, "password": GOOD_PASSWORD, "code": code_now(secret, rig.clock)},  # type: ignore[arg-type]
        )
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-session=")
    lowered = cookie.lower()
    for attribute in ("secure", "httponly", "samesite=lax", "path=/"):
        assert attribute in lowered, attribute
    assert "domain" not in lowered
    assert f"max-age={7 * 86400}" in lowered
    assert r.status_code == 303 and r.headers["location"] == "/"


async def test_a_person_with_a_session_sees_the_pages(rig: WebRig) -> None:
    secret = enrol(rig)
    async with signed_in(rig, secret) as c:
        assert (await c.get("/")).status_code == 200
        assert (await c.get("/settings")).status_code == 403  # a commenter, not the owner


async def test_every_failure_gives_the_same_page(rig: WebRig) -> None:
    secret = enrol(rig)
    assert secret is not None
    attempts = [
        {
            "email": "ghost@example.org",
            "password": GOOD_PASSWORD,
            "code": code_now(secret, rig.clock),
        },
        {"email": EMAIL, "password": OTHER_PASSWORD, "code": code_now(secret, rig.clock)},
        {"email": EMAIL, "password": GOOD_PASSWORD, "code": "000000"},
        {"email": EMAIL, "password": GOOD_PASSWORD, "code": ""},
    ]
    pages = []
    for attempt in attempts:
        rig.clock.now += 5000  # keep the delays out of this comparison
        async with anonymous(rig) as c:
            pages.append(await post(c, "/login", attempt))
    assert {r.status_code for r in pages} == {401}
    assert len({same_page(r.text) for r in pages}) == 1
    assert all("set-cookie" not in r.headers for r in pages)
    text = pages[0].text
    assert "did not work" in text
    for secret_text in ("ghost@example.org", EMAIL, GOOD_PASSWORD, OTHER_PASSWORD):
        assert secret_text not in text  # nothing typed is shown back


async def test_the_sixth_wrong_password_is_delayed_even_if_the_right_one_follows(
    rig: WebRig,
) -> None:
    secret = enrol(rig)
    assert secret is not None
    async with anonymous(rig) as c:
        for _ in range(5):
            r = await post(c, "/login", {"email": EMAIL, "password": OTHER_PASSWORD, "code": ""})
            assert r.status_code == 401
        r = await post(
            c,
            "/login",
            {"email": EMAIL, "password": GOOD_PASSWORD, "code": code_now(secret, rig.clock)},
        )
    assert r.status_code == 429 and "Too many attempts" in r.text
    assert int(r.headers["retry-after"]) > 0
    assert "set-cookie" not in r.headers


async def test_an_unknown_email_is_delayed_in_the_same_way(rig: WebRig) -> None:
    async with anonymous(rig) as c:
        for _ in range(5):
            await post(
                c, "/login", {"email": "ghost@example.org", "password": "x" * 14, "code": ""}
            )
        r = await post(
            c, "/login", {"email": "ghost@example.org", "password": "x" * 14, "code": ""}
        )
    assert r.status_code == 429


async def test_a_forwarded_header_is_ignored_unless_the_deployment_trusts_it(rig: WebRig) -> None:
    async with anonymous(rig) as c:
        for n in range(21):  # a new "client" every time, all from one real peer
            r = await post(
                c, "/login", {"email": f"p{n}@example.org", "password": "x" * 14, "code": ""},
                **{"X-Forwarded-For": f"198.51.100.{n}"},
            )  # fmt: skip
    assert r.status_code == 429  # the twenty-first from one address is delayed


async def test_a_trusted_header_names_the_client_address(tmp_path: Path) -> None:
    rig = WebRig(tmp_path, accounts=True, TRUSTED_IP_HEADER="X-Client-Ip")
    async with anonymous(rig) as c:
        for n in range(30):
            r = await post(
                c, "/login", {"email": f"p{n}@example.org", "password": "x" * 14, "code": ""},
                **{"X-Client-Ip": f"198.51.100.{n}"},
            )  # fmt: skip
            assert r.status_code == 401, n  # every "client" is a different address
        for _ in range(21):
            r = await post(
                c, "/login", {"email": "q@example.org", "password": "x" * 14, "code": ""},
                **{"X-Client-Ip": "203.0.113.200"},
            )  # fmt: skip
    assert r.status_code == 429


async def test_an_identifier_set_before_login_is_not_valid_after_it(rig: WebRig) -> None:
    secret = enrol(rig)
    assert secret is not None
    chosen = "attacker-chosen-identifier-0123456789abc"
    async with anonymous(rig) as c:
        r = await post(
            c,
            "/login",
            {"email": EMAIL, "password": GOOD_PASSWORD, "code": code_now(secret, rig.clock)},
            Cookie=f"__Host-session={chosen}",
        )
    assert r.status_code == 303
    issued = r.headers["set-cookie"].split(";")[0].split("=", 1)[1]
    assert issued != chosen
    async with anonymous(rig) as c:
        assert (await c.get("/", headers={"Cookie": f"__Host-session={chosen}"})).status_code == 303
        assert (await c.get("/", headers={"Cookie": f"__Host-session={issued}"})).status_code == 200


# ---- logging out and losing the role -----------------------------------------------------


async def test_logout_ends_the_session_even_for_someone_who_kept_the_cookie(rig: WebRig) -> None:
    secret = enrol(rig)
    async with signed_in(rig, secret) as c:
        kept = c.cookies.get("__Host-session")
        assert kept
        page = await c.get("/")
        token = rig.csrf.token(EMAIL)
        assert 'action="/logout"' in page.text
        r = await post(c, "/logout", {"csrf_token": token})
        assert r.status_code == 303 and r.headers["location"] == "/login"
        assert "max-age=0" in r.headers["set-cookie"].lower()
    async with anonymous(rig, cookies={"__Host-session": kept}) as c:
        assert (await c.get("/")).status_code == 303


async def test_logout_needs_the_forgery_token(rig: WebRig) -> None:
    secret = enrol(rig)
    async with signed_in(rig, secret) as c:
        r = await post(c, "/logout", {"csrf_token": "wrong"})
        assert r.status_code == 403
        assert (await c.get("/")).status_code == 200  # still signed in


async def test_removing_a_role_refuses_the_next_request_and_removes_the_session(
    rig: WebRig,
) -> None:
    secret = enrol(rig)
    async with signed_in(rig, secret) as c:
        assert (await c.get("/")).status_code == 200
        rig.people.remove(actor=OWNER, email=EMAIL)
        assert (await c.get("/")).status_code == 303
    assert rig.db.query("SELECT 1 FROM sessions") == []


async def test_a_valid_account_without_a_role_gets_the_same_refusal_page(rig: WebRig) -> None:
    secret = enrol(rig)
    async with signed_in(rig, secret) as c:
        rig.db.execute("DELETE FROM users WHERE email = ?", (EMAIL,))  # session survives this
        r = await c.get("/")
    assert r.status_code == 403 and "You do not have access" in r.text


async def test_an_idle_session_expires(rig: WebRig) -> None:
    secret = enrol(rig)
    async with signed_in(rig, secret) as c:
        rig.clock.now += 13 * 3600
        assert (await c.get("/")).status_code == 303


# ---- the owner's side --------------------------------------------------------------------


@contextlib.asynccontextmanager
async def owner_client(rig: WebRig) -> AsyncIterator[httpx.AsyncClient]:
    token = service(rig).reissue(actor="operator", email=OWNER)
    accepted = service(rig).set_password(token, GOOD_PASSWORD, GOOD_PASSWORD)
    assert accepted.enrollment is not None
    secret = accepted.enrollment.secret
    service(rig).confirm_code(token, code_now(secret, rig.clock))
    rig.clock.now += 31
    async with signed_in(rig, secret, OWNER) as c:
        yield c


async def test_the_owner_invites_a_person_and_the_link_is_shown_once(rig: WebRig) -> None:
    async with owner_client(rig) as c:
        form = {
            "csrf_token": rig.csrf.token(OWNER), "email": "new@example.org",
            "display_name": "Nina New", "role": "viewer",
        }  # fmt: skip
        r = await post(c, "/settings/accounts/invite", form)
        assert r.status_code == 200
        match = re.search(r"https://testserver/accept/([A-Za-z0-9_-]{40,})", r.text)
        assert match, r.text
        token = match.group(1)
        assert "not shown again" in r.text
        later = await c.get("/settings")
        assert token not in later.text and "new@example.org" in later.text
    user = rig.people.lookup("new@example.org")
    assert user is not None and user.role is Role.VIEWER
    async with anonymous(rig) as c2:
        assert (await c2.get(f"/accept/{token}")).status_code == 200


async def test_the_owner_reissues_an_invitation_and_the_old_account_stops_working(
    rig: WebRig,
) -> None:
    secret = enrol(rig)
    async with owner_client(rig) as owner, signed_in(rig, secret) as person:
        assert (await person.get("/")).status_code == 200
        r = await post(
            owner, "/settings/accounts/reissue",
            {"csrf_token": rig.csrf.token(OWNER), "email": EMAIL},
        )  # fmt: skip
        assert r.status_code == 200 and "/accept/" in r.text
        assert (await person.get("/")).status_code == 303
    async with anonymous(rig) as c:
        r = await post(
            c,
            "/login",
            {"email": EMAIL, "password": GOOD_PASSWORD, "code": code_now(secret, rig.clock)},  # type: ignore[arg-type]
        )
        assert r.status_code == 401


async def test_a_commenter_cannot_invite_or_reissue(rig: WebRig) -> None:
    secret = enrol(rig)
    async with signed_in(rig, secret) as c:
        token = rig.csrf.token(EMAIL)
        for path, data in (
            (
                "/settings/accounts/invite",
                {"email": "n@example.org", "display_name": "N", "role": "viewer"},
            ),
            ("/settings/accounts/reissue", {"email": EMAIL}),
        ):
            r = await post(c, path, {"csrf_token": token, **data})
            assert r.status_code == 403
    assert rig.people.lookup("n@example.org") is None


async def test_the_settings_page_lists_account_events_for_the_owner(rig: WebRig) -> None:
    async with anonymous(rig) as c:
        await post(c, "/login", {"email": "guess@example.org", "password": "x" * 14, "code": ""})
    async with owner_client(rig) as c:
        page = await c.get("/settings")
    assert "login.failure" in page.text and "guess@example.org" in page.text
    assert "x" * 14 not in page.text


async def test_the_settings_page_offers_invitations_instead_of_plain_adding(rig: WebRig) -> None:
    async with owner_client(rig) as c:
        page = await c.get("/settings")
    assert "/settings/accounts/invite" in page.text and "/settings/people/add" not in page.text
    assert "Reissue invitation" not in page.text  # nobody else to reissue for yet


# ---- nothing secret in logs --------------------------------------------------------------


async def test_no_log_line_holds_a_password_a_code_or_an_invitation_secret(
    rig: WebRig, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    path = invite_link(rig)
    token = path.rsplit("/", 1)[1]
    async with anonymous(rig) as c:
        await c.get(path)
        await post(c, path, {"password": GOOD_PASSWORD, "confirm": GOOD_PASSWORD})
        secret = service(rig).pending_enrollment(token).secret  # type: ignore[union-attr]
        code = code_now(secret, rig.clock)
        await post(c, path + "/confirm", {"code": code})
        await post(c, "/login", {"email": EMAIL, "password": OTHER_PASSWORD, "code": code})
    # the service's own log lines (the test client logs the addresses it asks for)
    ours = " ".join(r.getMessage() for r in caplog.records if r.name.startswith("org_vitrine"))
    assert "request id=" in ours  # the service did log the requests
    for secret_text in (GOOD_PASSWORD, OTHER_PASSWORD, secret, code, token):
        assert secret_text not in ours
