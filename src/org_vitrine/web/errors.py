"""Exception handlers: every failure becomes a fixed page with a request id."""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request

from org_vitrine.web import pages
from org_vitrine.web.deps import Refuse
from org_vitrine.web.hardening import apply_headers

log = logging.getLogger(__name__)


def _page(request: Request, page: tuple[str, int]) -> Response:
    template, status = page
    return pages.render(request, template, status, fixed=True)


async def _refuse(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, Refuse)
    if exc.status == 401:
        login = getattr(request.app.state.ctx.provider, "login_path", None)
        if login and request.method in ("GET", "HEAD"):
            return RedirectResponse(login, status_code=303)
    return pages.render(request, exc.template, exc.status, fixed=True)


async def _http_exception(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, StarletteHTTPException)
    if exc.status_code == 404:
        return _page(request, pages.NOT_FOUND)
    if exc.status_code == 413:
        return _page(request, pages.TOO_LARGE)
    if exc.status_code >= 500:
        return _page(request, pages.SERVER_ERROR)
    return _page(request, pages.BAD_REQUEST)


async def _validation(request: Request, exc: Exception) -> Response:
    # The reason is never shown: it would echo what the caller sent.
    return _page(request, pages.BAD_REQUEST)


async def _unhandled(request: Request, exc: Exception) -> Response:
    rid = pages.request_id(request)
    # Class name only. The message and traceback can carry item titles or backend text.
    log.error("unhandled_error id=%s type=%s", rid, type(exc).__name__)
    try:
        response: Response = pages.render(request, *pages.SERVER_ERROR)
    except Exception:
        response = PlainTextResponse(f"Something went wrong. Request id: {rid}", status_code=500)
    # This handler runs outside the hardening middleware, so it adds the headers itself.
    ctx = getattr(request.app.state, "ctx", None)
    https = bool(ctx and (ctx.settings.public_base_url or "").startswith("https://"))
    headers: dict[str, str] = {}
    apply_headers(headers, rid, hsts=https)
    for key, value in headers.items():
        response.headers[key] = value
    return response


def register(app: FastAPI) -> None:
    app.add_exception_handler(Refuse, _refuse)
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RequestValidationError, _validation)
    app.add_exception_handler(Exception, _unhandled)


__all__ = ["HTMLResponse", "register"]
