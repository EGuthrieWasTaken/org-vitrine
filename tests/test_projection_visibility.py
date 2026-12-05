"""Visibility predicate and the PublicItem allow-list (task 4.1)."""

import dataclasses
import json
import re

import pytest

from org_vitrine.backend.models import parse_item
from org_vitrine.projection.keys import Keyer
from org_vitrine.projection.model import PublicItem
from org_vitrine.projection.projector import project_archived, project_live
from org_vitrine.projection.visibility import VisibilityConfig
from tests.support.raws import CLOSED, KNOWN, raw

SECRET = "x" * 40


def cfg(**kw: object) -> VisibilityConfig:
    base: dict[str, object] = {
        "shared_tag": "advisor",
        "hide_tag": "noadvisor",
        "visible_tags": (),
        "closed_states": CLOSED,
        "known_states": KNOWN,
    }
    base.update(kw)
    return VisibilityConfig(**base)  # type: ignore[arg-type]


def live(items: list, **kw: object):  # type: ignore[no-untyped-def]
    return project_live(items, file="inbox.org", keyer=Keyer(SECRET), cfg=cfg(**kw))


def archived(items: list, **kw: object):  # type: ignore[no-untyped-def]
    return project_archived(
        items, file="archive/inbox.org_archive", keyer=Keyer(SECRET), cfg=cfg(**kw)
    )


def titles(projected: list) -> list[str]:  # type: ignore[type-arg]
    return [p.item.title for p in projected]


def test_the_public_item_allow_list_is_exactly_this() -> None:
    assert {f.name for f in dataclasses.fields(PublicItem)} == {
        "key", "title", "state", "is_open", "is_closed", "tags", "scheduled", "deadline",
        "closed", "effort", "parent_key", "archived", "comments", "attachments",
    }  # fmt: skip


def test_a_tagged_heading_exposes_its_untagged_children() -> None:
    items = [
        raw("Project", tags=("advisor",)),
        raw("Child", level=2, ancestors=("Project",), inherited=("advisor",)),
    ]
    assert titles(live(items)) == ["Project", "Child"]


def test_an_untagged_item_is_invisible() -> None:
    assert live([raw("Secret CANARY", tags=("other",))]) == []


def test_a_visible_item_under_an_untagged_parent_is_top_level_and_the_parent_is_dropped() -> None:
    items = [
        raw("Private Parent CANARY", state=None),
        raw("Shared child", level=2, ancestors=("Private Parent CANARY",), tags=("advisor",)),
    ]
    projected = live(items[1:])
    assert titles(projected) == ["Shared child"]
    assert projected[0].item.parent_key is None
    assert "CANARY" not in repr(projected)


def test_a_hide_tag_hides_a_subtree_under_a_visible_parent() -> None:
    items = [
        raw("Project", tags=("advisor",)),
        raw(
            "Hidden",
            level=2,
            ancestors=("Project",),
            tags=("noadvisor",),
            inherited=("advisor",),
        ),
        raw(
            "Hidden grandchild",
            level=3,
            ancestors=("Project", "Hidden"),
            inherited=("advisor", "noadvisor"),
        ),
        raw("Shown", level=2, ancestors=("Project",), inherited=("advisor",)),
    ]
    assert titles(live(items)) == ["Project", "Shown"]


def test_with_the_hide_tag_turned_off_the_hide_tag_has_no_effect() -> None:
    items = [raw("Hidden", tags=("advisor", "noadvisor"))]
    assert titles(live(items, hide_tag=None)) == ["Hidden"]


def test_a_renamed_share_tag_replaces_the_default() -> None:
    items = [raw("New", tags=("shared",)), raw("Old", tags=("advisor",))]
    assert titles(live(items, shared_tag="shared")) == ["New"]


def test_only_allow_listed_tags_are_shown_and_never_the_shared_or_hide_tags() -> None:
    items = [raw("A", tags=("advisor", "research", "partner"))]
    shown = live(items, visible_tags=("research", "advisor", "noadvisor"))[0].item.tags
    assert shown == ("research",)
    assert live(items)[0].item.tags == ()


def test_a_field_the_backend_adds_does_not_reach_the_public_item() -> None:
    parsed = parse_item(
        {
            "id": "o_0123456789",
            "rev": "r",
            "title": "Task",
            "tags": ["advisor"],
            "brand_new_field": "CANARY-NEW",
            "line": 7,
            "cookie": "[1/2]",
            "child_count": 2,
            "properties": {"CUSTOM": "CANARY-PROP"},
            "path": ["Private Ancestor CANARY"],
        }
    )
    public = live([parsed])[0].item
    dumped = json.dumps(dataclasses.asdict(public))
    for secret in ("CANARY", "[1/2]"):
        assert secret not in dumped
        assert secret not in repr(public)
    assert not hasattr(public, "brand_new_field")
    assert not hasattr(public, "path")
    assert not hasattr(public, "line")


