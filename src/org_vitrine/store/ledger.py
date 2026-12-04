"""The permanent record of who wrote each comment (advisor-comments spec).

A comment in the org file names its author by display name only. To show a non-owner just their
own comments, the service keeps the id of each comment it accepted with the author's email. The
record is append-only: there is no way to change or delete an entry, so renaming a person or
removing a note from the file never changes who a comment belongs to.
"""

from __future__ import annotations

from collections.abc import Iterable

from org_vitrine.store.db import Database

_CHUNK = 500  # stays well under SQLite's limit on bound parameters


class CommentLedger:
    def __init__(self, db: Database) -> None:
        self._db = db

    def record(self, comment_id: str, author_email: str, item_key: str, *, now: float) -> None:
        """Remember the author of a comment. The first record for an id is the only one kept."""
        self._db.execute(
            "INSERT OR IGNORE INTO comment_ledger (comment_id, author_email, item_key, created_at) "
            "VALUES (?, ?, ?, ?)",
            (comment_id, author_email, item_key, int(now)),
        )

    def authors(self, comment_ids: Iterable[str]) -> dict[str, str]:
        """``{comment id: author email}`` for the ids the ledger knows."""
        ids = list(dict.fromkeys(comment_ids))
        found: dict[str, str] = {}
        for start in range(0, len(ids), _CHUNK):
            chunk = ids[start : start + _CHUNK]
            marks = ",".join("?" * len(chunk))
            rows = self._db.query(
                f"SELECT comment_id, author_email FROM comment_ledger "  # noqa: S608
                f"WHERE comment_id IN ({marks})",
                tuple(chunk),
            )
            found.update({r["comment_id"]: r["author_email"] for r in rows})
        return found

    def count_by_author(self, author_email: str, *, since: float) -> int:
        """How many comments this person has had accepted since ``since`` (a timestamp)."""
        row = self._db.one(
            "SELECT COUNT(*) AS n FROM comment_ledger WHERE author_email = ? AND created_at >= ?",
            (author_email, int(since)),
        )
        return int(row["n"]) if row else 0
