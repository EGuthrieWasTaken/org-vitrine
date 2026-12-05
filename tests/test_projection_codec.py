"""Turning projected items into JSON and back, for the snapshot and the revision cache."""

import dataclasses
import json

from org_vitrine.projection import codec
from org_vitrine.projection.model import ProjectedItem, PublicComment, PublicItem


def sample_item(**overrides: object) -> PublicItem:
    base = PublicItem(
        key="k" * 16,
        title="Draft the survey",
        state="TODO",
        is_open=True,
        is_closed=False,
        tags=("research",),
        scheduled="2026-03-10",
        deadline="2026-03-14",
        closed=None,
        effort="4:00",
        parent_key="p" * 16,
        archived=False,
        comments=(
            PublicComment("c-0a1b2c3d", "Pat Example", "commenter", "2026-03-04 Wed 09:00",
                          ("Please share the draft.", "Thanks."), False),
        ),
    )  # fmt: skip
    return dataclasses.replace(base, **overrides)  # type: ignore[arg-type]


def test_an_item_survives_a_round_trip() -> None:
    item = sample_item()
    assert codec.item_from_json(codec.item_to_json(item)) == item


def test_a_bare_item_survives_a_round_trip() -> None:
    item = sample_item(
        state=None,
        is_open=False,
        tags=(),
        scheduled=None,
        deadline=None,
        effort=None,
        parent_key=None,
        comments=(),
    )
    assert codec.item_from_json(codec.item_to_json(item)) == item


def test_every_public_field_is_stored_so_a_new_field_cannot_be_forgotten() -> None:
    stored = set(json.loads(codec.item_to_json(sample_item())))
    declared = {f.name for f in dataclasses.fields(PublicItem)}
    # Attachments are a reserved, always-empty namespace and are not stored.
    assert stored == declared - {"attachments"}


def test_a_projected_item_survives_a_round_trip() -> None:
    projected = ProjectedItem(
        item=sample_item(archived=True),
        backend_id="o_0123456789",
        rev="abc",
        created="[2026-01-05 Mon]",
        match_key="m" * 16,
        olpath_key="o" * 16,
    )
    assert codec.projected_from_json(codec.projected_to_json(projected)) == projected


def test_comments_survive_a_round_trip() -> None:
    comments = sample_item().comments
    assert codec.comments_from_json(codec.comments_to_json(comments)) == comments


def test_garbage_is_refused_rather_than_guessed() -> None:
    import pytest

    with pytest.raises(codec.CodecError):
        codec.item_from_json("{not json")
    with pytest.raises(codec.CodecError):
        codec.item_from_json(json.dumps({"key": "x"}))
