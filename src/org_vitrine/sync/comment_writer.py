"""Writing queued comments into the org file (design.md decisions 9 and 10).

One comment is a short critical section: pull, find the item, check the id, add the note, commit
that one file, push. Everything runs in the single sync task, so there is no second writer to
coordinate with in this process; git is the only coordination with the owner's laptop.

What keeps it safe:

- The worktree must be clean before the first write. A change the service did not make stops
  everything (``DirtyWorktreeError``, state ``unexpected_changes``) instead of being committed.
  The one exception is a note this service wrote and did not get to commit before a restart.
- The comment id is looked for in the item's logbook before ``org_add_note``, so a retry after a
  crash never writes a second note.
- The commit always carries an explicit path list and a message with only the id.
- The target is the recorded item only if title and ``created`` still match; otherwise a single
  visible item that matches; otherwise the comment is held for the owner. Text is never written
  to an item the service is not sure of.
- Failures that affect the whole cycle (conflict, outside scope, auth, network) leave the
  comment queued and are raised to the worker, which turns them into a state.
- ``reconcile`` confirms a pushed comment once a read shows it in the file, and queues it again
  when it has vanished (for example after the owner merged by hand).
"""

from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import Callable
from typing import Any

from org_vitrine.backend import errors as e
from org_vitrine.backend.models import ItemDetail
from org_vitrine.backend.reader import BackendReader
from org_vitrine.backend.writer import BackendWriter
from org_vitrine.comments.format import build_note, comment_ids_in
from org_vitrine.projection.visibility import VisibilityConfig, is_visible
from org_vitrine.store.outbox import Job, Outbox, Status
from org_vitrine.store.snapshot import Snapshot
from org_vitrine.sync.state import code_of

log = logging.getLogger(__name__)

STALE_RETRIES = 3
PUSH_RETRIES = 3
MAX_PER_DRAIN = 25


