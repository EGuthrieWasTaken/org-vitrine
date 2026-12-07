"""Settings: typed, validated at startup, documented (task 1.6)."""

import dataclasses
import re
from pathlib import Path

import pytest

from org_vitrine import settings as s

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "org_vitrine"

SECRET_VALUE = "s3cr3t-value-that-must-never-be-printed"


def base_env(**extra: str) -> dict[str, str]:
    env = {
        "OWNER_EMAIL": "owner@example.com",
        "ACCESS_TEAM_DOMAIN": "team.cloudflareaccess.com",
        "ACCESS_AUD": "aud-tag-example",
        "BACKEND_URL": "http://org-backend.test:8080",
        "BACKEND_TOKEN_RO": "ro-token-" + "a" * 24,
        "BACKEND_TOKEN_RW": "rw-token-" + "b" * 24,
        "BACKEND_EXPECTED_KEYWORDS": "TODO,NEXT,WAIT,|,DONE,CANCELLED",
        "BACKEND_EXPECTED_TIMEZONE": "Etc/UTC",
        "SECRET_KEY": "k" * 40,
    }
    env.update(extra)
    return env


def test_defaults_match_the_design() -> None:
    cfg = s.load_settings(base_env())
    assert cfg.auth_provider == "access"
    assert cfg.advisor_tag == "advisor"
    assert cfg.advisor_hide_tag == "noadvisor"
    assert cfg.advisor_visible_tags == ()
    assert cfg.viewer_sees_comments is True
    assert cfg.comment_thread_scope == "shared"
    assert (cfg.comment_max_chars, cfg.comment_max_lines) == (2000, 30)
    assert (cfg.comment_rate_per_hour, cfg.comment_rate_per_day) == (10, 40)
    assert (cfg.comment_max_per_item, cfg.outbox_max_waiting) == (50, 200)
    assert cfg.backend_budget_fraction == 0.5
    assert (cfg.sync_interval_seconds, cfg.stale_after_seconds) == (60, 300)
    assert cfg.data_dir == Path("/data")
    assert cfg.accounts_require_totp is True
    assert (cfg.accounts_invite_ttl_hours, cfg.accounts_session_idle_hours) == (72, 12)
    assert cfg.accounts_session_max_days == 7


def test_owner_email_is_lowercased() -> None:
    assert s.load_settings(base_env(OWNER_EMAIL="Owner@Example.com")).owner_email == (
        "owner@example.com"
    )


def test_missing_required_setting_names_the_setting() -> None:
    env = base_env()
    del env["OWNER_EMAIL"]
    with pytest.raises(s.SettingsError) as info:
        s.load_settings(env)
    assert "OWNER_EMAIL" in str(info.value)


def test_all_problems_are_reported_together() -> None:
    env = base_env()
    del env["OWNER_EMAIL"]
    del env["BACKEND_URL"]
    with pytest.raises(s.SettingsError) as info:
        s.load_settings(env)
    assert {"OWNER_EMAIL", "BACKEND_URL"} <= {p.name for p in info.value.problems}


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("AUTH_PROVIDER", "oauth"),
        ("COMMENT_MAX_CHARS", "many"),
        ("COMMENT_MAX_CHARS", "0"),
        ("COMMENT_THREAD_SCOPE", "everyone"),
        ("VIEWER_SEES_COMMENTS", "maybe"),
        ("BACKEND_BUDGET_FRACTION", "0.9"),
        ("BACKEND_BUDGET_FRACTION", "0"),
        ("ADVISOR_TAG", "has space"),
        ("ADVISOR_TAG", ""),
        ("OWNER_EMAIL", "not-an-email"),
        ("BACKEND_URL", "ftp://backend.test"),
        ("BACKEND_URL", "http://user:pw@backend.test:8080"),
        ("SECRET_KEY", "too-short"),
        ("DATA_DIR", "relative/path"),
    ],
)
def test_invalid_value_stops_startup_without_printing_the_value(name: str, bad: str) -> None:
    with pytest.raises(s.SettingsError) as info:
        s.load_settings(base_env(**{name: bad}))
    message = str(info.value)
    assert name in message
    if len(bad) > 3:
        assert bad not in message


def test_a_secret_value_is_never_in_the_error_message() -> None:
    env = base_env(AUTH_PROVIDER=SECRET_VALUE)
    with pytest.raises(s.SettingsError) as info:
        s.load_settings(env)
    assert SECRET_VALUE not in str(info.value)
    assert SECRET_VALUE not in repr(info.value)


def test_secrets_can_come_from_a_file(tmp_path: Path) -> None:
    key_file = tmp_path / "key"
    key_file.write_text("f" * 40 + "\n")
    env = base_env()
    del env["SECRET_KEY"]
    env["SECRET_KEY_FILE"] = str(key_file)
    assert s.load_settings(env).secret_key == "f" * 40


def test_secret_given_twice_is_refused(tmp_path: Path) -> None:
    key_file = tmp_path / "key"
    key_file.write_text("f" * 40)
    with pytest.raises(s.SettingsError) as info:
        s.load_settings(base_env(SECRET_KEY_FILE=str(key_file)))
    assert "SECRET_KEY" in str(info.value)


def test_unreadable_secret_file_names_the_file_setting(tmp_path: Path) -> None:
    env = base_env()
    del env["SECRET_KEY"]
    env["SECRET_KEY_FILE"] = str(tmp_path / "missing")
    with pytest.raises(s.SettingsError) as info:
        s.load_settings(env)
    assert "SECRET_KEY_FILE" in str(info.value)
    assert str(tmp_path) not in str(info.value)


