"""Request shared sign-in links and save authorized grants in this MCP profile."""

import json
import math
from dataclasses import replace
from time import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from . import google, linkedin, oauth, reddit, shared_auth, x_ads

Provider = shared_auth.Provider
ADS = {"reddit": reddit, "linkedin": linkedin, "google": google, "x": x_ads}


def _pending(provider: Provider):
    return oauth.credential_path(f"{provider}-sign-in")


def _post(origin: str, provider: Provider, action: str = "", *, token: str = "", params=None) -> httpx.Response:
    try:
        return httpx.post(
            f"{origin}/v1/sign-in/{provider}{action}", params=params,
            headers={"Authorization": f"Bearer {token}"} if token else None, timeout=10,
        )
    except httpx.RequestError:
        raise oauth.SignInError("Unable to reach the Campaign MCP sign-in service.") from None


def _response_grant(response: httpx.Response, origin: str, requested: tuple[str, ...]) -> oauth.Grant:
    try:
        payload = response.json()
        access = payload["access_token"]
        refresh = payload.get("refresh_token")
        expiry = float(payload["expires_at"])
        scope_values = payload["scopes"]
        if (
            not isinstance(access, str) or not access
            or (refresh is not None and (not isinstance(refresh, str) or not refresh))
            or not math.isfinite(expiry) or expiry <= time()
            or not isinstance(scope_values, list) or not all(isinstance(scope, str) for scope in scope_values)
        ):
            raise ValueError
        scopes = tuple(scope_values) or requested
    except (KeyError, ValueError, TypeError, OverflowError):
        raise oauth.SignInError("The sign-in service returned an invalid grant.") from None
    if not set(requested).issubset(scopes):
        raise oauth.SignInError("The platform did not grant all requested permissions.")
    return oauth.Grant(access, expiry, scopes, refresh, origin)


def _selected(platforms: list[Provider] | None) -> tuple[Provider, ...]:
    return tuple(dict.fromkeys(platforms)) if platforms is not None else tuple(shared_auth.PROVIDERS)


def connect_ad_accounts(
    platforms: list[Provider] | None = None,
    write: bool = False,
    linkedin_page_write: bool = False,
    linkedin_reporting: bool = False,
) -> dict[str, Any]:
    """Return browser sign-in links for Reddit, LinkedIn, Google, and X Ads.

    With no platforms supplied, request links for all supported platforms. Users sign in directly
    through Telos, then approve the permissions on each platform. No personal
    developer app is required. Use write only when the user requests write access and pass
    linkedin_page_write only after they approve the Page content permission.
    Set linkedin_reporting for LinkedIn Ads performance reports. To keep
    previously authorized write access when reconnecting, request the approved
    write permissions along with reporting. Google uses one Ads scope for both
    reads and writes. Show the returned links
    without opening them and call complete_ad_sign_in after the user approves.
    """
    origin = shared_auth.configured_origin()
    if not origin and platforms == ["x"]:
        command = x_ads.LOGIN + (" --write" if write else "")
        return {"connections": {"x": {"status": "local_sign_in", "message": f"Run {command} in your terminal."}}}
    if not origin:
        return {"status": "setup_required", "message": "This installation has no Telos sign-in endpoint configured. Set CAMPAIGN_MCP_AUTH_URL to the Campaign MCP endpoint for your Telos deployment."}
    results = {}
    for provider in _selected(platforms):
        config = shared_auth.PROVIDERS[provider]
        try:
            response = _post(origin, provider, params={
                "write": str(write).lower(), "linkedin_page_write": str(linkedin_page_write).lower(),
                "linkedin_reporting": str(provider == "linkedin" and linkedin_reporting).lower(),
            })
            if response.status_code in {404, 503}:
                results[provider] = {"status": "setup_required", "message": f"The operator has not configured {config.name}."}
                continue
            if not response.is_success:
                results[provider] = {"status": "unavailable", "message": "Sign-in is temporarily unavailable. Try again."}
                continue
            payload = response.json()
            link, secret = payload["authorization_url"], payload["claim_code"]
            expected, returned = urlsplit(f"{origin}/browser/{provider}"), urlsplit(link)
            query = parse_qs(returned.query)
            if (
                (returned.scheme, returned.netloc, returned.path) != (expected.scheme, expected.netloc, expected.path)
                or returned.fragment or list(query) != ["state"] or len(query["state"]) != 1
                or not isinstance(secret, str) or not secret.startswith(f"{query['state'][0]}.")
                or len(secret) != 87
            ):
                raise ValueError
            scopes = shared_auth.scope_for(provider, write=write, linkedin_page_write=linkedin_page_write,
                                           linkedin_reporting=linkedin_reporting)
            oauth.save_private_json(_pending(provider), {"issuer": origin, "claim_code": secret, "scopes": scopes})
            results[provider] = {
                "status": "awaiting_consent", "label": f"Sign in to {config.name}",
                "sign_in_url": link, "expires_in_seconds": int(payload["expires_in"]),
            }
        except (oauth.SignInError, KeyError, TypeError, ValueError, OSError):
            results[provider] = {"status": "unavailable", "message": f"Could not prepare the {config.name} sign-in link."}
    return {"connections": results}


