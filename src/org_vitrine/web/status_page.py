"""The owner's status page (progress-view spec): sync, outbox, held comments, counts, boundary.

Everything shown is read from this service's own stores, never from the backend. A code from the
backend is shown only if it is a short word, and the backend's reply is never shown at all.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Form
from fastapi.responses import RedirectResponse, Response
from starlette.requests import Request

from org_vitrine.auth.permissions import Action, User
from org_vitrine.comments.service import SubmitRefused
from org_vitrine.projection.tree import exposure_warning
from org_vitrine.store.outbox import IllegalTransition, Status
from org_vitrine.web import messages, pages
from org_vitrine.web.deps import context_of, require, require_post

router = APIRouter()

AUDIT_LINES = 50
MAX_ITEMS_OFFERED = 500
_COMMENT_ID = re.compile(r"^c-[0-9a-f]{8}$")
_COMMENT = Form(max_length=20)
_ITEM = Form(max_length=64)


def _boundary(report_boundary: str | None, checked: bool) -> tuple[str, bool]:
    """The sentence about the backend's write boundary, and whether it is a warning."""
    if not checked:
        return "The backend has not been checked yet.", False
    if report_boundary is None:
        return messages.WRITE_BOUNDARY_MISSING, False
    if report_boundary == "software":
        return messages.WRITE_BOUNDARY["software"], True
    if report_boundary in messages.WRITE_BOUNDARY:
        return messages.WRITE_BOUNDARY[report_boundary], False
    return messages.WRITE_BOUNDARY_UNKNOWN, False


def _show(
    request: Request, *, notice: str | None = None, error: str | None = None, status: int = 200
) -> Response:
    ctx = context_of(request)
    now = ctx.clock()
    sync = ctx.sync_status.get(now=now)
    meta = ctx.snapshot.meta()
    snap = ctx.snapshot.load()
    report = ctx.backend_info.report
    boundary, boundary_warning = _boundary(
        report.write_boundary if report else None, report is not None
    )
    held = [
        {
            "comment_id": j.comment_id,
            "author": str(j.payload.get("author", "")),
            "text": str(j.payload.get("text", "")),
            "item_title": str((j.payload.get("target") or {}).get("title", "")),
            "reason": messages.ATTENTION_REASONS.get(
                j.last_error_code or "", messages.ATTENTION_DEFAULT
            ),
            "at": j.created_at,
        }
        for j in ctx.outbox.with_status(Status.NEEDS_ATTENTION)
    ]
    options = (
        sorted(
            ((p.item.key, p.item.title) for p in snap.items if not p.item.archived),
            key=lambda pair: pair[1].lower(),
        )[:MAX_ITEMS_OFFERED]
        if snap
        else []
    )
    counts = ctx.outbox.counts()
    return pages.render(
        request,
        "status.html",
        status,
        notice=notice,
        error=error,
        sync=sync,
        steps=messages.OWNER_STEPS[sync.state],
        meta=meta,
        exposure=messages.EXPOSURE_WARNING
        if meta and exposure_warning(visible=meta.visible_count, total=meta.total_count)
        else None,
        outbox=[(s.value.replace("_", " "), counts[s]) for s in Status],
        waiting=ctx.outbox.waiting_count(),
        oldest_age=ctx.outbox.oldest_waiting_age(now=now),
        last_push=ctx.outbox.last_pushed_at(),
        held=held,
        options=options,
        boundary=boundary,
        boundary_warning=boundary_warning,
        problems=list(report.problems) if report else [],
        audit=ctx.audit.recent(AUDIT_LINES),
    )


@router.get("/status")
async def status_page(
    request: Request,
    _user: Annotated[User, Depends(require(Action.VIEW_STATUS))],
    msg: str | None = None,
) -> Response:
    return _show(request, notice=messages.STATUS_NOTICES.get(msg or ""))


@router.post("/status/sync-now")
async def sync_now(
    request: Request, _user: Annotated[User, Depends(require_post(Action.SYNC_NOW))]
) -> Response:
    ctx = context_of(request)
    accepted = ctx.sync_status.request_sync(now=ctx.clock())
    if accepted:
        ctx.wake_sync()
    return RedirectResponse("/status?msg=" + ("sync" if accepted else "sync_wait"), status_code=303)


@router.post("/status/attention/reattach")
async def reattach(
    request: Request,
    user: Annotated[User, Depends(require_post(Action.RESOLVE_ATTENTION))],
    comment_id: Annotated[str, _COMMENT],
    item_key: Annotated[str, _ITEM],
) -> Response:
    ctx = context_of(request)
    if not _COMMENT_ID.match(comment_id):
        return _show(request, error=messages.REATTACH_REFUSED, status=400)
    try:
        ctx.comments.reattach(comment_id, item_key)
    except (SubmitRefused, IllegalTransition):
        return _show(request, error=messages.REATTACH_REFUSED, status=400)
    ctx.audit.record(
        now=ctx.clock(),
        actor=user.email,
        action="comment.reattach",
        detail=f"{comment_id} -> {item_key}",
    )
    ctx.sync_status.nudge(now=ctx.clock(), delay=ctx.nudge_seconds)
    ctx.wake_sync()
    return RedirectResponse("/status?msg=reattached", status_code=303)


@router.post("/status/attention/dismiss")
async def dismiss(
    request: Request,
    user: Annotated[User, Depends(require_post(Action.RESOLVE_ATTENTION))],
    comment_id: Annotated[str, _COMMENT],
) -> Response:
    ctx = context_of(request)
    if not _COMMENT_ID.match(comment_id):
        return _show(request, error=messages.DISMISS_REFUSED, status=400)
    try:
        ctx.outbox.dismiss(comment_id, now=ctx.clock())
    except (KeyError, IllegalTransition):
        return _show(request, error=messages.DISMISS_REFUSED, status=400)
    ctx.audit.record(now=ctx.clock(), actor=user.email, action="comment.dismiss", detail=comment_id)
    return RedirectResponse("/status?msg=dismissed", status_code=303)
