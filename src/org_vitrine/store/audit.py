"""Who did what and when. Details are short fixed phrases, never secrets or item text."""

from __future__ import annotations

from dataclasses import dataclass

from org_vitrine.store.db import Database

MAX_DETAIL = 500


@dataclass(frozen=True)
class AuditEvent:
    at: int
    actor: str
    action: str
    detail: str


class AuditLog:
    def __init__(self, db: Database) -> None:
        self._db = db

    def record(self, *, now: float, actor: str, action: str, detail: str = "") -> None:
        self._db.execute(
            "INSERT INTO audit (at, actor, action, detail) VALUES (?, ?, ?, ?)",
            (int(now), actor, action, detail[:MAX_DETAIL]),
        )

    def recent(self, limit: int) -> list[AuditEvent]:
        rows = self._db.query(
            "SELECT at, actor, action, detail FROM audit ORDER BY id DESC LIMIT ?", (limit,)
        )
        return [AuditEvent(r["at"], r["actor"], r["action"], r["detail"]) for r in rows]
