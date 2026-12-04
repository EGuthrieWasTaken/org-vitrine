"""Smoke tests of the fake backend itself, so that tests built on it can be trusted."""

import httpx

from org_vitrine.backend.client import McpClient
from org_vitrine.backend.reader import BackendReader
from tests.support.fake_backend import FakeBackend

ORG = """#+TITLE: Synthetic
* Public Project :advisor:
:PROPERTIES:
:EFFORT: 2:00
:END:
** TODO Write the draft
SCHEDULED: <2026-03-10 Tue> DEADLINE: <2026-03-14 Sat>
** DONE Collect sources
CLOSED: [2026-02-02 Mon 10:00]
* Private Parent
** TODO Shared child :advisor:
* Untagged Item
"""


def make() -> tuple[FakeBackend, BackendReader]:
    fake = FakeBackend({"inbox.org": ORG})
    client = McpClient(
        "http://org-backend.test:8080", fake.ro_token, transport=httpx.ASGITransport(app=fake.app)
    )
    return fake, BackendReader(client)


async def test_list_filters_by_inherited_tag_and_reports_today_and_settings() -> None:
    _, reader = make()
    result = await reader.list_items(file="inbox.org", tags=["advisor"], state="all")
    titles = [i.title for i in result.items]
    assert titles == ["Public Project", "Write the draft", "Collect sources", "Shared child"]
    assert result.today == "2026-03-15"
    assert "advisor" in result.settings["tags"]


async def test_item_fields_dates_and_ancestors_are_parsed() -> None:
    _, reader = make()
    items = (await reader.list_items(file="inbox.org", tags=["advisor"], state="all")).items
    draft = next(i for i in items if i.title == "Write the draft")
    assert (draft.state, draft.scheduled, draft.deadline) == ("TODO", "2026-03-10", "2026-03-14")
    assert draft.ancestors == ("Public Project",)
    done = next(i for i in items if i.title == "Collect sources")
    assert done.closed == "2026-02-02 10:00"
    shared = next(i for i in items if i.title == "Shared child")
    assert shared.ancestors == ("Private Parent",)
    assert shared.level == 2


async def test_add_note_then_get_item_reads_it_back() -> None:
    fake, reader = make()
    draft = (await reader.list_items(file="inbox.org", tags=["advisor"], state="all")).items[1]
    rw = BackendReader(
        McpClient(
            "http://org-backend.test:8080",
            fake.rw_token,
            transport=httpx.ASGITransport(app=fake.app),
        )
    )
    from org_vitrine.backend.writer import BackendWriter

    writer = BackendWriter(rw._client)
    await writer.add_note(draft.id, draft.rev, "[marker]\n> hello", file="inbox.org")
    detail = await reader.get_item(draft.id, file="inbox.org")
    assert [n.text for n in detail.notes] == ["[marker]\n> hello"]


async def test_count_items_reads_only_the_total_of_the_whole_file() -> None:
    fake, reader = make()
    assert await reader.count_items(file="inbox.org") == 6
    args = fake.tool_calls("org_list_items")[-1]
    assert args["limit"] == 1
    assert "tags" not in args
