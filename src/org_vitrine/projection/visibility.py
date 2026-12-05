"""Who may see an item (design.md decision 5).

An item is visible to non-owners when the shared tag is among its own or inherited tags and the
hide tag (when one is configured) is not. For archived items the inherited tags are the ones
recorded when the item was archived (``ARCHIVE_ITAGS``), because moving an item to the archive
file loses the parent heading it inherited the tag from.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from org_vitrine.settings import Settings

_SPLIT = re.compile(r"[\s:,]+")


@dataclass(frozen=True)
class VisibilityConfig:
    shared_tag: str
    hide_tag: str | None
    visible_tags: tuple[str, ...]
    closed_states: frozenset[str]
    known_states: frozenset[str]

    @classmethod
    def from_settings(cls, settings: Settings) -> VisibilityConfig:
        keywords = settings.backend_expected_keywords
        bar = keywords.index("|") if "|" in keywords else len(keywords)
        open_states = frozenset(k for k in keywords[:bar] if k != "|")
        closed_states = frozenset(keywords[bar + 1 :])
        return cls(
            shared_tag=settings.advisor_tag,
            hide_tag=settings.advisor_hide_tag,
            visible_tags=settings.advisor_visible_tags,
            closed_states=closed_states,
            known_states=open_states | closed_states,
        )


def is_visible(tags: Iterable[str], inherited: Iterable[str], cfg: VisibilityConfig) -> bool:
    """The one predicate. Runs again at write time (design.md decision 5)."""
    every = {*tags, *inherited}
    if cfg.shared_tag not in every:
        return False
    return not (cfg.hide_tag and cfg.hide_tag in every)


def archived_inherited_tags(properties: Mapping[str, str]) -> tuple[str, ...]:
    """Tags recorded when the item was archived (``ARCHIVE_ITAGS``)."""
    raw = properties.get("ARCHIVE_ITAGS", "")
    return tuple(t for t in _SPLIT.split(raw) if t)


def shown_tags(tags: Iterable[str], cfg: VisibilityConfig) -> tuple[str, ...]:
    """Own tags that the owner allowed non-owners to see. Never the shared or hide tag."""
    never = {cfg.shared_tag, cfg.hide_tag}
    return tuple(t for t in tags if t in cfg.visible_tags and t not in never)
