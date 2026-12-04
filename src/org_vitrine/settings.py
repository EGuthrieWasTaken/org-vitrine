"""Deployment settings: every environment variable the service reads (design.md decision 15).

Settings are read once at startup from a mapping (normally ``os.environ``), validated, and
frozen. A bad value stops the service with a message that names the setting and never prints
its value. Secrets may also be given as a file with ``<NAME>_FILE``.

This is the only module that reads the environment. ``docs/configuration.md`` holds a table
generated from ``SETTINGS`` (``python -m org_vitrine.settings``), and a test keeps the two equal.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Problem:
    """One thing wrong with the configuration. Never carries a value."""

    name: str
    reason: str

    def __str__(self) -> str:
        return f"{self.name}: {self.reason}"


class SettingsError(Exception):
    """Startup configuration is missing or invalid. The message names settings, not values."""

    def __init__(self, problems: list[Problem]) -> None:
        self.problems = tuple(problems)
        super().__init__("invalid configuration:\n" + "\n".join(f"  {p}" for p in problems))


@dataclass(frozen=True)
class Spec:
    """One setting. ``default`` is the text a deployment would write, or None for no default."""

    name: str
    field: str
    kind: str
    default: str | None
    doc: str
    required: str = "no"  # "yes", "no", "access" or "accounts" (required with that provider)
    secret: bool = False
    choices: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    min_length: int = 1


#: The settings each login provider reads, by environment name. ``docs/access.md`` explains each
#: one; ``tests/test_access_doc.py`` fails if a provider starts reading a setting that is missing
#: from here or the document.
PROVIDER_SETTINGS: dict[str, tuple[str, ...]] = {
    "access": ("ACCESS_TEAM_DOMAIN", "ACCESS_AUD"),
    "accounts": (
        "PUBLIC_BASE_URL",
        "DEV_ALLOW_INSECURE_HTTP",
        "ACCOUNTS_REQUIRE_TOTP",
        "ACCOUNTS_INVITE_TTL_HOURS",
        "ACCOUNTS_SESSION_IDLE_HOURS",
        "ACCOUNTS_SESSION_MAX_DAYS",
        "TRUSTED_IP_HEADER",
    ),
}

SETTINGS: tuple[Spec, ...] = (
    Spec(
        "AUTH_PROVIDER",
        "auth_provider",
        "enum",
        "access",
        "Login provider: `access` (Cloudflare Access) or `accounts` (app-managed).",
        choices=("access", "accounts"),
    ),
    Spec("OWNER_EMAIL", "owner_email", "email", None, "The configured owner.", required="yes"),
    Spec(
        "ACCESS_TEAM_DOMAIN",
        "access_team_domain",
        "access_domain",
        None,
        "Team host that issues the signed token, such as `team.cloudflareaccess.com`.",
        required="access",
    ),
    Spec(
        "ACCESS_AUD",
        "access_aud",
        "str",
        None,
        "Audience tag the signed token must carry.",
        required="access",
    ),
    Spec(
        "ACCOUNTS_REQUIRE_TOTP",
        "accounts_require_totp",
        "bool",
        "true",
        "Second factor for the `accounts` provider. Turning it off logs a warning at every start.",
    ),
    Spec(
        "ACCOUNTS_INVITE_TTL_HOURS",
        "accounts_invite_ttl_hours",
        "int",
        "72",
        "How long an invitation link stays valid.",
        minimum=1,
    ),
    Spec(
        "ACCOUNTS_SESSION_IDLE_HOURS",
        "accounts_session_idle_hours",
        "int",
        "12",
        "A session ends after this long without a request.",
        minimum=1,
    ),
    Spec(
        "ACCOUNTS_SESSION_MAX_DAYS",
        "accounts_session_max_days",
        "int",
        "7",
        "A session ends this long after login whatever its use.",
        minimum=1,
    ),
    Spec(
        "TRUSTED_IP_HEADER",
        "trusted_ip_header",
        "opt_str",
        None,
        "Header the tunnel sets with the client address. Used only for throttling.",
    ),
    Spec(
        "PUBLIC_BASE_URL",
        "public_base_url",
        "url",
        None,
        "The public address. Must be `https` unless `DEV_ALLOW_INSECURE_HTTP` is on.",
        required="accounts",
    ),
    Spec(
        "DEV_ALLOW_INSECURE_HTTP",
        "dev_allow_insecure_http",
        "bool",
        "false",
        "Development only: allow a plain `http` public address with the `accounts` provider.",
    ),
    Spec("ADVISOR_TAG", "advisor_tag", "tag", "advisor", "Tag that marks a subtree as shared."),
    Spec(
        "ADVISOR_HIDE_TAG",
        "advisor_hide_tag",
        "opt_tag",
        "noadvisor",
        "Tag that hides a subtree under a shared parent. Empty turns the feature off.",
    ),
    Spec(
        "ADVISOR_VISIBLE_TAGS",
        "advisor_visible_tags",
        "csv",
        "",
        "Comma-separated tags non-owners may see on an item.",
    ),
    Spec(
        "VIEWER_SEES_COMMENTS",
        "viewer_sees_comments",
        "bool",
        "true",
        "Whether the viewer role can read comments.",
    ),
    Spec(
        "COMMENT_THREAD_SCOPE",
        "comment_thread_scope",
        "enum",
        "shared",
        "`shared`: every non-owner sees every comment. `own`: a non-owner sees only their own.",
        choices=("shared", "own"),
    ),
    Spec(
        "COMMENT_MAX_CHARS",
        "comment_max_chars",
        "int",
        "2000",
        "Largest comment, in characters.",
        minimum=1,
    ),
    Spec(
        "COMMENT_MAX_LINES",
        "comment_max_lines",
        "int",
        "30",
        "Largest comment, in lines.",
        minimum=1,
    ),
    Spec(
        "COMMENT_RATE_PER_HOUR",
        "comment_rate_per_hour",
        "int",
        "10",
        "Comments one user may submit per hour.",
        minimum=1,
    ),
    Spec(
        "COMMENT_RATE_PER_DAY",
        "comment_rate_per_day",
        "int",
        "40",
        "Comments one user may submit per day.",
        minimum=1,
    ),
    Spec(
        "COMMENT_MAX_PER_ITEM",
        "comment_max_per_item",
        "int",
        "50",
        "Advisor comments one item may hold.",
        minimum=1,
    ),
    Spec(
        "OUTBOX_MAX_WAITING",
        "outbox_max_waiting",
        "int",
        "200",
        "New comments are refused while this many wait in the outbox.",
        minimum=1,
    ),
    Spec(
        "BACKEND_URL",
        "backend_url",
        "url",
        None,
        "Internal base URL of the dedicated backend, using the name in its `MCP_PUBLIC_HOSTNAME`.",
        required="yes",
    ),
    Spec(
        "BACKEND_TOKEN_RO",
        "backend_token_ro",
        "secret",
        None,
        "The backend's read-only bearer token.",
        required="yes",
        secret=True,
        min_length=16,
    ),
    Spec(
        "BACKEND_TOKEN_RW",
        "backend_token_rw",
        "secret",
        None,
        "The backend's read-write bearer token. Only the sync worker holds it.",
        required="yes",
        secret=True,
        min_length=16,
    ),
    Spec(
        "BACKEND_EXPECTED_KEYWORDS",
        "backend_expected_keywords",
        "csv",
        None,
        "TODO keywords the backend must report, in order, with `|` kept as written.",
        required="yes",
    ),
    Spec(
        "BACKEND_EXPECTED_TIMEZONE",
        "backend_expected_timezone",
        "str",
        None,
        "Timezone the backend must report.",
        required="yes",
    ),
    Spec(
        "BACKEND_BUDGET_FRACTION",
        "backend_budget_fraction",
        "float",
        "0.5",
        "Share of the backend's rate limit the service may use (at most 0.5).",
        minimum=0.0,
        maximum=0.5,
    ),
    Spec(
        "BACKEND_RATE_LIMIT_PER_MINUTE",
        "backend_rate_limit_per_minute",
        "int",
        "600",
        "The backend's own `RATE_LIMIT_PER_MINUTE`; the service budgets itself against it.",
        minimum=1,
    ),
    Spec(
        "BACKEND_TASK_FILE",
        "backend_task_file",
        "str",
        "inbox.org",
        "The task file, relative to the backend's served folder.",
    ),
    Spec(
        "BACKEND_ARCHIVE_FILES",
        "backend_archive_files",
        "csv",
        "archive/inbox.org_archive",
        "Archive files to read, relative to the served folder. Empty means none.",
    ),
    Spec(
        "SYNC_INTERVAL_SECONDS",
        "sync_interval_seconds",
        "int",
        "60",
        "Seconds between sync cycles.",
        minimum=5,
    ),
    Spec(
        "STALE_AFTER_SECONDS",
        "stale_after_seconds",
        "int",
        "300",
        "Pages say the data may be out of date after this long without a good sync.",
        minimum=10,
    ),
    Spec(
        "SECRET_KEY",
        "secret_key",
        "secret",
        None,
        "Server secret for public item keys, forgery tokens and encrypted fields.",
        required="yes",
        secret=True,
        min_length=32,
    ),
    Spec("DATA_DIR", "data_dir", "path", "/data", "The service's volume (SQLite)."),
)

_TAG_RE = re.compile(r"^[A-Za-z0-9_@#%]+$")
EMAIL_RE = re.compile(r"^[^@\s,;<>()\[\]\\\"]+@[^@\s,;<>()\[\]\\\"]+\.[A-Za-z]{2,}$")
_ACCESS_DOMAIN_RE = re.compile(r"^[a-z0-9][a-z0-9\-]*\.cloudflareaccess\.com$")
_EMPTY_OK = frozenset({"csv", "opt_tag", "opt_str"})
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


@dataclass(frozen=True)
class Settings:
    """The validated configuration. Secrets are kept out of ``repr``."""

    auth_provider: str
    owner_email: str
    access_team_domain: str | None
    access_aud: str | None
    accounts_require_totp: bool
    accounts_invite_ttl_hours: int
    accounts_session_idle_hours: int
    accounts_session_max_days: int
    trusted_ip_header: str | None
    public_base_url: str | None
    dev_allow_insecure_http: bool
    advisor_tag: str
    advisor_hide_tag: str | None
    advisor_visible_tags: tuple[str, ...]
    viewer_sees_comments: bool
    comment_thread_scope: str
    comment_max_chars: int
    comment_max_lines: int
    comment_rate_per_hour: int
    comment_rate_per_day: int
    comment_max_per_item: int
    outbox_max_waiting: int
    backend_url: str
    backend_token_ro: str = field(repr=False)
    backend_token_rw: str = field(repr=False)
    backend_expected_keywords: tuple[str, ...]
    backend_expected_timezone: str
    backend_budget_fraction: float
    backend_rate_limit_per_minute: int
    backend_task_file: str
    backend_archive_files: tuple[str, ...]
    sync_interval_seconds: int
    stale_after_seconds: int
    secret_key: str = field(repr=False)
    data_dir: Path


def _parse(spec: Spec, raw: str) -> Any:
    """Parse one value. Raises ValueError with a reason that never contains the value."""
    kind = spec.kind
    if kind == "bool":
        low = raw.strip().lower()
        if low in _TRUE:
            return True
        if low in _FALSE:
            return False
        raise ValueError("must be true or false")
    if kind in ("int", "float"):
        try:
            number: int | float = int(raw) if kind == "int" else float(raw)
        except ValueError:
            raise ValueError(f"must be a {'whole ' if kind == 'int' else ''}number") from None
        if spec.minimum is not None and (
            number < spec.minimum or (kind == "float" and number <= spec.minimum)
        ):
            raise ValueError("is below the allowed range")
        if spec.maximum is not None and number > spec.maximum:
            raise ValueError("is above the allowed range")
        return number
    if kind == "enum":
        low = raw.strip().lower()
        if low not in spec.choices:
            raise ValueError("must be one of: " + ", ".join(spec.choices))
        return low
    if kind == "email":
        email = raw.strip().lower()
        if not EMAIL_RE.match(email):
            raise ValueError("must be an email address")
        return email
    if kind in ("tag", "opt_tag"):
        tag = raw.strip()
        if not tag and kind == "opt_tag":
            return None
        if not _TAG_RE.match(tag):
            raise ValueError("must be a single org tag (letters, digits, _ @ # %)")
        return tag
    if kind == "csv":
        return tuple(p.strip() for p in raw.split(",") if p.strip())
    if kind == "url":
        return _parse_url(raw.strip())
    if kind == "access_domain":
        domain = raw.strip().lower()
        if not _ACCESS_DOMAIN_RE.match(domain):
            raise ValueError("must be a host such as team.cloudflareaccess.com")
        return domain
    if kind == "path":
        path = Path(raw.strip())
        if not path.is_absolute():
            raise ValueError("must be an absolute path")
        return path
    if kind == "secret":
        if len(raw) < spec.min_length:
            raise ValueError(f"must be at least {spec.min_length} characters")
        return raw
    if kind == "opt_str":
        return raw.strip() or None
    if kind == "str":
        text = raw.strip()
        if not text:
            raise ValueError("must not be empty")
        return text
    raise AssertionError(f"unknown setting kind {kind!r}")  # pragma: no cover


def _parse_url(raw: str) -> str:
    try:
        parts = urlsplit(raw)
        hostname = parts.hostname
        parts.port  # noqa: B018 - raises ValueError for a bad port
    except ValueError:
        raise ValueError("must be a valid http or https address") from None
    if parts.scheme not in ("http", "https") or not hostname:
        raise ValueError("must be a valid http or https address")
    if parts.username or parts.password:
        raise ValueError("must not contain credentials")
    if parts.query or parts.fragment:
        raise ValueError("must not contain a query or fragment")
    return raw.rstrip("/")


def _read_text(env: Mapping[str, str], spec: Spec, problems: list[Problem]) -> str | None:
    """Raw text for a setting, from NAME or (secrets only) NAME_FILE. None when absent."""
    direct = env.get(spec.name)
    file_name = f"{spec.name}_FILE"
    if spec.secret and env.get(file_name):
        if direct:
            problems.append(Problem(spec.name, f"set it or {file_name}, not both"))
            return None
        try:
            return Path(env[file_name]).read_text(encoding="utf-8").strip()
        except OSError:
            problems.append(Problem(file_name, "the file cannot be read"))
            return None
    return direct


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read, validate and freeze the configuration.

    Raises ``SettingsError`` listing every problem found.
    """
    source = os.environ if env is None else env
    problems: list[Problem] = []
    values: dict[str, Any] = {}
    provider_spec = next(sp for sp in SETTINGS if sp.name == "AUTH_PROVIDER")
    provider_raw = source.get("AUTH_PROVIDER")
    provider = "access"
    if provider_raw not in (None, ""):
        try:
            provider = _parse(provider_spec, provider_raw or "")
        except ValueError:
            provider = "access"  # reported below with the other problems

    for spec in SETTINGS:
        raw = _read_text(source, spec, problems)
        if any(p.name in (spec.name, f"{spec.name}_FILE") for p in problems):
            continue
        if raw is None and spec.default is not None:
            raw = spec.default
        if raw is None or (raw == "" and spec.kind not in _EMPTY_OK):
            if spec.required in ("yes", provider):
                problems.append(Problem(spec.name, "is required"))
            elif raw == "":
                problems.append(Problem(spec.name, "must not be empty"))
            values[spec.field] = _empty_value(spec)
            continue
        try:
            values[spec.field] = _parse(spec, raw)
        except ValueError as exc:
            problems.append(Problem(spec.name, str(exc)))

    _cross_check(values, problems)
    if problems:
        raise SettingsError(problems)
    return Settings(**values)


