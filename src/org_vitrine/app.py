"""Application factory."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from org_vitrine.web import accounts_pages, errors, settings_page, status_page, views
from org_vitrine.web.context import AppContext
from org_vitrine.web.hardening import HardeningMiddleware
from org_vitrine.web.limits import BodyLimitMiddleware

STATIC = Path(__file__).resolve().parent / "static"


def create_app(
    ctx: AppContext | None = None,
    *,
    lifespan: Callable[[FastAPI], AbstractAsyncContextManager[None]] | None = None,
) -> FastAPI:
    """Build the application.

    Without a context only the health endpoint exists (used by the container health check and
    some tests). With one, the pages, the fixed error pages and the static files are added.
    """
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    https = bool(ctx and (ctx.settings.public_base_url or "").startswith("https://"))
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(HardeningMiddleware, hsts=https)  # outermost: ids and headers on all

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    if ctx is not None:
        app.state.ctx = ctx
        errors.register(app)
        app.include_router(settings_page.router)
        app.include_router(status_page.router)
        app.include_router(views.router)
        if ctx.accounts is not None:
            app.include_router(accounts_pages.router)
        app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
