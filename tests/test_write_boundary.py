"""Only the sync worker can write (task 3.3; org-backend-boundary spec)."""

import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "org_vitrine"

# Every backend tool name the service may mention anywhere in its code.
READ_TOOLS = {"org_list_items", "org_get_item", "git_status", "get_folder_info", "tools/list"}
WRITE_TOOLS = {"org_add_note", "git_pull", "git_commit", "git_push"}
# Error codes that merely look like tool names.
ERROR_CODES = {"git_busy"}
TOOL_NAME_RE = re.compile(
    r"^(org_[a-z_]+|git_[a-z_]+|write_file|write_chunk|begin_write|commit_write|abort_write|"
    r"delete_file|move_file|copy_file|make_directory|request_upload|request_download)$"
)
ALLOWED_PREFIXES = ("org_vitrine.sync", "org_vitrine.backend")


def tool_names_in(source: str) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and TOOL_NAME_RE.match(node.value)
        ):
            names.add(node.value)
    return names


def writer_imports_in(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.endswith("backend.writer") or module == "writer":
                return True
            if module.endswith("backend") and any(a.name == "writer" for a in node.names):
                return True
        if isinstance(node, ast.Import) and any(
            a.name.endswith("backend.writer") for a in node.names
        ):
            return True
    return False


def module_name(path: Path) -> str:
    rel = path.relative_to(SRC.parent).with_suffix("")
    return ".".join(rel.parts)


def test_only_known_backend_tools_are_named_anywhere() -> None:
    offenders = {}
    for path in SRC.rglob("*.py"):
        extra = tool_names_in(path.read_text()) - READ_TOOLS - WRITE_TOOLS - ERROR_CODES
        if extra:
            offenders[path.name] = extra
    assert offenders == {}, f"unexpected backend tools: {offenders}"


# contract.py only *names* the write tools, to check that the backend still offers them. It takes
# the read-only reader and cannot call them.
MAY_NAME_WRITE_TOOLS = {"writer.py", "contract.py"}


def test_write_tools_are_named_only_in_the_writer_and_contract_modules() -> None:
    for path in SRC.rglob("*.py"):
        if path.name in MAY_NAME_WRITE_TOOLS:
            continue
        used = tool_names_in(path.read_text()) & WRITE_TOOLS
        assert not used, f"{path.name} names write tools {used}"


def test_only_the_sync_package_imports_the_writer() -> None:
    for path in SRC.rglob("*.py"):
        name = module_name(path)
        if name.startswith(ALLOWED_PREFIXES):
            continue
        assert not writer_imports_in(path.read_text()), f"{name} imports the write client"


def test_web_and_auth_code_never_mention_the_write_token() -> None:
    for path in SRC.rglob("*.py"):
        name = module_name(path)
        if name in (
            "org_vitrine.settings",
            "org_vitrine.app",
            "org_vitrine.cli",
        ) or name.startswith(ALLOWED_PREFIXES):
            continue
        assert "backend_token_rw" not in path.read_text(), name


def test_scanner_catches_a_new_write_tool_call() -> None:
    scratch = 'await client.call_tool("org_set_state", {"id": item_id, "state": "DONE"})'
    assert tool_names_in(scratch) == {"org_set_state"}
    assert tool_names_in(scratch) - READ_TOOLS - WRITE_TOOLS


def test_scanner_catches_a_writer_import() -> None:
    assert writer_imports_in("from org_vitrine.backend.writer import BackendWriter")
    assert writer_imports_in("from org_vitrine.backend import writer")
    assert writer_imports_in("import org_vitrine.backend.writer")
    assert not writer_imports_in("from org_vitrine.backend.reader import BackendReader")


def test_the_writer_refuses_a_commit_without_paths() -> None:
    import asyncio

    from org_vitrine.backend.writer import BackendWriter

    class Nobody:
        async def call_tool(self, name: str, arguments: dict[str, object]) -> object:
            raise AssertionError("must not be called")

        async def list_tools(self) -> list[dict[str, object]]:
            return []

    writer = BackendWriter(Nobody())  # type: ignore[arg-type]
    try:
        asyncio.run(writer.git_commit("msg", []))
    except ValueError:
        return
    raise AssertionError("a commit without paths must be refused")
