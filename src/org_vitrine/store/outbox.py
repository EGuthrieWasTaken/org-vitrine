"""The outbox: a durable, typed job queue (design.md decisions 9 and 14).

A comment is accepted only after its row is committed here, with its full text, so nothing the
service says "yes" to is lost to a restart or an outage. The queue is typed so that a later
feature, such as attachments, can add a second kind of job without changing how comments are
stored or written: every read below that is about comments takes ``job_type=JobType.COMMENT`` by
default, so a job of another kind is never mistaken for a comment (it does not count against the
comment limits, show up in a thread or get written by the comment writer). Pass ``job_type=None``
for "any kind", or a name for another kind. ``tests/test_roadmap_seams.py`` holds the proof.

Status machine::

    queued -> applying -> pushed -> confirmed
       ^         |  |        |
       |         |  |        +--> queued          (the note vanished after a later pull)
       +---------+  +--> needs_attention -> queued (the owner reattaches)
                  |                      -> rejected (the owner dismisses)
                  +--> rejected

``confirmed`` and ``rejected`` are final. Confirming a comment drops its text from the row: the
file has it now, and the service keeps no more of it than it needs.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from org_vitrine.store.db import Database


class JobType(StrEnum):
    COMMENT = "comment"


class Status(StrEnum):
    QUEUED = "queued"
    APPLYING = "applying"
    PUSHED = "pushed"
    CONFIRMED = "confirmed"
    NEEDS_ATTENTION = "needs_attention"
    REJECTED = "rejected"


class IllegalTransition(Exception):
    """A status change the machine does not allow."""


_ALLOWED: dict[Status, frozenset[Status]] = {
    Status.QUEUED: frozenset({Status.APPLYING, Status.REJECTED}),
    Status.APPLYING: frozenset(
        {Status.QUEUED, Status.PUSHED, Status.NEEDS_ATTENTION, Status.REJECTED}
    ),
    Status.PUSHED: frozenset({Status.CONFIRMED, Status.QUEUED}),
    Status.NEEDS_ATTENTION: frozenset({Status.QUEUED, Status.REJECTED}),
    Status.CONFIRMED: frozenset(),
    Status.REJECTED: frozenset(),
}
#: Statuses in which the comment has not reached the file yet.
WAITING = (Status.QUEUED, Status.APPLYING, Status.NEEDS_ATTENTION)
#: Statuses in which a comment is still shown to its author as pending.
OPEN = (Status.QUEUED, Status.APPLYING, Status.PUSHED, Status.NEEDS_ATTENTION)
_CODE = re.compile(r"^[a-z0-9_]{1,40}$")
_FINAL_DROPS = ("text",)


@dataclass(frozen=True)
class Job:
    id: int
    comment_id: str
    job_type: str
    status: Status
    item_key: str
    author_email: str
    payload: dict[str, Any]
    attempts: int
    last_error_code: str | None
    created_at: int
    updated_at: int
    confirmed_at: int | None


def _kind_of(stored: str) -> str:
    """A kind this product knows is its ``JobType``; any other is kept as the string it is."""
    try:
        return JobType(stored)
    except ValueError:
        return str(stored)


def _job(row: Any) -> Job:
    return Job(
        id=row["id"],
        comment_id=row["comment_id"],
        job_type=_kind_of(row["job_type"]),
        status=Status(row["status"]),
        item_key=row["item_key"],
        author_email=row["author_email"],
        payload=json.loads(row["payload"]),
        attempts=row["attempts"],
        last_error_code=row["last_error_code"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        confirmed_at=row["confirmed_at"],
    )


def _marks(statuses: tuple[Status, ...]) -> tuple[str, list[str]]:
    return ",".join("?" * len(statuses)), [s.value for s in statuses]


#: The kind of job a read is about. ``None`` means every kind.
Kind = str | None


def _kind(job_type: Kind) -> tuple[str, list[str]]:
    """An SQL condition (with a leading ``AND``) and its parameters, built from constants only."""
    return ("", []) if job_type is None else (" AND job_type = ?", [str(job_type)])


class Outbox:
    def __init__(self, db: Database) -> None:
        self._db = db

    # ---- reading -----------------------------------------------------------------------------

    def get(self, comment_id: str) -> Job | None:
        row = self._db.one("SELECT * FROM outbox WHERE comment_id = ?", (comment_id,))
        return _job(row) if row else None

    def _list(self, where: str, params: list[Any]) -> list[Job]:
        # ``where`` is built only from this module's own constants, never from input.
        rows = self._db.query(f"SELECT * FROM outbox WHERE {where} ORDER BY id", params)  # noqa: S608
        return [_job(r) for r in rows]

    def open_jobs(self, job_type: Kind = JobType.COMMENT) -> list[Job]:
        marks, params = _marks(OPEN)
        kind, extra = _kind(job_type)
        return self._list(f"status IN ({marks}){kind}", [*params, *extra])

    def with_status(self, status: Status, job_type: Kind = JobType.COMMENT) -> list[Job]:
        kind, extra = _kind(job_type)
        return self._list(f"status = ?{kind}", [status.value, *extra])

    def pending_for_item(self, item_key: str, job_type: Kind = JobType.COMMENT) -> list[Job]:
        marks, params = _marks(OPEN)
        kind, extra = _kind(job_type)
        return self._list(
            f"item_key = ? AND status IN ({marks}){kind}", [item_key, *params, *extra]
        )

    def counts(self) -> dict[Status, int]:
        found = dict.fromkeys(Status, 0)
        for row in self._db.query("SELECT status, COUNT(*) AS n FROM outbox GROUP BY status"):
            found[Status(row["status"])] = row["n"]
        return found

    def waiting_count(self, job_type: Kind = JobType.COMMENT) -> int:
        marks, params = _marks(WAITING)
        kind, extra = _kind(job_type)
        row = self._db.one(
            f"SELECT COUNT(*) AS n FROM outbox WHERE status IN ({marks}){kind}",  # noqa: S608
            [*params, *extra],
        )
        return int(row["n"]) if row else 0

    def last_pushed_at(self, job_type: Kind = JobType.COMMENT) -> int | None:
        """When a comment was last written to the repository (any comment still on record)."""
        kind, extra = _kind(job_type)
        row = self._db.one(
            "SELECT MAX(updated_at) AS t FROM outbox "  # noqa: S608
            f"WHERE status IN ('pushed', 'confirmed'){kind}",
            extra,
        )
        return None if row is None or row["t"] is None else int(row["t"])

    def oldest_waiting_age(self, *, now: float, job_type: Kind = JobType.COMMENT) -> int | None:
        marks, params = _marks(WAITING)
        kind, extra = _kind(job_type)
        row = self._db.one(
            f"SELECT MIN(created_at) AS first FROM outbox WHERE status IN ({marks}){kind}",  # noqa: S608
            [*params, *extra],
        )
        return None if row is None or row["first"] is None else int(now) - int(row["first"])

    # ---- writing -----------------------------------------------------------------------------

    def enqueue(
        self,
        *,
        comment_id: str,
        item_key: str,
        author_email: str,
        payload: dict[str, Any],
        now: float,
        job_type: str = JobType.COMMENT,
    ) -> None:
        with self._db.transaction():
            if self.get(comment_id) is not None:
                raise ValueError("this comment id is already in the outbox")
            self._db.execute(
                "INSERT INTO outbox (comment_id, job_type, status, item_key, author_email, "
                "payload, attempts, created_at, updated_at) "
                "VALUES (?, ?, 'queued', ?, ?, ?, 0, ?, ?)",
                (
                    comment_id,
                    str(job_type),
                    item_key,
                    author_email,
                    json.dumps(payload),
                    int(now),
                    int(now),
                ),
            )

    def claim_next(self, *, now: float, job_type: Kind = JobType.COMMENT) -> Job | None:
        """Take the oldest queued job (by default a comment) and mark it ``applying``."""
        kind, extra = _kind(job_type)
        with self._db.transaction():
            row = self._db.one(
                f"SELECT * FROM outbox WHERE status = 'queued'{kind} ORDER BY id LIMIT 1",  # noqa: S608
                extra,
            )
            if row is None:
                return None
            self._db.execute(
                "UPDATE outbox SET status = 'applying', attempts = attempts + 1, "
                "updated_at = ? WHERE id = ?",
                (int(now), row["id"]),
            )
            claimed = self._db.one("SELECT * FROM outbox WHERE id = ?", (row["id"],))
            assert claimed is not None
            return _job(claimed)

    def claim(self, comment_id: str, *, now: float) -> Job | None:
        """Take one named queued job and mark it ``applying``. None if it is not queued."""
        with self._db.transaction():
            changed = self._db.execute(
                "UPDATE outbox SET status = 'applying', attempts = attempts + 1, updated_at = ? "
                "WHERE comment_id = ? AND status = 'queued'",
                (int(now), comment_id),
            )
            return self.get(comment_id) if changed else None

    def transition(
        self,
        comment_id: str,
        to: Status,
        *,
        now: float,
        code: str | None = None,
    ) -> None:
        if code is not None and not _CODE.match(code):
            raise ValueError("an error code is a short word, never backend text")
        with self._db.transaction():
            job = self.get(comment_id)
            if job is None:
                raise KeyError("no such comment")
            if to not in _ALLOWED[job.status]:
                raise IllegalTransition(f"{job.status.value} -> {to.value}")
            payload = job.payload
            confirmed_at = job.confirmed_at
            if to in (Status.CONFIRMED, Status.REJECTED):
                payload = {k: v for k, v in payload.items() if k not in _FINAL_DROPS}
            if to is Status.CONFIRMED:
                confirmed_at = int(now)
            self._db.execute(
                "UPDATE outbox SET status = ?, last_error_code = ?, payload = ?, "
                "confirmed_at = ?, updated_at = ? WHERE comment_id = ?",
                (to.value, code, json.dumps(payload), confirmed_at, int(now), comment_id),
            )

    def recover(self, *, now: float) -> int:
        """After a restart nothing is being applied: put those jobs back in the queue.

        The attempt count is kept. Whether the note was already written is found out by the id
        check before the next write, not by guessing here.
        """
        with self._db.transaction():
            return self._db.execute(
                "UPDATE outbox SET status = 'queued', updated_at = ? WHERE status = 'applying'",
                (int(now),),
            )

    def reattach(
        self, comment_id: str, *, item_key: str, target: dict[str, Any], now: float
    ) -> None:
        """The owner chose an item for a held comment: queue it there. Checks run again."""
        with self._db.transaction():
            job = self.get(comment_id)
            if job is None or job.status is not Status.NEEDS_ATTENTION:
                raise IllegalTransition("only a comment needing attention can be reattached")
            payload = {**job.payload, "target": target}
            self._db.execute(
                "UPDATE outbox SET status = 'queued', item_key = ?, payload = ?, "
                "last_error_code = NULL, updated_at = ? WHERE comment_id = ?",
                (item_key, json.dumps(payload), int(now), comment_id),
            )

    def dismiss(self, comment_id: str, *, now: float) -> None:
        job = self.get(comment_id)
        if job is None or job.status is not Status.NEEDS_ATTENTION:
            raise IllegalTransition("only a comment needing attention can be dismissed")
        self.transition(comment_id, Status.REJECTED, now=now, code="dismissed")

    def purge_confirmed(self, *, now: float, retention_seconds: int) -> int:
        with self._db.transaction():
            return self._db.execute(
                "DELETE FROM outbox WHERE status = 'confirmed' AND confirmed_at <= ?",
                (int(now) - retention_seconds,),
            )
