"""Every route of an app, including those added with ``include_router``.

Newer FastAPI wraps an included router in an object that has no ``path``; a test that only
looks at the app's top-level ``APIRoute`` objects silently skips every included route.
"""

from collections.abc import Iterator

from fastapi import FastAPI
from fastapi.routing import APIRoute


def _walk(routes: list[object]) -> Iterator[APIRoute]:
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
            continue
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _walk(list(inner.routes))


def api_routes(app: FastAPI) -> list[APIRoute]:
    return list(_walk(list(app.routes)))
