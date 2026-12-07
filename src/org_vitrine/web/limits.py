"""A cap on the size of a request body.

Every form on this service is a few fields of short text, and the longest comment is
``RAW_TEXT_LIMIT`` characters (``views.py``). The cap is above that even when every character is
percent-encoded, and far below what could press on memory. A request that goes over is stopped
at the point where its body is read, and answered with a fixed page (``errors.py``).
"""

from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_BODY_BYTES = 256 * 1024


class BodyTooLarge(HTTPException):
    """The request body is over the cap. Never carries anything the client sent.

    It is an HTTP error with status 413 so that FastAPI, which turns any other exception raised
    while it reads a body into a 400, passes it on unchanged.
    """

    def __init__(self) -> None:
        super().__init__(status_code=413)


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, *, limit: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self._limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = dict(scope.get("headers", [])).get(b"content-length", b"")
        too_big_declared = declared.isdigit() and int(declared) > self._limit
        received = 0

        async def limited() -> Message:
            nonlocal received
            if too_big_declared:
                raise BodyTooLarge
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self._limit:
                    raise BodyTooLarge
            return message

        await self.app(scope, limited, send)
