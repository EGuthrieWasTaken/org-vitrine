from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI


def make_client(app: FastAPI, **kwargs: object) -> httpx.AsyncClient:
    """An in-process HTTP client for a FastAPI app (no network)."""
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="https://testserver", **kwargs)  # type: ignore[arg-type]


@pytest.fixture
async def anon_client() -> AsyncIterator[httpx.AsyncClient]:
    from org_vitrine.app import create_app

    async with make_client(create_app()) as client:
        yield client
