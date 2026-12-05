"""A structural check of an org file before and after comments were written.

The backend's own lint (``org_lint``) cannot run here, because the in-process fake has no such
tool and the real backend is not available. This stand-in checks the same kind of thing for
what a comment could damage: it parses both texts with the fake's parser and asserts that only
logbook notes were added. It is not a replacement for ``org_lint`` (see implementation-notes.md).
"""

from __future__ import annotations

import difflib
import re

from org_vitrine.comments.format import MARKER_PREFIX, UNTRUSTED_STATEMENT
from tests.support.fake_backend import DEFAULT_KEYWORDS, Section, parse_org

NOTE_HEAD = re.compile(r"^- Note taken on \[[^\]]+\] \\\\$")


def sections(text: str) -> list[Section]:
    return parse_org(text, list(DEFAULT_KEYWORDS))[0]


def shape(text: str) -> list[tuple[object, ...]]:
    """Everything about each item except its logbook notes."""
    found, filetags = parse_org(text, list(DEFAULT_KEYWORDS))
    return [
        (filetags, s.level, s.state, s.title, s.tags, s.planning, s.properties, s.uid)
        for s in found
    ]


def inserted_lines(before: str, after: str) -> list[str]:
    """The lines added, failing if any line was removed or changed."""
    old, new = before.split("\n"), after.split("\n")
    added: list[str] = []
    for op, _a1, _a2, b1, b2 in difflib.SequenceMatcher(
        None, old, new, autojunk=False
    ).get_opcodes():
        assert op in ("equal", "insert"), f"the file was changed, not just added to: {op}"
        if op == "insert":
            added.extend(new[b1:b2])
    return added


def assert_only_notes_added(before: str, after: str, *, target: str, notes: int) -> None:
    """``notes`` comment notes were added to the item titled ``target`` and nothing else changed."""
    added = inserted_lines(before, after)
    assert shape(before) == shape(after), "an item's state, dates, tags or properties changed"

    old = {s.uid: s for s in sections(before)}
    new = {s.uid: s for s in sections(after)}
    assert old.keys() == new.keys()
    for uid, section in new.items():
        if section.title == target:
            assert len(section.notes) == len(old[uid].notes) + notes
        else:
            assert section.text == old[uid].text, f"{section.title} changed"

    heads = [ln for ln in added if NOTE_HEAD.match(ln.strip())]
    assert len(heads) == notes
    logbook_wrappers = sum(1 for ln in added if ln.strip() == ":LOGBOOK:")
    assert logbook_wrappers <= 1
    for line in added:
        text = line.strip()
        if NOTE_HEAD.match(text) or text in (":LOGBOOK:", UNTRUSTED_STATEMENT):
            continue
        if text == ":END:":
            assert logbook_wrappers == 1, "a bare :END: line was added"
            continue
        assert text.startswith(MARKER_PREFIX) or text == ">" or text.startswith("> "), (
            f"an added line is not part of a marked note: {line!r}"
        )
    assert sum(1 for ln in added if ln.strip().startswith(MARKER_PREFIX)) == notes
    assert sum(1 for ln in added if ln.strip() == UNTRUSTED_STATEMENT) == notes
    # exactly one closing :END: per new logbook drawer, and none left unbalanced
    assert sum(1 for ln in added if ln.strip() == ":END:") == logbook_wrappers
