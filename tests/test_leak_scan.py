"""The leak harness, first against the projection layer (task 4.5), with the fixtures."""

import dataclasses
import json

import httpx

from org_vitrine.backend.client import McpClient
from org_vitrine.backend.reader import BackendReader
from org_vitrine.projection.keys import Keyer
from org_vitrine.projection.projector import project_archived, project_live
from org_vitrine.projection.tree import build_tree
from org_vitrine.projection.visibility import VisibilityConfig
from tests.support.fixtures import ARCHIVE_FILE, CANARIES, TASK_FILE, make_backend
from tests.support.leakscan import find_leaks
from tests.support.raws import CLOSED, KNOWN

CFG = VisibilityConfig("advisor", "noadvisor", (), CLOSED, KNOWN)


def test_clean_text_has_no_leaks() -> None:
    assert find_leaks("Research Project Alpha, 3 of 4 done") == []


def test_a_canary_injected_into_a_rendered_page_is_found() -> None:
    page = "<h1>Project</h1><p>CANARY-UNTAGGED-TITLE-1</p>"
    assert find_leaks(page) == ["canary:untagged parent title"]


def test_every_canary_is_detected_case_insensitively() -> None:
    for place, canary in CANARIES.items():
        assert find_leaks(f"<p>{canary.lower()}</p>") == [f"canary:{place}"]


def test_a_raw_backend_id_shape_is_found() -> None:
    assert find_leaks('<a href="/items/o_0123abcdef">x</a>') == ["raw-id:o_0123abcdef"]


def test_extra_strings_are_found() -> None:
    assert find_leaks("see /secret/path", extra_strings=["/secret/path"]) == ["string:/secret/path"]


async def project_fixtures():  # type: ignore[no-untyped-def]
    backend = make_backend()
    client = McpClient(
        "http://org-backend.test:8080",
        backend.ro_token,
        transport=httpx.ASGITransport(app=backend.app),
    )
    reader = BackendReader(client)
    keyer = Keyer("k" * 40)
    live_list = await reader.list_items(file=TASK_FILE, tags=["advisor"], state="all")
    live = project_live(live_list.items, file=TASK_FILE, keyer=keyer, cfg=CFG)
    arch_list = await reader.list_items(file=ARCHIVE_FILE, state="all")
    archived = project_archived(arch_list.items, file=ARCHIVE_FILE, keyer=keyer, cfg=CFG)
    return backend, live, archived, build_tree(live, archived, today=live_list.today)


async def test_the_fixture_projection_contains_exactly_the_shared_items() -> None:
    _, live, archived, _ = await project_fixtures()
    assert [p.item.title for p in live] == [
        "Shared work under a private parent",
        "Draft the survey instrument",
        "Pilot the survey",
        "Research Project Alpha",
        "Write the related work section",
        "Collect reviewer feedback",
        "Outline the paper",
        "Run a second pilot",
        "Duplicate title",
        "Duplicate title",
        "Another Shared Project",
        "Review the budget",
    ]
    assert [p.item.title for p in archived] == [
        "Collect interview data",
        "Transcribe the interviews",
        "Archived under a renamed parent",
        "Archived with its own tag",
    ]


async def test_nothing_the_projection_produces_leaks_a_canary_or_a_raw_id() -> None:
    _, live, archived, tree = await project_fixtures()
    public = [dataclasses.asdict(p.item) for p in (*live, *archived)]
    dumped = json.dumps(public) + repr(tree) + repr([p.item for p in (*live, *archived)])
    assert find_leaks(dumped) == []


async def test_the_untagged_parent_of_a_shared_item_is_not_in_the_tree() -> None:
    _, live, _, tree = await project_fixtures()
    shared = next(p for p in live if p.item.title == "Shared work under a private parent")
    assert shared.item.parent_key is None
    assert shared.item.key in tree.roots


async def test_progress_for_the_fixture_project_counts_archived_children_and_skips_hidden() -> None:
    _, live, _, tree = await project_fixtures()
    alpha = next(p for p in live if p.item.title == "Research Project Alpha").item.key
    # live: related work (TODO), reviewer feedback (WAIT), outline (DONE), second pilot (CANCELLED),
    # two duplicates (TODO) = 6 keyword children; hidden subtree is excluded; archived: 2 matched.
    assert (tree.progress[alpha].done, tree.progress[alpha].total) == (4, 8)
    assert len(tree.archived_children[alpha]) == 2


async def test_the_renamed_parent_archive_item_is_flat() -> None:
    _, _, archived, tree = await project_fixtures()
    flat_titles = [tree.items[k].title for k in tree.flat_archived]
    assert flat_titles == ["Archived under a renamed parent", "Archived with its own tag"]
    assert len(archived) == 4


async def test_overdue_items_in_the_fixture_use_the_backends_today() -> None:
    _, _, _, tree = await project_fixtures()
    titles = [tree.items[k].title for k in tree.overdue]
    assert titles == [
        "Draft the survey instrument",
        "Review the budget",
        "Collect reviewer feedback",
    ]
