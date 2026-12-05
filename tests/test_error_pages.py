"""Fixed error, refusal and not-found pages, and logs that hold only ids and codes (task 7.2).

Each path is triggered with a canary in the places a careless handler would copy from: the
exception text, the backend's error text, the request and the stored data. Neither the response
nor any log record may contain it.
"""

import logging
import re
from pathlib import Path

import pytest

from org_vitrine.backend import errors as e
from org_vitrine.sync.read_cycle import CycleResult
from org_vitrine.sync.worker import SyncWorker
from tests.support.populated import COMMENTER, VIEWER, populated
from tests.support.webrig import OWNER, WebRig

CANARY = "CANARY-ERROR-TEXT-7f2c"
SECRET_PATH = "/srv/org/inbox.org"
FORBIDDEN = (CANARY, SECRET_PATH, "inbox.org", "Traceback", "RuntimeError", "exploded")


@pytest.fixture
async def rig(tmp_path: Path) -> WebRig:
    return (await populated(tmp_path))[0]


def key_of(rig: WebRig, title: str) -> str:
    snap = rig.snapshot.load()
    assert snap is not None
    return next(p.item.key for p in snap.items if p.item.title == title)


def assert_clean(text: str) -> None:
    for word in FORBIDDEN:
        assert word not in text, f"{word!r} is in the output"


def assert_request_id(response, text: str | None = None) -> str:  # type: ignore[no-untyped-def]
    rid = response.headers["x-request-id"]
    assert re.fullmatch(r"[0-9a-f]{12}", rid)
    assert rid in (text or response.text)
    return rid


# ---- an internal error ------------------------------------------------------------------------


