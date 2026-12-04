"""The leak crawl (task 7.4): every route as every role, with hostile input, on every error path.

It visits every route the application has (read from the route table, so a new route is visited
without editing this file, or the crawl says it cannot fill one of its parameters), as the owner,
a commenter, a viewer, a person with no role and a visitor who is not signed in. After each
request it scans what the client could see (status, headers, cookies and body) for the canaries
that mark private data, raw backend ids, the people's addresses, and the owner-only error code.
It also sends those canaries *in* the request, so a page that echoes its input is found too.
"""

import html
import logging
import re
from dataclasses import dataclass, replace
from pathlib import Path

import httpx
import pytest

from org_vitrine.auth.permissions import Role
from org_vitrine.projection.model import PublicComment
from tests.support.fixtures import CANARIES
from tests.support.leakscan import find_leaks
from tests.support.populated import COMMENTER, VIEWER, populated
from tests.support.routes import api_routes
from tests.support.webrig import OWNER, WebRig

STRANGER = "stranger@example.org"
ROLES: dict[str, str | None] = {
    "owner": OWNER,
    "commenter": COMMENTER,
    "viewer": VIEWER,
    "stranger": STRANGER,
    "anonymous": None,
}
OWNER_ONLY_CODE = "zzqq_owner_only_code"
SAME_SITE = {"Sec-Fetch-Site": "same-origin"}
A_CANARY = CANARIES["untagged task title"]

HOSTILE_VALUES = [
    A_CANARY,
    "o_0123456789",
    "0" * 16,
    "f" * 16,
    "../../etc/passwd",
    "%2e%2e%2f%2e%2e%2fetc%2fpasswd",
    "%00",
    "%ZZ",
    "%E2%80%AE%E2%80%8B",
    "x" * 4000,
    "<script>alert(1)</script>",
    "' OR 1=1 --",
    "{{7*7}}",
    "${7*7}",
    ".",
    "..",
    "caf%C3%A9",
]
HOSTILE_FORM = [
    A_CANARY,
    "x" * 30_000,
    "x" * 300_000,
    "\x00\x1b[31m‮",
    "{{7*7}} ${7*7} <script>alert(1)</script>",
    "c-00000000",
    "' OR 1=1 --",
    "",
]


@dataclass
class Finding:
    who: str
    method: str
    path: str
    problem: str

    def __str__(self) -> str:
        return f"{self.who} {self.method} {self.path[:80]}: {self.problem}"


def seen_by_client(response: httpx.Response) -> str:
    """What the client was shown: not the request it sent (that may hold the canary on purpose)."""
    parts = [str(response.status_code)]
    parts += [f"{k}: {v}" for k, v in response.headers.items()]
    parts += [f"{c.name}={c.value}" for c in response.cookies.jar]
    parts.append(response.text)
    return "\n".join(parts)


class Crawler:
    def __init__(self, rig: WebRig, *, expect_no_server_errors: bool = True) -> None:
        self.rig = rig
        self.findings: list[Finding] = []
        self.requests = 0
        self.expect_no_server_errors = expect_no_server_errors
        self.visited: set[tuple[str, str]] = set()
        snap = rig.snapshot.load()
        self.keys = [p.item.key for p in snap.items] if snap else []
        self.emails = [OWNER, COMMENTER, VIEWER]
        self.tokens = ["x" * 43]
        if rig.accounts is not None:  # a real invitation, so the pages behind a good link are seen
            self.tokens.append(
                rig.accounts.invite(
                    actor=OWNER, email="invitee@example.org", display_name="Ina", role=Role.VIEWER
                )
            )

    def extra_strings(self, who: str) -> list[str]:
        extra = [OWNER_ONLY_CODE] if who != "owner" else []
        if who != "owner":
            extra += [e for e in self.emails if e != ROLES[who]]
        return extra

    def check(
        self, who: str, method: str, path: str, response: httpx.Response, *, echo_ok: bool = False
    ) -> None:
        self.requests += 1
        problems = find_leaks(seen_by_client(response), extra_strings=self.extra_strings(who))
        if self.expect_no_server_errors and response.status_code >= 500:
            problems.append(f"status {response.status_code}")
        if "x-request-id" not in response.headers:
            problems.append("no request id")
        if (
            not echo_ok
            and response.status_code in (400, 401, 403, 404, 413, 429)
            and "<h1>" in response.text
        ):
            # a value typed into a form comes back escaped if it comes back at all
            shown = response.text + html.unescape(response.text)
            tried = [v for v in (*HOSTILE_VALUES, *HOSTILE_FORM) if 6 < len(v) <= 100]
            problems += [f"echoed {v[:30]!r}" for v in tried if v in shown and v != "caf%C3%A9"]
        for problem in problems:
            self.findings.append(Finding(who, method, path, str(problem)))

    def paths_for(self, template: str, *, hostile_values: bool = True) -> list[str]:
        names = re.findall(r"{(\w+)}", template)
        if not names:
            return [template]
        if names == ["token"]:
            values = [*self.tokens, *(HOSTILE_VALUES if hostile_values else [])]
            return [template.format(token=v) for v in values]
        if names != ["key"]:
            raise AssertionError(f"the crawl cannot fill {names} in {template}: teach it")
        values = list(self.keys)
        if hostile_values:
            values += HOSTILE_VALUES
        return [template.format(key=v) for v in values]

    async def crawl(self, only_who: list[str] | None = None) -> None:
        for route in api_routes(self.rig.app):
            for who in only_who or list(ROLES):
                await self.visit_route(route, who)

    async def visit_route(self, route, who: str) -> None:  # type: ignore[no-untyped-def]
        email = ROLES[who]
        async with self.rig.client(email) as c:
            if "GET" in route.methods:
                for path in self.paths_for(route.path):
                    self.visited.add((route.path, who))
                    for query in (
                        "",
                        "?msg=" + A_CANARY,
                        "?msg=" + "x" * 5000,
                        "?a=1&a=2&msg=sent",
                    ):
                        response = await c.get(path + query)
                        self.check(who, "GET", path + query, response)
            if "POST" in route.methods:
                fields = [p.name for p in route.dependant.body_params]
                for path in self.paths_for(route.path):
                    self.visited.add((route.path, who))
                    # A person who may use a form is shown their own input again when it is
                    # refused (a comment's draft, an address typed into the settings), so the
                    # canary is sent only to people the form refuses outright.
                    may_use = who == "owner" or (
                        who == "commenter" and route.path.endswith("/comments")
                    )
                    values = [v for v in HOSTILE_FORM if v != A_CANARY] if may_use else HOSTILE_FORM
                    for value in values[:5] if len(path) > 60 else values:
                        data = dict.fromkeys(fields, value)
                        if email:
                            data["csrf_token"] = self.rig.token_for(email)
                        response = await c.post(path, data=data, headers=SAME_SITE)
                        self.check(who, "POST", path, response, echo_ok=may_use)
                    # also a post without the proof of origin and without a token
                    response = await c.post(path, data=dict.fromkeys(fields, A_CANARY))
                    self.check(who, "POST", path, response)


