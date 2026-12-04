"""Wiring: settings -> clients -> write step and read cycle -> worker -> app lifespan."""

import asyncio
from collections.abc import Callable
from pathlib import Path

import httpx

from org_vitrine.auth.access import AccessProvider
from org_vitrine.auth.permissions import Role
from org_vitrine.backend import errors as e
from org_vitrine.runtime import build_runtime
from org_vitrine.settings import load_settings
from org_vitrine.store.outbox import Status
from org_vitrine.store.sync_status import SyncStatusStore
from org_vitrine.sync.state import SyncState, classify
from tests.support.fake_backend import FakeBackend
from tests.support.fixtures import make_backend
from tests.support.webrig import IDENTITY_HEADER, OWNER, env

COMMENTER = "cam@example.org"


def settings_for(fake: FakeBackend, tmp_path: Path, **extra: str):  # type: ignore[no-untyped-def]
    return load_settings(
        env(
            BACKEND_TOKEN_RO=fake.ro_token,
            BACKEND_TOKEN_RW=fake.rw_token,
            DATA_DIR=str(tmp_path / "data"),
            BACKEND_ARCHIVE_FILES="archive/inbox.org_archive",
            **extra,
        )
    )


async def until(condition: Callable[[], bool], seconds: float = 5.0) -> None:
    for _ in range(int(seconds / 0.02)):
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timed out waiting for the service")


def runtime_for(fake: FakeBackend, tmp_path: Path, **kw: object):  # type: ignore[no-untyped-def]
    return build_runtime(
        settings_for(fake, tmp_path),
        backend_transport=httpx.ASGITransport(app=fake.app),
        **kw,  # type: ignore[arg-type]
    )


async def test_the_runtime_is_built_from_settings_alone(tmp_path: Path) -> None:
    rt = runtime_for(make_backend(), tmp_path)
    assert isinstance(rt.ctx.provider, AccessProvider)
    assert rt.ctx.settings.owner_email == OWNER
    assert rt.ctx.people.lookup(OWNER) is not None  # the configured owner always exists
    assert (tmp_path / "data").is_dir()
    await rt.aclose()


async def test_the_app_reads_the_backend_while_it_runs_and_serves_the_result(
    tmp_path: Path,
) -> None:
    fake = make_backend()
    rt = runtime_for(fake, tmp_path)
    rt.ctx.provider = _header_provider()  # the real provider needs Cloudflare; see test_access
    async with rt.app.router.lifespan_context(rt.app):
        await until(lambda: rt.ctx.snapshot.meta() is not None)
        transport = httpx.ASGITransport(app=rt.app)
        async with httpx.AsyncClient(
            transport=transport, base_url="https://testserver", headers={IDENTITY_HEADER: OWNER}
        ) as c:
            page = await c.get("/")
    assert page.status_code == 200 and "Research Project Alpha" in page.text
    assert rt.ctx.sync_status.get(now=rt.ctx.clock()).state in (SyncState.OK, SyncState.LOADING)


async def test_a_submitted_comment_is_written_without_waiting_for_the_interval(
    tmp_path: Path,
) -> None:
    fake = make_backend()
    rt = runtime_for(fake, tmp_path, nudge_seconds=0.0)
    rt.ctx.provider = _header_provider()
    rt.ctx.people.add(
        actor=OWNER, email=COMMENTER, display_name="Cam Commenter", role=Role.COMMENTER
    )
    async with rt.app.router.lifespan_context(rt.app):
        await until(lambda: rt.ctx.snapshot.meta() is not None)
        snap = rt.ctx.snapshot.load()
        assert snap is not None
        key = next(p.item.key for p in snap.items if p.item.title == "Review the budget")
        transport = httpx.ASGITransport(app=rt.app)
        async with httpx.AsyncClient(
            transport=transport, base_url="https://testserver", headers={IDENTITY_HEADER: COMMENTER}
        ) as c:
            r = await c.post(
                f"/items/{key}/comments",
                data={"csrf_token": rt.ctx.csrf.token(COMMENTER), "text": "Hello there"},
                headers={"Sec-Fetch-Site": "same-origin"},
            )
            assert r.status_code == 303
        await until(lambda: any(j.status is Status.CONFIRMED for j in _all(rt)), seconds=10)
    assert "Hello there" in fake.remote["inbox.org"]


def _all(rt):  # type: ignore[no-untyped-def]
    return [rt.ctx.outbox.get(c) for c in _ids(rt)]


def _ids(rt):  # type: ignore[no-untyped-def]
    return [r["comment_id"] for r in rt.ctx.db.query("SELECT comment_id FROM outbox")]


def _header_provider():  # type: ignore[no-untyped-def]
    from tests.support.webrig import FakeProvider

    return FakeProvider()


async def test_a_backend_that_does_not_match_the_settings_is_reported_not_trusted(
    tmp_path: Path,
) -> None:
    fake = make_backend(keywords=["TODO", "|", "DONE"])  # the settings expect NEXT, WAIT, ...
    rt = runtime_for(fake, tmp_path)
    async with rt.app.router.lifespan_context(rt.app):
        await until(
            lambda: rt.ctx.sync_status.get(now=rt.ctx.clock()).state is SyncState.MISCONFIGURED
        )
    status = rt.ctx.sync_status.get(now=rt.ctx.clock())
    assert status.last_error_code == "contract_mismatch"
    assert rt.ctx.snapshot.meta() is None  # nothing was read from a backend that is not trusted
    assert rt.ctx.backend_info.report is not None and rt.ctx.backend_info.report.problems


def test_a_contract_mismatch_is_classified_as_a_wrong_configuration() -> None:
    found = classify(e.ContractMismatchError("contract_mismatch"))
    assert found.state is SyncState.MISCONFIGURED and found.code == "contract_mismatch"
    assert isinstance(e.from_code("contract_mismatch"), e.ContractMismatchError)


# ---- nudging the worker ----------------------------------------------------------------------


def test_a_nudge_brings_the_next_cycle_forward_but_never_past_a_backoff(tmp_path: Path) -> None:
    from org_vitrine.store.db import Database

    status = SyncStatusStore(Database(tmp_path / "v.db"))
    status.record_success(now=100, complete=True, next_attempt_at=160)
    status.nudge(now=110, delay=2)
    assert status.get(now=110).next_attempt_at == 112
    status.nudge(now=111, delay=60)  # later than what is already planned: no change
    assert status.get(now=111).next_attempt_at == 112
    status.record_failure(now=120, state=SyncState.CONFLICT, code="conflict", next_attempt_at=400)
    status.nudge(now=121, delay=0)  # backing off from a failure: the delay stays
    assert status.get(now=121).next_attempt_at == 400
