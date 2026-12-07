"""JSON for the snapshot and the revision cache.

Both hold *projected* data only (a ``PublicItem`` and the internal keys), never a raw backend
payload, so nothing here can carry a body, a property or an untagged title into the database.
Reading is strict: a row that does not parse is an error, not a guess.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from org_vitrine.projection.model import ProjectedItem, PublicComment, PublicItem


class CodecError(ValueError):
    """Stored JSON is not a valid projected item."""


def _comment_obj(c: PublicComment) -> dict[str, Any]:
    return {
        "comment_id": c.comment_id,
        "author": c.author,
        "role": c.role,
        "timestamp": c.timestamp,
        "lines": list(c.lines),
        "pending": c.pending,
    }


def _comment_from(obj: Any) -> PublicComment:
    try:
        return PublicComment(
            comment_id=str(obj["comment_id"]),
            author=str(obj["author"]),
            role=str(obj["role"]),
            timestamp=None if obj["timestamp"] is None else str(obj["timestamp"]),
            lines=tuple(str(x) for x in obj["lines"]),
            pending=bool(obj["pending"]),
        )
    except (KeyError, TypeError) as exc:
        raise CodecError("bad comment") from exc


def _item_obj(item: PublicItem) -> dict[str, Any]:
    return {
        "key": item.key,
        "title": item.title,
        "state": item.state,
        "is_open": item.is_open,
        "is_closed": item.is_closed,
        "tags": list(item.tags),
        "scheduled": item.scheduled,
        "deadline": item.deadline,
        "closed": item.closed,
        "effort": item.effort,
        "parent_key": item.parent_key,
        "archived": item.archived,
        "comments": [_comment_obj(c) for c in item.comments],
    }


def _opt(value: Any) -> str | None:
    return None if value is None else str(value)


def _item_from(obj: Any) -> PublicItem:
    try:
        return PublicItem(
            key=str(obj["key"]),
            title=str(obj["title"]),
            state=_opt(obj["state"]),
            is_open=bool(obj["is_open"]),
            is_closed=bool(obj["is_closed"]),
            tags=tuple(str(t) for t in obj["tags"]),
            scheduled=_opt(obj["scheduled"]),
            deadline=_opt(obj["deadline"]),
            closed=_opt(obj["closed"]),
            effort=_opt(obj["effort"]),
            parent_key=_opt(obj["parent_key"]),
            archived=bool(obj["archived"]),
            comments=tuple(_comment_from(c) for c in obj["comments"]),
        )
    except (KeyError, TypeError) as exc:
        raise CodecError("bad item") from exc


def _loads(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise CodecError("not json") from exc


def _dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def item_to_json(item: PublicItem) -> str:
    return _dumps(_item_obj(item))


def item_from_json(text: str) -> PublicItem:
    return _item_from(_loads(text))


def comments_to_json(comments: Sequence[PublicComment]) -> str:
    return _dumps([_comment_obj(c) for c in comments])


def comments_from_json(text: str) -> tuple[PublicComment, ...]:
    obj = _loads(text)
    if not isinstance(obj, list):
        raise CodecError("bad comments")
    return tuple(_comment_from(c) for c in obj)


def projected_to_json(p: ProjectedItem) -> str:
    return _dumps(
        {
            "item": _item_obj(p.item),
            "backend_id": p.backend_id,
            "rev": p.rev,
            "created": p.created,
            "match_key": p.match_key,
            "olpath_key": p.olpath_key,
        }
    )


def projected_from_json(text: str) -> ProjectedItem:
    obj = _loads(text)
    try:
        return ProjectedItem(
            item=_item_from(obj["item"]),
            backend_id=str(obj["backend_id"]),
            rev=str(obj["rev"]),
            created=_opt(obj["created"]),
            match_key=_opt(obj["match_key"]),
            olpath_key=_opt(obj["olpath_key"]),
        )
    except (KeyError, TypeError) as exc:
        raise CodecError("bad projected item") from exc
