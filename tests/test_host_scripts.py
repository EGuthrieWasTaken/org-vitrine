"""The optional host-side scripts (task 9.5; design.md decision 9).

Each script runs for real against a bare repository standing in for the remote, a clone standing in
for the backend's clone, and a second clone standing in for the owner's laptop. The task's Verify
line asks for the integration harness's SSH server; that harness (task group 2) does not exist
yet, and the scripts run plain git, so these tests use a path as the remote.
"""

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

HOST = Path(__file__).resolve().parent.parent / "deploy" / "host"
PULL = HOST / "pull-clone.sh"
HEAL = HOST / "heal-clone.sh"
BRANCH = "main"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def git(cwd: Path, *args: str) -> str:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(cwd),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "GIT_AUTHOR_NAME": "Test Author",
        "GIT_AUTHOR_EMAIL": "author@example.org",
        "GIT_COMMITTER_NAME": "Test Author",
        "GIT_COMMITTER_EMAIL": "author@example.org",
    }
    out = subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, env=env, check=True
    )
    return out.stdout.strip()


class Rig:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.remote = root / "remote.git"
        self.service = root / "service-clone"
        self.owner = root / "owner-clone"
        self.state = root / "state"
        subprocess.run(
            ["git", "init", "--bare", "--quiet", f"--initial-branch={BRANCH}", str(self.remote)],
            check=True,
            env={"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null"},
        )
        for clone in (self.owner, self.service):
            subprocess.run(
                ["git", "clone", "--quiet", str(self.remote), str(clone)],
                check=True,
                capture_output=True,
                env={"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null"},
            )
            git(clone, "checkout", "--quiet", "-B", BRANCH)
        (self.owner / "org-projects").mkdir()
        (self.owner / "org-projects" / "inbox.org").write_text("* TODO First\n")
        self.owner_commit("seed")
        git(self.owner, "push", "--quiet", "-u", "origin", BRANCH)
        git(self.service, "pull", "--quiet", "origin", BRANCH)
        git(self.service, "branch", "--set-upstream-to", f"origin/{BRANCH}")
        self.conf = root / "host.conf"
        self.write_conf()

    def write_conf(self, **overrides: str) -> None:
        values = {
            "CLONE_PATH": str(self.service),
            "REMOTE_URL": str(self.remote),
            "BRANCH": BRANCH,
            "STATE_DIR": str(self.state),
            "HEAL_AFTER_SECONDS": "3600",
        } | overrides
        self.conf.write_text("".join(f"{k}='{v}'\n" for k, v in values.items()))

    def owner_commit(self, message: str, path: str = "elisp/init.el", text: str = "(setq a 1)\n"):
        target = self.owner / path
        target.parent.mkdir(exist_ok=True)
        target.write_text(text + message)
        git(self.owner, "add", "-A")
        git(self.owner, "commit", "--quiet", "-m", message)

    def owner_pushes_outside_the_org_folder(self) -> None:
        self.owner_commit("edit the editor configuration")
        git(self.owner, "push", "--quiet", "origin", BRANCH)

    def service_has_an_unpushed_commit(self) -> None:
        note = self.service / "org-projects" / "inbox.org"
        note.write_text(note.read_text() + "note\n")
        git(self.service, "add", "-A")
        git(self.service, "commit", "--quiet", "-m", "comment")

    def run(self, script: Path, *extra: str) -> subprocess.CompletedProcess[str]:
        env = {"PATH": os.environ["PATH"], "HOME": str(self.root), "GIT_CONFIG_GLOBAL": "/dev/null"}
        return subprocess.run(
            ["bash", str(script), str(self.conf), *extra],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def head(self, clone: Path) -> str:
        return git(clone, "rev-parse", "HEAD")


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


# ---- pull-clone.sh ----


def test_the_pull_brings_in_what_the_owner_pushed_outside_the_org_folder(rig: Rig) -> None:
    rig.owner_pushes_outside_the_org_folder()
    done = rig.run(PULL)
    assert done.returncode == 0, done.stderr
    assert (rig.service / "elisp" / "init.el").exists()
    assert rig.head(rig.service) == rig.head(rig.owner)


def test_the_pull_replays_an_unpushed_service_commit_on_top(rig: Rig) -> None:
    rig.service_has_an_unpushed_commit()
    rig.owner_pushes_outside_the_org_folder()
    assert rig.run(PULL).returncode == 0
    assert git(rig.service, "log", "-1", "--format=%s") == "comment"
    assert (rig.service / "elisp" / "init.el").exists()


def test_the_pull_leaves_a_clone_with_uncommitted_changes_alone(rig: Rig) -> None:
    (rig.service / "org-projects" / "inbox.org").write_text("* TODO Edited mid-write\n")
    rig.owner_pushes_outside_the_org_folder()
    before = rig.head(rig.service)
    done = rig.run(PULL)
    assert done.returncode == 75
    assert rig.head(rig.service) == before
    assert (rig.service / "org-projects" / "inbox.org").read_text() == "* TODO Edited mid-write\n"


def test_the_pull_never_removes_a_lock(rig: Rig) -> None:
    lock = rig.service / ".git" / "index.lock"
    lock.write_text("")
    done = rig.run(PULL)
    assert done.returncode == 75
    assert lock.exists()


# ---- heal-clone.sh ----


def test_a_healthy_clone_is_left_alone_and_forgotten(rig: Rig) -> None:
    rig.state.mkdir()
    (rig.state / "stuck-since").write_text("1\n")
    before = rig.head(rig.service)
    done = rig.run(HEAL)
    assert done.returncode == 0, done.stderr
    assert "healthy" in done.stdout
    assert rig.head(rig.service) == before
    assert not (rig.state / "stuck-since").exists()


def test_a_clone_behind_the_remote_is_not_stuck(rig: Rig) -> None:
    rig.owner_pushes_outside_the_org_folder()
    assert "healthy" in rig.run(HEAL).stdout


def test_a_stuck_clone_is_only_noted_the_first_time(rig: Rig) -> None:
    rig.service_has_an_unpushed_commit()
    rig.owner_pushes_outside_the_org_folder()
    before = rig.head(rig.service)
    done = rig.run(HEAL)
    assert done.returncode == 0
    assert rig.head(rig.service) == before, "nothing is reset on the first sighting"
    assert (rig.state / "stuck-since").exists()


def test_a_clone_stuck_for_less_than_the_delay_is_not_reset(rig: Rig) -> None:
    rig.service_has_an_unpushed_commit()
    rig.owner_pushes_outside_the_org_folder()
    rig.run(HEAL)
    (rig.state / "stuck-since").write_text(f"{int(time.time()) - 60}\n")
    before = rig.head(rig.service)
    done = rig.run(HEAL)
    assert "still stuck" in done.stdout
    assert rig.head(rig.service) == before


def test_a_clone_stuck_for_longer_than_the_delay_is_reset_to_the_remote(rig: Rig) -> None:
    rig.service_has_an_unpushed_commit()
    rig.owner_pushes_outside_the_org_folder()
    rig.run(HEAL)
    (rig.state / "stuck-since").write_text(f"{int(time.time()) - 7200}\n")
    done = rig.run(HEAL)
    assert done.returncode == 0, done.stderr
    assert rig.head(rig.service) == rig.head(rig.owner)
    assert git(rig.service, "status", "--porcelain") == ""
    assert not (rig.state / "stuck-since").exists()


def test_changes_the_service_did_not_commit_count_as_stuck_and_are_discarded(rig: Rig) -> None:
    (rig.service / "org-projects" / "inbox.org").write_text("* TODO Changed by hand\n")
    rig.write_conf(HEAL_AFTER_SECONDS="0")
    done = rig.run(HEAL)
    assert done.returncode == 0
    assert (rig.service / "org-projects" / "inbox.org").read_text() == "* TODO First\n"


# ---- the refusals ----


@pytest.mark.parametrize("script", [PULL, HEAL], ids=["pull", "heal"])
def test_it_refuses_a_path_that_is_not_the_root_of_its_work_tree(rig: Rig, script: Path) -> None:
    rig.service_has_an_unpushed_commit()
    rig.write_conf(CLONE_PATH=str(rig.service / "org-projects"), HEAL_AFTER_SECONDS="0")
    before = rig.head(rig.service)
    done = rig.run(script)
    assert done.returncode == 3
    assert "not the root" in done.stderr
    assert rig.head(rig.service) == before


@pytest.mark.parametrize("script", [PULL, HEAL], ids=["pull", "heal"])
def test_it_refuses_a_path_that_is_not_a_clone_at_all(rig: Rig, script: Path) -> None:
    elsewhere = rig.root / "elsewhere"
    elsewhere.mkdir()
    rig.write_conf(CLONE_PATH=str(elsewhere))
    assert rig.run(script).returncode == 3
    rig.write_conf(CLONE_PATH=str(rig.root / "missing"))
    assert rig.run(script).returncode == 3
    rig.write_conf(CLONE_PATH="relative/path")
    assert rig.run(script).returncode == 3


@pytest.mark.parametrize("script", [PULL, HEAL], ids=["pull", "heal"])
def test_it_refuses_a_clone_whose_remote_is_not_the_configured_one(rig: Rig, script: Path) -> None:
    rig.service_has_an_unpushed_commit()
    rig.write_conf(REMOTE_URL=str(rig.root / "another-remote.git"), HEAL_AFTER_SECONDS="0")
    before = rig.head(rig.service)
    done = rig.run(script)
    assert done.returncode == 3
    assert "remote is not the configured one" in done.stderr
    assert str(rig.remote) not in done.stderr, "a remote may be private and is never printed"
    assert rig.head(rig.service) == before


@pytest.mark.parametrize("script", [PULL, HEAL], ids=["pull", "heal"])
def test_it_refuses_a_clone_on_another_branch(rig: Rig, script: Path) -> None:
    git(rig.service, "checkout", "--quiet", "-b", "side")
    done = rig.run(script)
    assert done.returncode == 3
    assert "configured branch" in done.stderr


@pytest.mark.parametrize("script", [PULL, HEAL], ids=["pull", "heal"])
def test_it_refuses_an_incomplete_or_missing_configuration(rig: Rig, script: Path) -> None:
    rig.conf.write_text(f"CLONE_PATH='{rig.service}'\n")
    assert rig.run(script).returncode == 2
    rig.conf.unlink()
    assert rig.run(script).returncode == 2


def test_the_heal_script_needs_a_state_folder_and_a_numeric_delay(rig: Rig) -> None:
    rig.write_conf(STATE_DIR="")
    assert rig.run(HEAL).returncode == 2
    rig.write_conf(HEAL_AFTER_SECONDS="soon")
    assert rig.run(HEAL).returncode == 2


def test_the_heal_script_leaves_the_owners_clone_alone_when_pointed_at_it(rig: Rig) -> None:
    """A wrong path in a timer line: the owner's clone has the same remote and branch but is not
    the configured path, so the configuration (which names the service's clone) does not match."""
    rig.write_conf(CLONE_PATH=str(rig.owner / "elisp"), HEAL_AFTER_SECONDS="0")
    (rig.owner / "elisp").mkdir(exist_ok=True)
    rig.owner_commit("local work not pushed")
    before = rig.head(rig.owner)
    assert rig.run(HEAL).returncode == 3
    assert rig.head(rig.owner) == before
