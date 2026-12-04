"""Accessibility of the rendered pages (task 7.5): axe-core and a keyboard walk in a real browser.

These tests need Node, the packages in ``tests/a11y`` (``npm ci``) and a Chromium that Playwright
can start (``npx playwright install --with-deps chromium``), so the default test run skips them.
CI runs them in their own job with ``pytest -m a11y``. ``A11Y_CHROMIUM`` points at a browser that
is already installed.

The service is started for real (uvicorn, on a free port) with its pages filled from the fake
backend, and the browser signs in with the test-only identity header.
"""

import json
import os
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn

from org_vitrine.auth.permissions import Role, User
from org_vitrine.backend.contract import ContractReport
from org_vitrine.store.outbox import Status
from org_vitrine.sync.state import SyncState
from tests.support.populated import COMMENTER, VIEWER, populated
from tests.support.webrig import IDENTITY_HEADER, OWNER, WebRig

pytestmark = pytest.mark.a11y

HERE = Path(__file__).resolve().parent / "a11y"
BLOCKING = {"serious", "critical"}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def key_of(rig: WebRig, title: str) -> str:
    snap = rig.snapshot.load()
    assert snap is not None
    return next(p.item.key for p in snap.items if p.item.title == title)


@pytest.fixture
async def served(tmp_path: Path) -> Iterator[tuple[str, WebRig]]:
    rig, _ = await populated(tmp_path)
    # Fill the pages that only show something in unusual states, so they are checked too.
    cam = User(COMMENTER, "Cam Commenter", Role.COMMENTER)
    key = key_of(rig, "Review the budget")
    held = rig.comments.submit(cam, key, "Please check the totals")
    rig.outbox.claim(held, now=rig.clock.now)
    rig.outbox.transition(held, Status.NEEDS_ATTENTION, now=rig.clock.now, code="target_unsure")
    rig.comments.submit(cam, key, "A second comment, still waiting")
    rig.sync_status.record_failure(
        now=rig.clock.now, state=SyncState.CONFLICT, code="conflict", next_attempt_at=None
    )
    rig.ctx.backend_info.report = ContractReport(("keywords_mismatch",), (), "software", None)
    port = free_port()
    server = uvicorn.Server(
        uvicorn.Config(rig.app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started, "the test server did not start"
    try:
        yield f"http://127.0.0.1:{port}", rig
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def plan_for(rig: WebRig) -> dict[str, object]:
    alpha = key_of(rig, "Research Project Alpha")
    budget = key_of(rig, "Review the budget")
    archived = key_of(rig, "Collect interview data")
    pages = ["/", f"/items/{alpha}", f"/items/{budget}", f"/items/{archived}"]
    errors = ["/items/0000000000000000", "/nowhere"]
    return {
        "people": [
            {
                "name": "owner",
                "headers": {IDENTITY_HEADER: OWNER},
                "paths": [*pages, "/status", "/settings", *errors],
            },
            {
                "name": "commenter",
                "headers": {IDENTITY_HEADER: COMMENTER},
                "paths": [*pages, "/status", *errors],
            },
            {
                "name": "viewer",
                "headers": {IDENTITY_HEADER: VIEWER},
                "paths": [*pages, "/settings", *errors],
            },
            {"name": "visitor", "headers": {}, "paths": ["/"]},
        ]
    }


@pytest.fixture
def results(served: tuple[str, WebRig], tmp_path: Path) -> list[dict[str, object]]:
    if shutil.which("node") is None:
        pytest.fail("Node is needed for the accessibility check")
    if not (HERE / "node_modules" / "axe-core").is_dir():
        pytest.fail("run `npm ci` in tests/a11y first")
    base, rig = served
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(plan_for(rig)))
    run = subprocess.run(  # noqa: S603
        ["node", str(HERE / "run_axe.mjs"), base, str(plan)],  # noqa: S607
        capture_output=True,
        text=True,
        timeout=300,
        env={**os.environ},
        check=False,
    )
    assert run.returncode == 0, run.stderr[-2000:]
    out: list[dict[str, object]] = json.loads(run.stdout)
    return out


def test_every_page_was_checked_in_both_colour_schemes(results: list[dict[str, object]]) -> None:
    assert len(results) >= 2 * 22
    assert {r["scheme"] for r in results} == {"light", "dark"}
    statuses = {(r["who"], r["path"]): r["status"] for r in results if r["scheme"] == "light"}
    assert statuses[("owner", "/status")] == 200
    assert statuses[("viewer", "/settings")] == 403
    assert statuses[("owner", "/nowhere")] == 404
    assert statuses[("visitor", "/")] == 401


def test_no_page_has_a_serious_accessibility_violation(results: list[dict[str, object]]) -> None:
    found = [
        f"{r['scheme']} {r['who']} {r['path'][:30]}: {v['id']} ({v['impact']}) {v['targets']}"  # type: ignore[index]
        for r in results
        for v in r["violations"]  # type: ignore[attr-defined]
        if v["impact"] in BLOCKING
    ]
    assert found == []


def test_no_page_has_any_violation_at_all(results: list[dict[str, object]]) -> None:
    found = sorted(
        {
            f"{v['id']} ({v['impact']}): {v['help']}"  # type: ignore[index]
            for r in results
            for v in r["violations"]  # type: ignore[attr-defined]
        }
    )
    assert found == []


def test_everything_can_be_reached_and_seen_with_the_keyboard_alone(
    results: list[dict[str, object]],
) -> None:
    problems = []
    for r in results:
        k = r["keyboard"]
        where = f"{r['scheme']} {r['who']} {r['path'][:30]}"
        if k["unreachable"]:  # type: ignore[index]
            problems.append(f"{where}: unreachable controls {k['unreachable']}")  # type: ignore[index]
        if k["noOutline"]:  # type: ignore[index]
            problems.append(f"{where}: no focus outline on {set(k['noOutline'])}")  # type: ignore[index]
        if k["controls"] and not k["firstIsSkip"]:  # type: ignore[index]
            problems.append(f"{where}: the first stop is not the skip link")
        if k["controls"] and not k["skipVisible"]:  # type: ignore[index]
            problems.append(f"{where}: the skip link is not visible when focused")
    assert problems == []
