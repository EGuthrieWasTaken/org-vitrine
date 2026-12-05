"""The list and item pages, built from the snapshot (progress-view spec).

Handlers read only the snapshot, never the backend, so a page cannot be slowed or broken by it.
Every value a template shows comes from ``PublicItem`` or from fixed text, and Jinja escapes it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, Form
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from org_vitrine.auth.permissions import Action, Role, User, can
from org_vitrine.comments.audience import visible_comments
from org_vitrine.comments.service import SubmitRefused
from org_vitrine.projection.model import PublicComment, PublicItem
from org_vitrine.projection.tree import Tree, build_tree
from org_vitrine.store.outbox import Status
from org_vitrine.store.snapshot import Snapshot
from org_vitrine.sync.state import CONTRACT_MISMATCH, SyncState
from org_vitrine.web import messages, pages
from org_vitrine.web.context import AppContext
from org_vitrine.web.deps import context_of, require, require_post
from org_vitrine.web.freshness_view import notice_for

router = APIRouter()


def _tree(snapshot: Snapshot) -> Tree:
    live = [p for p in snapshot.items if not p.item.archived]
    archived = [p for p in snapshot.items if p.item.archived]
    return build_tree(live, archived, today=snapshot.meta.today)


def _not_found(request: Request) -> Response:
    return pages.render(request, *pages.NOT_FOUND, fixed=True)


def _withheld(ctx: AppContext, user: User) -> bool:
    """Whether this person is shown no data at all.

    A backend that does not match the settings may be misparsed (org-backend-boundary spec), so
    only the owner, who is told why, sees what an earlier run left in the snapshot. Any other
    failure, a missing task file or a refused Host header included, keeps the last good data with
    a warning.
    """
    if user.role is Role.OWNER:
        return False
    status = ctx.sync_status.get(now=ctx.clock())
    return status.state is SyncState.MISCONFIGURED and status.last_error_code == CONTRACT_MISMATCH


def _archived_groups(snapshot: Snapshot, tree: Tree) -> list[tuple[str, tuple[str, ...]]]:
    """Archived items that belong to a visible project, in the order the projects are listed."""
    return [
        (p.item.key, tree.archived_children[p.item.key])
        for p in snapshot.items
        if p.item.key in tree.archived_children
    ]


@router.get("/")
async def index(request: Request, user: Annotated[User, Depends(require(Action.VIEW))]) -> Response:
    ctx = context_of(request)
    notice = notice_for(ctx, user)
    if _withheld(ctx, user):
        return pages.render(
            request, "list.html", notice=notice, tree=None, groups=[], empty=False, withheld=True
        )
    snapshot = ctx.snapshot.load()
    if snapshot is None:
        return pages.render(
            request, "list.html", notice=notice, tree=None, groups=[], empty=False, withheld=False
        )
    tree = _tree(snapshot)
    nothing = not snapshot.items
    return pages.render(
        request,
        "list.html",
        notice=notice,
        tree=tree,
        groups=_archived_groups(snapshot, tree),
        empty=nothing and snapshot.meta.complete,
        withheld=False,
    )


@dataclass(frozen=True)
class ThreadEntry:
    comment: PublicComment
    #: Fixed words for a comment not yet in the file; None for one that is.
    label: str | None


# Larger than any comment the limits allow, so the limits (and their friendly messages) decide.
RAW_TEXT_LIMIT = 20_000


def _thread(ctx: AppContext, user: User, item: PublicItem) -> tuple[bool, tuple[ThreadEntry, ...]]:
    """(whether the page has a comment section at all, the entries this person may see)."""
    if user.role is Role.VIEWER and not ctx.settings.viewer_sees_comments:
        return False, ()
    in_file = {c.comment_id for c in item.comments}
    labels: dict[str, str] = {}
    pending: list[PublicComment] = []
    for job in ctx.outbox.pending_for_item(item.key):
        text = job.payload.get("text")
        if job.comment_id in in_file or not isinstance(text, str):
            continue  # the file already shows it, or its text has been dropped
        labels[job.comment_id] = (
            "Waiting for the owner" if job.status is Status.NEEDS_ATTENTION else "Pending"
        )
        pending.append(
            PublicComment(
                job.comment_id,
                str(job.payload.get("author", "")),
                str(job.payload.get("role", "")),
                None,
                tuple(text.split("\n")),
                pending=True,
            )
        )
    every = (*item.comments, *pending)
    shown = visible_comments(
        user,
        every,
        viewer_sees_comments=ctx.settings.viewer_sees_comments,
        scope=ctx.settings.comment_thread_scope,
        authors=ctx.ledger.authors(c.comment_id for c in every),
    )
    return True, tuple(ThreadEntry(c, labels.get(c.comment_id)) for c in shown)


def _item_page(
    request: Request,
    user: User,
    key: str,
    *,
    status: int = 200,
    notice: str | None = None,
    error: str | None = None,
    draft: str = "",
) -> Response:
    ctx = context_of(request)
    snapshot = None if _withheld(ctx, user) else ctx.snapshot.load()
    if snapshot is None:
        return _not_found(request)
    tree = _tree(snapshot)
    item = tree.items.get(key)
    if item is None:
        if ctx.snapshot.was_published(key):  # renamed or refiled: its address changed
            return pages.render(request, *pages.MOVED, fixed=True)
        return _not_found(request)
    show_comments, thread = _thread(ctx, user, item)
    parent = item.parent_key if item.parent_key in tree.items else None
    if parent is None:
        parent = next((k for k, kids in tree.archived_children.items() if key in kids), None)
    return pages.render(
        request,
        "item.html",
        status,
        notice=notice_for(ctx, user),
        tree=tree,
        item=item,
        parent=tree.items[parent] if parent else None,
        children=tree.children.get(key, ()),
        archived_children=tree.archived_children.get(key, ()),
        item_progress=tree.progress.get(key),
        overdue=key in tree.overdue,
        show_comments=show_comments,
        thread=thread,
        can_comment=can(user, Action.COMMENT, item),
        max_chars=ctx.settings.comment_max_chars,
        message=notice_text(notice),
        error=error,
        draft=draft,
    )


def notice_text(code: str | None) -> str | None:
    return messages.COMMENT_SENT if code == "sent" else None


@router.get("/items/{key}")
async def item_page(
    request: Request,
    key: str,
    user: Annotated[User, Depends(require(Action.VIEW))],
    msg: str | None = None,
) -> Response:
    return _item_page(request, user, key, notice=msg)


@router.post("/items/{key}/comments")
async def post_comment(
    request: Request,
    key: str,
    user: Annotated[User, Depends(require_post(Action.COMMENT))],
    text: Annotated[str, Form(max_length=RAW_TEXT_LIMIT)],
) -> Response:
    ctx = context_of(request)
    if _withheld(ctx, user):
        return _not_found(request)
    try:
        ctx.comments.submit(user, key, text)
        ctx.sync_status.nudge(now=ctx.clock(), delay=ctx.nudge_seconds)
        ctx.wake_sync()
    except SubmitRefused as refused:
        if refused.code == "not_found":
            return _not_found(request)
        if refused.code == "not_allowed":
            return pages.render(request, *pages.REFUSAL, fixed=True)
        return _item_page(
            request,
            user,
            key,
            status=400,
            error=messages.comment_refusal(refused.code, ctx.settings),
            draft=text,
        )
    return RedirectResponse(f"/items/{key}?msg=sent#comments", status_code=303)
