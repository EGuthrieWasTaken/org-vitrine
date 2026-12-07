"""Choosing the login provider, and the same behavior after it (tasks 6.1 and 6.6 to 6.8).

The provider's only job is to turn a request into a verified email or nothing. Everything after
that is shared code, so the same roles and refusals must come out whichever provider ran.
"""

from __future__ import annotations

import contextlib
import logging
import re
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import httpx
import pytest

from org_vitrine.auth.access import HEADER, AccessProvider
from org_vitrine.auth.accounts_provider import COOKIE, AccountsProvider
from org_vitrine.auth.factory import build_provider
from org_vitrine.auth.permissions import Role
from org_vitrine.runtime import build_runtime
from org_vitrine.settings import SettingsError, load_settings
from tests.support import access_tokens as t
from tests.support.fake_backend import FakeBackend
from tests.support.fixtures import make_backend
from tests.support.webrig import IDENTITY_HEADER, OWNER, WebRig, env

KEY = t.new_key()
SAME_SITE = {"Sec-Fetch-Site": "same-origin"}
RID = re.compile(r"Request id: [0-9a-f]+")


def runtime_settings(tmp_path: Path, fake: FakeBackend, **extra: str):  # type: ignore[no-untyped-def]
    values = env(
        BACKEND_TOKEN_RO=fake.ro_token,
        BACKEND_TOKEN_RW=fake.rw_token,
        DATA_DIR=str(tmp_path / "data"),
        **extra,
    )
    if extra.get("AUTH_PROVIDER") == "accounts":
        del values["ACCESS_TEAM_DOMAIN"], values["ACCESS_AUD"]
    return load_settings(values)


# ---- selection and start-up checks -------------------------------------------------------


def test_the_default_provider_is_cloudflare_access() -> None:
    settings = load_settings(env())
    assert settings.auth_provider == "access"
    provider = build_provider(settings, http=httpx.AsyncClient())
    assert isinstance(provider, AccessProvider) and provider.name == "access"


def test_an_unknown_provider_name_stops_the_start_and_names_the_setting() -> None:
    with pytest.raises(SettingsError) as caught:
        load_settings(env(AUTH_PROVIDER="saml"))
    text = str(caught.value)
    assert "AUTH_PROVIDER" in text and "saml" not in text


@pytest.mark.parametrize(
    ("changes", "missing"),
    [
        ({"AUTH_PROVIDER": "access", "ACCESS_AUD": ""}, "ACCESS_AUD"),
        ({"AUTH_PROVIDER": "access", "ACCESS_TEAM_DOMAIN": ""}, "ACCESS_TEAM_DOMAIN"),
        ({"AUTH_PROVIDER": "accounts"}, "PUBLIC_BASE_URL"),
        (
            {"AUTH_PROVIDER": "accounts", "PUBLIC_BASE_URL": "http://vitrine.example.org"},
            "PUBLIC_BASE_URL",
        ),
    ],
)
def test_a_missing_or_unsafe_provider_setting_stops_the_start(
    changes: dict[str, str], missing: str
) -> None:
    values = env(**changes)
    for key, value in changes.items():
        if value == "":
            del values[key]
    with pytest.raises(SettingsError) as caught:
        load_settings(values)
    assert missing in str(caught.value)


def test_a_plain_http_address_is_allowed_only_with_the_development_flag() -> None:
    values = env(AUTH_PROVIDER="accounts", PUBLIC_BASE_URL="http://localhost:8000")
    with pytest.raises(SettingsError):
        load_settings(values)
    load_settings(values | {"DEV_ALLOW_INSECURE_HTTP": "true"})


def test_the_accounts_provider_needs_its_service() -> None:
    settings = load_settings(
        env(AUTH_PROVIDER="accounts", PUBLIC_BASE_URL="https://vitrine.example.org")
    )
    with pytest.raises(RuntimeError, match="account service"):
        build_provider(settings, http=httpx.AsyncClient())


