"""docs/sync.md says what the code does (task 5.5)."""

import re
from pathlib import Path

from org_vitrine.backend import errors as e
from org_vitrine.sync.state import (
    BACKOFF_CAP_SECONDS,
    SYNC_NOW_MIN_GAP_SECONDS,
    SyncState,
    classify,
)

DOC = Path(__file__).resolve().parent.parent / "docs" / "sync.md"
CELL = re.compile(r"^\|\s*`([a-z_]+)`\s*\|")


def table_after(heading: str) -> list[list[str]]:
    """The rows of the first markdown table under ``heading``, as lists of cell text."""
    text = DOC.read_text()
    start = text.index(f"## {heading}")
    rows: list[list[str]] = []
    for line in text[start:].splitlines()[1:]:
        if line.startswith("## "):
            break
        if line.startswith("|") and not set(line) <= set("|- "):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows[1:]  # drop the header row


def test_the_state_table_lists_exactly_the_states_in_the_code() -> None:
    documented = [re.sub(r"[`]", "", row[0]) for row in table_after("States")]
    assert sorted(documented) == sorted(s.value for s in SyncState)
    assert len(documented) == len(set(documented))


def test_the_failure_table_agrees_with_the_classifier() -> None:
    rows = table_after("What each failure does")
    assert rows
    for row in rows:
        code = row[0].strip("`")
        state = row[1].strip("`")
        assert classify(e.from_code(code)).state.value == state, code


def test_the_numbers_in_the_document_are_the_numbers_in_the_code() -> None:
    text = DOC.read_text()
    assert f"{int(BACKOFF_CAP_SECONDS)} seconds" in text
    assert f"{SYNC_NOW_MIN_GAP_SECONDS} seconds" in text


def test_the_document_says_the_cold_start_cost_is_not_yet_measured() -> None:
    text = DOC.read_text().lower()
    assert "not yet measured" in text and "task 2.5" in text
