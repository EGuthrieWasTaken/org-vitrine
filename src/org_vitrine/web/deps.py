"""Request dependencies: who is this, may they, and is this request genuine.

A route that changes state uses ``require_post``, which checks the forgery token and the
same-origin proof as well as the role. ``tests/test_web_foundation.py`` fails when any route that
is not a GET lacks the check.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends
from starlette.requests import Request

from org_vitrine.auth.csrf import FIELD, same_origin
from org_vitrine.auth.permissions import Action, User, can
from org_vitrine.web import pages
from org_vitrine.web.context import AppContext


class Refuse(Exception):
    """Stop the request and show a fixed page."""

    def __init__(self, page: tuple[str, int]) -> None:
        self.template, self.status = page
        super().__init__(self.template)


def context_of(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


async def authenticate(request: Request) -> User:
    """Identify the caller with the configured provider, then look their role up *now*.

    The role is read from the table on every request, so removing a person takes effect on
    their next request even while their token or session is still valid.
    """
    ctx = context_of(request)
    email = await ctx.provider.identify(request)
    if email is None:
        raise Refuse(pages.UNAUTHENTICATED)
    user = ctx.people.lookup(email)
    if user is None:
        raise Refuse(pages.REFUSAL)  # verified, but no role: no access by default
    request.state.user = user
    return user


async def verify_csrf(request: Request, user: Annotated[User, Depends(authenticate)]) -> None:
    ctx = context_of(request)
    if not same_origin(request, ctx.settings.public_base_url):
        raise Refuse(pages.FORGERY)
    form = await request.form()
    token = form.get(FIELD)
    if not isinstance(token, str) or not ctx.csrf.verify(user.email, token):
        raise Refuse(pages.FORGERY)


def require(action: Action | None) -> Callable[..., Awaitable[User]]:
    """A dependency for a read-only route: the caller must hold a role that allows ``action``."""

    async def dependency(user: Annotated[User, Depends(authenticate)]) -> User:
        if action is not None and not _allowed(user, action):
            raise Refuse(pages.REFUSAL)
        return user

    return dependency


def require_post(action: Action | None) -> Callable[..., Awaitable[User]]:
    """A dependency for a state-changing route: role, forgery token and same-origin proof."""

    async def dependency(
        user: Annotated[User, Depends(authenticate)],
        _genuine: Annotated[None, Depends(verify_csrf)],
    ) -> User:
        if action is not None and not _allowed(user, action):
            raise Refuse(pages.REFUSAL)
        return user

    return dependency


def _allowed(user: User, action: Action) -> bool:
    """Role-level check. Item-specific checks (commenting) call ``can`` again with the item."""
    return can(user, action, any_item=True)
