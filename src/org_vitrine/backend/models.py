"""Typed views of the backend's tool results.

These parsers name the fields the service reads. They are the *assumed* shapes from design.md
(assumptions 3, 4, 5 and 7); the spike (task group 2) confirms or corrects them, and this is the
one place to change. Fields the service must never use (``line``, ``cookie``, ``child_count``)
are not parsed at all, so they cannot be forwarded by mistake.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from org_vitrine.backend import errors as e


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) and value != "" else None


def _timestamp(value: Any) -> str | None:
    """A date or date-time as text. Accepts a string or a ``{"date": ..., "time": ...}`` object."""
    if isinstance(value, str):
        return value or None
    if isinstance(value, Mapping):
        date = _str(value.get("date"))
        time = _str(value.get("time"))
        if date:
            return f"{date} {time}" if time else date
    return None


def _str_tuple(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return tuple(t for t in value.strip(":").split(":") if t)
    if isinstance(value, list | tuple):
        return tuple(v for v in value if isinstance(v, str))
    return ()


def _path(value: Any) -> tuple[str, ...]:
    """Ancestor titles of an item (assumed to exclude the item itself)."""
    if isinstance(value, str):
        return tuple(p for p in value.split("/") if p) if value else ()
    if isinstance(value, list | tuple):
        return tuple(v for v in value if isinstance(v, str))
    return ()


def _props(value: Any) -> dict[str, str]:
    if not isinstance(value, Mapping):
        return {}
    return {str(k).upper(): str(v) for k, v in value.items() if isinstance(v, str | int | float)}


@dataclass(frozen=True)
class RawItem:
    """One org item as the backend lists it. Never leaves the projection boundary."""

    id: str
    rev: str
    level: int
    title: str
    state: str | None
    tags: tuple[str, ...]
    inherited_tags: tuple[str, ...]
    ancestors: tuple[str, ...]
    scheduled: str | None
    deadline: str | None
    closed: str | None
    effort: str | None
    properties: dict[str, str] = field(default_factory=dict)
    created: str | None = None


@dataclass(frozen=True)
class LogbookNote:
    text: str
    timestamp: str | None


@dataclass(frozen=True)
class ItemDetail:
    item: RawItem
    notes: tuple[LogbookNote, ...]


@dataclass(frozen=True)
class ListResult:
    items: tuple[RawItem, ...]
    total: int | None
    today: str | None
    settings: dict[str, Any]


@dataclass(frozen=True)
class NoteResult:
    file: str | None
    rev: str | None


def parse_item(data: Any) -> RawItem:
    if not isinstance(data, Mapping):
        raise e.ProtocolError("bad_item")
    item_id = _str(data.get("id"))
    title = data.get("title", data.get("heading"))
    if item_id is None or not isinstance(title, str):
        raise e.ProtocolError("bad_item")
    level = data.get("level")
    props = _props(data.get("properties"))
    return RawItem(
        id=item_id,
        rev=_str(data.get("rev")) or "",
        level=level if isinstance(level, int) else 1,
        title=title,
        state=_str(data.get("state", data.get("keyword", data.get("todo")))),
        tags=_str_tuple(data.get("tags")),
        inherited_tags=_str_tuple(data.get("inherited_tags")),
        ancestors=_path(data.get("path")),
        scheduled=_timestamp(data.get("scheduled")),
        deadline=_timestamp(data.get("deadline")),
        closed=_timestamp(data.get("closed")),
        effort=_str(data.get("effort")),
        properties=props,
        created=_str(data.get("created")) or props.get("CREATED"),
    )


def parse_list_result(data: Any) -> ListResult:
    if not isinstance(data, Mapping) or not isinstance(data.get("items"), list):
        raise e.ProtocolError("bad_list")
    settings = data.get("settings")
    total = data.get("total")
    return ListResult(
        items=tuple(parse_item(i) for i in data["items"]),
        total=total if isinstance(total, int) else None,
        today=_str(data.get("today")),
        settings=dict(settings) if isinstance(settings, Mapping) else {},
    )


def parse_item_detail(data: Any) -> ItemDetail:
    if not isinstance(data, Mapping):
        raise e.ProtocolError("bad_item_detail")
    raw_item = data.get("item", data)
    item = parse_item(raw_item)
    notes: list[LogbookNote] = []
    logbook = data.get(
        "logbook", raw_item.get("logbook") if isinstance(raw_item, Mapping) else None
    )
    for entry in logbook if isinstance(logbook, list) else []:
        if isinstance(entry, Mapping) and entry.get("kind", entry.get("type")) == "note":
            text = entry.get("text", entry.get("note"))
            if isinstance(text, str):
                notes.append(LogbookNote(text, _str(entry.get("timestamp", entry.get("time")))))
    return ItemDetail(item=item, notes=tuple(notes))


def parse_note_result(data: Any) -> NoteResult:
    if not isinstance(data, Mapping):
        raise e.ProtocolError("bad_note_result")
    return NoteResult(file=_str(data.get("file")), rev=_str(data.get("rev")))
