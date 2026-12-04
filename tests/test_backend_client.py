"""The thin MCP client (task 3.1)."""

import json
import logging
from typing import Any

import httpx
import pytest
from fastapi import Response

from org_vitrine.backend import errors as e
from org_vitrine.backend.client import McpClient
from tests.support.scripted_mcp import ScriptedMcp, rpc_result, tool_error, tool_ok

TOKEN = "ro-token-" + "z" * 24
BASE = "http://org-backend.test:8080"


def client_for(server: ScriptedMcp, token: str = TOKEN, **kw: Any) -> McpClient:
    return McpClient(BASE, token, transport=httpx.ASGITransport(app=server.app), **kw)


async def test_tool_call_is_one_json_rpc_post_to_mcp_with_only_the_bearer_header() -> None:
    server = ScriptedMcp(tool_ok({"items": []}))
    result = await client_for(server).call_tool("org_list_items", {"state": "all"})
    assert result == {"items": []}
    headers, body, path = server.requests[0]
    assert path == "/mcp"
    assert body["jsonrpc"] == "2.0"
    assert body["method"] == "tools/call"
    assert body["params"] == {"name": "org_list_items", "arguments": {"state": "all"}}
    assert headers["authorization"] == f"Bearer {TOKEN}"
    assert headers["content-type"].startswith("application/json")
    assert headers["accept"] == "application/json, text/event-stream"


async def test_host_header_is_the_configured_internal_name_and_nothing_is_forwarded() -> None:
    server = ScriptedMcp(tool_ok({}))
    await client_for(server).call_tool("get_folder_info", {})
    headers = server.requests[0][0]
    assert headers["host"] == "org-backend.test:8080"
    for forbidden in ("x-api-key", "cookie", "origin", "x-forwarded-for", "x-forwarded-host"):
        assert forbidden not in headers


async def test_token_is_never_in_the_url() -> None:
    server = ScriptedMcp(tool_ok({}))
    await client_for(server).call_tool("get_folder_info", {})
    assert TOKEN not in server.requests[0][2]


async def test_structured_content_is_preferred_when_present() -> None:
    server = ScriptedMcp(tool_ok({"a": 1}, structured=True))
    assert await client_for(server).call_tool("x", {}) == {"a": 1}


async def test_list_tools_returns_the_tool_descriptions() -> None:
    tools = [{"name": "org_add_note", "inputSchema": {"properties": {"id": {}}}}]
    server = ScriptedMcp(lambda body, _r: rpc_result(body, {"tools": tools}))
    assert await client_for(server).list_tools() == tools
    assert server.requests[0][1]["method"] == "tools/list"


@pytest.mark.parametrize(
    ("text", "exc"),
    [
        ("stale: the item changed", e.StaleError),
        ("not_found: no such item", e.NotFoundError),
        ("unsafe_structure: line starts a heading", e.UnsafeStructureError),
        ("diverged: unpushed commits", e.DivergedError),
        ("conflict: both sides changed", e.ConflictError),
        ("outside_scope: paths changed", e.OutsideScopeError),
        ("non_fast_forward: remote moved", e.NonFastForwardError),
        ("stale_remote: remote moved", e.StaleRemoteError),
        ("outside_scope_commits: a commit", e.OutsideScopeCommitsError),
        ("dirty_worktree: uncommitted", e.DirtyWorktreeError),
        ("locked: index lock", e.GitBusyError),
        ("git_busy: busy", e.GitBusyError),
        ("uploads_in_flight: busy", e.GitBusyError),
        ("nothing_to_commit: clean", e.NothingToCommitError),
        ("too_many_changes: runaway", e.TooManyChangesError),
        ("auth_failed: key refused", e.AuthFailedError),
        ("network: unreachable", e.TransientError),
        ("timeout: slow", e.TransientError),
        ("something_new: unknown", e.ToolError),
    ],
)
async def test_tool_error_codes_map_to_typed_exceptions(text: str, exc: type[Exception]) -> None:
    server = ScriptedMcp(tool_error(text))
    with pytest.raises(exc) as info:
        await client_for(server).call_tool("x", {})
    assert isinstance(info.value, e.BackendError)
    assert info.value.code == text.split(":")[0]