def test_non_secret_settings_have_no_file_form(tmp_path: Path) -> None:
    f = tmp_path / "owner"
    f.write_text("owner@example.com")
    env = base_env()
    del env["OWNER_EMAIL"]
    env["OWNER_EMAIL_FILE"] = str(f)
    with pytest.raises(s.SettingsError):
        s.load_settings(env)


def test_access_provider_needs_team_and_audience() -> None:
    for missing in ("ACCESS_TEAM_DOMAIN", "ACCESS_AUD"):
        env = base_env()
        del env[missing]
        with pytest.raises(s.SettingsError) as info:
            s.load_settings(env)
        assert missing in str(info.value)


def test_access_team_domain_must_be_a_cloudflare_access_host() -> None:
    with pytest.raises(s.SettingsError) as info:
        s.load_settings(base_env(ACCESS_TEAM_DOMAIN="team.example.com"))
    assert "ACCESS_TEAM_DOMAIN" in str(info.value)


def accounts_env(**extra: str) -> dict[str, str]:
    env = base_env(AUTH_PROVIDER="accounts", PUBLIC_BASE_URL="https://vitrine.example.org")
    del env["ACCESS_TEAM_DOMAIN"]
    del env["ACCESS_AUD"]
    env.update(extra)
    return env


def test_accounts_provider_needs_no_access_settings() -> None:
    cfg = s.load_settings(accounts_env())
    assert cfg.auth_provider == "accounts"
    assert cfg.public_base_url == "https://vitrine.example.org"


def test_accounts_provider_needs_a_public_base_url() -> None:
    env = accounts_env()
    del env["PUBLIC_BASE_URL"]
    with pytest.raises(s.SettingsError) as info:
        s.load_settings(env)
    assert "PUBLIC_BASE_URL" in str(info.value)


def test_accounts_provider_refuses_plain_http_unless_development_flag() -> None:
    with pytest.raises(s.SettingsError) as info:
        s.load_settings(accounts_env(PUBLIC_BASE_URL="http://vitrine.example.org"))
    assert "PUBLIC_BASE_URL" in str(info.value)
    cfg = s.load_settings(
        accounts_env(PUBLIC_BASE_URL="http://vitrine.example.org", DEV_ALLOW_INSECURE_HTTP="true")
    )
    assert cfg.dev_allow_insecure_http is True


def test_shared_and_hide_tags_must_differ() -> None:
    with pytest.raises(s.SettingsError) as info:
        s.load_settings(base_env(ADVISOR_TAG="shared", ADVISOR_HIDE_TAG="shared"))
    assert "ADVISOR_TAG" in str(info.value)
    assert "ADVISOR_HIDE_TAG" in str(info.value)


def test_hide_tag_can_be_turned_off_with_empty_value() -> None:
    assert s.load_settings(base_env(ADVISOR_HIDE_TAG="")).advisor_hide_tag is None


def test_renamed_share_tag_and_visible_tags_are_parsed() -> None:
    cfg = s.load_settings(base_env(ADVISOR_TAG="shared", ADVISOR_VISIBLE_TAGS="research, review"))
    assert cfg.advisor_tag == "shared"
    assert cfg.advisor_visible_tags == ("research", "review")


def test_expected_keywords_are_a_list_with_the_separator_kept() -> None:
    cfg = s.load_settings(base_env())
    assert cfg.backend_expected_keywords == ("TODO", "NEXT", "WAIT", "|", "DONE", "CANCELLED")


def test_archive_files_default_and_empty() -> None:
    assert s.load_settings(base_env()).backend_archive_files == ("archive/inbox.org_archive",)
    assert s.load_settings(base_env(BACKEND_ARCHIVE_FILES="")).backend_archive_files == ()


def test_settings_object_is_frozen_and_hides_secrets_in_repr() -> None:
    cfg = s.load_settings(base_env())
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.owner_email = "x@example.com"  # type: ignore[misc]
    text = repr(cfg)
    assert "rw-token" not in text
    assert "ro-token" not in text
    assert "k" * 40 not in text


def test_every_table_entry_has_a_field_and_every_field_a_table_entry() -> None:
    fields = {f.name for f in dataclasses.fields(s.Settings)}
    table = {spec.field for spec in s.SETTINGS}
    assert fields == table


def test_no_module_reads_the_environment_except_settings() -> None:
    offenders = []
    for path in SRC.rglob("*.py"):
        if path.name == "settings.py":
            continue
        text = path.read_text()
        if re.search(r"os\.environ|os\.getenv|\bgetenv\(", text):
            offenders.append(path.name)
    assert offenders == []


def test_settings_module_only_names_documented_settings() -> None:
    text = (SRC / "settings.py").read_text()
    literal = set(re.findall(r'"([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)"', text))
    known = {spec.name for spec in s.SETTINGS}
    known |= {f"{spec.name}_FILE" for spec in s.SETTINGS if spec.secret}
    assert literal - known == set()


def test_configuration_document_matches_the_settings_table() -> None:
    doc = (ROOT / "docs" / "configuration.md").read_text()
    start, end = "<!-- BEGIN SETTINGS -->", "<!-- END SETTINGS -->"
    assert start in doc
    assert end in doc
    region = doc.split(start, 1)[1].split(end, 1)[0].strip()
    assert region == s.render_settings_table().strip(), (
        "docs/configuration.md is out of date: run `python -m org_vitrine.settings` and paste "
        "the output between the markers"
    )
    documented = set(re.findall(r"^\| `([A-Z0-9_]+)`", region, re.MULTILINE))
    assert documented == {spec.name for spec in s.SETTINGS}