@pytest.fixture
async def rig(tmp_path: Path) -> WebRig:
    web, _ = await populated(tmp_path)
    return web


@pytest.fixture
async def accounts_rig(tmp_path: Path) -> WebRig:
    web, _ = await populated(tmp_path, accounts=True)
    return web


def table_sizes(rig: WebRig) -> dict[str, int]:
    return {
        t: rig.db.one(f"SELECT COUNT(*) AS n FROM {t}")["n"]  # noqa: S608
        for t in ("users", "audit", "outbox", "comment_ledger")
    }


# ---- the crawl ----------------------------------------------------------------------------------


async def test_every_route_as_every_role_leaks_nothing(rig: WebRig) -> None:
    crawler = Crawler(rig)
    await crawler.crawl()
    assert crawler.requests > 500, "the crawl visited suspiciously few pages"
    assert [str(f) for f in crawler.findings] == []


async def test_every_route_under_the_accounts_provider_leaks_nothing_either(
    accounts_rig: WebRig,
) -> None:
    crawler = Crawler(accounts_rig)
    await crawler.crawl()
    routes = {r.path for r in api_routes(accounts_rig.app)}
    assert routes >= {"/login", "/logout", "/accept/{token}", "/accept/{token}/confirm"}
    assert routes >= {"/settings/accounts/invite", "/settings/accounts/reissue"}
    assert {path for path, _who in crawler.visited} >= routes
    assert crawler.requests > 700, "the crawl visited suspiciously few pages"
    assert [str(f) for f in crawler.findings] == []


async def test_the_crawl_visits_every_route_for_every_role(rig: WebRig) -> None:
    crawler = Crawler(rig)
    await crawler.crawl()
    routes = {r.path for r in api_routes(rig.app)}
    assert routes >= {"/", "/items/{key}", "/status", "/settings", "/items/{key}/comments"}
    assert {(path, who) for path in routes for who in ROLES} == crawler.visited


async def test_a_hostile_post_by_someone_who_may_not_post_changes_nothing(rig: WebRig) -> None:
    before = table_sizes(rig)
    crawler = Crawler(rig)
    await crawler.crawl(only_who=["viewer", "stranger", "anonymous"])
    assert [str(f) for f in crawler.findings] == []
    assert table_sizes(rig) == before


async def test_a_commenter_posting_hostile_input_cannot_reach_the_owner_pages(
    rig: WebRig,
) -> None:
    before = table_sizes(rig)
    crawler = Crawler(rig)
    async with rig.client(COMMENTER) as c:
        for path in ("/settings/people/add", "/settings/people/role", "/status/sync-now"):
            for value in HOSTILE_FORM[:4]:
                r = await c.post(
                    path,
                    data={
                        "csrf_token": rig.token_for(COMMENTER),
                        "email": value,
                        "role": "owner",
                        "display_name": value,
                    },
                    headers=SAME_SITE,
                )
                assert r.status_code in (403, 413)
                crawler.check("commenter", "POST", path, r)
    assert [str(f) for f in crawler.findings] == []
    assert table_sizes(rig) == before


