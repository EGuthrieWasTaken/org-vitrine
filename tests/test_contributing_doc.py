"""Every command a document tells a reader to run is checked by some test (task 10.4).

``docs/access.md`` and ``docs/operations.md`` have their commands run by their own tests. The
contributing guide's commands are the developer's checks and the lock-file regeneration, so they
are compared with what CI runs and what the lock files record, and the files they name must exist.
"""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
FENCE = re.compile(r"^```bash\n(.*?)^```", re.MULTILINE | re.DOTALL)

# Documents with bash blocks, and the test file that checks them.
CHECKED_BY = {
    "docs/access.md": "tests/test_access_doc.py",
    "docs/operations.md": "tests/test_operations_doc.py",
    "docs/contributing.md": "tests/test_contributing_doc.py",
}


def section(text: str, heading: str) -> str:
    body = text.split(f"## {heading}", 1)[1]
    return body.split("\n## ", 1)[0]


def commands(text: str) -> list[str]:
    return [block.strip() for block in FENCE.findall(text)]


def contributing() -> str:
    return (DOCS / "contributing.md").read_text()


def ci_checks() -> list[str]:
    """The single-line ``run:`` steps of the job that runs the checks, in order."""
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    job = text.split("  accessibility:", 1)[0]
    return re.findall(r"^\s+run: (\S.*)$", job, re.MULTILINE)


def test_every_document_with_commands_has_a_test_that_checks_them() -> None:
    documents = [ROOT / "README.md", *sorted(DOCS.glob("*.md"))]
    with_commands = {str(p.relative_to(ROOT)) for p in documents if commands(p.read_text())}
    assert with_commands <= set(CHECKED_BY), (
        f"{sorted(with_commands - set(CHECKED_BY))} have commands that no test checks: "
        "run them in a test and list the document in CHECKED_BY"
    )
    for document, test in CHECKED_BY.items():
        assert (ROOT / test).exists(), test
        assert Path(document).name in (ROOT / test).read_text(), f"{test} never names {document}"


def test_the_checks_the_guide_lists_are_the_ones_ci_runs_in_the_same_order() -> None:
    listed = commands(section(contributing(), "Run each check"))
    run_by_ci = [c for c in ci_checks() if c in listed]
    assert listed == run_by_ci
    assert len(listed) == 6


def test_the_lock_commands_are_the_ones_the_lock_files_record() -> None:
    listed = commands(section(contributing(), "Changing dependencies"))
    recorded = []
    for lock in ("requirements.lock", "requirements-dev.lock"):
        header = (ROOT / lock).read_text().splitlines()[1]
        recorded.append(header.removeprefix("#").strip())
    assert listed == recorded


def test_the_set_up_commands_name_files_that_exist_and_the_python_the_guide_requires() -> None:
    steps = commands(section(contributing(), "Set up"))
    install = [s for s in steps if "pip install" in s]
    assert install, "no install command"
    for step in install:
        for name in re.findall(r"-r (\S+)", step):
            assert (ROOT / name).exists(), name
    assert (ROOT / "pyproject.toml").exists()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert "3.12" in project["requires-python"]
    assert "Python 3.12 is required" in contributing()
    assert (ROOT / ".venv").name in steps[1]  # the activate step names the venv the first created