class CommentWriter:
    def __init__(
        self,
        *,
        reader: BackendReader,
        writer: BackendWriter,
        outbox: Outbox,
        cfg: VisibilityConfig,
        clock: Callable[[], float] = time.time,
        max_per_drain: int = MAX_PER_DRAIN,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._outbox = outbox
        self._cfg = cfg
        self._clock = clock
        self._max = max_per_drain

    # ---- the queue ---------------------------------------------------------------------------

    async def drain(self) -> int:
        """Write the queued comments, oldest first. Returns how many were pushed."""
        self._outbox.recover(now=self._clock())
        queued = [j.comment_id for j in self._outbox.with_status(Status.QUEUED)][: self._max]
        if not queued:
            return 0
        await self._require_clean_worktree(queued)
        pushed = 0
        for comment_id in queued:
            job = self._outbox.claim(comment_id, now=self._clock())
            if job is None:
                continue
            try:
                pushed += 1 if await self._apply(job) else 0
            except e.BackendError as exc:
                self._requeue(job, code_of(exc))
                raise
            except Exception:
                self._requeue(job, "internal")
                raise
        return pushed

    def _requeue(self, job: Job, code: str) -> None:
        self._outbox.transition(job.comment_id, Status.QUEUED, now=self._clock(), code=code)

    def _hold(self, job: Job, code: str) -> bool:
        self._outbox.transition(
            job.comment_id, Status.NEEDS_ATTENTION, now=self._clock(), code=code
        )
        log.info("comment_held code=%s", code)
        return False

    def _reject(self, job: Job, code: str) -> bool:
        self._outbox.transition(job.comment_id, Status.REJECTED, now=self._clock(), code=code)
        log.warning("comment_rejected code=%s", code)
        return False

    # ---- the clean-worktree precondition -------------------------------------------------------

    async def _require_clean_worktree(self, queued: list[str]) -> None:
        """Stop unless the in-scope worktree is clean, or holds only notes this service wrote.

        A note written just before a restart is committed first, so the pull that follows has a
        clean tree. Anything else in the tree is not this service's and is never committed.
        """
        dirty = await self._dirty_paths()
        if not dirty:
            return
        own = await self._files_with_own_unsaved_notes(queued)
        if not own or not all(any(p.endswith(f) for f in own) for p in dirty):
            raise e.DirtyWorktreeError("dirty_worktree")
        for file, comment_id in own.items():
            with contextlib.suppress(e.NothingToCommitError):
                await self._writer.git_commit(f"Add advisor comment {comment_id}", [file])
        if await self._dirty_paths():
            raise e.DirtyWorktreeError("dirty_worktree")

    async def _dirty_paths(self) -> list[str]:
        status = await self._reader.git_status()
        changes = status.get("changes") or []
        return [
            str(c.get("path", ""))
            for c in changes
            if isinstance(c, dict) and c.get("in_scope", True)
        ]

    async def _files_with_own_unsaved_notes(self, queued: list[str]) -> dict[str, str]:
        """``{file: first comment id}`` for queued comments whose note is already in the clone."""
        files: dict[str, str] = {}
        for comment_id in queued:
            job = self._outbox.get(comment_id)
            if job is None or job.attempts == 0:
                continue  # never tried, so it cannot have written anything
            target = job.payload.get("target") or {}
            try:
                detail = await self._reader.get_item(target["backend_id"], file=target["file"])
            except (e.NotFoundError, KeyError):
                continue
            if comment_id in comment_ids_in(detail.notes):
                files.setdefault(str(target["file"]), comment_id)
        return files

    # ---- one comment -------------------------------------------------------------------------

    async def _apply(self, job: Job) -> bool:
        payload = job.payload
        target: dict[str, Any] = payload.get("target") or {}
        try:
            note = build_note(job.comment_id, payload["author"], payload["role"], payload["text"])
            file = str(target["file"])
        except (KeyError, ValueError):
            return self._reject(job, "invalid_note")

        await self._pull()
        for _ in range(STALE_RETRIES + 1):
            detail = await self._resolve(target)
            if detail is None:
                return self._hold(job, "target_unsure")
            if job.comment_id in comment_ids_in(detail.notes):
                break  # an earlier attempt already wrote it
            try:
                result = await self._writer.add_note(
                    detail.item.id, detail.item.rev, note, file=file
                )
            except e.StaleError:
                continue  # re-read, check identity and visibility again, never overwrite
            except e.NotFoundError:
                continue  # moved between the read and the write: resolve again
            except e.UnsafeStructureError:
                return self._reject(job, "unsafe_structure")
            file = result.file or file
            break
        else:
            self._requeue(job, "stale")
            return False

        with contextlib.suppress(e.NothingToCommitError):  # an earlier attempt committed it
            await self._writer.git_commit(f"Add advisor comment {job.comment_id}", [file])

        for attempt in range(PUSH_RETRIES + 1):
            try:
                await self._writer.git_push()
                break
            except (e.NonFastForwardError, e.StaleRemoteError):
                if attempt == PUSH_RETRIES:
                    self._requeue(job, "push_retry")
                    return False
                await self._pull()

        self._outbox.transition(job.comment_id, Status.PUSHED, now=self._clock())
        return True

    async def _pull(self) -> None:
        try:
            await self._writer.git_pull()
        except e.DivergedError:
            # An unpushed commit of the service's own: replay it over the owner's changes.
            await self._writer.git_pull("rebase")

    # ---- which item (design.md decision 10) --------------------------------------------------

    async def _resolve(self, target: dict[str, Any]) -> ItemDetail | None:
        file = str(target["file"])
        detail: ItemDetail | None = None
        try:
            detail = await self._reader.get_item(str(target["backend_id"]), file=file)
        except e.NotFoundError:
            detail = None
        if detail is None or not self._same_item(detail, target):
            detail = await self._relocate(target)
        if detail is None:
            return None
        item = detail.item
        if not is_visible(item.tags, item.inherited_tags, self._cfg):
            return None
        return detail

    @staticmethod
    def _same_item(detail: ItemDetail, target: dict[str, Any]) -> bool:
        return detail.item.title == target.get("title") and detail.item.created == target.get(
            "created"
        )

    async def _relocate(self, target: dict[str, Any]) -> ItemDetail | None:
        """A single visible item with the recorded title and ``created``, else none."""
        file = str(target["file"])
        listing = await self._reader.list_items(file=file, tags=[self._cfg.shared_tag])
        matches = [
            r
            for r in listing.items
            if r.title == target.get("title")
            and r.created == target.get("created")
            and is_visible(r.tags, r.inherited_tags, self._cfg)
        ]
        if len(matches) != 1:
            return None
        try:
            return await self._reader.get_item(matches[0].id, file=file)
        except e.NotFoundError:
            return None

    # ---- after a read ------------------------------------------------------------------------

    def reconcile(self, snapshot: Snapshot | None) -> None:
        """Confirm pushed comments the read shows, and queue the ones that vanished.

        Nothing is decided from an incomplete read, and not from one that finished before the
        push. A comment re-queued by mistake is harmless: the id check finds the note and
        writes nothing.
        """
        if snapshot is None or not snapshot.meta.complete:
            return
        present = {c.comment_id for p in snapshot.items for c in p.item.comments}
        for job in self._outbox.with_status(Status.PUSHED):
            if job.comment_id in present:
                self._outbox.transition(job.comment_id, Status.CONFIRMED, now=self._clock())
            elif snapshot.meta.synced_at >= job.updated_at:
                self._outbox.transition(
                    job.comment_id, Status.QUEUED, now=self._clock(), code="missing_after_pull"
                )