def complete_ad_sign_in(platforms: list[Provider] | None = None) -> dict[str, Any]:
    """Finish sign-ins after the user approves the links and verify account access.

    Return each platform independently so pending or declined sign-ins do not
    block other platforms. Keep pending links open and retry after consent.
    """
    origin = shared_auth.configured_origin()
    results = {}
    for provider in _selected(platforms):
        platform = ADS[provider]
        path = _pending(provider)
        try:
            pending = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(pending, dict):
                raise ValueError
        except FileNotFoundError:
            results[provider] = platform.connection_status()
            continue
        except (OSError, ValueError):
            results[provider] = {"status": "credentials_unreadable", "message": "Request a new sign-in link."}
            continue
        if not origin or pending.get("issuer") != origin:
            results[provider] = {"status": "setup_required", "message": "Request a new link from this installation's sign-in service."}
            continue
        try:
            response = _post(origin, provider, "/claim", token=pending["claim_code"])
            if response.status_code == 202:
                results[provider] = {"status": "awaiting_consent"}
                continue
            if response.status_code in {400, 404}:
                failure = response.json().get("status")
                results[provider] = {"status": failure if failure in {"denied", "failed"} else "expired",
                                     "message": "Request a new sign-in link."}
                path.unlink(missing_ok=True)
                continue
            if not response.is_success:
                raise oauth.SignInError("Sign-in is temporarily unavailable. Try again.")
            grant = _response_grant(response, origin, tuple(pending["scopes"]))
            result = platform.check_access(grant)
            if result["status"] in {"connected", "no_ad_accounts"}:
                oauth.save_grant(provider, grant)
            path.unlink(missing_ok=True)
            results[provider] = {**result, "scopes": list(grant.scopes)}
        except (oauth.SignInError, KeyError, TypeError, ValueError, OSError) as error:
            message = str(error) if isinstance(error, oauth.SignInError) else "Could not finish sign-in. Request a new link."
            results[provider] = {"status": "unavailable", "message": message}
    return {"connections": results}


def refresh_grant(provider: Provider, previous: oauth.Grant) -> oauth.Grant:
    try:
        origin = shared_auth.configured_origin()
        if not origin or previous.issuer != origin or not previous.refresh_token:
            raise oauth.SignInError("The original sign-in service is unavailable.")
        response = _post(origin, provider, "/refresh", token=previous.refresh_token)
        if not response.is_success:
            raise oauth.SignInError("The platform could not refresh the grant.")
        grant = _response_grant(response, origin, previous.scopes)
        grant = replace(grant, refresh_token=grant.refresh_token or previous.refresh_token)
        oauth.save_grant(provider, grant)
        return grant
    except (oauth.SignInError, OSError):
        raise oauth.GrantUnavailable("expired", "Request a new sign-in link in your chat.") from None
