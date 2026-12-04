"""Documents that name tests must name tests that exist (tasks 3.6, 5.5, 8.8, 9.3, 10.1)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
REF = re.compile(r"`(tests/[\w/.\-]+\.py)(?:::(\w+))?`")


def test_every_test_named_in_a_document_exists() -> None:
    missing = []
    for doc in sorted(DOCS.glob("*.md")):
        for file, name in REF.findall(doc.read_text()):
            path = ROOT / file
            if not path.exists():
                missing.append(f"{doc.name}: {file}")
            elif name and f"def {name}" not in path.read_text():
                missing.append(f"{doc.name}: {file}::{name}")
    assert missing == []


def test_the_backend_contract_names_at_least_one_test_per_section() -> None:
    text = (DOCS / "backend-contract.md").read_text()
    sections = re.split(r"^## ", text, flags=re.MULTILINE)[1:]
    for section in sections:
        title = section.splitlines()[0]
        if title.startswith("Not yet verified"):
            continue
        assert REF.search(section), f"section {title!r} names no test"
