"""The command line: ``serve`` and ``check-config`` (design.md decision 15)."""

import re
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from argon2 import PasswordHasher as Argon2

from org_vitrine import cli
from org_vitrine.auth.accounts import AccountService
from org_vitrine.auth.passwords import Passwords
from org_vitrine.auth.people import PeopleStore
from org_vitrine.runtime import DB_NAME
from org_vitrine.settings import Settings, load_settings
from org_vitrine.store.audit import AuditLog
from org_vitrine.store.db import Database
from tests.support.accounts_rig import GOOD_PASSWORD, OTHER_PASSWORD, PUBLIC
from tests.support.webrig import OWNER, env

CHEAP = Argon2(time_cost=1, memory_cost=8, parallelism=1)


def totp_now(secret: str) -> str:
    from tests.support.accounts_rig import code_now
    from tests.support.webrig import Clock

    return code_now(secret, Clock(time.time()))


def set_env(monkeypatch: pytest.MonkeyPatch, **extra: str) -> None:
    for key in list(__import__("os").environ):
        if key.isupper() and key.split("_")[0] in {
            "OWNER", "ACCESS", "ACCOUNTS", "BACKEND", "SECRET", "DATA", "AUTH", "PUBLIC", "SYNC",
            "STALE", "TRUSTED", "DEV",
        }:  # fmt: skip
            monkeypatch.delenv(key, raising=False)
    for key, value in env(**extra).items():
        monkeypatch.setenv(key, value)


def test_check_config_accepts_a_valid_configuration(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    set_env(monkeypatch)
    assert cli.main(["check-config"]) == 0
    assert "configuration is valid" in capsys.readouterr().out.lower()


def test_check_config_names_each_problem_and_never_prints_a_value(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    set_env(monkeypatch, SYNC_INTERVAL_SECONDS="not-a-number")
    monkeypatch.delenv("OWNER_EMAIL")
    assert cli.main(["check-config"]) == 2
    shown = capsys.readouterr()
    text = shown.out + shown.err
    assert "OWNER_EMAIL" in text and "SYNC_INTERVAL_SECONDS" in text
    assert "not-a-number" not in text and "rw-token-" not in text


def test_serve_starts_the_server_with_the_built_app(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pytest.TempPathFactory
) -> None:
    set_env(monkeypatch, DATA_DIR=str(tmp_path))
    seen: dict[str, object] = {}

    def fake_run(app: object, **kw: object) -> None:
        seen["app"] = app
        seen.update(kw)

    monkeypatch.setattr(cli.uvicorn, "run", fake_run)
    assert cli.main(["serve", "--port", "8123"]) == 0
    assert seen["port"] == 8123 and seen["access_log"] is False
    assert seen["app"] is not None


def test_serve_refuses_to_start_with_an_invalid_configuration(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    set_env(monkeypatch)
    monkeypatch.delenv("SECRET_KEY")
    assert cli.main(["serve"]) == 2
    assert "SECRET_KEY" in capsys.readouterr().err


def test_an_unknown_command_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as stop:
        cli.main(["frobnicate"])
    assert stop.value.code == 2


# ---- owner-reset (task 6.9) ---------------------------------------------------------------


def owner_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **extra: str) -> None:
    set_env(
        monkeypatch,
        DATA_DIR=str(tmp_path),
        AUTH_PROVIDER="accounts",
        PUBLIC_BASE_URL=PUBLIC,
        **extra,
    )


def open_accounts(settings: Settings, clock: Callable[[], float]):  # type: ignore[no-untyped-def]
    db = Database(settings.data_dir / DB_NAME)
    audit = AuditLog(db)
    people = PeopleStore(db, owner_email=settings.owner_email, audit=audit, clock=clock)
    service = AccountService(
        settings=settings, db=db, audit=audit, people=people, clock=clock,
        passwords=Passwords(CHEAP),
    )  # fmt: skip
    return db, service


def test_owner_reset_prints_a_single_use_link_that_replaces_the_owner_account(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    owner_env(monkeypatch, tmp_path)
    settings = load_settings()
    db, service = open_accounts(settings, time.time)
    token = service.reissue(actor="setup", email=OWNER)
    secret = service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD).enrollment.secret  # type: ignore[union-attr]
    old_session = service.confirm_code(token, totp_now(secret))
    assert old_session is not None
    db.close()

    assert cli.main(["owner-reset"]) == 0
    out = capsys.readouterr().out
    link = re.search(re.escape(PUBLIC) + r"/accept/([A-Za-z0-9_-]{40,})", out)
    assert link, out

    db, service = open_accounts(settings, time.time)
    try:
        assert service.sessions.lookup(old_session) is None  # the old session is gone
        assert db.query("SELECT 1 FROM credentials") == []  # so is the old password
        invitation = service.open_invitation(link.group(1))
        assert invitation is not None and invitation.email == OWNER
        assert service.set_password(link.group(1), OTHER_PASSWORD, OTHER_PASSWORD).enrollment
        actions = [e.action for e in AuditLog(db).recent(10)]
        assert "invitation.issue" in actions and "credentials.reset" in actions
        issued = next(e for e in AuditLog(db).recent(10) if e.action == "invitation.issue")
        assert issued.actor == "operator"
        assert link.group(1) not in " ".join(
            f"{e.actor} {e.detail}" for e in AuditLog(db).recent(50)
        )
    finally:
        db.close()


def test_owner_reset_makes_a_new_link_each_time_and_only_the_last_works(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    owner_env(monkeypatch, tmp_path)
    links = []
    for _ in range(2):
        assert cli.main(["owner-reset"]) == 0
        links.append(re.search(r"/accept/([A-Za-z0-9_-]{40,})", capsys.readouterr().out).group(1))  # type: ignore[union-attr]
    assert links[0] != links[1]
    db, service = open_accounts(load_settings(), time.time)
    try:
        assert service.open_invitation(links[0]) is None
        assert service.open_invitation(links[1]) is not None
    finally:
        db.close()


def test_owner_reset_does_not_apply_under_cloudflare_access(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    set_env(monkeypatch, DATA_DIR=str(tmp_path))
    assert cli.main(["owner-reset"]) == 2
    err = capsys.readouterr().err
    assert "AUTH_PROVIDER" in err and "accounts" in err
    assert not (tmp_path / DB_NAME).exists()  # nothing was created


def test_owner_reset_with_a_bad_configuration_prints_no_link(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    owner_env(monkeypatch, tmp_path)
    monkeypatch.delenv("SECRET_KEY")
    assert cli.main(["owner-reset"]) == 2
    shown = capsys.readouterr()
    assert "SECRET_KEY" in shown.err and "/accept/" not in shown.out + shown.err
