"""Workflow files follow the repository's CI rules (task 1.2)."""

import re
from pathlib import Path

WORKFLOWS = sorted((Path(__file__).resolve().parent.parent / ".github" / "workflows").glob("*.yml"))
USES_RE = re.compile(r"^\s*-?\s*uses:\s*(\S+)", re.MULTILINE)
SHA_RE = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")


def test_there_is_at_least_one_workflow() -> None:
    assert WORKFLOWS, "task 1.2 requires .github/workflows/ci.yml"


def test_third_party_actions_are_pinned_to_a_commit() -> None:
    for wf in WORKFLOWS:
        for ref in USES_RE.findall(wf.read_text()):
            if ref.startswith("./"):
                continue
            assert SHA_RE.match(ref), f"{wf.name}: {ref} is not pinned to a commit"


def test_permissions_are_declared_read_only_by_default() -> None:
    for wf in WORKFLOWS:
        text = wf.read_text()
        top = re.search(r"^permissions:\s*\n((?:[ ]+\S.*\n)+)", text, re.MULTILINE)
        assert top, f"{wf.name}: missing top-level permissions"
        assert "write" not in top.group(1), f"{wf.name}: top-level permissions must be read-only"


def test_pull_request_target_is_not_used() -> None:
    for wf in WORKFLOWS:
        assert "pull_request_target" not in wf.read_text(), wf.name


def test_ci_runs_on_pull_requests_and_pushes_to_main() -> None:
    text = (WORKFLOWS[0].parent / "ci.yml").read_text()
    assert re.search(r"^\s+pull_request:", text, re.MULTILINE)
    assert re.search(r"^\s+push:\s*\n\s+branches: \[main\]", text, re.MULTILINE)
    for step in ("ruff check", "ruff format --check", "mypy", "pytest", "pip-audit", "hygiene"):
        assert step in text, f"ci.yml is missing the {step} step"


def test_ci_scans_the_whole_history_for_private_strings() -> None:
    """A string removed later is still public (task 10.4): the scan needs every commit."""
    text = (WORKFLOWS[0].parent / "ci.yml").read_text()
    assert "scripts/hygiene_check.py --history" in text
    checks = text.split("  accessibility:", 1)[0]  # the job that runs the scan
    assert "fetch-depth: 0" in checks, "a shallow checkout would scan one commit only"


def test_every_ci_checkout_uses_the_pull_requests_own_commit() -> None:
    """The first pull request's runs could not fetch the merge commit that checkout pins by
    default ("couldn't find remote ref"), so every job failed before any code ran. CI checks out
    the head commit of a pull request instead, and the pushed commit on a push to main."""
    text = (WORKFLOWS[0].parent / "ci.yml").read_text()
    steps = re.findall(r"uses: actions/checkout@\S+.*\n((?:[ ]{8,}\S.*\n)+)", text)
    assert len(steps) == 3
    for step in steps:
        assert "ref: ${{ github.event.pull_request.head.sha || github.sha }}" in step
