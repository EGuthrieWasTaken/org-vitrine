"""docs/security.md covers every risk and leak surface of the design (task 10.1).

The checklist is only worth reading if it cannot fall behind the design. The lists below are the
design's own: the bullets of "Risks and Trade-offs" and the rows of the leak table in decision 5.
When the design file is present they are compared with it, so a risk added there fails here until
the document has its row.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "security.md"
DESIGN = ROOT / "openspec" / "changes" / "add-advisor-web-view" / "design.md"
TEST_REF = re.compile(r"`(tests/[\w/.\-]+\.py)(?:::(\w+))?`")

RISKS = [
    "Credential boundary not met in letter by the same-repository layout",
    "Strict scope wedges layout A on unrelated pushes",
    "Prompt injection through comments",
    "Leakage through a field nobody thought of",
    "Id drift",
    "Backend rate budget",
    "Cloudflare dependency",
    "Backend contract drift",
    "One process holds both tokens",
]

SURFACES = [
    "`path`",
    "`line`",
    "`cookie`, `child_count`",
    "`properties`",
    "`body`, non-comment logbook notes",
    "`tags`, `inherited_tags`",
    "`settings` in list results",
    "`stale` error JSON",
    "`git_status`, `git_log`",
    "File names, ids in error pages",
    "Logs",
]


def table_after(marker: str) -> list[list[str]]:
    """The cells of each body row of the first table after ``<!-- security-doc:... -->``."""
    text = DOC.read_text()
    assert marker in text, f"{marker} is missing from the document"
    lines = text.split(marker, 1)[1].splitlines()
    rows: list[list[str]] = []
    started = False
    for line in lines:
        if line.startswith("|"):
            started = True
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
            rows.append(cells)
        elif started:
            break
    return rows[2:]  # the header and the separator are not rows


def risk_rows() -> list[list[str]]:
    return table_after("<!-- security-doc:risks -->")


def surface_rows() -> list[list[str]]:
    return table_after("<!-- security-doc:surfaces -->")


def test_every_risk_of_the_design_has_a_row_and_nothing_else_does() -> None:
    assert [r[0] for r in risk_rows()] == RISKS


def test_every_leak_surface_of_the_design_has_a_row_and_nothing_else_does() -> None:
    assert [r[0] for r in surface_rows()] == SURFACES


def test_every_risk_row_names_a_control_tests_and_what_no_test_can_show() -> None:
    for risk, control, tests, residual, *rest in (r for r in risk_rows()):
        assert not rest, risk
        assert len(control) > 30, f"{risk}: no control is described"
        assert TEST_REF.search(tests), f"{risk}: no test is named"
        assert len(residual) > 20, f"{risk}: the residual is not stated"


def test_every_leak_surface_row_names_a_rule_and_tests() -> None:
    for surface, rule, tests, *rest in surface_rows():
        assert not rest, surface
        assert len(rule) > 10, f"{surface}: no rule is stated"
        assert TEST_REF.search(tests), f"{surface}: no test is named"


def test_every_named_test_function_exists_and_is_a_test() -> None:
    problems = []
    for file, name in TEST_REF.findall(DOC.read_text()):
        path = ROOT / file
        if not path.exists():
            problems.append(f"{file} does not exist")
        elif name and not re.search(rf"^(async )?def {name}\(", path.read_text(), re.MULTILINE):
            problems.append(f"{file}::{name} does not exist")
        elif name and not name.startswith("test_"):
            problems.append(f"{file}::{name} is not a test")
    assert problems == []


def test_a_risk_is_never_covered_only_by_the_document_tests() -> None:
    """A row that names only a doc test would check the wording, not the control."""
    own = {"tests/test_security_doc.py", "tests/test_docs_references.py"}
    for row in [*risk_rows(), *surface_rows()]:
        named = {file for file, _ in TEST_REF.findall(row[2])}
        assert named - own, f"{row[0]}: only document tests are named"


def test_the_lists_above_match_the_design() -> None:
    if not DESIGN.exists():  # the change is archived: the document is then the record
        return
    # the design says "Profile A and B"; the documents and the templates say "layout"
    design = DESIGN.read_text().replace("Profile", "layout")
    risks_text = design.split("## Risks and Trade-offs", 1)[1].split("\n## ", 1)[0]
    from_design = re.findall(r"^- \*\*(.+?)\*\*", risks_text, re.MULTILINE)
    assert [r.rstrip(".") for r in from_design] == [r.rstrip(".") for r in RISKS], (
        "a risk was added to or removed from the design: add its row to docs/security.md and "
        "list it here"
    )
    leak = design.split("*Fields that leak and must never be forwarded:*", 1)[1]
    leak = leak.split("*Removal versus allow-listing.*", 1)[0]
    surfaces = [line.split("|")[1].strip() for line in leak.splitlines() if line.startswith("| ")][
        1:
    ]  # the header (the separator row starts with "|-")
    assert surfaces == SURFACES, (
        "a surface was added to or removed from the leak table: add its row to docs/security.md "
        "and list it here"
    )


def test_the_document_is_linked_from_the_readme_and_the_architecture_map() -> None:
    assert "docs/security.md" in (ROOT / "README.md").read_text()
    assert "security.md" in (ROOT / "docs" / "architecture.md").read_text()
