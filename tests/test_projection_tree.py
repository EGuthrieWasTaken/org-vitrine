"""Tree building, progress, overdue and the exposure check (tasks 4.2, 4.3, 4.4)."""

import dataclasses

from org_vitrine.projection.keys import Keyer
from org_vitrine.projection.projector import project_archived, project_live
from org_vitrine.projection.tree import Progress, build_tree, exposure_warning
from org_vitrine.projection.visibility import VisibilityConfig
from tests.support.raws import CLOSED, KNOWN, raw

CFG = VisibilityConfig("advisor", "noadvisor", (), CLOSED, KNOWN)
KEYER = Keyer("s" * 40)
ADV = ("advisor",)


def tree_of(live_raws, archived_raws=(), today="2026-03-15"):  # type: ignore[no-untyped-def]
    live = project_live(live_raws, file="inbox.org", keyer=KEYER, cfg=CFG)
    arch = project_archived(list(archived_raws), file="a.org_archive", keyer=KEYER, cfg=CFG)
    return build_tree(live, arch, today=today), live, arch


def key_of(live, title):  # type: ignore[no-untyped-def]
    return next(p.item.key for p in live if p.item.title == title)


# --- nesting (progress-view: "Nesting under a visible parent only") ---------------------------


def test_an_item_is_nested_under_its_visible_parent_not_its_untagged_grandparent() -> None:
    items = [
        raw("Parent", level=2, ancestors=("Grandparent CANARY",), tags=ADV),
        raw(
            "Child",
            level=3,
            ancestors=("Grandparent CANARY", "Parent"),
            inherited=ADV,
        ),
    ]
    tree, live, _ = tree_of(items)
    assert tree.roots == (key_of(live, "Parent"),)
    assert tree.children[key_of(live, "Parent")] == (key_of(live, "Child"),)
    assert "CANARY" not in repr(tree)


def test_a_visible_item_under_an_untagged_parent_is_top_level() -> None:
    tree, live, _ = tree_of([raw("Shared", level=2, ancestors=("Private",), tags=ADV)])
    assert tree.roots == (key_of(live, "Shared"),)


def test_siblings_with_the_same_title_attach_to_the_right_parent() -> None:
    items = [
        raw("P1", tags=ADV, id="o_p1"),
        raw("Same", level=2, ancestors=("P1",), inherited=ADV, id="o_a"),
        raw("P2", tags=ADV, id="o_p2"),
        raw("Same", level=2, ancestors=("P2",), inherited=ADV, id="o_b"),
        raw("Same", level=2, ancestors=("P2",), inherited=ADV, id="o_c"),
    ]
    tree, live, _ = tree_of(items)
    p1, p2 = key_of(live, "P1"), key_of(live, "P2")
    assert len(tree.children[p1]) == 1
    assert len(tree.children[p2]) == 2
    assert tree.roots == (p1, p2)


def test_the_tree_holds_no_path_strings() -> None:
    items = [raw("Child", level=2, ancestors=("Private Ancestor CANARY",), tags=ADV)]
    tree, _, _ = tree_of(items)
    assert "Private Ancestor" not in repr(dataclasses.asdict(tree))


# --- progress -------------------------------------------------------------------------------


def project_with(children: list[str], extra=()):  # type: ignore[no-untyped-def]
    items = [raw("Project", tags=ADV, state=None)]
    items += [raw(f"c{i}", level=2, ancestors=("Project",), inherited=ADV, state=s, id=f"o_c{i}")
              for i, s in enumerate(children)]  # fmt: skip
    items += list(extra)
    return tree_of(items)


def test_three_of_four_complete() -> None:
    tree, live, _ = project_with(["DONE", "DONE", "CANCELLED", "TODO"])
    assert tree.progress[key_of(live, "Project")] == Progress(done=3, total=4)


def test_a_hidden_child_does_not_change_the_figure() -> None:
    hidden = raw("Hidden", level=2, ancestors=("Project",), tags=("noadvisor",), inherited=ADV)
    tree, live, _ = project_with(["DONE", "DONE", "CANCELLED", "TODO"], extra=[hidden])
    assert tree.progress[key_of(live, "Project")] == Progress(3, 4)
    assert "Hidden" not in repr(tree)


def test_cancelled_counts_as_closed_but_keeps_its_own_label() -> None:
    tree, live, _ = project_with(["CANCELLED"])
    child = tree.items[key_of(live, "c0")]
    assert child.is_closed
    assert child.state == "CANCELLED"
    assert tree.progress[key_of(live, "Project")] == Progress(1, 1)


def test_an_item_without_visible_descendants_has_no_progress() -> None:
    tree, live, _ = project_with(["DONE"])
    assert key_of(live, "c0") not in tree.progress


def test_progress_counts_nested_descendants_not_just_children() -> None:
    items = [
        raw("Project", tags=ADV, state=None),
        raw("Phase", level=2, ancestors=("Project",), inherited=ADV, state=None),
        raw("t1", level=3, ancestors=("Project", "Phase"), inherited=ADV, state="DONE"),
        raw("t2", level=3, ancestors=("Project", "Phase"), inherited=ADV, state="TODO"),
    ]
    tree, live, _ = tree_of(items)
    assert tree.progress[key_of(live, "Project")] == Progress(1, 2)
    assert tree.progress[key_of(live, "Phase")] == Progress(1, 2)


def archived_child(title: str, olpath: str, **kw):  # type: ignore[no-untyped-def]
    return raw(
        title,
        state="DONE",
        level=1,
        properties={"ARCHIVE_ITAGS": "advisor", "ARCHIVE_OLPATH": olpath},
        **kw,
    )