async def test_the_accounts_provider_is_selected_by_the_setting(tmp_path: Path) -> None:
    rt = build_runtime(
        runtime_settings(
            tmp_path,
            make_backend(),
            AUTH_PROVIDER="accounts",
            PUBLIC_BASE_URL="https://v.example.org",
        )
    )
    try:
        assert isinstance(rt.ctx.provider, AccountsProvider) and rt.ctx.accounts is not None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=rt.app), base_url="https://v.example.org"
        ) as c:
            assert (await c.get("/login")).status_code == 200
    finally:
        await rt.aclose()


async def test_the_login_pages_do_not_exist_under_cloudflare_access(tmp_path: Path) -> None:
    rt = build_runtime(runtime_settings(tmp_path, make_backend()))
    try:
        assert rt.ctx.accounts is None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=rt.app), base_url="https://testserver"
        ) as c:
            for path in ("/login", "/accept/anything"):
                assert (await c.get(path)).status_code == 404
            r = await c.post("/login", data={"email": "a@example.org"}, headers=SAME_SITE)
            assert r.status_code in (404, 400)
    finally:
        await rt.aclose()


async def test_turning_the_second_factor_off_warns_at_every_start(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    settings = runtime_settings(
        tmp_path,
        make_backend(),
        AUTH_PROVIDER="accounts",
        PUBLIC_BASE_URL="https://v.example.org",
        ACCOUNTS_REQUIRE_TOTP="false",
    )
    for _ in range(2):
        await build_runtime(settings).aclose()
    warnings = [r for r in caplog.records if "ACCOUNTS_REQUIRE_TOTP" in r.getMessage()]
    assert len(warnings) == 2 and all(r.levelno == logging.WARNING for r in warnings)


async def test_there_is_no_warning_when_the_second_factor_is_on(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    settings = runtime_settings(
        tmp_path, make_backend(), AUTH_PROVIDER="accounts", PUBLIC_BASE_URL="https://v.example.org"
    )
    await build_runtime(settings).aclose()
    assert not [r for r in caplog.records if "ACCOUNTS_REQUIRE_TOTP" in r.getMessage()]


def test_there_is_no_mail_setting() -> None:
    """Recovery needs no email, so the service has nowhere to configure a mail server."""
    from org_vitrine.settings import SETTINGS

    names = " ".join(spec.name for spec in SETTINGS).upper()
    for word in ("SMTP", "MAIL_", "MAILGUN", "SENDGRID", "EMAIL_HOST"):
        assert word not in names


# ---- the same behavior under each provider ------------------------------------------------


class Setup:
    """One provider wired into a web app, and a way to be signed in as someone under it."""

    def __init__(self, kind: str, rig: WebRig, token_for: Callable[[str], dict[str, str]]) -> None:
        self.kind = kind
        self.rig = rig
        self._token_for = token_for

    @contextlib.asynccontextmanager
    async def as_person(self, email: str | None) -> AsyncIterator[httpx.AsyncClient]:
        headers = {} if email is None else self._token_for(email)
        transport = httpx.ASGITransport(app=self.rig.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="https://testserver", headers=headers
        ) as c:
            yield c

    def lose_the_role_quietly(self, email: str) -> None:
        """Remove the role row without telling the provider (as any other route might)."""
        self.rig.db.execute("DELETE FROM users WHERE email = ?", (email,))


def make_setup(kind: str, tmp_path: Path) -> Setup:
    if kind == "fake":
        rig = WebRig(tmp_path)
        return Setup(kind, rig, lambda email: {IDENTITY_HEADER: email})
    if kind == "access":
        keyset = t.KeySetServer(keys=[t.jwk_for(KEY, "k1")])
        provider = AccessProvider(team_domain=t.TEAM, audience=t.AUD, http=keyset.client())
        rig = WebRig(tmp_path, provider=provider)
        return Setup(kind, rig, lambda email: {HEADER: t.sign(KEY, "k1", email=email)})
    rig = WebRig(tmp_path, accounts=True)
    assert rig.accounts is not None
    accounts = rig.accounts

    def cookie(email: str) -> dict[str, str]:
        return {"Cookie": f"{COOKIE}={accounts.sessions.create(email)}"}

    return Setup(kind, rig, cookie)


@pytest.fixture(params=["fake", "access", "accounts"])
def setup(request: pytest.FixtureRequest, tmp_path: Path) -> Setup:
    s = make_setup(request.param, tmp_path)
    s.rig.people.add(actor=OWNER, email="vera@example.org", display_name="Vera", role=Role.VIEWER)
    s.rig.people.add(actor=OWNER, email="cam@example.org", display_name="Cam", role=Role.COMMENTER)
    return s


def same(text: str) -> str:
    return RID.sub("Request id: -", text)


async def test_a_commenter_and_a_viewer_can_read(setup: Setup) -> None:
    for email in ("cam@example.org", "vera@example.org", OWNER):
        async with setup.as_person(email) as c:
            assert (await c.get("/")).status_code == 200, (setup.kind, email)


async def test_a_person_with_no_role_gets_the_one_refusal_page(setup: Setup) -> None:
    async with setup.as_person("stranger@example.org") as c:
        r = await c.get("/")
    assert r.status_code == 403 and "You do not have access" in r.text
    assert "stranger@example.org" not in r.text


async def test_the_refusal_and_list_pages_are_the_same_under_every_provider(
    tmp_path: Path,
) -> None:
    refusals, lists = {}, {}
    for kind in ("fake", "access", "accounts"):
        s = make_setup(kind, tmp_path / kind)
        s.rig.people.add(
            actor=OWNER, email="cam@example.org", display_name="Cam", role=Role.COMMENTER
        )
        async with s.as_person("stranger@example.org") as c:
            refusals[kind] = same((await c.get("/")).text)
        async with s.as_person("cam@example.org") as c:
            page = same((await c.get("/")).text)
        page = re.sub(r"\s*<form[^>]*action=\"/logout\".*?</form>", "", page, flags=re.DOTALL)
        lists[kind] = re.sub(r'name="csrf_token" value="[0-9a-f]+"', "", page)
    assert refusals["fake"] == refusals["access"] == refusals["accounts"]
    assert lists["fake"] == lists["access"] == lists["accounts"]


async def test_the_owner_pages_are_for_the_owner_alone(setup: Setup) -> None:
    for email, expected in (("cam@example.org", 403), ("vera@example.org", 403), (OWNER, 200)):
        async with setup.as_person(email) as c:
            assert (await c.get("/settings")).status_code == expected, (setup.kind, email)


async def test_a_viewer_cannot_post_a_comment_and_a_commenter_is_checked_like_anyone(
    setup: Setup,
) -> None:
    async with setup.as_person("vera@example.org") as c:
        r = await c.post(
            "/items/anything/comments",
            data={"csrf_token": setup.rig.csrf.token("vera@example.org"), "text": "hello"},
            headers=SAME_SITE,
        )
    assert r.status_code in (403, 404)
    assert setup.rig.db.query("SELECT 1 FROM outbox") == []


async def test_a_role_removed_while_the_person_is_signed_in_is_refused_next(setup: Setup) -> None:
    async with setup.as_person("cam@example.org") as c:
        assert (await c.get("/")).status_code == 200
        setup.lose_the_role_quietly("cam@example.org")
        r = await c.get("/")
    assert r.status_code == 403 and "You do not have access" in r.text


async def test_a_post_without_the_forgery_proof_is_refused(setup: Setup) -> None:
    async with setup.as_person(OWNER) as c:
        r = await c.post(
            "/settings/people/remove",
            data={"csrf_token": "wrong", "email": "vera@example.org"},
            headers=SAME_SITE,
        )
    assert r.status_code == 403 and "Request not verified" in r.text
    assert setup.rig.people.lookup("vera@example.org") is not None


async def test_nobody_signed_in_is_not_served_a_page(setup: Setup) -> None:
    async with setup.as_person(None) as c:
        r = await c.get("/", follow_redirects=False)
    assert r.status_code in (401, 303)
    assert "Draft" not in r.text and "Research" not in r.text
