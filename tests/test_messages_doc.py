"""docs/messages.md lists exactly the fixed messages the code can show (task 7.5)."""

import re
from pathlib import Path

from tests.support.messages import collect, composed_sources_ok

DOC = (Path(__file__).resolve().parent.parent / "docs" / "messages.md").read_text()


def documented() -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = ""
    for line in DOC.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current] = []
        elif line.startswith("- ") and current:
            sections[current].append(line[2:].strip())
    return sections


def test_every_message_in_the_code_is_in_the_document_and_the_other_way_round() -> None:
    assert documented() == collect()


def test_the_labels_built_from_parts_are_still_produced_where_they_say() -> None:
    assert composed_sources_ok() == []


def test_no_message_carries_a_placeholder_or_markup() -> None:
    for sections in collect().values():
        for message in sections:
            assert not re.search(r"[{}<>]|%s|%d", message), message


def test_messages_are_plain_sentences() -> None:
    for title, sections in collect().items():
        for message in sections:
            assert message[0].isupper(), f"{title}: {message!r} does not start with a capital"
            assert message.endswith((".", ":")) or title.startswith(("Pages", "Labels")), message
