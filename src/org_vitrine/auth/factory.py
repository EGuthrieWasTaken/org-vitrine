"""Chooses the login provider named by the settings."""

from __future__ import annotations

import httpx

from org_vitrine.auth.access import AccessProvider
from org_vitrine.auth.identity import IdentityProvider
from org_vitrine.settings import Settings


def build_provider(settings: Settings, *, http: httpx.AsyncClient) -> IdentityProvider:
    if settings.auth_provider == "access":
        assert settings.access_team_domain and settings.access_aud  # checked by the settings
        return AccessProvider(
            team_domain=settings.access_team_domain, audience=settings.access_aud, http=http
        )
    raise RuntimeError("the app-managed accounts provider is not available in this build")
