"""Templates and the fixed pages (refusal, not found, error).

Every message here is fixed text plus a request id. Nothing from the request, the backend or an
exception is ever put into a page: no title, no path, no file name, no backend id, no error
text (advisor-access spec, "Refusals reveal nothing").
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import jinja2
from fastapi.responses import HTMLResponse
from starlette.requests import Request

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"

_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(TEMPLATES),
    autoescape=jinja2.select_autoescape(["html"], default_for_string=True, default=True),
    undefined=jinja2.StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


def _utc(value: int | float | None) -> str:
    if value is None:
        return "never"
    return datetime.fromtimestamp(value, UTC).strftime("%Y-%m-%d %H:%M UTC")


def _age(seconds: int | float) -> str:
    """How long ago, in plain words."""
    seconds = max(int(seconds), 0)
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds >= size:
            n = seconds // size
            return f"{n} {unit}{'' if n == 1 else 's'}"
    return "less than a minute"


_CODE = re.compile(r"^[a-z0-9_]{1,40}$")


def _safe_code(value: str | None) -> str:
    """An error code as a short word. Anything else (it may hold backend text) is "unknown"."""
    if not value:
        return ""
    return value if _CODE.match(value) else "unknown"


_STATE_LABELS = {
    "TODO": "To do",
    "NEXT": "Next",
    "WAIT": "Waiting",
    "DONE": "Done",
    "CANCELLED": "Cancelled",
}
_DATE_TIME = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?")


def _state_label(state: str | None) -> str:
    """A friendly label for a keyword the page knows; any other keyword is shown as it is."""
    return "" if state is None else _STATE_LABELS.get(state, state)


def _state_class(state: str | None) -> str:
    return {"DONE": "done", "CANCELLED": "cancelled"}.get(state or "", "")


def _when(value: str | None) -> str:
    """The date, and the time when there is one, from a backend timestamp."""
    if not value:
        return ""
    match = _DATE_TIME.match(value)
    if match is None:
        return value
    return f"{match.group(1)} {match.group(2)}" if match.group(2) else match.group(1)


_env.filters["utc"] = _utc
_env.filters["age"] = _age
_env.filters["safe_code"] = _safe_code
_env.filters["state_label"] = _state_label
_env.filters["state_class"] = _state_class
_env.filters["when"] = _when


def request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "unknown"))


def render(
    request: Request, template: str, status: int = 200, *, fixed: bool = False, **context: Any
) -> HTMLResponse:
    """Render a page. A ``fixed`` page (refusal, not found, error) never shows who is signed in,
    so two different people refused for two different reasons see the same page."""
    user = None if fixed else getattr(request.state, "user", None)
    ctx = request.app.state.ctx
    token = ctx.csrf.token(user.email) if user is not None else ""
    html = _env.get_template(template).render(
        request_id=request_id(request),
        user=user,
        csrf_token=token,
        can_log_out=user is not None and ctx.accounts is not None,
        **context,
    )
    return HTMLResponse(html, status_code=status)


# page name -> (status, template)
REFUSAL = ("refused.html", 403)
UNAUTHENTICATED = ("unauthenticated.html", 401)
INVITATION_INVALID = ("invitation_invalid.html", 404)
FORGERY = ("forgery.html", 403)
NOT_FOUND = ("not_found.html", 404)
MOVED = ("moved.html", 404)
BAD_REQUEST = ("bad_request.html", 400)
TOO_LARGE = ("too_large.html", 413)
TOO_MANY = ("too_many.html", 429)
SERVER_ERROR = ("error.html", 500)