def test_archived_children_of_a_visible_project_count_in_its_progress() -> None:
    live_raws = [raw("Project", tags=ADV, state=None)] + [
        raw(f"open{i}", level=2, ancestors=("Project",), inherited=ADV, id=f"o_open{i}")
        for i in range(4)
    ]
    archived_raws = [archived_child(f"done{i}", "Project", id=f"o_a{i}") for i in range(6)]
    tree, live, _arch = tree_of(live_raws, archived_raws)
    project = key_of(live, "Project")
    assert tree.progress[project] == Progress(done=6, total=10)
    assert len(tree.archived_children[project]) == 6
    assert tree.flat_archived == ()


def test_an_archived_item_whose_parent_was_renamed_is_flat_and_counts_nowhere() -> None:
    live_raws = [
        raw("Project", tags=ADV, state=None),
        raw("t", level=2, ancestors=("Project",), inherited=ADV),
    ]
    tree, live, arch = tree_of(live_raws, [archived_child("old", "Old Name", id="o_old")])
    assert tree.progress[key_of(live, "Project")] == Progress(0, 1)
    assert tree.flat_archived == (arch[0].item.key,)


def test_an_archived_item_matching_two_visible_headings_is_not_guessed() -> None:
    live_raws = [
        raw("Dup", tags=ADV, state=None, id="o_d1"),
        raw("Dup", tags=ADV, state=None, id="o_d2"),
    ]
    tree, _, arch = tree_of(live_raws, [archived_child("old", "Dup", id="o_old")])
    assert tree.flat_archived == (arch[0].item.key,)


def test_archived_children_of_a_nested_project_count_for_its_ancestors_too() -> None:
    live_raws = [
        raw("Project", tags=ADV, state=None),
        raw("Phase", level=2, ancestors=("Project",), inherited=ADV, state=None),
    ]
    tree, live, _ = tree_of(live_raws, [archived_child("old", "Project/Phase", id="o_old")])
    assert tree.progress[key_of(live, "Phase")] == Progress(1, 1)
    assert tree.progress[key_of(live, "Project")] == Progress(1, 1)


def test_archived_item_with_unrecorded_parent_is_flat() -> None:
    item = raw("old", state="DONE", properties={"ARCHIVE_ITAGS": "advisor"}, id="o_old")
    tree, _, arch = tree_of([], [item])
    assert tree.flat_archived == (arch[0].item.key,)


# --- overdue ----------------------------------------------------------------------------------


def overdue_titles(live_raws, today="2026-03-15"):  # type: ignore[no-untyped-def]
    tree, live, _ = tree_of(live_raws, today=today)
    by_key = {p.item.key: p.item.title for p in live}
    return [by_key[k] for k in tree.overdue]


def test_an_open_item_past_its_deadline_is_overdue() -> None:
    assert overdue_titles([raw("Late", tags=ADV, deadline="2026-03-14")]) == ["Late"]


def test_an_open_item_past_its_scheduled_date_is_overdue() -> None:
    assert overdue_titles([raw("Late", tags=ADV, scheduled="2026-03-10 09:00")]) == ["Late"]


def test_due_today_is_not_overdue() -> None:
    assert overdue_titles([raw("Today", tags=ADV, deadline="2026-03-15")]) == []


def test_closed_items_are_never_overdue() -> None:
    items = [raw("Done", tags=ADV, state="DONE", deadline="2026-01-01")]
    assert overdue_titles(items) == []


def test_a_heading_without_a_keyword_is_never_overdue() -> None:
    assert overdue_titles([raw("H", tags=ADV, state=None, deadline="2026-01-01")]) == []


def test_overdue_uses_the_backends_today_not_the_host_clock() -> None:
    item = raw("T", tags=ADV, deadline="2026-03-14")
    assert overdue_titles([item], today="2026-03-14") == []
    assert overdue_titles([item], today="2026-03-15") == ["T"]


def test_without_a_known_today_nothing_is_overdue() -> None:
    assert overdue_titles([raw("T", tags=ADV, deadline="2000-01-01")], today=None) == []  # type: ignore[arg-type]


def test_overdue_items_are_listed_earliest_first() -> None:
    items = [
        raw("B", tags=ADV, deadline="2026-03-12"),
        raw("A", tags=ADV, scheduled="2026-03-01"),
        raw("C", tags=ADV, deadline="2026-03-14"),
    ]
    assert overdue_titles(items) == ["A", "B", "C"]


def test_unknown_state_keywords_are_shown_and_do_not_fail() -> None:
    tree, live, _ = tree_of([raw("Odd", tags=ADV, state="SOMEDAY")])
    assert tree.items[key_of(live, "Odd")].state == "SOMEDAY"


def test_nothing_shared_gives_an_empty_tree() -> None:
    tree, _, _ = tree_of([raw("Private", tags=("other",))])
    assert tree.roots == ()
    assert tree.items == {}


# --- whole-file exposure (4.4) ------------------------------------------------------------------


def test_exposure_warning_when_everything_is_visible_above_the_threshold() -> None:
    assert exposure_warning(visible=12, total=12) is True


def test_no_exposure_warning_when_some_items_are_not_visible() -> None:
    assert exposure_warning(visible=11, total=12) is False


def test_no_exposure_warning_for_a_tiny_file() -> None:
    assert exposure_warning(visible=3, total=3) is False
    assert exposure_warning(visible=5, total=5) is False
    assert exposure_warning(visible=6, total=6) is True


def test_no_exposure_warning_when_the_total_is_unknown() -> None:
    assert exposure_warning(visible=50, total=None) is False
