import secrets
from dataclasses import replace

import httpx

from . import oauth

AUTHORIZE_URL = "https://www.linkedin.com/oauth/native-pkce/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
API = "https://api.linkedin.com/rest"
ACCOUNT_USERS_URL = f"{API}/adAccountUsers"
API_VERSION = "202611"


def connection_status() -> dict[str, str]:
    return oauth.connection_status("linkedin", "campaign-mcp login", check_access)


def check_access(grant: oauth.Grant) -> dict[str, str]:
    try:
        response = httpx.get(
            ACCOUNT_USERS_URL,
            params={"q": "authenticatedUser", "count": 1},
            headers={
                "Authorization": f"Bearer {grant.access_token}",
                "LinkedIn-Version": API_VERSION,
                "X-Restli-Protocol-Version": "2.0.0",
            },
            timeout=10,
        )
    except httpx.RequestError:
        return {"status": "unavailable", "message": "Could not reach LinkedIn."}

    if response.status_code == 401:
        return {"status": "unauthorized", "message": "LinkedIn rejected the token. Sign in again."}
    if response.status_code == 403:
        return {"status": "access_denied", "message": "LinkedIn denied Advertising API access. Check the app's r_ads permission or rw_ads permission and your ad account role."}
    if not response.is_success:
        return {"status": "api_error", "message": f"LinkedIn returned HTTP {response.status_code}."}

    try:
        accounts = response.json()["elements"]
        if not isinstance(accounts, list):
            raise TypeError
    except (KeyError, TypeError, ValueError):
        return {"status": "api_error", "message": "LinkedIn returned an unexpected response."}
    if not accounts:
        return {"status": "no_ad_accounts", "message": "LinkedIn accepted the connection. This member has no accessible ad accounts."}
    return {"status": "connected", "message": "LinkedIn Advertising API access verified."}


def await_authorization(client_id: str, verifier: str, *, write: bool = False) -> tuple[str, str]:
    challenge = oauth.pkce_challenge(verifier)
    return oauth.await_authorization(
        AUTHORIZE_URL,
        {
            "client_id": client_id,
            "scope": "rw_ads" if write else "r_ads",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )


def login(client_id: str, *, write: bool = False) -> dict[str, str]:
    verifier = secrets.token_urlsafe(64)
    code, redirect_uri = await_authorization(client_id, verifier, write=write)
    grant = oauth.exchange_code(
        TOKEN_URL,
        {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
        platform="LinkedIn",
    )
    if write:
        if grant.scopes and "rw_ads" not in grant.scopes:
            raise oauth.SignInError("LinkedIn did not grant rw_ads.")
        # An omitted scope means the OAuth grant matches the requested scope.
        grant = replace(grant, scopes=grant.scopes or ("rw_ads",))
    status = check_access(grant)
    if status["status"] not in {"connected", "no_ad_accounts"}:
        raise oauth.SignInError(status["message"])
    oauth.save_grant("linkedin", grant)
    return status
