"""The adapter: backend items in, ``ProjectedItem`` out. Items that are not visible are dropped.

This is the only place that reads a backend item's ancestor titles, ``ARCHIVE_*`` properties and
tags. Titles of hidden ancestors are used here to find a visible item's parent and to compute
one-way keys, then discarded: nothing in the output holds them.
"""

from __future__ import annotations

from collections.abc import Sequence

from org_vitrine.backend.models import RawItem
from org_vitrine.projection.keys import Keyer
from org_vitrine.projection.model import ProjectedItem, PublicItem
from org_vitrine.projection.visibility import (
    VisibilityConfig,
    archived_inherited_tags,
    is_visible,
    shown_tags,
)


def _flags(state: str | None, cfg: VisibilityConfig) -> tuple[bool, bool]:
    """(is_open, is_closed). A heading with no keyword is neither; an unknown keyword is open."""
    if state is None:
        return False, False
    if state in cfg.closed_states:
        return False, True
    return True, False


def _public(
    raw: RawItem, key: str, parent_key: str | None, archived: bool, cfg: VisibilityConfig
) -> PublicItem:
    is_open, is_closed = _flags(raw.state, cfg)
    return PublicItem(
        key=key,
        title=raw.title,
        state=raw.state,
        is_open=is_open,
        is_closed=is_closed,
        tags=shown_tags(raw.tags, cfg),
        scheduled=raw.scheduled,
        deadline=raw.deadline,
        closed=raw.closed,
        effort=raw.effort,
        parent_key=parent_key,
        archived=archived,
    )


def project_live(
    raws: Sequence[RawItem], *, file: str, keyer: Keyer, cfg: VisibilityConfig
) -> list[ProjectedItem]:
    """Project the live items of one file, in file order, keeping only visible ones."""
    visible = [r for r in raws if is_visible(r.tags, r.inherited_tags, cfg)]
    keys = [keyer.item_key(file, r.id) for r in visible]
    out: list[ProjectedItem] = []
    for index, raw in enumerate(visible):
        parent_key: str | None = None
        for back in range(index - 1, -1, -1):
            candidate = visible[back]
            if (
                candidate.level < raw.level
                and (*candidate.ancestors, candidate.title) == raw.ancestors
            ):
                parent_key = keys[back]
                break
        outline = "/".join((*raw.ancestors, raw.title))
        out.append(
            ProjectedItem(
                item=_public(raw, keys[index], parent_key, False, cfg),
                backend_id=raw.id,
                rev=raw.rev,
                created=raw.created,
                match_key=keyer.match_key(outline),
                olpath_key=None,
            )
        )
    return out


def project_archived(
    raws: Sequence[RawItem], *, file: str, keyer: Keyer, cfg: VisibilityConfig
) -> list[ProjectedItem]:
    """Project archived items. ``raws`` must carry their ``ARCHIVE_*`` properties."""
    out: list[ProjectedItem] = []
    for raw in raws:
        recorded = archived_inherited_tags(raw.properties)
        if not is_visible(raw.tags, (*raw.inherited_tags, *recorded), cfg):
            continue
        olpath = raw.properties.get("ARCHIVE_OLPATH")
        out.append(
            ProjectedItem(
                item=_public(raw, keyer.item_key(file, raw.id), None, True, cfg),
                backend_id=raw.id,
                rev=raw.rev,
                created=raw.created,
                match_key=None,
                olpath_key=keyer.match_key(olpath) if olpath else None,
            )
        )
    return out
