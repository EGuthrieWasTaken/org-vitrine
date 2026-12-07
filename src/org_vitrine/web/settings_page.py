"""The owner-only settings page: people, roles, display names and the audit list."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, Form
from fastapi.responses import RedirectResponse, Response
from starlette.requests import Request

from org_vitrine.auth.people import PeopleError
from org_vitrine.auth.permissions import Action, Role, User
from org_vitrine.web import pages
from org_vitrine.web.deps import context_of, require, require_post

router = APIRouter()

AUDIT_LINES = 50
NOTICES = {
    "added": "The person was added.",
    "role": "The role was changed.",
    "name": "The display name was changed.",
    "removed": "The person was removed.",
}


@dataclass(frozen=True)
class InviteShown:
    """A new invitation link, shown once, in the response to the form that made it."""

    email: str
    link: str


_EMAIL = Form(max_length=320)
_NAME = Form(max_length=200)
_ROLE = Form(max_length=20)


def _show(
    request: Request,
    *,
    notice: str | None = None,
    error: str | None = None,
    form: dict[str, str] | None = None,
    invite: InviteShown | None = None,
    status: int = 200,
) -> Response:
    ctx = context_of(request)
    owner = ctx.people.lookup(ctx.settings.owner_email)
    assert owner is not None
    pending = (
        {p.email: p.expires_at for p in ctx.accounts.invitations.pending()}
        if ctx.accounts is not None
        else {}
    )
    return pages.render(
        request,
        "settings.html",
        status,
        owner=owner,
        people=ctx.people.list(),
        audit=ctx.audit.recent(AUDIT_LINES),
        notice=notice,
        error=error,
        accounts=ctx.accounts is not None,
        ttl_hours=ctx.settings.accounts_invite_ttl_hours,
        pending=pending,
        invite=invite,
        form={"email": "", "display_name": "", "role": "commenter", **(form or {})},
    )


def _role(value: str) -> Role:
    try:
        return Role(value)
    except ValueError:
        raise PeopleError("Choose the role commenter or viewer.") from None


@router.get("/settings")
async def settings_page(
    request: Request,
    _user: Annotated[User, Depends(require(Action.MANAGE_ROLES))],
    msg: str | None = None,
) -> Response:
    return _show(request, notice=NOTICES.get(msg or ""))


@router.post("/settings/people/add")
async def add_person(
    request: Request,
    user: Annotated[User, Depends(require_post(Action.MANAGE_ROLES))],
    email: Annotated[str, _EMAIL],
    display_name: Annotated[str, _NAME],
    role: Annotated[str, _ROLE],
) -> Response:
    try:
        context_of(request).people.add(
            actor=user.email, email=email, display_name=display_name, role=_role(role)
        )
    except PeopleError as exc:
        form = {"email": email, "display_name": display_name, "role": role}
        return _show(request, error=str(exc), form=form, status=400)
    return RedirectResponse("/settings?msg=added", status_code=303)


@router.post("/settings/people/role")
async def change_role(
    request: Request,
    user: Annotated[User, Depends(require_post(Action.MANAGE_ROLES))],
    email: Annotated[str, _EMAIL],
    role: Annotated[str, _ROLE],
) -> Response:
    try:
        context_of(request).people.set_role(actor=user.email, email=email, role=_role(role))
    except PeopleError as exc:
        return _show(request, error=str(exc), status=400)
    return RedirectResponse("/settings?msg=role", status_code=303)


@router.post("/settings/people/name")
async def change_name(
    request: Request,
    user: Annotated[User, Depends(require_post(Action.MANAGE_ROLES))],
    email: Annotated[str, _EMAIL],
    display_name: Annotated[str, _NAME],
) -> Response:
    try:
        context_of(request).people.set_display_name(
            actor=user.email, email=email, display_name=display_name
        )
    except PeopleError as exc:
        return _show(request, error=str(exc), status=400)
    return RedirectResponse("/settings?msg=name", status_code=303)


@router.post("/settings/people/remove")
async def remove_person(
    request: Request,
    user: Annotated[User, Depends(require_post(Action.MANAGE_ROLES))],
    email: Annotated[str, _EMAIL],
) -> Response:
    try:
        context_of(request).people.remove(actor=user.email, email=email)
    except PeopleError as exc:
        return _show(request, error=str(exc), status=400)
    return RedirectResponse("/settings?msg=removed", status_code=303)
