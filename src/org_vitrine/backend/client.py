"""A thin httpx client for the backend's stateless ``/mcp`` endpoint (design.md decision 11).

One call is one JSON-RPC ``tools/call`` POST and one JSON reply. The client sends the bearer
header and the fixed headers below, and nothing taken from a browser request: no ``Host``,
``Origin``, ``Cookie``, ``Authorization`` or ``X-Forwarded-*`` is ever copied. The token is never
put in a URL or a log line.
"""

from __future__ import annotations

import itertools
import json
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from org_vitrine.backend import errors as e

_CODE_RE = re.compile(r"^\s*([a-z][a-z0-9_]*)\s*(?::|$)")
_DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=5.0)


def _parse_retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


class McpClient:
    """Calls tools on the backend with one bearer token."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: httpx.Timeout | None = None,
    ) -> None:
        parts = urlsplit(base_url)
        if parts.username or parts.password or parts.query or parts.fragment or not parts.hostname:
            raise ValueError("backend base URL must be a plain http(s) address")
        self._url = base_url.rstrip("/") + "/mcp"
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        self._http = httpx.AsyncClient(transport=transport, timeout=timeout or _DEFAULT_TIMEOUT)
        self._ids = itertools.count(1)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def list_tools(self) -> list[dict[str, Any]]:
        """The backend's tool descriptions (name and input schema)."""
        result = await self._rpc("tools/list", {})
        tools = result.get("tools")
        if not isinstance(tools, list) or not all(isinstance(t, dict) for t in tools):
            raise e.ProtocolError("bad_tool_list")
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        """Call one tool and return its decoded result, or raise a typed error."""
        result = await self._rpc("tools/call", {"name": name, "arguments": arguments})
        return self._decode_tool_result(result)

    # ---------------------------------------------------------------------------------------

    async def _rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        body = {"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params}
        try:
            response = await self._http.post(
                self._url, headers=self._headers, content=json.dumps(body)
            )
        except httpx.TimeoutException:
            raise e.BackendTimeoutError("timeout") from None
        except httpx.HTTPError:
            raise e.TransientError("network") from None
        self._raise_for_status(response)
        try:
            payload = response.json()
        except ValueError:
            raise e.ProtocolError("not_json") from None
        if not isinstance(payload, dict):
            raise e.ProtocolError("not_an_object")
        if "error" in payload:
            raise e.ProtocolError("rpc_error")
        result = payload.get("result")
        if not isinstance(result, dict):
            raise e.ProtocolError("no_result")
        return result

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        status = response.status_code
        if status in (401, 403):
            raise e.AuthFailedError("auth_failed")
        if status == 421:
            raise e.HostRejectedError("host_rejected")
        if status == 429:
            raise e.RateLimitedError(_parse_retry_after(response.headers.get("Retry-After")))
        if status >= 500:
            raise e.TransientError(f"http_{status}")
        if status >= 400:
            raise e.ProtocolError(f"http_{status}")

    @staticmethod
    def _decode_tool_result(result: dict[str, Any]) -> Any:
        content = result.get("content")
        text = ""
        if isinstance(content, list) and content and isinstance(content[0], dict):
            text = str(content[0].get("text", ""))
        if result.get("isError"):
            raise _tool_error(text)
        structured = result.get("structuredContent")
        if structured is not None:
            return structured
        if not text:
            raise e.ProtocolError("empty_result")
        try:
            return json.loads(text)
        except ValueError:
            raise e.ProtocolError("result_not_json") from None


def _tool_error(text: str) -> e.BackendError:
    """Turn an error result's text into a typed exception. Text is kept private."""
    stripped = text.strip()
    state: Any = None
    code: str | None = None
    if stripped.startswith("{"):
        try:
            data = json.loads(stripped)
        except ValueError:
            data = None
        if isinstance(data, dict):
            raw = data.get("error") or data.get("code")
            code = raw if isinstance(raw, str) else None
            state = data.get("state") if "state" in data else data.get("current")
    if code is None:
        match = _CODE_RE.match(stripped)
        code = match.group(1) if match else "unknown"
    return e.from_code(code, stripped, state)
