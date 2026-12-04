"""The public-repository hygiene check (task 1.3).

Violating samples are assembled from pieces so that this file itself passes the scan.
"""

import os
import subprocess
from pathlib import Path

import pytest
from scripts import hygiene_check as hc

AT = "@"
DOT = "."


def rules(path: str, text: str) -> set[str]:
    return {v.rule for v in hc.scan_text(path, text)}


def test_clean_text_passes() -> None:
    text = (
        "Contact owner"
        + AT
        + "example.com or advisor"
        + AT
        + "example.org.\nSee https://github.com/x/y\n"
    )
    assert rules("docs/a.md", text) == set()


@pytest.mark.parametrize("domain", ["example.com", "example.org", "example.net", "mail.test"])
def test_reserved_email_domains_pass(domain: str) -> None:
    assert rules("a.md", "pat" + AT + domain) == set()


def test_real_looking_email_fails() -> None:
    assert rules("a.md", "pat" + AT + "gmail" + DOT + "com") == {"email"}


def test_hostname_in_url_outside_reserved_fails() -> None:
    assert rules("a.md", "https://" + "nas" + DOT + "mylab" + DOT + "io/x") == {"hostname"}


def test_reserved_and_public_hosts_pass() -> None:
    text = "https://example.com/a ssh://git.example.org/r http://localhost:8080 https://ghcr.io/x"
    assert rules("a.md", text) == set()


def test_placeholder_hosts_pass() -> None:
    assert rules("a.md", "https://<team>.cloudflareaccess.com/cdn-cgi/access/certs") == set()


def test_ip_address_fails_but_loopback_and_documentation_ranges_pass() -> None:
    assert rules("a.md", "host 10." + "0.0.7 here") == {"ip"}
    assert rules("a.md", "127.0.0.1 and 0.0.0.0 and 192.0.2.10 and 198.51.100.3") == set()


def test_private_key_header_fails() -> None:
    header = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"
    assert rules("a.txt", header) == {"private-key"}


def test_token_shapes_fail() -> None:
    assert rules("a.txt", "token=ghp_" + "a" * 36) == {"secret"}
    assert rules("a.txt", "AKIA" + "A" * 16) == {"secret"}


def test_latest_image_tag_fails_in_deployment_files_only() -> None:
    line = "    image: ghcr.io/example/backend:latest\n"
    assert rules("deploy/compose.yml", line) == {"latest-tag"}
    assert rules("docs/notes.md", line) == set()
    assert rules("Dockerfile", "FROM python:latest\n") == {"latest-tag"}


def test_key_looking_file_names_fail() -> None:
    assert hc.suspicious_path("deploy/id_ed25519") == "key-file"
    assert hc.suspicious_path("certs/server.pem") == "key-file"
    assert hc.suspicious_path("deploy/id_ed25519.pub") is None
    assert hc.suspicious_path("docs/readme.md") is None


def test_the_whole_repository_is_clean() -> None:
    root = Path(__file__).resolve().parent.parent
    violations = hc.scan_repository(root)
    assert violations == [], "\n".join(str(v) for v in violations)


def test_lock_files_are_not_scanned_for_hostnames() -> None:
    registry = "https://" + "registry" + DOT + "npmjs" + DOT + "org/axe-core/-/axe-core-1.0.0.tgz"
    assert rules("tests/a11y/package-lock.json", registry) == set()
    assert rules("docs/a.md", registry) == {"hostname"}


# ---- the whole history (task 10.4) ---------------------------------------------------------------
# A string that was committed and then removed is still public in a public repository, so the
# check reads every added line of every commit, every file name that ever existed, and every
# commit message. Commit authors are not scanned: they are the owner's own git identity.

REAL_ADDRESS = "pat" + AT + "private-lab" + DOT + "net"
KEY_NAME = "deploy/id_" + "ed25519"
SCHEME = "https" + ":" + "//"


class Repo:
    """A throwaway git repository whose commits carry a reserved-domain identity."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "repo"
        self.root.mkdir()
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test" + AT + "example.org",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test" + AT + "example.org",
        }
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True, capture_output=True)

    def commit(self, files: dict[str, str | None], message: str = "Change") -> None:
        for name, text in files.items():
            path = self.root / name
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)


def found(root: Path) -> list[tuple[str, str]]:
    """``(rule, file)`` for each finding in the history, without the commit part of the path."""
    return [(v.rule, v.path.split(":", 1)[1]) for v in hc.scan_history(root)]


def test_a_clean_history_passes(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"a.md": "write to team" + AT + "example.org\n"})
    assert hc.scan_history(repo.root) == []


def test_a_string_that_was_committed_and_then_removed_is_still_found(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"a.md": f"contact {REAL_ADDRESS}\n"}, "Add a")
    repo.commit({"a.md": "contact the team\n"}, "Remove the address")
    assert hc.scan_repository(repo.root) == []  # the working tree is clean...
    assert found(repo.root) == [("email", "a.md")]  # ...and the history is not
    assert len(hc.scan_history(repo.root)[0].path.split(":", 1)[0]) == 7  # the commit that added it


def test_a_key_file_name_that_was_later_deleted_is_found(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({KEY_NAME: "not a key\n"}, "Add a file")
    repo.commit({KEY_NAME: None}, "Remove it")
    assert found(repo.root) == [("key-file", KEY_NAME)]


def test_every_branch_is_scanned_not_only_the_current_one(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"a.md": "fine\n"}, "Add a")
    repo.git("checkout", "-q", "-b", "side")
    repo.commit({"b.md": f"{REAL_ADDRESS}\n"}, "Side work")
    repo.git("checkout", "-q", "main")
    assert found(repo.root) == [("email", "b.md")]


def test_a_commit_message_on_another_branch_is_scanned(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"a.md": "fine\n"}, "Add a")
    repo.git("checkout", "-q", "-b", "side")
    repo.commit({"b.md": "fine\n"}, f"Thanks to {REAL_ADDRESS}")
    repo.git("checkout", "-q", "main")
    assert found(repo.root) == [("email", "commit message")]


def test_a_commit_message_is_scanned_but_the_trailers_are_not(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    trailers = (
        "\n\nCo-Authored-By: Claude <noreply" + AT + "anthropic" + DOT + "com>\n"
        "Claude-Session: " + SCHEME + "claude" + DOT + "ai/code/session_x\n"
    )
    repo.commit({"a.md": "fine\n"}, "Add a" + trailers)
    assert hc.scan_history(repo.root) == []
    repo.commit({"b.md": "fine\n"}, "Fix the host at " + SCHEME + "intranet" + DOT + "acme/x")
    assert found(repo.root) == [("hostname", "commit message")]


def test_a_content_line_that_looks_like_a_diff_header_is_still_scanned(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"a.md": f"x\n++ {REAL_ADDRESS}\n"})  # the diff line is "+++ ..."
    assert found(repo.root) == [("email", "a.md")]


def test_the_history_flag_scans_the_history_and_fails_on_it(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"a.md": f"{REAL_ADDRESS}\n"})
    repo.commit({"a.md": "clean\n"})
    assert hc.main([], root=repo.root) == 0
    assert hc.main(["--history"], root=repo.root) == 1


def test_the_history_of_this_repository_is_clean() -> None:
    root = Path(__file__).resolve().parent.parent
    violations = hc.scan_history(root)
    assert violations == [], "\n".join(str(v) for v in violations)
