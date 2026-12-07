"""What every login provider offers: a verified email for a request, or nothing.

Everything after identification (role lookup, default deny, refusal pages, forgery protection)
takes only the email, so the two providers behave identically from there on
(advisor-access spec, "Same behavior").
"""

from __future__ import annotations

from typing import Protocol

from starlette.requests import Request


class IdentityProvider(Protocol):
    name: str

    async def identify(self, request: Request) -> str | None:
        """The verified, lowercase email this request is from, or None when unauthenticated."""
        ...
