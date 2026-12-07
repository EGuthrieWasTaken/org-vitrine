"""Forgery protection that works the same under either login provider (design.md decision 3).

Both providers identify a person with a cookie the browser sends on every request, including
requests a hostile page makes on the person's behalf. Every state-changing request therefore
needs two things:

* a token derived by HMAC from the server secret and the verified identity, which a hostile page
  cannot know, and
* proof the request came from this site: ``Sec-Fetch-Site: same-origin``, or an ``Origin`` that
  equals the service's own. A request showing neither is refused.
"""

from __future__ import annotations

import hashlib
import hmac
from urllib.parse import urlsplit

from starlette.requests import Request

FIELD = "csrf_token"
_MIN_SECRET = 32


class CsrfProtector:
    def __init__(self, secret: str) -> None:
        if len(secret) < _MIN_SECRET:
            raise ValueError("the CSRF secret must be at least 32 characters")
        self._secret = secret.encode()

    def token(self, subject: str) -> str:
        message = b"csrf\x00" + subject.strip().lower().encode()
        return hmac.new(self._secret, message, hashlib.sha256).hexdigest()

    def verify(self, subject: str, token: str | None) -> bool:
        if not token or len(token) > 128:
            return False
        return hmac.compare_digest(self.token(subject), token)


def _origin_of(url: str) -> tuple[str, str, int | None] | None:
    parts = urlsplit(url)
    if not parts.scheme or not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    default = {"https": 443, "http": 80}.get(parts.scheme)
    return parts.scheme, parts.hostname.lower(), port if port is not None else default


def same_origin(request: Request, public_base_url: str | None) -> bool:
    """True when the request shows that it came from this site, and nothing says it did not."""
    fetch_site = request.headers.get("sec-fetch-site")
    origin = request.headers.get("origin")
    if fetch_site is None and origin is None:
        return False
    if fetch_site is not None and fetch_site.lower() != "same-origin":
        return False
    if origin is None:
        return True
    shown = _origin_of(origin)
    if shown is None:
        return False
    if public_base_url:
        return shown == _origin_of(public_base_url)
    host = request.headers.get("host")
    if not host:
        return False
    ours = _origin_of(f"{shown[0]}://{host}")
    return shown == ours
