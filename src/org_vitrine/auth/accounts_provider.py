"""The app-managed accounts login provider: a session cookie in, a verified email out.

The cookie is ``__Host-`` prefixed (so a browser sends it only to this exact host, over https,
and refuses one set by a sibling host), ``Secure``, ``HttpOnly`` and ``SameSite=Lax``.
"""

from __future__ import annotations

import ipaddress

from starlette.requests import Request
from starlette.responses import Response

from org_vitrine.auth.sessions import SessionStore

COOKIE = "__Host-session"
LOGIN_PATH = "/login"


class AccountsProvider:
    name = "accounts"
    login_path = LOGIN_PATH

    def __init__(self, sessions: SessionStore) -> None:
        self._sessions = sessions

    async def identify(self, request: Request) -> str | None:
        value = request.cookies.get(COOKIE)
        if not value:
            return None
        return self._sessions.lookup(value)


def set_session_cookie(response: Response, identifier: str, *, max_age: int) -> None:
    response.set_cookie(
        COOKIE,
        identifier,
        max_age=max_age,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")


def client_address(request: Request, trusted_header: str | None) -> str:
    """The address to count failed logins against.

    A proxy header is believed only when the deployment names it as trusted (the tunnel sets it,
    the browser cannot). Otherwise the address of the connection is used and the header is
    ignored, so a visitor cannot choose which address is counted by sending one.
    """
    if trusted_header:
        shown = request.headers.get(trusted_header)
        if shown:
            last = shown.split(",")[-1].strip()  # a proxy appends; the end is the proxy's word
            try:
                return str(ipaddress.ip_address(last))
            except ValueError:
                pass
    return request.client.host if request.client else "unknown"
