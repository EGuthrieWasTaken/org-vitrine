"""The startup contract check (task 3.4), against the in-process fake."""

import httpx
import pytest

from org_vitrine.backend.client import McpClient
from org_vitrine.backend.contract import Expectations, check_backend
from org_vitrine.backend.reader import BackendReader
from tests.support import fake_backend as fb

EXPECT = Expectations(
    shared_tag="advisor",
    hide_tag="noadvisor",
    keywords=("TODO", "NEXT", "WAIT", "|", "DONE", "CANCELLED"),
    timezone="Etc/UTC",
    task_file="inbox.org",
    archive_files=("archive/inbox.org_archive",),
)
FILES = {"inbox.org": "* TODO a :advisor:\n", "archive/inbox.org_archive": "* DONE b\n"}


def reader_for(fake: fb.FakeBackend) -> BackendReader:
    client = McpClient(
        "http://org-backend.test:8080", fake.ro_token, transport=httpx.ASGITransport(app=fake.app)
    )
    return BackendReader(client)


async def test_a_matching_backend_is_ready() -> None:
    report = await check_backend(reader_for(fb.FakeBackend(dict(FILES))), EXPECT)
    assert report.ok
    assert report.problems == ()


async def test_missing_shared_tag_is_misconfigured() -> None:
    fake = fb.FakeBackend(dict(FILES), allowed_tags=["noadvisor"])
    report = await check_backend(reader_for(fake), EXPECT)
    assert not report.ok
    assert "missing_tag:advisor" in report.problems


async def test_missing_hide_tag_is_misconfigured_only_when_one_is_set() -> None:
    fake = fb.FakeBackend(dict(FILES), allowed_tags=["advisor"])
    assert "missing_tag:noadvisor" in (await check_backend(reader_for(fake), EXPECT)).problems
    no_hide = Expectations(**{**EXPECT.__dict__, "hide_tag": None})
    assert (await check_backend(reader_for(fake), no_hide)).ok


async def test_different_keywords_are_misconfigured() -> None:
    fake = fb.FakeBackend(dict(FILES), keywords=["TODO", "|", "DONE"])
    assert "keywords_mismatch" in (await check_backend(reader_for(fake), EXPECT)).problems


async def test_different_timezone_is_misconfigured() -> None:
    fake = fb.FakeBackend(dict(FILES), timezone="America/Indiana/Indianapolis")
    assert "timezone_mismatch" in (await check_backend(reader_for(fake), EXPECT)).problems


async def test_archive_file_that_is_not_served_is_misconfigured() -> None:
    fake = fb.FakeBackend({"inbox.org": FILES["inbox.org"]})
    report = await check_backend(reader_for(fake), EXPECT)
    assert "file_not_served:archive/inbox.org_archive" in report.problems


async def test_a_missing_tool_is_misconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    schemas = {k: v for k, v in fb.TOOL_SCHEMAS.items() if k != "org_get_item"}
    monkeypatch.setattr(fb, "TOOL_SCHEMAS", schemas)
    report = await check_backend(reader_for(fb.FakeBackend(dict(FILES))), EXPECT)
    assert "missing_tool:org_get_item" in report.problems


async def test_a_missing_parameter_is_misconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    schemas = {**fb.TOOL_SCHEMAS, "org_add_note": ["id", "note"]}
    monkeypatch.setattr(fb, "TOOL_SCHEMAS", schemas)
    report = await check_backend(reader_for(fb.FakeBackend(dict(FILES))), EXPECT)
    assert "missing_parameter:org_add_note.rev" in report.problems


async def test_software_write_boundary_is_a_warning_not_a_failure() -> None:
    fake = fb.FakeBackend(dict(FILES), write_boundary="software")
    report = await check_backend(reader_for(fake), EXPECT)
    assert report.ok
    assert report.write_boundary == "software"
    assert "write_boundary_software" in report.warnings


async def test_an_unreachable_backend_raises_instead_of_reporting_ready() -> None:
    from org_vitrine.backend import errors as e

    fake = fb.FakeBackend(dict(FILES))
    fake.fail_next("get_folder_info", "http_503")
    with pytest.raises(e.TransientError):
        await check_backend(reader_for(fake), EXPECT)