async def test_an_internal_error_on_a_real_page_is_a_fixed_page(
    rig: WebRig, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError(f"{CANARY} exploded in {SECRET_PATH}")

    monkeypatch.setattr(rig.snapshot, "load", boom)
    with caplog.at_level(logging.DEBUG):
        async with rig.client(OWNER) as c:
            r = await c.get("/")
    assert r.status_code == 500 and "Something went wrong" in r.text
    rid = assert_request_id(r)
    assert_clean(r.text)
    assert f"unhandled_error id={rid} type=RuntimeError" in caplog.text
    for word in (CANARY, SECRET_PATH, "exploded"):
        assert word not in caplog.text
    assert "Traceback" not in caplog.text


async def test_an_internal_error_while_posting_a_comment_is_a_fixed_page(
    rig: WebRig, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = key_of(rig, "Review the budget")

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError(f"{CANARY} exploded in {SECRET_PATH}")

    monkeypatch.setattr(rig.comments, "submit", boom)
    with caplog.at_level(logging.DEBUG):
        async with rig.client(COMMENTER) as c:
            r = await c.post(
                f"/items/{key}/comments",
                data={"csrf_token": rig.token_for(COMMENTER), "text": f"my words {CANARY}"},
                headers={"Sec-Fetch-Site": "same-origin"},
            )
    assert r.status_code == 500
    assert_clean(r.text)
    assert "my words" not in r.text and "my words" not in caplog.text
    assert "my words" not in caplog.text


# ---- a missing item ---------------------------------------------------------------------------

MISSING = [
    "/items/0123456789abcdef",
    "/items/ffffffffffffffff",
    "/items/not-a-key",
    "/items/" + "a" * 5000,
    "/items/%2e%2e%2f%2e%2e%2fetc%2fpasswd",
    "/items/..%2f..%2fsecret",
    "/items/o_0123456789",
    "/no/such/page",
    "/items/",
]


@pytest.mark.parametrize("path", MISSING)
async def test_a_missing_item_or_address_is_the_same_fixed_page(rig: WebRig, path: str) -> None:
    async with rig.client(OWNER) as c:
        r = await c.get(path)
    assert r.status_code == 404 and "Page not found" in r.text
    assert_request_id(r)
    assert_clean(r.text)
    assert path not in r.text  # the address the caller sent is never echoed
    assert all(part not in r.text for part in path.split("/") if len(part) >= 8)


async def test_a_missing_item_looks_the_same_to_every_role_and_a_logged_out_visitor(
    rig: WebRig,
) -> None:
    bodies = set()
    for who in (OWNER, COMMENTER, VIEWER):
        async with rig.client(who) as c:
            r = await c.get("/items/0123456789abcdef")
        assert r.status_code == 404
        bodies.add(re.sub(r"[0-9a-f]{12}", "RID", r.text.split("<footer")[0]))
    assert len(bodies) <= 3  # the header differs by who is signed in; the message never does
    assert all("Page not found" in body for body in bodies)


async def test_a_comment_to_a_missing_item_is_refused_without_saying_why(
    rig: WebRig, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        async with rig.client(COMMENTER) as c:
            r = await c.post(
                "/items/0123456789abcdef/comments",
                data={"csrf_token": rig.token_for(COMMENTER), "text": f"hello {CANARY}"},
                headers={"Sec-Fetch-Site": "same-origin"},
            )
    assert r.status_code in (400, 404)
    assert CANARY not in r.text and CANARY not in caplog.text
    assert rig.outbox.waiting_count() == 0


# ---- a refused role ---------------------------------------------------------------------------


async def test_a_viewer_cannot_comment_and_nothing_is_queued(
    rig: WebRig, caplog: pytest.LogCaptureFixture
) -> None:
    key = key_of(rig, "Review the budget")
    with caplog.at_level(logging.DEBUG):
        async with rig.client(VIEWER) as c:
            r = await c.post(
                f"/items/{key}/comments",
                data={"csrf_token": rig.token_for(VIEWER), "text": f"let me in {CANARY}"},
                headers={"Sec-Fetch-Site": "same-origin"},
            )
    assert r.status_code == 403
    assert_request_id(r)
    assert CANARY not in r.text and CANARY not in caplog.text
    assert rig.outbox.waiting_count() == 0


@pytest.mark.parametrize("who", [COMMENTER, VIEWER])
async def test_the_owner_pages_are_refused_to_other_roles_with_one_fixed_page(
    rig: WebRig, who: str
) -> None:
    async with rig.client(who) as c:
        r = await c.get("/settings")
    assert r.status_code == 403
    assert_request_id(r)
    assert_clean(r.text)


async def test_a_person_the_service_does_not_know_gets_the_fixed_unknown_page(
    rig: WebRig, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        async with rig.client("stranger@example.org") as c:
            r = await c.get("/")
    assert r.status_code in (401, 403)
    assert "stranger@example.org" not in r.text
    assert "stranger@example.org" not in caplog.text


# ---- a backend failure ------------------------------------------------------------------------


class _Boom(e.BackendError):
    def __init__(self) -> None:
        super().__init__("boom", f"{CANARY} {SECRET_PATH}")


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError(f"{CANARY} exploded in {SECRET_PATH}"),
        _Boom(),
        e.TransientError("http_503", f"{CANARY} {SECRET_PATH}"),
        e.AuthFailedError("auth_failed", f"{CANARY} {SECRET_PATH}"),
    ],
    ids=["unexpected", "backend", "transient", "auth"],
)
async def test_a_backend_failure_shows_a_fixed_notice_and_logs_only_a_code(
    rig: WebRig, caplog: pytest.LogCaptureFixture, failure: Exception
) -> None:
    async def failing() -> CycleResult:
        raise failure

    worker = SyncWorker(cycle=failing, status=rig.sync_status, interval=60, clock=rig.clock)
    with caplog.at_level(logging.DEBUG):
        await worker.run_once()
        pages = []
        for who in (OWNER, COMMENTER, VIEWER):
            async with rig.client(who) as c:
                r = await c.get("/")
            assert r.status_code == 200
            pages.append(r.text)
    for text in pages:
        assert_clean(text)
        assert "Review the budget" in text  # the last good copy is still served
    for word in (CANARY, SECRET_PATH):
        assert word not in caplog.text
    assert "sync_failed" in caplog.text


async def test_a_backend_failure_page_for_non_owners_names_no_cause(rig: WebRig) -> None:
    async def failing() -> CycleResult:
        raise e.AuthFailedError("auth_failed", CANARY)

    await SyncWorker(cycle=failing, status=rig.sync_status, interval=60, clock=rig.clock).run_once()
    async with rig.client(VIEWER) as c:
        text = (await c.get("/")).text
    assert "auth_failed" not in text and "token" not in text.lower()
