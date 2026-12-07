"""Roles and the single permission check (design.md decision 4, docs/roadmap.md).

Every access decision in the service goes through ``can``. Today it reads a fixed table of
three roles; a later change can replace the table with a permission list without touching a
caller.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from org_vitrine.projection.model import PublicItem


class Role(StrEnum):
    OWNER = "owner"
    COMMENTER = "commenter"
    VIEWER = "viewer"


class Action(StrEnum):
    VIEW = "view"
    VIEW_COMMENTS = "view_comments"
    COMMENT = "comment"
    VIEW_STATUS = "view_status"
    MANAGE_ROLES = "manage_roles"
    SYNC_NOW = "sync_now"
    RESOLVE_ATTENTION = "resolve_attention"


@dataclass(frozen=True)
class User:
    email: str
    display_name: str
    role: Role


_VIEWER = frozenset({Action.VIEW, Action.VIEW_COMMENTS})
_COMMENTER = _VIEWER | {Action.COMMENT}
_PERMISSIONS: dict[Role, frozenset[Action]] = {
    Role.VIEWER: _VIEWER,
    Role.COMMENTER: _COMMENTER,
    Role.OWNER: frozenset(Action),
}


def can(
    user: User | None,
    action: Action,
    item: PublicItem | None = None,
    *,
    any_item: bool = False,
) -> bool:
    """Whether ``user`` may take ``action`` (on ``item``, when the action is about one).

    No user means no access. Commenting needs a live item: archived items are read-only, and an
    action about an item that is not named is refused rather than assumed. A route that has not
    yet looked an item up asks the role-level question with ``any_item=True``; the handler asks
    again with the item.
    """
    if user is None or action not in _PERMISSIONS.get(user.role, frozenset()):
        return False
    if action is Action.COMMENT and not any_item:
        return item is not None and not item.archived
    return True