# ---- the error paths ----------------------------------------------------------------------------


async def test_an_internal_error_on_every_page_leaks_nothing(
    rig: WebRig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError(f"{A_CANARY} {OWNER_ONLY_CODE} /srv/org/inbox.org")

    crawler = Crawler(rig, expect_no_server_errors=False)  # reads the keys before the failure
    monkeypatch.setattr(rig.snapshot, "load", boom)
    monkeypatch.setattr(rig.snapshot, "find", boom)
    with caplog.at_level(logging.DEBUG):
        await crawler.crawl()
    assert [str(f) for f in crawler.findings if "status 5" not in f.problem] == []
    # the test client logs the addresses it asks for; only the service's own records count
    service_log = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("org_"))
    assert "unhandled_error" in service_log
    for word in (A_CANARY, "/srv/org", OWNER_ONLY_CODE, "exploded"):
        assert word not in service_log


async def test_a_backend_failure_state_is_shown_to_the_owner_only(rig: WebRig) -> None:
    from org_vitrine.sync.state import SyncState

    rig.sync_status.record_failure(
        now=rig.clock.now,
        state=SyncState.CONFLICT,
        code=OWNER_ONLY_CODE,
        next_attempt_at=rig.clock.now + 600,
    )
    owner = await (await _get(rig, OWNER, "/status")).aread()
    assert b"conflict" in owner
    crawler = Crawler(rig)
    await crawler.crawl()
    assert [str(f) for f in crawler.findings] == []


async def _get(rig: WebRig, who: str, path: str) -> httpx.Response:
    async with rig.client(who) as c:
        return await c.get(path)


async def test_the_pages_before_the_first_read_and_with_nothing_shared_leak_nothing(
    tmp_path: Path,
) -> None:
    from tests.support.webrig import WebRig as Fresh

    empty = Fresh(tmp_path)
    empty.people.add(
        actor=OWNER,
        email=COMMENTER,
        display_name="Cam Commenter",
        role=__import__("org_vitrine.auth.permissions", fromlist=["Role"]).Role.COMMENTER,
    )
    crawler = Crawler(empty)
    await crawler.crawl()
    assert [str(f) for f in crawler.findings] == []


# ---- the crawl itself can fail ------------------------------------------------------------------

RENDERED_FIELDS = ["title", "state", "scheduled", "deadline", "closed", "effort"]


def with_field(rig: WebRig, title: str, field: str, value: object) -> None:
    snap = rig.snapshot.load()
    assert snap is not None
    rows = [
        ("inbox.org", replace(p, item=replace(p.item, **{field: value})))
        if p.item.title == title
        else ("inbox.org", p)
        for p in snap.items
    ]
    rig.snapshot.replace(meta=snap.meta, rows=rows, cache={})


@pytest.mark.parametrize("field", RENDERED_FIELDS)
async def test_the_crawl_fails_when_a_canary_is_in_a_rendered_field(
    rig: WebRig, field: str
) -> None:
    with_field(rig, "Review the budget", field, A_CANARY)
    crawler = Crawler(rig)
    for route in api_routes(rig.app):
        if route.path in ("/", "/items/{key}") and "GET" in route.methods:
            await crawler.visit_route(route, "viewer")
    assert any("canary" in f.problem for f in crawler.findings), f"{field} is not scanned"


async def test_tags_are_not_shown_on_any_page(rig: WebRig) -> None:
    with_field(rig, "Review the budget", "tags", (A_CANARY,))
    crawler = Crawler(rig)
    for route in api_routes(rig.app):
        if route.path in ("/", "/items/{key}") and "GET" in route.methods:
            await crawler.visit_route(route, "viewer")
    assert crawler.findings == []


async def test_the_crawl_fails_when_a_canary_is_in_a_comment(rig: WebRig) -> None:
    snap = rig.snapshot.load()
    assert snap is not None
    target = next(p for p in snap.items if p.item.title == "Review the budget")
    comment = PublicComment("c-12345678", "Cam Commenter", "commenter", None, (A_CANARY,))
    with_field(rig, "Review the budget", "comments", (comment,))
    assert target.item.key
    crawler = Crawler(rig)
    for route in api_routes(rig.app):
        if route.path == "/items/{key}" and "GET" in route.methods:
            await crawler.visit_route(route, "viewer")
    assert any("canary" in f.problem for f in crawler.findings)


async def test_the_crawl_fails_when_a_page_shows_a_raw_backend_id(rig: WebRig) -> None:
    with_field(rig, "Review the budget", "title", "see o_0123456789")
    crawler = Crawler(rig)
    for route in api_routes(rig.app):
        if route.path == "/" and "GET" in route.methods:
            await crawler.visit_route(route, "viewer")
    assert any("raw-id" in f.problem for f in crawler.findings)
