"""Roles and the one `can` function (tasks 6.3, advisor-access spec)."""

import pytest

from org_vitrine.auth.permissions import Action, Role, User, can
from org_vitrine.projection.model import PublicItem


def user(role: Role) -> User:
    return User(email=f"{role.value}@example.org", display_name=role.value.title(), role=role)


def item(*, archived: bool = False) -> PublicItem:
    return PublicItem(
        key="k" * 16, title="t", state="TODO", is_open=True, is_closed=False, tags=(),
        scheduled=None, deadline=None, closed=None, effort=None, parent_key=None,
        archived=archived,
    )  # fmt: skip


MATRIX = {
    Role.VIEWER: {Action.VIEW, Action.VIEW_COMMENTS},
    Role.COMMENTER: {Action.VIEW, Action.VIEW_COMMENTS, Action.COMMENT},
    Role.OWNER: set(Action),
}


@pytest.mark.parametrize("role", list(Role))
@pytest.mark.parametrize("action", list(Action))
def test_each_role_has_exactly_its_permissions(role: Role, action: Action) -> None:
    target = item() if action is Action.COMMENT else None
    assert can(user(role), action, target) is (action in MATRIX[role])


@pytest.mark.parametrize("action", list(Action))
def test_a_person_with_no_role_may_do_nothing(action: Action) -> None:
    assert can(None, action, item()) is False


def test_the_owner_has_every_action_the_commenter_has_and_more() -> None:
    assert MATRIX[Role.COMMENTER] < MATRIX[Role.OWNER]
    assert {Action.VIEW_STATUS, Action.MANAGE_ROLES, Action.SYNC_NOW} <= MATRIX[Role.OWNER]
    assert not {Action.VIEW_STATUS, Action.MANAGE_ROLES, Action.SYNC_NOW} & MATRIX[Role.COMMENTER]


def test_nobody_comments_on_an_archived_item() -> None:
    for role in Role:
        assert can(user(role), Action.COMMENT, item(archived=True)) is False


def test_commenting_needs_a_target_item() -> None:
    assert can(user(Role.COMMENTER), Action.COMMENT, None) is False


def test_exactly_three_roles_exist() -> None:
    assert {r.value for r in Role} == {"owner", "commenter", "viewer"}


def test_the_role_level_question_can_be_asked_before_an_item_is_known() -> None:
    assert can(user(Role.COMMENTER), Action.COMMENT, any_item=True)
    assert can(user(Role.OWNER), Action.COMMENT, any_item=True)
    assert not can(user(Role.VIEWER), Action.COMMENT, any_item=True)
    assert not can(None, Action.COMMENT, any_item=True)
