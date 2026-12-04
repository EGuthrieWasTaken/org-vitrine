"""Backend write calls. Uses the read-write bearer token.

Only the sync worker (``org_vitrine.sync``) may import this module; ``tests/test_write_boundary.py``
fails otherwise. The only tool that changes task data is ``org_add_note``. ``git_pull``,
``git_commit`` and ``git_push`` move that change to and from the remote.
"""

from __future__ import annotations

from typing import Any

from org_vitrine.backend import models
from org_vitrine.backend.reader import ToolCaller


class BackendWriter:
    def __init__(self, client: ToolCaller) -> None:
        self._client = client

    async def git_pull(self, strategy: str = "ff-only") -> dict[str, Any]:
        result = await self._client.call_tool("git_pull", {"strategy": strategy})
        return result if isinstance(result, dict) else {}

    async def add_note(
        self, item_id: str, rev: str, note: str, *, file: str | None
    ) -> models.NoteResult:
        args: dict[str, Any] = {"id": item_id, "rev": rev, "note": note}
        if file is not None:
            args["file"] = file
        return models.parse_note_result(await self._client.call_tool("org_add_note", args))

    async def git_commit(self, message: str, paths: list[str]) -> dict[str, Any]:
        if not paths:
            raise ValueError("a commit needs an explicit list of paths")
        result = await self._client.call_tool("git_commit", {"message": message, "paths": paths})
        return result if isinstance(result, dict) else {}

    async def git_push(self) -> dict[str, Any]:
        result = await self._client.call_tool("git_push", {})
        return result if isinstance(result, dict) else {}
