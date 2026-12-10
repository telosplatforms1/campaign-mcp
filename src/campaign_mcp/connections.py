"""Sign-in steps for a self-hosted Campaign MCP, which uses the advertiser's own platform apps.

The hosted Telos Campaign MCP handles these tools itself and keeps every grant on its server.
"""

from typing import Any

from . import ads_mcp, google, linkedin, openai_ads, reddit, shared_auth

Provider = shared_auth.Provider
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
            "project. Campaign MCP reads them directly.")}
    if provider == "openai":
        return {"status": "local_sign_in", "message": (
            f"Set {openai_ads.KEY_ENV} to an Advertiser API key in the environment that runs Campaign MCP.")}
    platform = ads_mcp.PLATFORMS[provider]
    return {"status": "local_sign_in", "message": (
        f"Set {platform.client_id_env} from your {platform.name} app, then run "
        f"{platform.login_command}{flag} in your terminal.")}


def connect_ad_accounts(platforms: list[Provider] | None = None, read_only: bool = False) -> dict[str, Any]:
    """Connect Reddit, LinkedIn, Google, X, Meta and ChatGPT Ads accounts.

    With no platforms supplied, cover every supported platform. Through Telos,
    this returns browser sign-in links: show them without opening them and call
    complete_ad_sign_in after the user approves. A self-hosted install returns
    the steps to sign in with the advertiser's own platform apps instead.
    Sign-in requests every permission Campaign MCP can use, including ad
    writes, LinkedIn reporting and LinkedIn Page posting; changes still need
    the advertiser's approval. Set read_only only when the user asks for
    read-only access.
    """
    return {"connections": {provider: _steps(provider, read_only) for provider in _selected(platforms)}}


def complete_ad_sign_in(platforms: list[Provider] | None = None) -> dict[str, Any]:
    """Finish sign-ins after the user approves the links and verify account access.

    Return each platform independently so pending or declined sign-ins do not
    block other platforms.
    """
    return {"connections": {provider: ADS[provider].connection_status() for provider in _selected(platforms)}}
