"""Sign-in steps for a self-hosted Distribution Factory, which uses the advertiser's own platform apps.

The hosted Telos Distribution Factory handles these tools itself and keeps every grant on its server.
"""

import time
from datetime import datetime, timezone
from typing import Any

from . import ads_mcp, connector_guides, connector_store, google, linkedin, oauth, openai_ads, reddit, shared_auth, telos_sign_in

Provider = shared_auth.Provider
EXPIRY_WARNING_SECONDS = 14 * 86400
ADS = {"reddit": reddit, "linkedin": linkedin, "google": google, "openai": openai_ads, **ads_mcp.PLATFORMS}


def _selected(platforms: list[Provider] | None) -> tuple[Provider, ...]:
    return tuple(dict.fromkeys(platforms)) if platforms is not None else shared_auth.PROVIDERS


def connect_ad_accounts(platforms: list[Provider] | None = None, read_only: bool = True) -> dict[str, Any]:
    """Connect Reddit, LinkedIn, Google, X, Meta, TikTok and ChatGPT Ads accounts.

    Limit access to the platforms the user requested. With no platforms supplied,
    cover every supported platform. Share the returned sign_in_url without opening
    it. Verify only the selected platforms with complete_ad_sign_in after the
    user confirms platform consent. A self-hosted install returns
    two ways to sign in: telos_option, or connections, the steps for the
    advertiser's own platform apps. Use connector_setup_guide for direct links,
    access and troubleshooting. Honor the explicit or saved approach, even
    after a failure. Only ask when unknown. Give only the chosen steps.
    For reporting never substitute the hosted management page for consent.
    Call this again whenever the user asks for the sign-in link or the chat was
    reopened: an earlier link or earlier steps in the chat may no longer work.
    Pass read_only=true for reporting unless ad creation was requested.
    Ad changes still require approval.
    """
    guides = connector_guides.catalog("open_source")
    return {
        "connections": {key: {
            "status": "local_sign_in", "read_only": read_only, "guide": guides[key],
            "message": f"Open Connectors → Open source → {guides[key]['name']}. Enter credentials only in the app.",
        } for key in _selected(platforms)},
        "telos_option": {"sign_in_url": telos_sign_in.link(read_only), "message": (
            "Sign in through Telos: give this full link. The user opens it on this computer, approves once and "
            + ("returns to Connectors → Telos → Refresh before selecting a platform, or comes back to chat for a fresh read_only link for that platform. " if read_only
               else "lands on the page where they connect the ad accounts they use, then says they are done. ")
            + "Nothing needs adding or restarting. It is free to connect, and there are no developer apps or keys "
            "to set up, except that ChatGPT Ads needs its own API key. Telos keeps the sign-ins on its servers. From then on the ad account, "
            "ad draft and ad creation tools here use Telos until the user signs out in Connectors. The user approves ads in Telos. Saved audits, designs and boards stay on this machine.")},
    }


def complete_ad_sign_in(platforms: list[Provider] | None = None) -> dict[str, Any]:
    """Finish sign-ins after the user approves the links and verify account access.

    Return each platform independently so pending or declined sign-ins do not
    block other platforms.
    """
    return {"connections": {provider: ADS[provider].connection_status() for provider in _selected(platforms)}}


def _saved(provider: Provider) -> dict[str, Any]:
    if provider == "google":
        if connector_store.saved(provider):
            return {"status": "connected", "renews_automatically": True}
        return {"status": "managed_outside", "message": "Google Ads uses Application Default Credentials; manage them with gcloud."}
    if provider == "openai":
        return {"status": "connected" if any(connector_store.describe(provider).values()) else "not_connected", "access": "api_key"}
    try:
        grant = oauth._read_grant(provider, "campaign-mcp login")
    except oauth.GrantUnavailable as error:
        return {"status": "not_connected" if error.status == "signed_out" else "reconnect"}
    if provider in ads_mcp.PLATFORMS:
        platform = ads_mcp.PLATFORMS[provider]
        writable = (grant.allow_write if platform.read_scopes == platform.write_scopes
                    else set(platform.write_scopes).difference(platform.read_scopes).issubset(grant.scopes))
    else:
        writable = "adsedit" in grant.scopes if provider == "reddit" else {"rw_ads", "w_organization_social"}.issubset(grant.scopes)
    renews = bool(grant.refresh_token)
    remaining = grant.expires_at - time.time()
    return {
        "status": "connected" if renews or remaining > EXPIRY_WARNING_SECONDS else "expiring" if remaining > 0 else "reconnect",
        "access": "read_and_write" if writable else "read",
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
        if connector_store.saved(platform):
            return {"platform": platform, "status": "managed_outside",
                    "message": "Open Connectors → Open source → Manage to remove the saved credentials."}
        return {"platform": platform, "status": "managed_outside", "message": (
            "Revoke Application Default Credentials with gcloud." if platform == "google"
            else f"Remove {openai_ads.KEY_ENV} from the environment that runs Distribution Factory.")}
    path = oauth.credential_path(platform)
    removed = path.exists()
    connector_store.remove_login(platform)
    path.unlink(missing_ok=True)
    path.with_suffix(".lock").unlink(missing_ok=True)
    return {"platform": platform, "status": "disconnected" if removed else "not_connected"}
