"""Sign-in steps for a self-hosted Distribution Factory, which uses the advertiser's own platform apps.

The hosted Telos Distribution Factory handles these tools itself and keeps every grant on its server.
"""

import os
import time
from datetime import datetime, timezone
from typing import Any

from . import ads_mcp, google, linkedin, oauth, openai_ads, reddit, shared_auth, telos_sign_in

Provider = shared_auth.Provider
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
    if platform.issuer:
        return {"status": "local_sign_in", "message": (
            f"Run {platform.login_command}{flag} in your terminal to sign in to {platform.name} MCP. "
            "Distribution Factory registers a public client automatically.")}
    return {"status": "local_sign_in", "message": (
        f"Set {platform.client_id_env} from your {platform.name} app, then run "
        f"{platform.login_command}{flag} in your terminal.")}


def connect_ad_accounts(platforms: list[Provider] | None = None, read_only: bool = False) -> dict[str, Any]:
    """Connect Reddit, LinkedIn, Google, X, Meta, TikTok and ChatGPT Ads accounts.

    With no platforms supplied, cover every supported platform. Through Telos,
    this returns sign_in_url, one page with a step for each platform that the
    user can skip. Put the full link in your reply without opening it, and again
    in every later reply that still needs the sign-in, then call
    complete_ad_sign_in when they say they are done. A self-hosted install returns
    two ways to sign in: telos_option, or connections, the steps for the
    advertiser's own platform apps. Ask the user to pick one, as equal choices,
    before giving any steps, then give only the steps for their choice.
    Call this again whenever the user asks for the sign-in link or the chat was
    reopened: an earlier link or earlier steps in the chat may no longer work.
    Sign-in requests every permission Distribution Factory can use, including ad
    writes, LinkedIn reporting and LinkedIn Page posting; changes still need
    the advertiser's approval. Set read_only only when the user asks for
    read-only access.
    """
    return {
        "connections": {provider: _steps(provider, read_only) for provider in _selected(platforms)},
        "telos_option": {"sign_in_url": telos_sign_in.link(read_only), "message": (
            "Sign in through Telos: give this full link. The user opens it on this computer, approves once and "
            + ("comes back here; then call connect_ad_accounts again with read_only for the links to each platform. " if read_only
               else "lands on the page where they connect the ad accounts they use, then says they are done. ")
            + "Nothing needs adding or restarting. It is free to connect, and there are no developer apps or keys "
            "to set up, except that ChatGPT Ads needs its own API key. Telos keeps the sign-ins on its servers. From then on the ad account, "
            "ad draft and ad creation tools here use Telos instead of platform apps on this machine, and the user approves ads in Telos, until they run "
            "campaign-mcp logout. Saved audits, designs and boards stay on this machine.")},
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
