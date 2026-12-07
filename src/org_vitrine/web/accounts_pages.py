"""Login, logout, accepting an invitation, and the owner's invitation forms.

These routes exist only when the deployment uses the app-managed accounts provider. The
forms a person submits before they are signed in check only that the request came from this
site (``verify_same_origin``); every other form uses ``require_post``.
"""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Form
from fastapi.responses import RedirectResponse, Response
from starlette.requests import Request

from org_vitrine.auth.accounts import AcceptError, AccountService, Enrollment, InvitationInvalid
from org_vitrine.auth.accounts_provider import (
    COOKIE,
    clear_session_cookie,
    client_address,
    set_session_cookie,
)
from org_vitrine.auth.passwords import MIN_LENGTH
from org_vitrine.auth.people import PeopleError
from org_vitrine.auth.permissions import Action, User
from org_vitrine.web import messages, pages
from org_vitrine.web.deps import context_of, require_post, verify_same_origin
from org_vitrine.web.settings_page import InviteShown, _role, _show

router = APIRouter()

_EMAIL = Form(max_length=320)
_NAME = Form(max_length=200)
_ROLE = Form(max_length=20)
_SECRET = Form(max_length=2000)
#: Hashing a password takes memory, so only a few run at once however many arrive.
HASHING_AT_ONCE = 2


def accounts_of(request: Request) -> AccountService:
    accounts = context_of(request).accounts
    assert accounts is not None  # these routes are only added when it exists
    return accounts


def _gate(request: Request) -> asyncio.Semaphore:
    gate: asyncio.Semaphore | None = getattr(request.app.state, "hash_gate", None)
    if gate is None:
        gate = request.app.state.hash_gate = asyncio.Semaphore(HASHING_AT_ONCE)
    return gate


async def _blocking(request: Request, call, *args, **kwargs):  # type: ignore[no-untyped-def]
    """Run work that hashes a password off the event loop, a few at a time."""
    async with _gate(request):
        return await asyncio.to_thread(call, *args, **kwargs)


def _signed_in(request: Request, session: str, to: str = "/") -> Response:
    ctx = context_of(request)
    response = RedirectResponse(to, status_code=303)
    set_session_cookie(response, session, max_age=ctx.settings.accounts_session_max_days * 86400)
    return response


# ---- login and logout -------------------------------------------------------------------------


def _login_page(
    request: Request, *, status: int = 200, error: str | None = None, wait: int = 0
) -> Response:
    response = pages.render(
        request,
        "login.html",
        status,
        error=error,
        require_code=accounts_of(request).require_totp,
    )
    if wait:
        response.headers["Retry-After"] = str(wait)
    return response


@router.get("/login")
async def login_form(request: Request) -> Response:
    return _login_page(request)


@router.post("/login", dependencies=[Depends(verify_same_origin)])
async def login(
    request: Request,
    email: Annotated[str, _EMAIL],
    password: Annotated[str, _SECRET],
    code: Annotated[str, Form(max_length=64)] = "",
) -> Response:
    ctx = context_of(request)
    result = await _blocking(
        request,
        accounts_of(request).login,
        email=email,
        password=password,
        code=code,
        address=client_address(request, ctx.settings.trusted_ip_header),
        previous_session=request.cookies.get(COOKIE),
    )
    if result.status == "ok":
        assert result.session is not None
        return _signed_in(request, result.session)
    if result.status == "wait":
        return _login_page(request, status=429, error=messages.LOGIN_WAIT, wait=result.wait_seconds)
    return _login_page(request, status=401, error=messages.LOGIN_FAILED)


@router.post("/logout")
async def logout(request: Request, _user: Annotated[User, Depends(require_post(None))]) -> Response:
    session = request.cookies.get(COOKIE)
    if session:
        accounts_of(request).logout(session)
    response = RedirectResponse("/login", status_code=303)
    clear_session_cookie(response)
    return response


# ---- accepting an invitation ------------------------------------------------------------------


def _invalid(request: Request) -> Response:
    return pages.render(request, *pages.INVITATION_INVALID, fixed=True)


def _password_page(
    request: Request, token: str, email: str, *, status: int = 200, error: str | None = None
) -> Response:
    return pages.render(
        request, "accept.html", status, email=email, token=token, min_length=MIN_LENGTH, error=error
    )


def _enroll_page(
    request: Request, token: str, enrollment: Enrollment, *, error: str | None = None
) -> Response:
    return pages.render(
        request,
        "enroll.html",
        400 if error else 200,
        token=token,
        secret=enrollment.secret,
        uri=enrollment.uri,
        error=error,
    )


@router.get("/accept/{token}")
async def accept_form(request: Request, token: str) -> Response:
    invitation = accounts_of(request).open_invitation(token)
    if invitation is None:
        return _invalid(request)
    return _password_page(request, token, invitation.email)


@router.post("/accept/{token}", dependencies=[Depends(verify_same_origin)])
async def accept(
    request: Request,
    token: str,
    password: Annotated[str, _SECRET],
    confirm: Annotated[str, _SECRET],
) -> Response:
    accounts = accounts_of(request)
    invitation = accounts.open_invitation(token)
    if invitation is None:
        return _invalid(request)
    try:
        accepted = await _blocking(request, accounts.set_password, token, password, confirm)
    except InvitationInvalid:
        return _invalid(request)
    except AcceptError as exc:
        return _password_page(request, token, invitation.email, status=400, error=str(exc))
    if accepted.session is not None:
        return _signed_in(request, accepted.session)
    assert accepted.enrollment is not None
    return _enroll_page(request, token, accepted.enrollment)


@router.post("/accept/{token}/confirm", dependencies=[Depends(verify_same_origin)])
async def confirm(
    request: Request, token: str, code: Annotated[str, Form(max_length=64)]
) -> Response:
    accounts = accounts_of(request)
    try:
        session = accounts.confirm_code(token, code)
    except InvitationInvalid:
        return _invalid(request)
    if session is not None:
        return _signed_in(request, session)
    pending = accounts.pending_enrollment(token)
    if pending is None:
        return _invalid(request)
    return _enroll_page(request, token, pending, error=messages.CODE_WRONG)


# ---- the owner's forms ------------------------------------------------------------------------


@router.post("/settings/accounts/invite")
async def invite(
    request: Request,
    user: Annotated[User, Depends(require_post(Action.MANAGE_ROLES))],
    email: Annotated[str, _EMAIL],
    display_name: Annotated[str, _NAME],
    role: Annotated[str, _ROLE],
) -> Response:
    accounts = accounts_of(request)
    try:
        token = accounts.invite(
            actor=user.email, email=email, display_name=display_name, role=_role(role)
        )
    except PeopleError as exc:
        form = {"email": email, "display_name": display_name, "role": role}
        return _show(request, error=str(exc), form=form, status=400)
    return _show(request, invite=InviteShown(email.strip().lower(), accounts.link_for(token)))


@router.post("/settings/accounts/reissue")
async def reissue(
    request: Request,
    user: Annotated[User, Depends(require_post(Action.MANAGE_ROLES))],
    email: Annotated[str, _EMAIL],
) -> Response:
    accounts = accounts_of(request)
    try:
        token = accounts.reissue(actor=user.email, email=email)
    except PeopleError as exc:
        return _show(request, error=str(exc), status=400)
    return _show(request, invite=InviteShown(email.strip().lower(), accounts.link_for(token)))
