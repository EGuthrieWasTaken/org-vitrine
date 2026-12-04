"""The command line: ``serve`` and ``check-config`` (design.md decision 15)."""

import pytest

from org_vitrine import cli
from tests.support.webrig import env


def set_env(monkeypatch: pytest.MonkeyPatch, **extra: str) -> None:
    for key in list(__import__("os").environ):
        if key.isupper() and key.split("_")[0] in {
            "OWNER", "ACCESS", "BACKEND", "SECRET", "DATA", "AUTH", "PUBLIC", "SYNC", "STALE",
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
