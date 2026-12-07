"""A scripted stand-in for the backend's ``/mcp`` endpoint, served in-process over ASGI."""

import json
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, Request, Response

Reply = Callable[[dict[str, Any], Request], Response | dict[str, Any]]


class ScriptedMcp:
    """Records every request and answers from a function the test supplies."""

    def __init__(self, reply: Reply | None = None) -> None:
        self.requests: list[tuple[dict[str, str], dict[str, Any], str]] = []
        self.reply: Reply = reply or (lambda body, _req: tool_ok({}))
        self.app = FastAPI()

        @self.app.post("/mcp")
        async def mcp(request: Request) -> Response:
            raw = await request.body()
            try:
                body = json.loads(raw)
            except ValueError:
                body = {}
            self.requests.append((dict(request.headers), body, request.url.path))
            out = self.reply(body, request)
            if isinstance(out, Response):
                return out
            return Response(json.dumps(out), media_type="application/json")


def rpc_result(body: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": body.get("id"), "result": result}


def tool_ok(payload: Any, *, structured: bool = False) -> Callable[[dict[str, Any], Any], Any]:
    def reply(body: dict[str, Any], _req: Any = None) -> dict[str, Any]:
        result: dict[str, Any] = {"content": [{"type": "text", "text": json.dumps(payload)}]}
        if structured:
            result["structuredContent"] = payload
        return rpc_result(body, result)

    return reply


def tool_error(text: str) -> Callable[[dict[str, Any], Any], Any]:
    def reply(body: dict[str, Any], _req: Any = None) -> dict[str, Any]:
        return rpc_result(body, {"isError": True, "content": [{"type": "text", "text": text}]})

    return reply
