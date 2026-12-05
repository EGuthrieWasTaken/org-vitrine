"""Generates Cloudflare-Access-shaped signed tokens and a fake key-set endpoint for tests."""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.requests import Request

TEAM = "team.cloudflareaccess.com"
AUD = "a" * 64
ISS = f"https://{TEAM}"


def new_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwk_for(key: rsa.RSAPrivateKey, kid: str) -> dict[str, Any]:
    data = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    data.update({"kid": kid, "alg": "RS256", "use": "sig"})
    return dict(data)


def private_pem(key: rsa.RSAPrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def public_pem(key: rsa.RSAPrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def claims(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    base: dict[str, Any] = {
        "aud": [AUD],
        "email": "Advisor@Example.org",
        "iss": ISS,
        "iat": now - 5,
        "nbf": now - 5,
        "exp": now + 600,
        "type": "app",
        "sub": "user-1",
    }
    base.update(overrides)
    return {k: v for k, v in base.items() if v is not None}


def sign(key: rsa.RSAPrivateKey, kid: str, **overrides: Any) -> str:
    return jwt.encode(
        claims(**overrides), private_pem(key), algorithm="RS256", headers={"kid": kid}
    )


def b64(data: dict[str, Any]) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unsigned_token(kid: str = "k1", **overrides: Any) -> str:
    """A token with ``alg: none`` and no signature."""
    return f"{b64({'alg': 'none', 'typ': 'JWT', 'kid': kid})}.{b64(claims(**overrides))}."


def hmac_token(public: bytes, kid: str = "k1", **overrides: Any) -> str:
    """The classic confusion attack: HS256 signed with the RSA public key as the secret."""
    header = b64({"alg": "HS256", "typ": "JWT", "kid": kid})
    body = b64(claims(**overrides))
    import hashlib
    import hmac

    sig = hmac.new(public, f"{header}.{body}".encode(), hashlib.sha256).digest()
    return f"{header}.{body}.{base64.urlsafe_b64encode(sig).rstrip(b'=').decode()}"


@dataclass
class KeySetServer:
    """Serves ``/cdn-cgi/access/certs`` and counts the fetches."""

    keys: list[dict[str, Any]] = field(default_factory=list)
    up: bool = True
    fetches: list[str] = field(default_factory=list)

    def handler(self) -> Callable[[httpx.Request], httpx.Response]:
        def handle(request: httpx.Request) -> httpx.Response:
            self.fetches.append(str(request.url))
            if not self.up:
                raise httpx.ConnectError("down", request=request)
            return httpx.Response(
                200, json={"keys": self.keys, "public_cert": {}, "public_certs": []}
            )

        return handle

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler()))


def make_request(
    headers: dict[str, str] | None = None, query: str = "", cookies: str | None = None
) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    if cookies:
        raw.append((b"cookie", cookies.encode()))
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "query_string": query.encode(),
        "headers": raw,
        "client": ("203.0.113.5", 1234),
        "scheme": "https",
        "server": ("testserver", 443),
    }
    return Request(scope)


def forged_token(kid: str) -> str:
    """Looks like an RS256 token for an unknown key id. Cheap: the signature is junk."""
    return f"{b64({'alg': 'RS256', 'typ': 'JWT', 'kid': kid})}.{b64(claims())}.c2ln"