def test_public_keys_are_opaque_stable_and_secret_dependent() -> None:
    item = raw("Task", id="o_abcdef0123", tags=("advisor",))
    a = project_live([item], file="inbox.org", keyer=Keyer("a" * 40), cfg=cfg())[0].item.key
    a2 = project_live([item], file="inbox.org", keyer=Keyer("a" * 40), cfg=cfg())[0].item.key
    b = project_live([item], file="inbox.org", keyer=Keyer("b" * 40), cfg=cfg())[0].item.key
    assert a == a2
    assert a != b
    assert re.fullmatch(r"[0-9a-f]{16}", a)
    assert "o_abcdef0123" not in a


def test_public_keys_differ_between_files_for_the_same_backend_id() -> None:
    keyer = Keyer(SECRET)
    assert keyer.item_key("inbox.org", "o_abcdef0123") != keyer.item_key(
        "other.org", "o_abcdef0123"
    )


def test_the_internal_record_keeps_the_backend_id_but_the_public_item_does_not() -> None:
    item = raw("Task", id="o_abcdef0123", tags=("advisor",), created="[2026-01-05 Mon]")
    projected = live([item])[0]
    assert projected.backend_id == "o_abcdef0123"
    assert projected.created == "[2026-01-05 Mon]"
    assert "o_abcdef0123" not in repr(projected.item)


def test_attachments_are_reserved_and_empty() -> None:
    assert live([raw("Task", tags=("advisor",))])[0].item.attachments == ()


def test_state_and_open_flags() -> None:
    items = [
        raw("Open", tags=("advisor",), state="TODO"),
        raw("Closed", tags=("advisor",), state="CANCELLED"),
        raw("Heading", tags=("advisor",), state=None),
        raw("Odd", tags=("advisor",), state="SOMEDAY"),
    ]
    by_title = {p.item.title: p.item for p in live(items)}
    assert (by_title["Open"].is_open, by_title["Open"].is_closed) == (True, False)
    assert (by_title["Closed"].is_open, by_title["Closed"].is_closed) == (False, True)
    assert (by_title["Heading"].is_open, by_title["Heading"].is_closed) == (False, False)
    assert by_title["Odd"].state == "SOMEDAY"
    assert by_title["Odd"].is_open


# --- archived items ---------------------------------------------------------------------------


def test_an_archived_item_is_visible_through_the_tags_recorded_when_it_was_archived() -> None:
    item = raw("Done work", state="DONE", properties={"ARCHIVE_ITAGS": "advisor research"})
    assert titles(archived([item])) == ["Done work"]


def test_an_archived_item_is_visible_through_its_own_tag() -> None:
    assert titles(archived([raw("Own", state="DONE", tags=("advisor",))])) == ["Own"]


def test_an_archived_item_with_no_shared_tag_appears_nowhere() -> None:
    items = [
        raw("Private CANARY", state="DONE", properties={"ARCHIVE_ITAGS": "other"}),
        raw("None", state="DONE", properties={"ARCHIVE_ITAGS": ""}),
        raw("Missing", state="DONE"),
    ]
    assert archived(items) == []


def test_an_archived_item_with_the_hide_tag_is_hidden() -> None:
    item = raw("Hidden", state="DONE", tags=("noadvisor",), properties={"ARCHIVE_ITAGS": "advisor"})
    assert archived([item]) == []


def test_an_archived_item_never_exposes_archive_properties() -> None:
    item = raw(
        "Done",
        state="DONE",
        properties={
            "ARCHIVE_ITAGS": "advisor",
            "ARCHIVE_OLPATH": "Private Parent CANARY",
            "ARCHIVE_FILE": "/example/inbox.org",
        },
    )
    projected = archived([item])[0]
    assert projected.item.archived is True
    assert "CANARY" not in repr(projected.item)
    assert "/example" not in repr(projected.item)
    assert projected.olpath_key is not None
    assert "CANARY" not in projected.olpath_key


@pytest.mark.parametrize("value", ["advisor research", ":advisor:research:", "advisor,research"])
def test_recorded_inherited_tags_parse_in_the_common_separators(value: str) -> None:
    item = raw("Done", state="DONE", properties={"ARCHIVE_ITAGS": value})
    assert titles(archived([item])) == ["Done"]
