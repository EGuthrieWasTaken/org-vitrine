"""The allow-listed shape of what a page may show (design.md decision 5).

``PublicItem`` is the complete list of fields a template can use. A field the backend invents
tomorrow is not here, so it cannot reach a page until someone adds it on purpose (and the test
that pins this list is changed in the same commit).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PublicComment:
    """An advisor comment as shown on a page. Text is plain, escaped by the template."""

    comment_id: str
    author: str
    role: str
    timestamp: str | None
    lines: tuple[str, ...]
    pending: bool = False


@dataclass(frozen=True)
class PublicItem:
    key: str
    title: str
    state: str | None
    is_open: bool
    is_closed: bool
    tags: tuple[str, ...]
    scheduled: str | None
    deadline: str | None
    closed: str | None
    effort: str | None
    parent_key: str | None
    archived: bool
    comments: tuple[PublicComment, ...] = ()
    # Reserved namespace for file attachments (docs/roadmap.md). Renders nothing today.
    attachments: tuple[()] = ()


@dataclass(frozen=True)
class ProjectedItem:
    """A ``PublicItem`` plus the internal facts the service needs but no page may show.

    ``backend_id`` and ``created`` are used to find the item again when a comment is written.
    ``match_key`` and ``olpath_key`` are one-way hashes used only to attach archived items to
    their project. None of these reaches a template.
    """

    item: PublicItem
    backend_id: str
    rev: str
    created: str | None
    match_key: str | None
    olpath_key: str | None
