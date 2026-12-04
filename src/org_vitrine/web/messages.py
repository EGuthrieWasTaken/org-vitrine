"""Fixed messages shown to people. Nothing here is built from request, backend or exception text.

``docs/messages.md`` lists these; ``tests/test_messages_doc.py`` keeps the two in step.
"""

from __future__ import annotations

from org_vitrine.settings import Settings

COMMENT_SENT = "Your comment was received. It shows as pending until it is saved to the task file."


def comment_refusal(code: str, settings: Settings) -> str:
    """The sentence for a refused comment. Only fixed words and the configured limits."""
    messages = {
        "empty": "Please write something before sending.",
        "too_long": (
            f"That comment is too long. The limit is {settings.comment_max_chars} characters. "
            "Please shorten it."
        ),
        "too_many_lines": (
            f"That comment has too many lines. The limit is {settings.comment_max_lines} lines. "
            "Please shorten it."
        ),
        "rate_hour": (
            "You have sent as many comments as are allowed in an hour. Please try again later."
        ),
        "rate_day": (
            "You have sent as many comments as are allowed in a day. Please try again later."
        ),
        "item_full": "This item has reached the limit for comments.",
        "outbox_full": "Comments cannot be accepted right now. Please try again later.",
        "archived": "Comments are closed on archived items.",
    }
    return messages.get(code, "Your comment could not be sent.")
