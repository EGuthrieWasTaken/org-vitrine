"""docs/operations.md matches the code and the files it points at (task 9.4).

The task's Verify line also asks for a staging walk-through on a spare host, which only a person
can do; this test checks everything about the document that a machine can.
"""

import contextlib
import io
import re
import shlex
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from org_vitrine import cli
from org_vitrine.sync.state import FAILURE_STATES, SyncState
from tests.support.accounts_rig import PUBLIC
from tests.support.webrig import env

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "operations.md").read_text()
BASH = re.compile(r"^ *```bash\n(.*?)^ *```", re.MULTILINE | re.DOTALL)
CONSOLE = re.compile(r"^ *```console\n(.*?)^ *```", re.MULTILINE | re.DOTALL)


def lines(pattern: re.Pattern[str]) -> list[str]:
    found: list[str] = []
    for block in pattern.findall(DOC):
        found += [line.strip() for line in block.splitlines() if line.strip()]
    return found


def test_every_failure_state_has_a_recovery_row() -> None:
    table = DOC[DOC.index("## Recover a stuck clone") :]
    for state in FAILURE_STATES:
        assert f"| `{state.value}` |" in table, state
    assert SyncState.OK not in FAILURE_STATES


def test_it_names_the_scripts_and_settings_that_exist() -> None:
    for name in ("pull-clone.sh", "heal-clone.sh", "host.conf.example"):
        assert name in DOC
        assert (ROOT / "deploy" / "host" / name).exists(), name
    config = (ROOT / "deploy" / "host" / "host.conf.example").read_text()
    for setting in ("HEAL_AFTER_SECONDS", "CLONE_PATH"):
        assert setting in DOC and setting in config
    for path in re.findall(r"`(deploy/[\w./\-]+)`", DOC):
        assert (ROOT / path).exists(), path


def test_it_covers_every_runbook_topic_the_task_lists() -> None:
    for heading in (
        "## Install",
        "## Rotate tokens and keys",
        "## Upgrade",
        "## The host-side pull",
        "## Recover a stuck clone",
        "## Back up and restore",
        "## Reset the owner",
        "## When Cloudflare is down",
    ):
        assert heading in DOC, heading
    for phrase in ("deploy key", "never run the backend on `latest`", "known_hosts", "outside"):
        assert phrase in DOC.lower(), phrase


def test_it_says_no_comment_is_lost_when_a_clone_is_discarded() -> None:
    assert "loses nothing" in DOC
    assert "not yet `confirmed`" in DOC


def test_it_warns_that_secret_key_rotation_resets_accounts() -> None:
    assert "`SECRET_KEY`" in DOC and "reissue each person's invitation" in DOC


@pytest.mark.parametrize("command", lines(BASH))
def test_each_checked_command_runs_as_written(
    command: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for key in env():
        monkeypatch.setenv(key, env()[key])
    for key, value in env(
        AUTH_PROVIDER="accounts", PUBLIC_BASE_URL=PUBLIC, DATA_DIR=str(tmp_path)
    ).items():
        monkeypatch.setenv(key, value)
    words = shlex.split(command)
    if "org-vitrine" in words and words[-1] in {"check-config", "owner-reset"}:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            assert cli.main([words[-1]]) == 0, err.getvalue()
        if words[-1] == "owner-reset":
            assert re.search(r"/accept/[A-Za-z0-9_-]{40,}", out.getvalue())
        return
    if "python" in words and "-c" in words:
        code = words[words.index("-c") + 1]
        if "sqlite3" in code:
            database = tmp_path / "org-vitrine.db"
            with contextlib.closing(sqlite3.connect(database)) as db:
                db.execute("CREATE TABLE people (email TEXT)")
                db.execute("INSERT INTO people VALUES ('a@example.org')")
                db.commit()
            run = subprocess.run(  # noqa: S603
                [sys.executable, "-c", code.replace("/data", str(tmp_path))],
                capture_output=True,
                text=True,
                check=False,
            )
            assert run.returncode == 0, run.stderr
            with contextlib.closing(sqlite3.connect(tmp_path / "backup.db")) as copy:
                assert copy.execute("SELECT email FROM people").fetchall() == [("a@example.org",)]
            return
        run = subprocess.run(  # noqa: S603
            [sys.executable, "-c", code], capture_output=True, text=True, check=True
        )
        assert len(run.stdout.strip()) >= 32
        return
    pytest.fail(f"a `bash` command this test cannot run (use a `console` block): {command}")


def test_console_blocks_hold_only_host_commands() -> None:
    """A console block is for commands that need the host; none of them may be a command that the
    tests could have run (those belong in a `bash` block)."""
    for line in lines(CONSOLE):
        assert not line.startswith(("org-vitrine ", "docker exec")), line
