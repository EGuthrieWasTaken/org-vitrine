"""docs/access.md covers both login providers, and what it says can be run (task 6.10)."""

from __future__ import annotations

import ast
import contextlib
import io
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from org_vitrine import cli
from org_vitrine.settings import PROVIDER_SETTINGS, SETTINGS
from tests.support.accounts_rig import PUBLIC
from tests.support.webrig import env

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "org_vitrine"
DOC = (ROOT / "docs" / "access.md").read_text()

#: Modules that belong to each provider (they may read the settings through ``settings.<field>``).
PROVIDER_MODULES = {
    "access": ["auth/access.py"],
    "accounts": [
        "auth/accounts.py",
        "auth/accounts_provider.py",
        "auth/invitations.py",
        "auth/sessions.py",
        "auth/throttle.py",
        "auth/passwords.py",
        "auth/totp.py",
        "web/accounts_pages.py",
    ],
}
#: Read by both providers' surroundings (roles, forgery tokens), documented under "Both".
SHARED_FIELDS = {"owner_email", "secret_key", "public_base_url", "data_dir", "auth_provider"}


def section(title: str) -> str:
    """The text under one ``## `` heading of the document."""
    parts = re.split(r"^## ", DOC, flags=re.MULTILINE)
    for part in parts:
        if part.splitlines()[0].strip() == title:
            return part
    raise AssertionError(f"docs/access.md has no section {title!r}")


def fields_read_in(modules: list[str]) -> set[str]:
    """Names of the ``Settings`` fields a set of modules reads, found in the source."""
    known = {spec.field for spec in SETTINGS}
    found: set[str] = set()
    for module in modules:
        for node in ast.walk(ast.parse((SRC / module).read_text())):
            if isinstance(node, ast.Attribute) and node.attr in known:
                found.add(node.attr)
    return found


# ---- the settings -------------------------------------------------------------------------


def test_every_setting_a_provider_reads_is_listed_for_it() -> None:
    by_field = {spec.field: spec.name for spec in SETTINGS}
    for provider, modules in PROVIDER_MODULES.items():
        read = {by_field[f] for f in fields_read_in(modules) if f not in SHARED_FIELDS}
        assert read <= set(PROVIDER_SETTINGS[provider]), (provider, read)


def test_the_listed_settings_exist_and_each_is_in_its_providers_section() -> None:
    names = {spec.name for spec in SETTINGS}
    titles = {"access": "Cloudflare Access", "accounts": "App-managed accounts"}
    for provider, listed in PROVIDER_SETTINGS.items():
        text = section(titles[provider])
        for name in listed:
            assert name in names, name
            assert f"`{name}`" in text, f"{name} is not explained in the {titles[provider]} section"


def test_the_shared_settings_are_explained_too() -> None:
    text = section("Both providers")
    for name in ("OWNER_EMAIL", "SECRET_KEY", "AUTH_PROVIDER"):
        assert f"`{name}`" in text


def test_the_document_says_how_to_choose() -> None:
    text = section("Which to choose")
    assert "Cloudflare Access" in text and "app-managed accounts" in text.lower()
    assert "recommended" in text.lower()


def test_the_document_covers_each_step_the_owner_must_take() -> None:
    access = section("Cloudflare Access").lower()
    for need in ("tunnel", "application", "allow", "audience", "team domain"):
        assert need in access, f"the Access section does not mention {need!r}"
    accounts = section("App-managed accounts").lower()
    for need in (
        "invit", "second factor", "authenticator", "trusted", "owner-reset", "reissue",
        "https", "no email", "secret_key",
    ):  # fmt: skip
        assert need in accounts, f"the accounts section does not mention {need!r}"


# ---- the commands --------------------------------------------------------------------------

BLOCK = re.compile(r"```bash\n(.*?)```", re.DOTALL)


def commands() -> list[str]:
    found = []
    for block in BLOCK.findall(DOC):
        found += [line.strip() for line in block.splitlines() if line.strip() and line[0] != "#"]
    return found


def test_the_document_has_commands() -> None:
    assert len(commands()) >= 3


@pytest.mark.parametrize("command", commands())
def test_each_command_runs_as_written(
    command: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for key in list(__import__("os").environ):
        if key.split("_")[0] in {
            "OWNER",
            "ACCESS",
            "ACCOUNTS",
            "AUTH",
            "PUBLIC",
            "BACKEND",
            "SECRET",
        }:
            monkeypatch.delenv(key, raising=False)
    for key, value in env(
        AUTH_PROVIDER="accounts", PUBLIC_BASE_URL=PUBLIC, DATA_DIR=str(tmp_path)
    ).items():
        monkeypatch.setenv(key, value)

    words = shlex.split(command)
    if "org-vitrine" in words:
        # `org-vitrine check-config` itself, or the same inside `docker exec ... <container> ...`
        argv = words[len(words) - 1 - words[::-1].index("org-vitrine") + 1 :]
        assert argv and argv[0] in {"check-config", "owner-reset"}, command
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            assert cli.main(argv) == 0, err.getvalue()
        if argv[0] == "owner-reset":
            assert re.search(r"/accept/[A-Za-z0-9_-]{40,}", out.getvalue())
        return
    if words[:2] == ["python", "-c"]:
        run = subprocess.run(  # noqa: S603
            [sys.executable, *words[1:]], capture_output=True, text=True, check=True
        )
        assert len(run.stdout.strip()) >= 32  # a secret long enough for SECRET_KEY
        return
    pytest.fail(f"the document has a command this test does not know how to run: {command}")
