"""Tree, progress and overdue, computed from visible items only (progress-view spec).

The tree is built from ``ProjectedItem`` records that already passed the visibility predicate.
Hidden items are not here, so no count, progress figure or ordering can reveal them. The
backend's ``cookie`` and ``child_count`` are never used because they include hidden items.

Progress counts the visible descendants that carry a TODO keyword: a closed state is complete
and still shows its own keyword (so CANCELLED is labeled Cancelled). Plain headings with no
keyword are structure, not tasks, and are not counted, as with org's own progress cookies. This
is an interpretation of "descendants in a closed state out of all of them" and is listed in
``implementation-notes.md`` for the owner to confirm.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from org_vitrine.projection.model import ProjectedItem, PublicItem

EXPOSURE_THRESHOLD = 5  # "more than a few" (design.md decision 5)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass(frozen=True)
class Progress:
    done: int
    total: int


@dataclass(frozen=True)
class Tree:
    items: Mapping[str, PublicItem]
    roots: tuple[str, ...]
    children: Mapping[str, tuple[str, ...]]
    archived_children: Mapping[str, tuple[str, ...]]
    flat_archived: tuple[str, ...]
    progress: Mapping[str, Progress]
    overdue: tuple[str, ...]
    today: str | None


def _date_part(stamp: str | None) -> str | None:
    if not stamp:
        return None
    match = _DATE.match(stamp)
    return match.group(0) if match else None


def _overdue_date(item: PublicItem, today: str | None) -> str | None:
    """The earliest scheduled or deadline date before ``today``, if the item is open."""
    if today is None or not item.is_open:
        return None
    dates = [d for d in (_date_part(item.scheduled), _date_part(item.deadline)) if d]
    late = [d for d in dates if d < today]
    return min(late) if late else None


def build_tree(
    live: Sequence[ProjectedItem], archived: Sequence[ProjectedItem], *, today: str | None
) -> Tree:
    items: dict[str, PublicItem] = {p.item.key: p.item for p in (*live, *archived)}
    children: dict[str, list[str]] = defaultdict(list)
    roots: list[str] = []
    for p in live:
        if p.item.parent_key is None:
            roots.append(p.item.key)
        else:
            children[p.item.parent_key].append(p.item.key)

    by_match: dict[str, list[str]] = defaultdict(list)
    for p in live:
        if p.match_key:
            by_match[p.match_key].append(p.item.key)
    archived_children: dict[str, list[str]] = defaultdict(list)
    flat: list[str] = []
    for p in archived:
        targets = by_match.get(p.olpath_key, []) if p.olpath_key else []
        if len(targets) == 1:
            archived_children[targets[0]].append(p.item.key)
        else:  # no visible parent, a renamed parent, or two headings that match: do not guess
            flat.append(p.item.key)

    progress: dict[str, Progress] = {}

    def counted(key: str) -> tuple[int, int]:
        """(closed, total) over the keyword-bearing descendants of ``key``."""
        done = total = 0
        for child in (*children.get(key, ()), *archived_children.get(key, ())):
            item = items[child]
            if item.state is not None:
                total += 1
                done += 1 if item.is_closed else 0
            d, t = counted(child)
            done, total = done + d, total + t
        return done, total

    for p in live:
        d, t = counted(p.item.key)
        if t:
            progress[p.item.key] = Progress(d, t)

    late: list[tuple[str, int, str]] = []
    for position, p in enumerate(live):
        when = _overdue_date(p.item, today)
        if when:
            late.append((when, position, p.item.key))
    overdue = tuple(key for _, _, key in sorted(late))

    return Tree(
        items=items,
        roots=tuple(roots),
        children={k: tuple(v) for k, v in children.items()},
        archived_children={k: tuple(v) for k, v in archived_children.items()},
        flat_archived=tuple(flat),
        progress=progress,
        overdue=overdue,
        today=today,
    )


def exposure_warning(*, visible: int, total: int | None) -> bool:
    """True when every item the backend lists is visible, above a small threshold.

    That usually means a file-wide tag was set by mistake (design.md decision 5).
    """
    return total is not None and visible == total and visible > EXPOSURE_THRESHOLD
