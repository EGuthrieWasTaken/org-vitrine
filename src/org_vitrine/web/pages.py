"""Templates and the fixed pages (refusal, not found, error).

Every message here is fixed text plus a request id. Nothing from the request, the backend or an
exception is ever put into a page: no title, no path, no file name, no backend id, no error
text (advisor-access spec, "Refusals reveal nothing").
"""

from __future__ import annotations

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


def request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "unknown"))


def render(request: Request, template: str, status: int = 200, **context: Any) -> HTMLResponse:
    user = getattr(request.state, "user", None)
    ctx = request.app.state.ctx
    token = ctx.csrf.token(user.email) if user is not None else ""
    html = _env.get_template(template).render(
        request_id=request_id(request), user=user, csrf_token=token, **context
    )
    return HTMLResponse(html, status_code=status)


# page name -> (status, template)
REFUSAL = ("refused.html", 403)
UNAUTHENTICATED = ("unauthenticated.html", 401)
FORGERY = ("forgery.html", 403)
NOT_FOUND = ("not_found.html", 404)
BAD_REQUEST = ("bad_request.html", 400)
TOO_LARGE = ("too_large.html", 413)
TOO_MANY = ("too_many.html", 429)
SERVER_ERROR = ("error.html", 500)
