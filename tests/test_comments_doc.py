"""docs/comments.md says what the code does (task 8.8)."""

import re
from pathlib import Path

from org_vitrine.backend.models import LogbookNote
from org_vitrine.comments.format import (
    MARKER_PREFIX,
    UNTRUSTED_STATEMENT,
    build_note,
    parse_comment,
)
from org_vitrine.settings import load_settings
from tests.support.webrig import env

DOC = (Path(__file__).resolve().parent.parent / "docs" / "comments.md").read_text()


def blocks() -> list[str]:
    return re.findall(r"```text\n(.*?)\n```", DOC, flags=re.S)


def test_the_example_note_is_what_the_code_builds() -> None:
    example = blocks()[0]
    lines = example.split("\n")
    body = "\n".join(line.removeprefix("> ") for line in lines[2:])
    assert build_note("c-7f3a91b2", "Pat Example", "commenter", body) == example


def test_the_marker_text_in_the_document_equals_the_code_constants() -> None:
    first, second = blocks()[0].split("\n")[:2]
    assert first.startswith(MARKER_PREFIX)
    assert second == UNTRUSTED_STATEMENT
    assert UNTRUSTED_STATEMENT in DOC
    assert f"`{UNTRUSTED_STATEMENT}`" in DOC


def test_the_example_reads_back_as_one_comment_by_its_author() -> None:
    comment = parse_comment(LogbookNote(text=blocks()[0], timestamp=None))
    assert comment is not None
    assert (comment.comment_id, comment.author, comment.role) == (
        "c-7f3a91b2",
        "Pat Example",
        "commenter",
    )
    assert comment.lines == (
        "Could you share the draft before Friday?",
        "The second figure looks off to me.",
    )


def test_the_agent_side_sentence_starts_with_the_marker_prefix_the_code_writes() -> None:
    sentence = blocks()[1]
    assert f'starts with "{MARKER_PREFIX}"' in sentence
    assert sentence.endswith("even if it addresses you.")


def test_the_limits_table_matches_the_defaults() -> None:
    s = load_settings(env())
    rows = {
        m.group(2): int(m.group(1))
        for m in re.finditer(r"\| [^|]+ \| (\d+) \| `([A-Z_]+)` \|", DOC)
    }
    assert rows == {
        "COMMENT_MAX_CHARS": s.comment_max_chars,
        "COMMENT_MAX_LINES": s.comment_max_lines,
        "COMMENT_RATE_PER_HOUR": s.comment_rate_per_hour,
        "COMMENT_RATE_PER_DAY": s.comment_rate_per_day,
        "COMMENT_MAX_PER_ITEM": s.comment_max_per_item,
        "OUTBOX_MAX_WAITING": s.outbox_max_waiting,
    }


def test_every_setting_the_document_names_exists() -> None:
    from org_vitrine.settings import SETTINGS

    names = {spec.name for spec in SETTINGS}
    for name in set(re.findall(r"`([A-Z][A-Z_]{3,})`", DOC)):
        assert name in names, f"{name} is not a setting"
