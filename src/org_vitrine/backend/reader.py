"""Read-only backend calls. Uses the read-only bearer token only."""

from __future__ import annotations

from typing import Any, Protocol

from org_vitrine.backend import models


class ToolCaller(Protocol):
    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any: ...

    async def list_tools(self) -> list[dict[str, Any]]: ...


class BackendReader:
    """The read calls the service makes: list, get, status and info."""

    def __init__(self, client: ToolCaller) -> None:
        self._client = client

    async def list_tools(self) -> list[dict[str, Any]]:
        return await self._client.list_tools()

    async def get_folder_info(self) -> dict[str, Any]:
        result = await self._client.call_tool("get_folder_info", {})
        return result if isinstance(result, dict) else {}

    async def list_items(
        self, *, file: str | None, tags: list[str] | None = None, state: str = "all"
    ) -> models.ListResult:
        args: dict[str, Any] = {"state": state}
        if file is not None:
            args["file"] = file
        if tags:
            args["tags"] = tags
        return models.parse_list_result(await self._client.call_tool("org_list_items", args))

    async def count_items(self, *, file: str | None) -> int | None:
        """How many items the file holds, for the whole-file exposure check.

        Asks for a single item and reads only ``total``; the item itself is never parsed, so
        no untagged title or tag enters the service. The one item is dropped with the reply.
        """
        args: dict[str, Any] = {"state": "all", "limit": 1}
        if file is not None:
            args["file"] = file
        result = await self._client.call_tool("org_list_items", args)
        total = result.get("total") if isinstance(result, dict) else None
        return total if isinstance(total, int) else None

    async def get_item(self, item_id: str, *, file: str | None) -> models.ItemDetail:
        args: dict[str, Any] = {"id": item_id}
        if file is not None:
            args["file"] = file
        return models.parse_item_detail(await self._client.call_tool("org_get_item", args))

    async def git_status(self) -> dict[str, Any]:
        result = await self._client.call_tool("git_status", {})
        return result if isinstance(result, dict) else {}
