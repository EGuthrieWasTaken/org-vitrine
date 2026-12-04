"""The audit table (design.md decision 4)."""

from pathlib import Path

from org_vitrine.store.audit import AuditLog
from org_vitrine.store.db import Database


def test_events_are_recorded_and_listed_newest_first(tmp_path: Path) -> None:
    log = AuditLog(Database(tmp_path / "v.db"))
    log.record(now=100, actor="owner@example.org", action="role.add", detail="pat: viewer")
    log.record(
        now=200, actor="owner@example.org", action="role.change", detail="pat: viewer -> commenter"
    )
    events = log.recent(10)
    assert [e.action for e in events] == ["role.change", "role.add"]
    assert events[0].at == 200 and events[0].detail == "pat: viewer -> commenter"


def test_the_list_is_limited(tmp_path: Path) -> None:
    log = AuditLog(Database(tmp_path / "v.db"))
    for n in range(5):
        log.record(now=n, actor="a", action="x", detail=str(n))
    assert [e.detail for e in log.recent(2)] == ["4", "3"]


def test_details_are_trimmed_to_a_sane_length(tmp_path: Path) -> None:
    log = AuditLog(Database(tmp_path / "v.db"))
    log.record(now=1, actor="a", action="x", detail="y" * 5000)
    assert len(log.recent(1)[0].detail) <= 500
