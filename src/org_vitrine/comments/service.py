"""Accepting a comment (advisor-comments spec).

``submit`` is the only way a comment enters the system. It checks, in this order: the person's
role, that the item is a visible, live item, the text (sanitized, then limited), and the rate and
size limits. Only then does it write the comment to the outbox and record its author in the
ledger, in one transaction, and return the new id. A refusal stores nothing.

The service does not talk to the backend; the sync worker writes the outbox row to the org file
(``org_vitrine.sync.comment_writer``). Accepting a comment therefore never waits for, or fails
because of, the backend.
"""

from __future__ import annotations

from collections.abc import Callable

from org_vitrine.auth.permissions import Action, User, can
from org_vitrine.comments.format import CommentRejected, new_comment_id, sanitize
from org_vitrine.settings import Settings
from org_vitrine.store.db import Database
from org_vitrine.store.ledger import CommentLedger
from org_vitrine.store.outbox import Outbox
from org_vitrine.store.snapshot import SnapshotStore

HOUR = 3600
DAY = 86400
_ID_ATTEMPTS = 8

#: Every code a refusal can carry. The web layer maps each to one fixed sentence.
REFUSAL_CODES = (
    "not_allowed",
    "not_found",
    "archived",
    "empty",
    "too_long",
    "too_many_lines",
    "rate_hour",
    "rate_day",
    "item_full",
    "outbox_full",
)


class SubmitRefused(Exception):
    """The comment was not accepted and nothing was stored. ``code`` is in ``REFUSAL_CODES``."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class CommentService:
    def __init__(
        self,
        *,
        settings: Settings,
        db: Database,
        snapshot: SnapshotStore,
        outbox: Outbox,
        ledger: CommentLedger,
        clock: Callable[[], float],
        new_id: Callable[[], str] = new_comment_id,
    ) -> None:
        self._settings = settings
        self._db = db
        self._snapshot = snapshot
        self._outbox = outbox
        self._ledger = ledger
        self._clock = clock
        self._new_id = new_id

    def submit(self, user: User, item_key: str, text: str) -> str:
        s = self._settings
        if not can(user, Action.COMMENT, any_item=True):
            raise SubmitRefused("not_allowed")
        found = self._snapshot.find(item_key)
        if found is None:
            raise SubmitRefused("not_found")
        file, projected = found
        if not can(user, Action.COMMENT, projected.item):
            raise SubmitRefused("archived" if projected.item.archived else "not_allowed")
        try:
            body = sanitize(text, max_chars=s.comment_max_chars, max_lines=s.comment_max_lines)
        except CommentRejected as exc:
            raise SubmitRefused(exc.code) from None

        with self._db.transaction():
            now = self._clock()
            self._check_limits(user, item_key, len(projected.item.comments), now)
            comment_id = self._unused_id()
            self._outbox.enqueue(
                comment_id=comment_id,
                item_key=item_key,
                author_email=user.email,
                payload={
                    "text": body,
                    "author": user.display_name,
                    "role": user.role.value,
                    "target": {
                        "backend_id": projected.backend_id,
                        "file": file,
                        "title": projected.item.title,
                        "created": projected.created,
                    },
                },
                now=now,
            )
            self._ledger.record(comment_id, user.email, item_key, now=now)
        return comment_id

    def reattach(self, comment_id: str, item_key: str) -> None:
        """The owner picked an item for a held comment. Queue it there; checks run again later.

        The caller has already checked the owner's permission. An archived or unknown item is
        refused, and the comment stays held.
        """
        found = self._snapshot.find(item_key)
        if found is None:
            raise SubmitRefused("not_found")
        file, projected = found
        if projected.item.archived:
            raise SubmitRefused("archived")
        self._outbox.reattach(
            comment_id,
            item_key=item_key,
            target={
                "backend_id": projected.backend_id,
                "file": file,
                "title": projected.item.title,
                "created": projected.created,
            },
            now=self._clock(),
        )

    def _check_limits(self, user: User, item_key: str, existing: int, now: float) -> None:
        s = self._settings
        if self._ledger.count_by_author(user.email, since=now - HOUR) >= s.comment_rate_per_hour:
            raise SubmitRefused("rate_hour")
        if self._ledger.count_by_author(user.email, since=now - DAY) >= s.comment_rate_per_day:
            raise SubmitRefused("rate_day")
        if existing + len(self._outbox.pending_for_item(item_key)) >= s.comment_max_per_item:
            raise SubmitRefused("item_full")
        if self._outbox.waiting_count() >= s.outbox_max_waiting:
            raise SubmitRefused("outbox_full")

    def _unused_id(self) -> str:
        for _ in range(_ID_ATTEMPTS):
            candidate = self._new_id()
            if not self._ledger.authors([candidate]) and self._outbox.get(candidate) is None:
                return candidate
        raise RuntimeError("could not make an unused comment id")
