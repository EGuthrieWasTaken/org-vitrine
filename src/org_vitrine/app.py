"""Application factory."""

from fastapi import FastAPI


def create_app() -> FastAPI:
    """Build the application. For now it serves only the health endpoint."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
