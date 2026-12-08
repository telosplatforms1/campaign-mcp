"""Private protocol between the local MCP client and the shared OAuth service."""

import os
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from . import oauth, x_ads

Provider = Literal["reddit", "linkedin", "google", "x"]

AUTH_URL_ENV = "CAMPAIGN_MCP_AUTH_URL"
GOOGLE_SCOPE = "https://www.googleapis.com/auth/adwords"
LINKEDIN_REPORTING_SCOPE = "r_ads_reporting"


@dataclass(frozen=True)
class ProviderOAuth:
    name: str
    read: tuple[str, ...]
    write: tuple[str, ...]


PROVIDERS: dict[Provider, ProviderOAuth] = {
    "x": ProviderOAuth("X Ads", x_ads.READ_SCOPES, x_ads.WRITE_SCOPES),
    "reddit": ProviderOAuth("Reddit Ads", ("adsread",), ("adsread", "adsedit")),
    "linkedin": ProviderOAuth("LinkedIn Ads", ("r_ads",), ("rw_ads",)),
    "google": ProviderOAuth("Google Ads", (GOOGLE_SCOPE,), (GOOGLE_SCOPE,)),
}


def configured_origin() -> str | None:
    value = os.environ.get(AUTH_URL_ENV)
    if not value:
        return None
    try:
        url = urlsplit(value)
        loopback = url.hostname in {"localhost", "127.0.0.1", "::1"}
        if (
            not url.hostname or url.username is not None or url.password is not None
            or url.path.rstrip("/") != "/api/campaign-mcp" or url.query or url.fragment
            or not (url.scheme == "https" or (url.scheme == "http" and loopback))
        ):
            raise ValueError
        return f"{url.scheme}://{url.netloc}{url.path.rstrip('/')}"
    except ValueError:
        raise oauth.SignInError(f"{AUTH_URL_ENV} must be the HTTPS Campaign MCP endpoint ending in /api/campaign-mcp, or its local loopback equivalent.") from None


def scope_for(provider: Provider, *, write: bool, linkedin_page_write: bool, linkedin_reporting: bool = False) -> tuple[str, ...]:
    config = PROVIDERS[provider]
    scopes = config.write if write else config.read
    if provider == "linkedin" and linkedin_page_write:
        scopes = (*config.write, "w_organization_social")
    if provider == "linkedin" and linkedin_reporting:
        scopes = (*scopes, LINKEDIN_REPORTING_SCOPE)
    return scopes
