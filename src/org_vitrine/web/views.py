"""The list and item pages, built from the snapshot (progress-view spec).

Handlers read only the snapshot, never the backend, so a page cannot be slowed or broken by it.
Every value a template shows comes from ``PublicItem`` or from fixed text, and Jinja escapes it.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from starlette.requests import Request
from starlette.responses import Response

from org_vitrine.auth.permissions import Action, Role, User, can
from org_vitrine.comments.audience import visible_comments
from org_vitrine.projection.tree import Tree, build_tree
from org_vitrine.store.snapshot import Snapshot
from org_vitrine.web import pages
from org_vitrine.web.context import AppContext
from org_vitrine.web.deps import context_of, require
from org_vitrine.web.freshness_view import notice_for

router = APIRouter()


def _tree(snapshot: Snapshot) -> Tree:
    live = [p for p in snapshot.items if not p.item.archived]
    archived = [p for p in snapshot.items if p.item.archived]
    return build_tree(live, archived, today=snapshot.meta.today)


def _not_found(request: Request) -> Response:
    return pages.render(request, *pages.NOT_FOUND, fixed=True)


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
    snapshot = ctx.snapshot.load()
    notice = notice_for(ctx, user)
    if snapshot is None:
        return pages.render(request, "list.html", notice=notice, tree=None, groups=[], empty=False)
    tree = _tree(snapshot)
    nothing = not snapshot.items
    return pages.render(
        request,
        "list.html",
        notice=notice,
        tree=tree,
        groups=_archived_groups(snapshot, tree),
        empty=nothing and snapshot.meta.complete,
    )


def _comments(ctx: AppContext, user: User, key: str, tree: Tree) -> tuple[bool, tuple[object, ...]]:
    """(whether to show a comment section at all, the comments this person may see)."""
    if user.role is Role.VIEWER and not ctx.settings.viewer_sees_comments:
        return False, ()
    item = tree.items[key]
    authors = ctx.ledger.authors(c.comment_id for c in item.comments)
    shown = visible_comments(
        user,
        item.comments,
        viewer_sees_comments=ctx.settings.viewer_sees_comments,
        scope=ctx.settings.comment_thread_scope,
        authors=authors,
    )
    return True, shown


@router.get("/items/{key}")
async def item_page(
    request: Request, key: str, user: Annotated[User, Depends(require(Action.VIEW))]
) -> Response:
    ctx = context_of(request)
    snapshot = ctx.snapshot.load()
    if snapshot is None:
        return _not_found(request)
    tree = _tree(snapshot)
    item = tree.items.get(key)
    if item is None:
        return _not_found(request)
    show_comments, comments = _comments(ctx, user, key, tree)
    parent = item.parent_key if item.parent_key in tree.items else None
    if parent is None:
        parent = next((k for k, kids in tree.archived_children.items() if key in kids), None)
    return pages.render(
        request,
        "item.html",
        notice=notice_for(ctx, user),
        tree=tree,
        item=item,
        parent=tree.items[parent] if parent else None,
        children=tree.children.get(key, ()),
        archived_children=tree.archived_children.get(key, ()),
        item_progress=tree.progress.get(key),
        overdue=key in tree.overdue,
        show_comments=show_comments,
        comments=comments,
        can_comment=can(user, Action.COMMENT, item),
    )