async def test_stale_error_carries_the_state_but_never_prints_it() -> None:
    payload = json.dumps({"error": "stale", "state": {"title": "Private Canary", "rev": "r2"}})
    server = ScriptedMcp(tool_error(payload))
    with pytest.raises(e.StaleError) as info:
        await client_for(server).call_tool("org_add_note", {})
    assert info.value.state == {"title": "Private Canary", "rev": "r2"}
    assert "Private Canary" not in str(info.value)
    assert "Private Canary" not in repr(info.value)


async def test_error_text_from_the_backend_is_not_in_the_exception_message() -> None:
    server = ScriptedMcp(tool_error("not_found: Private Canary heading is gone"))
    with pytest.raises(e.NotFoundError) as info:
        await client_for(server).call_tool("org_get_item", {})
    assert "Private Canary" not in str(info.value)


@pytest.mark.parametrize(
    "reply",
    [
        lambda _b, _r: Response("not json at all", media_type="application/json"),
        lambda _b, _r: Response("[1, 2]", media_type="application/json"),
        lambda b, _r: {"jsonrpc": "2.0", "id": b["id"]},
        lambda b, _r: {"jsonrpc": "2.0", "id": b["id"], "error": {"code": -32601, "message": "x"}},
        lambda b, _r: rpc_result(b, {"content": [{"type": "text", "text": "not json"}]}),
        lambda b, _r: rpc_result(b, {"content": []}),
    ],
)
async def test_malformed_replies_raise_a_protocol_error(reply: Any) -> None:
    with pytest.raises(e.ProtocolError):
        await client_for(ScriptedMcp(reply)).call_tool("x", {})


@pytest.mark.parametrize(
    ("status", "exc"),
    [(401, e.AuthFailedError), (403, e.AuthFailedError), (421, e.HostRejectedError)],
)
async def test_http_statuses_map_to_typed_exceptions(status: int, exc: type[Exception]) -> None:
    server = ScriptedMcp(lambda _b, _r: Response("no", status_code=status))
    with pytest.raises(exc):
        await client_for(server).call_tool("x", {})


async def test_429_carries_retry_after() -> None:
    server = ScriptedMcp(
        lambda _b, _r: Response("slow down", status_code=429, headers={"Retry-After": "7"})
    )
    with pytest.raises(e.RateLimitedError) as info:
        await client_for(server).call_tool("x", {})
    assert info.value.retry_after == 7.0


async def test_429_without_retry_after_has_none() -> None:
    server = ScriptedMcp(lambda _b, _r: Response("slow down", status_code=429))
    with pytest.raises(e.RateLimitedError) as info:
        await client_for(server).call_tool("x", {})
    assert info.value.retry_after is None


@pytest.mark.parametrize("status", [500, 502, 503])
async def test_server_errors_are_transient(status: int) -> None:
    server = ScriptedMcp(lambda _b, _r: Response("boom", status_code=status))
    with pytest.raises(e.TransientError):
        await client_for(server).call_tool("x", {})


async def test_timeout_is_transient() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client = McpClient(BASE, TOKEN, transport=httpx.MockTransport(handler))
    with pytest.raises(e.TransientError) as info:
        await client.call_tool("x", {})
    assert isinstance(info.value, e.BackendTimeoutError)


async def test_connection_failure_is_transient() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = McpClient(BASE, TOKEN, transport=httpx.MockTransport(handler))
    with pytest.raises(e.TransientError):
        await client.call_tool("x", {})


async def test_the_token_never_appears_in_debug_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    server = ScriptedMcp(tool_ok({}))
    await client_for(server).call_tool("get_folder_info", {})
    assert TOKEN not in caplog.text


def test_base_url_with_credentials_or_query_is_refused() -> None:
    with pytest.raises(ValueError, match="backend base URL"):
        McpClient("http://user:pw@org-backend.test:8080", TOKEN)
    with pytest.raises(ValueError, match="backend base URL"):
        McpClient("http://org-backend.test:8080/?a=b", TOKEN)
