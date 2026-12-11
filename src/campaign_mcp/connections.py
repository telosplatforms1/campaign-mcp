"""Sign-in steps for a self-hosted Distribution Factory, which uses the advertiser's own platform apps.

The hosted Telos Distribution Factory handles these tools itself and keeps every grant on its server.
"""

import os
import time
from datetime import datetime, timezone
from typing import Any

from . import ads_mcp, google, linkedin, oauth, openai_ads, reddit, shared_auth

Provider = shared_auth.Provider
TELOS_MCP_URL = "https://api.telosplatforms.com/v1/campaign/mcp"
EXPIRY_WARNING_SECONDS = 14 * 86400
ADS = {"reddit": reddit, "linkedin": linkedin, "google": google, "openai": openai_ads, **ads_mcp.PLATFORMS}


def _selected(platforms: list[Provider] | None) -> tuple[Provider, ...]:
    return tuple(dict.fromkeys(platforms)) if platforms is not None else shared_auth.PROVIDERS


def _steps(provider: Provider, read_only: bool) -> dict[str, str]:
    flag = " --read-only" if read_only else ""
    if provider == "reddit":
        return {"status": "local_sign_in", "message": (
            "Set REDDIT_ADS_CLIENT_ID and REDDIT_ADS_CLIENT_SECRET from your Reddit app, then run "
            f"campaign-mcp login --provider reddit{flag} in your terminal.")}
    if provider == "linkedin":
        return {"status": "local_sign_in", "message": (
            "Set LINKEDIN_CLIENT_ID from your LinkedIn app, then run "
            f"campaign-mcp login --provider linkedin{flag} in your terminal.")}
    if provider == "google":
        return {"status": "local_sign_in", "message": (
            "Set up Application Default Credentials with the Google Ads scope for your Google Cloud "
            "project. Distribution Factory reads them directly.")}
    if provider == "openai":
        return {"status": "local_sign_in", "message": (
            f"Set {openai_ads.KEY_ENV} to an Advertiser API key in the environment that runs Distribution Factory.")}
    platform = ads_mcp.PLATFORMS[provider]
    return {"status": "local_sign_in", "message": (
        f"Set {platform.client_id_env} from your {platform.name} app, then run "
        f"{platform.login_command}{flag} in your terminal.")}


def connect_ad_accounts(platforms: list[Provider] | None = None, read_only: bool = False) -> dict[str, Any]:
    """Connect Reddit, LinkedIn, Google, X, Meta and ChatGPT Ads accounts.

    With no platforms supplied, cover every supported platform. Through Telos,
    this returns browser sign-in links: show them without opening them and call
    complete_ad_sign_in after the user approves. A self-hosted install returns
    the steps to sign in with the advertiser's own platform apps instead:
    lead with those, and offer telos_option only as an optional shortcut.
    Sign-in requests every permission Distribution Factory can use, including ad
    writes, LinkedIn reporting and LinkedIn Page posting; changes still need
    the advertiser's approval. Set read_only only when the user asks for
    read-only access.
    """
    telos_url = os.getenv("CAMPAIGN_MCP_TELOS_MCP_URL", TELOS_MCP_URL)
    return {
        "connections": {provider: _steps(provider, read_only) for provider in _selected(platforms)},
        "telos_option": {"url": telos_url, "message": (
            f"Optional: to skip registering platform developer apps, add {telos_url} as a connector in this "
            "client and sign in with Telos. Telos then returns browser sign-in links for each ad account and "
            "keeps the grants on its servers. Everything else works without a Telos account, and saved audits "
            "and designs on this machine stay here.")},
    }


def complete_ad_sign_in(platforms: list[Provider] | None = None) -> dict[str, Any]:
    """Finish sign-ins after the user approves the links and verify account access.

    Return each platform independently so pending or declined sign-ins do not
    block other platforms.
    """
    return {"connections": {provider: ADS[provider].connection_status() for provider in _selected(platforms)}}


def _saved(provider: Provider) -> dict[str, Any]:
    if provider == "google":
        return {"status": "managed_outside", "message": "Google Ads uses Application Default Credentials; manage them with gcloud."}
    if provider == "openai":
        return {"status": "connected" if os.getenv(openai_ads.KEY_ENV) else "not_connected", "access": "api_key"}
    try:
        grant = oauth._read_grant(provider, "campaign-mcp login")
    except oauth.GrantUnavailable as error:
        return {"status": "not_connected" if error.status == "signed_out" else "reconnect"}
    renews = bool(grant.refresh_token)
    remaining = grant.expires_at - time.time()
    return {
        "status": "connected" if renews or remaining > EXPIRY_WARNING_SECONDS else "expiring" if remaining > 0 else "reconnect",
        "scopes": list(grant.scopes), "renews_automatically": renews,
        "expires_at": None if renews else datetime.fromtimestamp(grant.expires_at, timezone.utc).isoformat(),
    }


def ad_connections(platforms: list[Provider] | None = None) -> dict[str, Any]:
    """List the user's ad platform connections: status, access, whether the
    sign-in renews automatically and when it expires.

    Use it when the user asks what is connected, why a platform stopped
    working, or before suggesting a reconnect. Status is connected, expiring
    (within two weeks, so suggest reconnecting), reconnect, not_connected,
    setup_required or managed_outside. It reads saved sign-ins without
    contacting the platforms; complete_ad_sign_in verifies live access. Through
    Telos it also returns manage_url, the Telos page where the user can
    connect, reconnect or disconnect each platform; share it when they want to
    manage connections themselves.
    """
    return {"connections": [{"platform": provider, **_saved(provider)} for provider in _selected(platforms)]}


def disconnect_ad_account(platform: Provider) -> dict[str, Any]:
    """Remove the saved sign-in for one ad platform.

    Call only when the user asks to disconnect that platform. Distribution
    Factory loses access to it until they connect again. To also revoke the app
    at the platform, the user removes it in that platform's account settings.
    """
    if platform in {"google", "openai"}:
        return {"platform": platform, "status": "managed_outside", "message": (
            "Revoke Application Default Credentials with gcloud." if platform == "google"
            else f"Remove {openai_ads.KEY_ENV} from the environment that runs Distribution Factory.")}
    path = oauth.credential_path(platform)
    removed = path.exists()
    path.unlink(missing_ok=True)
    path.with_suffix(".lock").unlink(missing_ok=True)
    return {"platform": platform, "status": "disconnected" if removed else "not_connected"}
