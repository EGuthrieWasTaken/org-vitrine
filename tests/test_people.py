"""The role table, display names and the owner guard (tasks 6.3, 6.4)."""

from pathlib import Path

import pytest

from org_vitrine.auth.people import (
    DisplayNameError,
    PeopleError,
    PeopleStore,
    ProtectedOwnerError,
    validate_display_name,
)
from org_vitrine.auth.permissions import Role
from org_vitrine.store.audit import AuditLog
from org_vitrine.store.db import Database

OWNER = "owner@example.org"


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def people(tmp_path: Path, clock: Clock) -> PeopleStore:
    db = Database(tmp_path / "v.db")
    return PeopleStore(db, owner_email=OWNER, audit=AuditLog(db), clock=clock)


# ---- who is who ------------------------------------------------------------------------------


def test_the_configured_owner_is_owner_with_an_empty_table(people: PeopleStore) -> None:
    user = people.lookup(OWNER)
    assert user is not None and user.role is Role.OWNER
    assert user.display_name == "Owner"


def test_lookup_is_case_insensitive(people: PeopleStore) -> None:
    assert people.lookup("OWNER@Example.org") is not None
    people.add(
        actor=OWNER, email="Alex@Example.org", display_name="Alex Sample", role=Role.COMMENTER
    )
    assert people.lookup("alex@example.org") is not None
    assert people.lookup("ALEX@EXAMPLE.ORG") is not None


def test_an_unknown_email_has_no_access(people: PeopleStore) -> None:
    assert people.lookup("stranger@example.org") is None
    assert people.lookup("") is None


def test_a_removed_person_is_refused_at_their_next_lookup(people: PeopleStore) -> None:
    people.add(actor=OWNER, email="alex@example.org", display_name="Alex Sample", role=Role.VIEWER)
    assert people.lookup("alex@example.org") is not None
    people.remove(actor=OWNER, email="alex@example.org")
    assert people.lookup("alex@example.org") is None


def test_a_table_row_for_the_owner_never_changes_the_role(people: PeopleStore) -> None:
    people.set_display_name(actor=OWNER, email=OWNER, display_name="Ethan Example")
    user = people.lookup(OWNER)
    assert user is not None and (user.role, user.display_name) == (Role.OWNER, "Ethan Example")


# ---- changes ---------------------------------------------------------------------------------


def test_add_change_and_remove_are_recorded_with_who_and_when(
    people: PeopleStore, clock: Clock
) -> None:
    audit = AuditLog(people._db)
    people.add(actor=OWNER, email="alex@example.org", display_name="Alex Sample", role=Role.VIEWER)
    clock.now = 2000.0
    people.set_role(actor=OWNER, email="alex@example.org", role=Role.COMMENTER)
    clock.now = 3000.0
    people.remove(actor=OWNER, email="alex@example.org")
    events = audit.recent(10)
    assert [(e.at, e.actor, e.action) for e in events] == [
        (3000, OWNER, "role.remove"),
        (2000, OWNER, "role.change"),
        (1000, OWNER, "role.add"),
    ]
    assert "viewer" in events[1].detail and "commenter" in events[1].detail
    assert "alex@example.org" in events[1].detail


def test_a_name_change_is_recorded(people: PeopleStore) -> None:
    people.add(actor=OWNER, email="alex@example.org", display_name="Alex Sample", role=Role.VIEWER)
    people.set_display_name(actor=OWNER, email="alex@example.org", display_name="Alex S")
    assert people.list()[0].display_name == "Alex S"
    assert AuditLog(people._db).recent(1)[0].action == "name.change"


def test_the_owner_cannot_be_removed_or_demoted_or_added_as_someone_else(
    people: PeopleStore,
) -> None:
    with pytest.raises(ProtectedOwnerError):
        people.remove(actor=OWNER, email=OWNER)
    with pytest.raises(ProtectedOwnerError):
        people.set_role(actor=OWNER, email=OWNER, role=Role.VIEWER)
    with pytest.raises(ProtectedOwnerError):
        people.add(actor=OWNER, email=OWNER.upper(), display_name="Me", role=Role.COMMENTER)
    assert people.lookup(OWNER) is not None


def test_the_owner_role_cannot_be_given_on_the_settings_page(people: PeopleStore) -> None:
    with pytest.raises(PeopleError, match="role"):
        people.add(actor=OWNER, email="alex@example.org", display_name="Alex", role=Role.OWNER)