def _empty_value(spec: Spec) -> Any:
    return () if spec.kind == "csv" else None


def _cross_check(values: dict[str, Any], problems: list[Problem]) -> None:
    failed = {p.name for p in problems}
    tag, hide = values.get("advisor_tag"), values.get("advisor_hide_tag")
    if tag and hide and tag == hide:
        problems.append(Problem("ADVISOR_TAG", "must differ from ADVISOR_HIDE_TAG"))
        problems.append(Problem("ADVISOR_HIDE_TAG", "must differ from ADVISOR_TAG"))
    base = values.get("public_base_url")
    if (
        values.get("auth_provider") == "accounts"
        and base
        and "PUBLIC_BASE_URL" not in failed
        and not str(base).startswith("https://")
        and not values.get("dev_allow_insecure_http")
    ):
        problems.append(Problem("PUBLIC_BASE_URL", "must be https with the accounts provider"))


def render_settings_table() -> str:
    """The markdown table for docs/configuration.md."""
    rows = ["| Setting | Default | Required | What it decides |", "|---|---|---|---|"]
    for spec in SETTINGS:
        if spec.default is None:
            default = "none"
        elif spec.default == "":
            default = "empty"
        else:
            default = f"`{spec.default}`"
        required = {
            "yes": "yes",
            "no": "no",
            "access": "with `access`",
            "accounts": "with `accounts`",
        }[spec.required]
        name = f"`{spec.name}`"
        doc = spec.doc + (
            f" Also read from the file named by `{spec.name}_FILE`." if spec.secret else ""
        )
        rows.append(f"| {name} | {default} | {required} | {doc} |")
    return "\n".join(rows)


if __name__ == "__main__":
    print(render_settings_table())
