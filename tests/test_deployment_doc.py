"""docs/deployment.md says what the deployment files do (task 9.3).

The backend settings table is parsed and compared with what ``docker compose config`` renders for
each layout, in both directions, so the document cannot drift from the files that are shipped.
The task's Verify line compares with the integration harness's backend configuration as well; that
harness (task group 2) does not exist yet, so this test stands in for it.
"""

import re
from pathlib import Path
from typing import Any

import pytest

from tests.test_deploy_templates import render

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "deployment.md").read_text()
ROW = re.compile(r"^\| `([A-Z][A-Z0-9_]*)` \| (.+?) \| (.+?) \| (.+?) \|$", re.MULTILINE)
PLACEHOLDER = re.compile(r"<[^>]+>")


def section(title: str) -> str:
    match = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", DOC, re.MULTILINE | re.DOTALL)
    assert match, f"no section {title!r}"
    return match.group(1)


def table() -> dict[str, tuple[str, str]]:
    rows = ROW.findall(section("Settings for the backend instance"))
    assert len(rows) > 20
    return {name: (a.strip("`"), b.strip("`")) for name, a, b, _ in rows}


def env_of(layout: str) -> dict[str, Any]:
    env: dict[str, Any] = render(layout, "access")["services"]["org-backend"]["environment"]
    return env


@pytest.mark.parametrize("layout", ["a", "b"])
def test_each_row_matches_the_rendered_backend_configuration(layout: str) -> None:
    env = env_of(layout)
    column = 0 if layout == "a" else 1
    for name, cells in table().items():
        value = cells[column]
        if value == "unset":
            assert name not in env, f"{name} is documented as unset but is rendered"
        elif PLACEHOLDER.search(value):
            assert name in env, f"{name} is documented as chosen at deployment but is not set"
            shape = ".*".join(re.escape(part) for part in PLACEHOLDER.split(value))
            assert re.fullmatch(shape, str(env[name])), f"{name}: {env[name]!r} is not {value!r}"
        else:
            assert env.get(name) == value, f"{name}: the document says {value!r}"


@pytest.mark.parametrize("layout", ["a", "b"])
def test_every_rendered_backend_setting_is_in_the_table(layout: str) -> None:
    assert set(env_of(layout)) - set(table()) == set()


def test_the_mounts_the_document_names_are_the_mounts_that_are_rendered() -> None:
    mounts = section("Settings for the backend instance")
    a = {v["target"] for v in render("a", "access")["services"]["org-backend"]["volumes"]}
    b = {v["target"] for v in render("b", "access")["services"]["org-backend"]["volumes"]}
    for target in a | b:
        assert f"`{target}`" in mounts or target.startswith("/run/keys/"), target
    assert "`/run/keys/`" in mounts


def test_it_says_outside_scope_pulls_are_unsupported_and_names_the_risks() -> None:
    text = DOC.lower()
    assert "outside the org folder are not supported" in text
    assert "`git_pull_outside_scope=true`" in text
    for phrase in (
        "repository-wide deploy key",
        "read-write token can use every tool",
        "enable-local-eval",
        "if cloudflare is down",
        "dedicated repository",
        "recommended",
    ):
        assert phrase in text, phrase
    assert "never `latest`" in text or "pinned by an exact version" in text


def test_it_names_the_layout_costs_and_protections() -> None:
    layouts = section("The backend's layouts")
    for column in ("What it protects", "What it costs"):
        assert column in layouts
    assert "Layout A" in DOC and "Layout B" in DOC