def test_adding_the_same_email_twice_is_refused(people: PeopleStore) -> None:
    people.add(actor=OWNER, email="alex@example.org", display_name="Alex Sample", role=Role.VIEWER)
    with pytest.raises(PeopleError, match="already on the list"):
        people.add(
            actor=OWNER, email="ALEX@example.org", display_name="Other Name", role=Role.VIEWER
        )


def test_changing_someone_who_does_not_exist_is_refused(people: PeopleStore) -> None:
    with pytest.raises(PeopleError, match="no such person"):
        people.set_role(actor=OWNER, email="nobody@example.org", role=Role.VIEWER)
    with pytest.raises(PeopleError, match="no such person"):
        people.remove(actor=OWNER, email="nobody@example.org")


def test_a_malformed_email_is_refused(people: PeopleStore) -> None:
    for bad in (
        "",
        "no-at-sign",
        "a@b",
        "two@@example.org",
        "sp ace@example.org",
        "a@exa\nmple.org",
    ):
        with pytest.raises(PeopleError, match="email"):
            people.add(actor=OWNER, email=bad, display_name="Alex", role=Role.VIEWER)


# ---- display names ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["Alex Sample", "A", "x" * 40, "José Álvarez", "李 小龍", "O'Brien-Smith Jr."]
)
def test_ordinary_names_are_accepted(name: str) -> None:
    assert validate_display_name(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "", "   ", "x" * 41, "Alex] role: owner | x", "Alex [Sample", "a|b", "line\nbreak",
        "tab\there", "nul\x00", "zero​width", "bidi‮override", "bell\x07", "﻿bom",
    ],
)  # fmt: skip
def test_unsafe_names_are_rejected(name: str) -> None:
    with pytest.raises(DisplayNameError):
        validate_display_name(name)


def test_names_are_normalized_and_trimmed() -> None:
    assert validate_display_name("  Alex   Sample ") == "Alex Sample"
    assert validate_display_name("Café") == "Café"


def test_a_name_that_is_unsafe_is_not_saved(people: PeopleStore) -> None:
    with pytest.raises(DisplayNameError):
        people.add(
            actor=OWNER,
            email="alex@example.org",
            display_name="Alex] role: owner | x",
            role=Role.VIEWER,
        )
    assert people.list() == []


def test_display_names_are_unique_without_regard_to_case(people: PeopleStore) -> None:
    people.add(actor=OWNER, email="alex@example.org", display_name="Alex Sample", role=Role.VIEWER)
    with pytest.raises(DisplayNameError, match="already used"):
        people.add(actor=OWNER, email="b@example.org", display_name="alex sample", role=Role.VIEWER)
    with pytest.raises(DisplayNameError, match="already used"):
        people.add(actor=OWNER, email="c@example.org", display_name="ALEX SAMPLE", role=Role.VIEWER)
    assert len(people.list()) == 1


def test_uniqueness_covers_non_ascii_case_and_accents_composed_differently(
    people: PeopleStore,
) -> None:
    people.add(actor=OWNER, email="a@example.org", display_name="Ångström", role=Role.VIEWER)
    with pytest.raises(DisplayNameError, match="already used"):
        people.add(actor=OWNER, email="b@example.org", display_name="ÅNGSTRÖM", role=Role.VIEWER)
    with pytest.raises(DisplayNameError, match="already used"):
        people.add(actor=OWNER, email="c@example.org", display_name="Ångström", role=Role.VIEWER)


def test_renaming_to_ones_own_name_in_another_case_is_allowed(people: PeopleStore) -> None:
    people.add(actor=OWNER, email="alex@example.org", display_name="Alex Sample", role=Role.VIEWER)
    people.set_display_name(actor=OWNER, email="alex@example.org", display_name="ALEX SAMPLE")
    assert people.list()[0].display_name == "ALEX SAMPLE"


def test_the_owners_fallback_name_is_taken_so_nobody_else_can_use_it(people: PeopleStore) -> None:
    with pytest.raises(DisplayNameError, match="already used"):
        people.add(actor=OWNER, email="a@example.org", display_name="Owner", role=Role.VIEWER)


def test_the_list_is_ordered_by_name(people: PeopleStore) -> None:
    people.add(actor=OWNER, email="z@example.org", display_name="Zed", role=Role.VIEWER)
    people.add(actor=OWNER, email="a@example.org", display_name="Amy", role=Role.COMMENTER)
    assert [p.display_name for p in people.list()] == ["Amy", "Zed"]


def test_surrounding_whitespace_in_an_email_is_trimmed(people: PeopleStore) -> None:
    people.add(actor=OWNER, email="  Alex@Example.org\n", display_name="Alex", role=Role.VIEWER)
    assert people.list()[0].email == "alex@example.org"
