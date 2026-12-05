"""The release workflow publishes only from a version tag in this repository (task 9.6).

The Verify line asks for a dry run on a pre-release tag that publishes to the registry; that needs
the repository's first tag and GitHub itself, so it is still open. These tests keep the workflow
from drifting from what the task asks for.
"""

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
TEXT = (WORKFLOWS / "release.yml").read_text()


def job(name: str) -> str:
    match = re.search(rf"^  {name}:\n(.*?)(?=^  \w[\w-]*:\n|\Z)", TEXT, re.MULTILINE | re.DOTALL)
    assert match, name
    return match.group(1)


def test_it_runs_only_for_a_version_tag() -> None:
    on = TEXT[TEXT.index("\non:") : TEXT.index("\npermissions:")]
    assert "tags:" in on and "push:" in on
    assert "branches" not in on
    assert not re.search(r"pull_request|workflow_dispatch|schedule|issue_comment", TEXT)
    patterns = re.findall(r'"(v\[0-9\][^"]*)"', on)
    assert patterns and all(p.startswith("v[0-9]+.[0-9]+.[0-9]+") for p in patterns)


def test_it_cannot_run_in_a_fork() -> None:
    for name in ("verify", "publish"):
        assert "!github.event.repository.fork" in job(name).split("steps:")[0], name
    assert "pull_request_target" not in TEXT


def test_only_the_publish_job_may_write_and_only_packages() -> None:
    top = TEXT[TEXT.index("\npermissions:") : TEXT.index("\nconcurrency:")]
    assert "write" not in top
    assert "permissions" not in job("verify")
    publish = job("publish")
    assert re.search(r"packages: write", publish)
    assert not re.search(r"(contents|id-token|actions|pull-requests): write", publish)


def test_the_image_is_published_with_a_bill_of_materials_and_provenance_and_never_as_latest() -> (
    None
):
    publish = job("publish")
    assert "sbom: true" in publish
    assert "provenance: mode=max" in publish
    assert "push: true" in publish
    assert "latest=false" in publish
    assert not re.search(r":latest|type=raw,value=latest", TEXT)


def test_it_verifies_the_tagged_commit_before_it_publishes() -> None:
    assert "needs: verify" in job("publish")
    verify = job("verify")
    assert "git merge-base --is-ancestor" in verify, "the tag must be on the default branch"
    assert "python -m pytest" in verify and "hygiene_check.py" in verify


def test_no_job_keeps_the_checkout_credentials() -> None:
    assert TEXT.count("actions/checkout@") == TEXT.count("persist-credentials: false")


def test_it_logs_in_with_the_workflows_own_token_and_names_no_other_secret() -> None:
    assert re.findall(r"secrets\.(\w+)", TEXT) == ["GITHUB_TOKEN"]
