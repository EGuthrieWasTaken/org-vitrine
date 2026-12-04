"""The leak-table rows that the canary crawl cannot reach (task 10.1; design.md decision 5).

The crawl seeds strings in item fields and looks at pages. Four rows of the table are about data
that never becomes an item field: the raw listing of ``git_status``, the state inside a ``stale``
error, the ``settings`` block of a list result, and the web code's reach into the backend package.
Each is checked here by planting a string in it and searching every place the service writes.
"""

import ast
import json
import logging
from pathlib import Path
from typing import Any

import pytest

from org_vitrine.backend.contract import Expectations, check_backend
from org_vitrine.store.outbox import Status
from org_vitrine.store.sync_status import SyncStatusStore
from org_vitrine.sync.state import SyncState
from org_vitrine.sync.worker import SyncWorker
from tests.support.comment_rig import Harness
from tests.support.fake_backend import ToolFailure
from tests.support.fixtures import ARCHIVE_FILE, TASK_FILE, make_backend
from tests.support.sync_rig import Rig
from tests.test_minimum_fetch import database_text
from tests.test_sync_step import step_for

SRC = Path(__file__).resolve().parent.parent / "src" / "org_vitrine"

GIT_PATH = "org/CANARY-GIT-PATH-1.org"
OUT_OF_SCOPE_PATH = "private/CANARY-GIT-PATH-2.txt"
GIT_SUBJECT = "CANARY-GIT-SUBJECT-1"
STALE_TITLE = "CANARY-STALE-TITLE-1"
STALE_PATH = "CANARY-STALE-ANCESTOR-1"
STALE_PROPERTY = "CANARY-STALE-PROPERTY-1"
SETTING_TAG = "CANARY-SETTING-TAG-1"
SETTING_ZONE = "Canary/Settings-Zone-1"


@pytest.fixture
async def h(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    await harness.read()
    return harness


def every_place_the_service_writes(h: Harness, caplog: pytest.LogCaptureFixture) -> str:
    """The database, its write-ahead log and every log record, as lower-case text."""
    h.rig.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    logs = "\n".join(f"{r.name} {r.getMessage()}" for r in caplog.records)
    assert logs, "nothing was logged, so a clean result would mean nothing"
    return (database_text(h.rig.db.path) + "\n" + logs).lower()


# ---- git_status and git_log -------------------------------------------------------------------


async def test_a_git_status_listing_never_reaches_the_database_or_the_logs(
    h: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    cid = h.submit("Task one")

    def listing(fetch: bool = False, limit: int = 500) -> dict[str, Any]:
        return {
            "branch": "main",
            "ahead": 0,
            "behind": 0,
            "changes": [
                {"path": GIT_PATH, "in_scope": True},
                {"path": OUT_OF_SCOPE_PATH, "in_scope": False},
            ],
            "log": [{"subject": GIT_SUBJECT}],
        }

    h.fake.tool_git_status = listing  # type: ignore[method-assign]
    status = SyncStatusStore(h.rig.db)
    worker = SyncWorker(
        cycle=step_for(h), status=status, interval=60, clock=lambda: h.rig.now, rng=lambda: 0.5
    )
    with caplog.at_level(logging.DEBUG):
        state = await worker.run_once()
    assert state is SyncState.UNEXPECTED_CHANGES  # the stray file stopped the write
    assert h.status(cid) is Status.QUEUED
    assert status.get(now=h.rig.now).last_error_code == "dirty_worktree"  # a fixed word
    text = every_place_the_service_writes(h, caplog)
    for planted in (GIT_PATH, OUT_OF_SCOPE_PATH, GIT_SUBJECT):
        assert planted.lower() not in text


def test_the_service_has_no_way_to_ask_for_the_commit_log() -> None:
    from org_vitrine.backend.reader import BackendReader
    from org_vitrine.backend.writer import BackendWriter

    # tests/test_write_boundary.py::test_only_known_backend_tools_are_named_anywhere keeps
    # ``git_log`` out of every module, so neither client can send it.
    for client in (BackendReader, BackendWriter):
        assert not [n for n in dir(client) if "log" in n.lower()], client
    assert "git_log" not in "\n".join(p.read_text() for p in SRC.rglob("*.py"))


def test_the_web_and_auth_code_import_only_the_contract_report_from_the_backend_package() -> None:
    """Raw backend output has no route to a template: the pages cannot be handed it."""
    allowed = {"org_vitrine.backend.contract"}
    seen: dict[str, set[str]] = {}
    for package in ("web", "auth"):
        for path in sorted((SRC / package).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                modules = []
                if isinstance(node, ast.ImportFrom) and node.module:
                    modules = [node.module]
                elif isinstance(node, ast.Import):
                    modules = [a.name for a in node.names]
                for module in modules:
                    if module.startswith("org_vitrine.backend") and module not in allowed:
                        seen.setdefault(path.name, set()).add(module)
    assert seen == {}


# ---- the state inside a stale error -------------------------------------------------------------


async def test_the_state_inside_a_stale_error_never_reaches_the_database_or_the_logs(
    h: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    cid = h.submit("Task one")

    def always_stale(**_args: Any) -> dict[str, Any]:
        state = {
            "title": STALE_TITLE,
            "path": ["Private Planning", STALE_PATH],
            "properties": {"SECRET": STALE_PROPERTY},
        }
        raise ToolFailure("stale", json.dumps({"error": "stale", "state": state}))

    h.fake.tool_org_add_note = always_stale  # type: ignore[method-assign]
    with caplog.at_level(logging.DEBUG):
        await h.cw.drain()
    assert h.status(cid) is Status.QUEUED and h.code(cid) == "stale"  # a fixed word
    text = every_place_the_service_writes(h, caplog)
    for planted in (STALE_TITLE, STALE_PATH, STALE_PROPERTY, "private planning"):
        assert planted.lower() not in text


# ---- the settings block of a list result --------------------------------------------------------


async def test_backend_settings_never_reach_the_database_the_logs_or_the_report(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fake = make_backend()
    fake.allowed_tags.append(SETTING_TAG)
    fake.timezone = SETTING_ZONE
    rig = Rig(fake, tmp_path)
    expect = Expectations(
        shared_tag="advisor",
        hide_tag="noadvisor",
        keywords=tuple(fake.keywords),
        timezone="Etc/UTC",
        task_file=TASK_FILE,
        archive_files=(ARCHIVE_FILE,),
    )
    with caplog.at_level(logging.DEBUG):
        report = await check_backend(rig.reader, expect)
        await rig.cycle.run()
    assert "timezone_mismatch" in report.problems  # the mismatch is reported, as a code only
    rig.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    logs = "\n".join(f"{r.name} {r.getMessage()}" for r in caplog.records)
    text = (database_text(rig.db.path) + "\n" + logs + "\n" + repr(report)).lower()
    for planted in (SETTING_TAG, SETTING_ZONE):
        assert planted.lower() not in text
