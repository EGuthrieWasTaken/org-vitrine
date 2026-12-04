"""Chooses the login provider named by the settings."""

from __future__ import annotations

import logging

import httpx

from org_vitrine.auth.access import AccessProvider
from org_vitrine.auth.accounts import AccountService
from org_vitrine.auth.accounts_provider import AccountsProvider
from org_vitrine.auth.identity import IdentityProvider
from org_vitrine.settings import Settings

log = logging.getLogger(__name__)


def build_provider(
    settings: Settings, *, http: httpx.AsyncClient, accounts: AccountService | None = None
) -> IdentityProvider:
    """The provider for ``AUTH_PROVIDER``. The settings were validated when they were loaded, so
    the values each provider needs are there; the two are never mixed in one deployment."""
    if settings.auth_provider == "access":
        assert settings.access_team_domain and settings.access_aud  # checked by the settings
        return AccessProvider(
            team_domain=settings.access_team_domain, audience=settings.access_aud, http=http
        )
    if settings.auth_provider == "accounts":
        if accounts is None:
            raise RuntimeError("the accounts provider needs its account service")
        if not accounts.require_totp:
            log.warning(
                "ACCOUNTS_REQUIRE_TOTP is off: people sign in with a password alone, "
                "with no second factor."
            )
        return AccountsProvider(accounts.sessions)
    raise RuntimeError("the login provider setting is not one this build knows")
