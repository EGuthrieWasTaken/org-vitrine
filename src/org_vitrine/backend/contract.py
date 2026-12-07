"""Startup check of the backend's tools and settings (design.md decision 11).

The service refuses to report ready, and shows non-owners no items, when the backend's tools,
tag list, TODO keywords, timezone or served files differ from what it was configured to expect.
That is a visible ``misconfigured`` state, not a silent misparse.
"""

from __future__ import annotations

from dataclasses import dataclass

from org_vitrine.backend.reader import BackendReader

# Every tool the service calls, with the parameters it passes.
REQUIRED_TOOLS: dict[str, frozenset[str]] = {
    "org_list_items": frozenset({"state", "tags", "file"}),
    "org_get_item": frozenset({"id", "file"}),
    "org_add_note": frozenset({"id", "rev", "note", "file"}),
    "git_pull": frozenset({"strategy"}),
    "git_commit": frozenset({"message", "paths"}),
    "git_push": frozenset(),
    "git_status": frozenset(),
    "get_folder_info": frozenset(),
}


@dataclass(frozen=True)
class Expectations:
    """What the deployment says the backend must look like."""

    shared_tag: str
    hide_tag: str | None
    keywords: tuple[str, ...]
    timezone: str
    task_file: str
    archive_files: tuple[str, ...]


@dataclass(frozen=True)
class ContractReport:
    """Result of the check. Codes are fixed strings; they hold no backend text."""

    problems: tuple[str, ...]
    warnings: tuple[str, ...]
    write_boundary: str | None
    today: str | None

    @property
    def ok(self) -> bool:
        return not self.problems


def _norm(path: str) -> str:
    return path.removeprefix("./").strip("/")


def check_tools(tools: list[dict[str, object]]) -> list[str]:
    by_name = {str(t.get("name")): t for t in tools}
    problems: list[str] = []
    for name, wanted in REQUIRED_TOOLS.items():
        tool = by_name.get(name)
        if tool is None:
            problems.append(f"missing_tool:{name}")
            continue
        schema = tool.get("inputSchema")
        props = schema.get("properties") if isinstance(schema, dict) else None
        have = set(props) if isinstance(props, dict) else set()
        problems.extend(f"missing_parameter:{name}.{p}" for p in sorted(wanted - have))
    return problems


def check_settings(settings: dict[str, object], expect: Expectations) -> list[str]:
    problems: list[str] = []
    tags = settings.get("tags")
    if not isinstance(tags, list):
        problems.append("settings_unreadable:tags")
    else:
        if expect.shared_tag not in tags:
            problems.append(f"missing_tag:{expect.shared_tag}")
        if expect.hide_tag and expect.hide_tag not in tags:
            problems.append(f"missing_tag:{expect.hide_tag}")
    keywords = settings.get("todo_keywords")
    if not isinstance(keywords, list):
        problems.append("settings_unreadable:todo_keywords")
    elif tuple(keywords) != expect.keywords:
        problems.append("keywords_mismatch")
    timezone = settings.get("timezone")
    if not isinstance(timezone, str):
        problems.append("settings_unreadable:timezone")
    elif timezone != expect.timezone:
        problems.append("timezone_mismatch")
    files = settings.get("files")
    if not isinstance(files, list):
        problems.append("settings_unreadable:files")
    else:
        served = {_norm(str(f)) for f in files}
        for wanted in (expect.task_file, *expect.archive_files):
            if _norm(wanted) not in served:
                problems.append(f"file_not_served:{wanted}")
    return problems


async def check_backend(reader: BackendReader, expect: Expectations) -> ContractReport:
    """Run the whole check. Transport errors propagate: an unreachable backend is not ready."""
    problems = check_tools(await reader.list_tools())
    listing = await reader.list_items(file=expect.task_file, tags=[expect.shared_tag], state="all")
    problems.extend(check_settings(listing.settings, expect))
    info = await reader.get_folder_info()
    boundary = info.get("write_boundary")
    boundary_text = boundary if isinstance(boundary, str) else None
    warnings = ["write_boundary_software"] if boundary_text == "software" else []
    return ContractReport(tuple(problems), tuple(warnings), boundary_text, listing.today)
