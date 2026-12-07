"""Cloudflare Access: identity from the signed assertion, never from a bare header.

Anything that can reach the origin can forge a header such as
``Cf-Access-Authenticated-User-Email``, so this provider ignores every unsigned value and
verifies the assertion Access adds to each request (design.md decision 3):

* the signature, against a key from the team's published key set, chosen by ``kid``;
* only RS256 (``alg: none`` and HMAC-with-the-public-key tokens are refused before any key is
  looked up);
* the audience tag, the issuer and the validity period, with 30 seconds of leeway;
* an ``email`` claim (a service token has none and is refused).

Keys are cached and refreshed on a timer and when an unknown ``kid`` appears, but never more
often than a floor, successful or not, so a stream of forged key ids cannot turn the service
into a request amplifier. When the key set cannot be fetched, a cached key still verifies and
anything else fails closed. Nothing in the token's own headers (``jku``, ``x5u``) is ever
fetched.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

import httpx
import jwt
from starlette.requests import Request

log = logging.getLogger(__name__)

HEADER = "Cf-Access-Jwt-Assertion"
LEEWAY_SECONDS = 30
MAX_TOKEN_CHARS = 8192
_MAX_KID = 200
_FETCH_TIMEOUT = 5.0


class AccessProvider:
    name = "access"

    def __init__(
        self,
        *,
        team_domain: str,
        audience: str,
        http: httpx.AsyncClient,
        clock: Callable[[], float] = time.monotonic,
        min_refresh_seconds: float = 60.0,
        refresh_after_seconds: float = 3600.0,
    ) -> None:
        if not team_domain:
            raise ValueError("the Access team domain is required")
        if not audience:
            raise ValueError("the Access audience tag is required")
        self._issuer = f"https://{team_domain}"
        self._certs_url = f"{self._issuer}/cdn-cgi/access/certs"
        self._audience = audience
        self._http = http
        self._clock = clock
        self._min_refresh = min_refresh_seconds
        self._refresh_after = refresh_after_seconds
        self._keys: dict[str, Any] = {}
        self._fetched_at: float | None = None
        self._last_attempt: float | None = None
        self._lock = asyncio.Lock()

    async def identify(self, request: Request) -> str | None:
        token = request.headers.get(HEADER)
        if not token:
            return None
        if len(token) > MAX_TOKEN_CHARS:
            return self._reject("too_long")
        try:
            header = jwt.get_unverified_header(token)
        except (jwt.PyJWTError, ValueError):
            return self._reject("malformed")
        if header.get("alg") != "RS256":
            return self._reject("algorithm")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid or len(kid) > _MAX_KID:
            return self._reject("no_key_id")
        key = await self._key_for(kid)
        if key is None:
            return self._reject("unknown_key")
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self._audience,
                issuer=self._issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp"]},
            )
        except (jwt.PyJWTError, ValueError) as exc:
            return self._reject(type(exc).__name__)
        email = claims.get("email")
        if not isinstance(email, str) or not email.strip():
            return self._reject("no_email")
        return email.strip().lower()

    @staticmethod
    def _reject(reason: str) -> None:
        log.info("access_assertion_rejected reason=%s", reason)

    # ---- the published key set -------------------------------------------------------------

    async def _key_for(self, kid: str) -> Any | None:
        now = self._clock()
        if self._fetched_at is None or now - self._fetched_at >= self._refresh_after:
            await self._refresh()
        key = self._keys.get(kid)
        if key is None:
            await self._refresh()
            key = self._keys.get(kid)
        return key

    async def _refresh(self) -> None:
        async with self._lock:
            now = self._clock()
            if self._last_attempt is not None and now - self._last_attempt < self._min_refresh:
                return
            self._last_attempt = now
            try:
                response = await self._http.get(self._certs_url, timeout=_FETCH_TIMEOUT)
                response.raise_for_status()
                keys = self._parse(response.json())
            except (httpx.HTTPError, ValueError):
                log.warning("access_keys_unavailable")
                return
            self._keys = keys
            self._fetched_at = now

    @staticmethod
    def _parse(data: Any) -> dict[str, Any]:
        entries = data.get("keys") if isinstance(data, dict) else None
        keys: dict[str, Any] = {}
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict) or entry.get("kty") != "RSA":
                continue
            kid = entry.get("kid")
            if not isinstance(kid, str) or not kid:
                continue
            try:
                keys[kid] = jwt.PyJWK.from_dict(entry).key
            except (jwt.PyJWTError, ValueError, KeyError, TypeError):
                continue
        return keys
