"""Every fixed message a person can be shown, collected from the code (task 7.5).

``docs/messages.md`` must list exactly these (``tests/test_messages_doc.py``). A message is fixed
text: nothing in it comes from a request, the backend or an exception.
"""

from __future__ import annotations

import ast
import html
import re
from pathlib import Path

from org_vitrine.settings import load_settings
from org_vitrine.web import messages, settings_page
from tests.support.webrig import env

SRC = Path(__file__).resolve().parents[2] / "src" / "org_vitrine"
TEMPLATES = SRC / "templates"

FIXED_PAGES = [
    "unauthenticated",
    "refused",
    "not_found",
    "moved",
    "bad_request",
    "forgery",
    "too_large",
    "too_many",
    "error",
    "invitation_invalid",
]
PAGE_TEMPLATES = [
    "_freshness", "list", "item", "settings", "status", "login", "accept", "enroll",
]  # fmt: skip
_TEXT = re.compile(r"<(h1|h2|h3|p)(?: [^>]*)?>([^<{}]+)</\1>")
_COMMENT_CODES = [
    "empty",
    "too_long",
    "too_many_lines",
    "rate_hour",
    "rate_day",
    "item_full",
    "outbox_full",
    "archived",
]


def _words(raw: str) -> str:
    return " ".join(html.unescape(raw).split())


def template_sentences(name: str, *, headings: bool) -> list[str]:
    """Paragraphs (and optionally headings) whose text is all fixed, in template order."""
    text = (TEMPLATES / f"{name}.html").read_text()
    found = []
    for tag, body in _TEXT.findall(text):
        if tag != "p" and not headings:
            continue
        sentence = _words(body)
        if sentence and not sentence.startswith("Request id"):
            found.append(sentence)
    return found


def error_messages(path: Path, namespace: dict[str, object]) -> list[str]:
    """The text of every ``...Error("...")`` raised in a source file."""
    tree = ast.parse(path.read_text())
    found: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id.endswith("Error")
            and node.args
        ):
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                found.append(arg.value)
            elif isinstance(arg, ast.JoinedStr):
                found.append(eval(compile(ast.Expression(arg), "<msg>", "eval"), dict(namespace)))  # noqa: S307
    return sorted(set(found))


def people_messages() -> list[str]:
    """The text of every error the role table can raise (``auth/people.py``)."""
    return error_messages(SRC / "auth" / "people.py", {"MAX_NAME": _max_name()})


def account_messages() -> list[str]:
    """What a person is told about a password, from the accounts code."""
    from org_vitrine.auth.passwords import MAX_LENGTH, MIN_LENGTH

    namespace = {"MIN_LENGTH": MIN_LENGTH, "MAX_LENGTH": MAX_LENGTH}
    found = error_messages(SRC / "auth" / "passwords.py", namespace)
    found += error_messages(SRC / "auth" / "accounts.py", namespace)
    return sorted(set(found) - set(people_messages()))


def _max_name() -> int:
    from org_vitrine.auth.people import MAX_NAME

    return int(MAX_NAME)


#: Sentences a template or view builds from parts, so they cannot be read off by pattern. Each
#: is looked for in the source that produces it.
COMPOSED = {
    "This information may be out of date.": "templates/_freshness.html",
    "Pending": "web/views.py",
    "Waiting for the owner": "web/views.py",
    "No comment has been saved yet.": "templates/status.html",
    "The backend has not been checked yet.": "web/status_page.py",
}


def composed_sources_ok() -> list[str]:
    """The composed sentences that are no longer in the file said to produce them."""
    return [
        sentence
        for sentence, where in COMPOSED.items()
        if sentence not in (SRC / where).read_text()
    ]


def collect() -> dict[str, list[str]]:
    settings = load_settings(env())
    sections: dict[str, list[str]] = {}
    pages: list[str] = []
    for name in FIXED_PAGES:
        pages += template_sentences(name, headings=True)
    sections["Pages for a request that cannot be served"] = pages
    for name in PAGE_TEMPLATES:
        sections[f"Text on the {name.strip('_')} page"] = template_sentences(name, headings=False)
    sections["After a comment is sent"] = [
        messages.COMMENT_SENT,
        *[messages.comment_refusal(code, settings) for code in _COMMENT_CODES],
        messages.comment_refusal("anything else", settings),
    ]
    sections["Settings page"] = [*settings_page.NOTICES.values(), *people_messages()]
    sections["Signing in and accepting an invitation"] = [
        messages.LOGIN_FAILED,
        messages.LOGIN_WAIT,
        messages.CODE_WRONG,
        *account_messages(),
    ]
    sections["Status page"] = [
        *messages.STATUS_NOTICES.values(),
        messages.REATTACH_REFUSED,
        messages.DISMISS_REFUSED,
        messages.EXPOSURE_WARNING,
        *messages.OWNER_STEPS.values(),
        *messages.ATTENTION_REASONS.values(),
        messages.ATTENTION_DEFAULT,
        *messages.WRITE_BOUNDARY.values(),
        messages.WRITE_BOUNDARY_MISSING,
        messages.WRITE_BOUNDARY_UNKNOWN,
    ]
    sections["Labels and sentences built from parts"] = list(COMPOSED)
    return {k: list(dict.fromkeys(v)) for k, v in sections.items() if v}
