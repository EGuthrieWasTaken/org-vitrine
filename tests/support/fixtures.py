"""Loads the synthetic org fixtures and the strings that must never leak."""

from pathlib import Path

from tests.support.fake_backend import FakeBackend

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "org"
TASK_FILE = "inbox.org"
ARCHIVE_FILE = "archive/inbox.org_archive"

# One unique canary per place that must not leak (design.md decision 12). Each appears exactly
# once in the fixtures (tests/test_fixtures.py checks) and in no visible output.
CANARIES = {
    "untagged parent title": "CANARY-UNTAGGED-TITLE-1",
    "untagged task title": "CANARY-UNTAGGED-TITLE-2",
    "untagged project title": "CANARY-UNTAGGED-TITLE-3",
    "untagged follow-up title": "CANARY-UNTAGGED-TITLE-4",
    "untagged body": "CANARY-UNTAGGED-BODY-1",
    "visible item body": "CANARY-BODY-1",
    "visible item property": "CANARY-PROPERTY-VALUE-1",
    "non-comment logbook entry": "CANARY-LOGBOOK-STATE-1",
    "non-comment note": "CANARY-NOTE-1",
    "hidden subtree title": "CANARY-HIDDEN-TITLE-1",
    "hidden subtree child": "CANARY-HIDDEN-TITLE-2",
    "archived private item": "CANARY-ARCHIVED-TITLE-1",
    "archive original location": "CANARY-ARCHIVE-OLPATH-1",
    "tag off the allow-list": "canarytag",
}


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def fixture_files() -> dict[str, str]:
    return {TASK_FILE: read_fixture(TASK_FILE), ARCHIVE_FILE: read_fixture(ARCHIVE_FILE)}


def make_backend(**kwargs: object) -> FakeBackend:
    return FakeBackend(fixture_files(), **kwargs)  # type: ignore[arg-type]
