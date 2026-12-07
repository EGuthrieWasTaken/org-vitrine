"""Fixed messages shown to people. Nothing here is built from request, backend or exception text.

``docs/messages.md`` lists these; ``tests/test_messages_doc.py`` keeps the two in step.
"""

from __future__ import annotations

from org_vitrine.settings import Settings
from org_vitrine.sync.state import SyncState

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


# ---- the owner's status page ------------------------------------------------------------------

#: What the owner does in each sync state. These are the "The owner does" cells of the States
#: table in docs/sync.md; ``tests/test_status_page.py`` keeps the two the same.
OWNER_STEPS: dict[SyncState, str] = {
    SyncState.OK: "Nothing.",
    SyncState.LOADING: "Wait; a large history takes a few cycles.",
    SyncState.DEGRADED: "Look at the backend container if it lasts.",
    SyncState.CONFLICT: ("Resolve on the host, or reset the service's clone (docs/operations.md)."),
    SyncState.BEHIND_OUTSIDE_SCOPE: "Run the host-side pull.",
    SyncState.UNEXPECTED_CHANGES: "Inspect the clone on the host.",
    SyncState.AUTH_FAILED: 'Rotate the token or key, then "sync now".',
    SyncState.MISCONFIGURED: 'Fix the settings and restart, or "sync now".',
}

#: Why a comment is waiting for the owner. Keyed by the outbox's error code.
ATTENTION_REASONS = {
    "target_unsure": (
        "The item could not be found with certainty, or it is no longer shared, "
        "so the comment could not be placed."
    ),
}
ATTENTION_DEFAULT = "The comment could not be placed and needs a decision."

WRITE_BOUNDARY = {
    "software": (
        "The backend reports a software-only write boundary: the kernel boundary is not in "
        "force. See docs/deployment.md for the strict layout."
    ),
    "kernel": "The backend reports a write boundary enforced by the kernel.",
}
WRITE_BOUNDARY_MISSING = "The backend did not report its write boundary."
WRITE_BOUNDARY_UNKNOWN = (
    "The backend reported a write boundary value this version does not recognize."
)

STATUS_NOTICES = {
    "sync": "A sync was requested. It starts within a few seconds.",
    "sync_wait": (
        "A sync was requested a moment ago. Please wait half a minute before asking again."
    ),
    "reattached": "The comment was queued for the item you chose.",
    "dismissed": "The comment was dismissed.",
}
REATTACH_REFUSED = "That comment cannot be moved to that item."
DISMISS_REFUSED = "That comment cannot be dismissed."
EXPOSURE_WARNING = (
    "Every item in the task file is shared. That usually means a tag was set on the whole file "
    "by mistake. Check the file's tags."
)

# ---- signing in with an app-managed account ---------------------------------------------------

LOGIN_FAILED = "That email, password or code did not work."
LOGIN_WAIT = "Too many attempts. Wait a while before trying again."
CODE_WRONG = "That code did not match. Check the code and try again."
