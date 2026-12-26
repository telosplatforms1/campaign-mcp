import base64
import hashlib
import json
import math
import os
import secrets
import sqlite3
import tempfile
import time
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx


class SignInError(Exception):
    """An error that can be shown without exposing credentials."""


@dataclass(frozen=True)
class Grant:
    access_token: str = field(repr=False)
    expires_at: float
    scopes: tuple[str, ...] = ()
    refresh_token: str | None = field(default=None, repr=False)
    allow_write: bool = False
    visibility_engines: tuple[str, ...] = ()


def credential_path(provider: str) -> Path:
    config_home = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config_home) / "campaign-mcp" / f"{provider}.json"


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    return verifier, pkce_challenge(verifier)


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def save_private_json(path: Path, values: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(values, file)
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def save_grant(provider: str, grant: Grant) -> None:
    from . import connector_store

    record = {
        "access_token": grant.access_token, "expires_at": grant.expires_at, "scopes": grant.scopes,
        "refresh_token": grant.refresh_token, "allow_write": grant.allow_write,
    }
    if provider == "telos-wallet":
        record["visibility_engines"] = grant.visibility_engines
    if provider in connector_store.FIELDS and connector_store.saved(provider):
        connector_store.save_login(provider, record)
    else:
        save_private_json(credential_path(provider), record)


class TemporarySignInError(SignInError):
    """Retry a read later without requesting new consent."""


class GrantUnavailable(SignInError):
    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status


def _read_grant(provider: str, login_command: str) -> Grant:
    try:
        stored = json.loads(credential_path(provider).read_text(encoding="utf-8"))
        if not isinstance(stored, dict):
            raise ValueError
        if stored.get("device_login") is True:
            from . import connector_store

            try:
                stored = connector_store.read_login(provider)
            except connector_store.Unavailable:
                raise GrantUnavailable("credentials_unreadable", "Unlock the device credential store.") from None
        if stored.get("issuer"):
            # Telos-issued grants stay on Telos's servers; ignore copies saved by older versions.
            raise FileNotFoundError
        scopes = stored.get("scopes", [])
        if not isinstance(scopes, list) or not all(isinstance(scope, str) for scope in scopes):
            raise ValueError
        grant = Grant(
            stored["access_token"], float(stored["expires_at"]), tuple(scopes),
            stored.get("refresh_token"), stored.get("allow_write") is True, tuple(stored.get("visibility_engines", [])),
        )
        if not isinstance(grant.access_token, str) or not grant.access_token or not math.isfinite(grant.expires_at):
            raise ValueError
    except FileNotFoundError:
        raise GrantUnavailable("signed_out", "Use connect_ad_accounts for the sign-in steps.") from None
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        raise GrantUnavailable("credentials_unreadable", f"Run {login_command} again.") from None

    return grant


def load_grant(provider: str, login_command: str) -> Grant:
    from .credential_context import request_grant

    provided = request_grant(provider)
    if provided is not None:
        return provided
    grant = _read_grant(provider, login_command)
    from .ads_mcp import PLATFORMS
    if provider in PLATFORMS and grant.refresh_token and grant.expires_at <= time.time() + 30:
        # Processes using the same profile must consume each rotating refresh token once.
        with sqlite3.connect(credential_path(provider).with_suffix(".lock"), timeout=30) as lock:
            lock.execute("BEGIN IMMEDIATE")
            grant = _read_grant(provider, login_command)
            if grant.expires_at > time.time() + 30:
                return grant
            try:
                updated = PLATFORMS[provider].refresh(grant)
            except SignInError as error:
                raise GrantUnavailable("refresh_failed", str(error)) from None
            save_grant(provider, updated)
            return updated
    if grant.expires_at <= time.time():
        raise GrantUnavailable("expired", f"Run {login_command} again.")
    return grant


def connection_status(
    provider: str,
    login_command: str,
    check_access: Callable[[Grant], dict[str, str]],
) -> dict[str, str]:
    try:
        grant = load_grant(provider, login_command)
    except GrantUnavailable as error:
        return {"status": error.status, "message": str(error)}
    return check_access(grant)


def await_authorization(
    authorize_url: str,
    params: dict[str, str],
    *,
    port: int = 0,
    path: str = "/callback",
    require_browser: bool = False,
) -> tuple[str, str]:
    state = secrets.token_urlsafe(32)
    authorization_code = None
    denied = False

    class Callback(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, format, *args):
            # The request URL includes an authorization code. Keep it out of logs.
            pass

        def do_GET(self):
            nonlocal authorization_code, denied
            request = urlsplit(self.path)
            if request.path != path:
                self.send_error(404)
                return

            params = parse_qs(request.query)
            received = params.get("state", [""])[0]
            if not secrets.compare_digest(received.encode(), state.encode()):
                self.send_error(400, "Invalid OAuth state")
                return

            authorization_code = params.get("code", [""])[0]
            denied = "error" in params or not authorization_code
            self.send_response(400 if denied else 200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b"Sign-in declined. Return to Distribution Factory." if denied else b"Authorization received. Return to Distribution Factory.")

    with HTTPServer(("127.0.0.1", port), Callback) as server:
        redirect_uri = f"http://127.0.0.1:{server.server_port}{path}"
        query = urlencode({**params, "response_type": "code", "state": state, "redirect_uri": redirect_uri})
        url = f"{authorize_url}?{query}"
        if not webbrowser.open(url):
            if require_browser:
                raise SignInError("Open a local browser to authorize Search Console.")
            print(f"Open this URL in your browser:\n{url}", flush=True)

        deadline = time.monotonic() + 180
        server.timeout = 1
        while not authorization_code and not denied and time.monotonic() < deadline:
            server.handle_request()

    if denied:
        raise SignInError("The platform did not authorize the app.")
    if not authorization_code:
        raise SignInError("Sign-in timed out.")
    return authorization_code, redirect_uri


def exchange_code(
    token_url: str,
    fields: dict[str, str],
    *,
    platform: str,
    auth: tuple[str, str] | None = None,
    headers: dict[str, str] | None = None,
    requested_scopes: tuple[str, ...] = (),
) -> Grant:
    try:
        response = httpx.post(token_url, data=fields, auth=auth, headers=headers, timeout=10)
    except httpx.RequestError:
        raise TemporarySignInError(f"Could not reach {platform}'s token endpoint.") from None

    if not response.is_success:
        error = TemporarySignInError if response.status_code in (408, 429) or response.status_code >= 500 else SignInError
        raise error(f"{platform} rejected the token exchange (HTTP {response.status_code}).")
    try:
        payload = response.json()
        access_token = payload["access_token"]
        expires_in = int(payload["expires_in"])
        if not isinstance(access_token, str) or not access_token or expires_in <= 0:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise SignInError(f"{platform} returned an invalid token response.") from None

    scope = payload.get("scope", " ".join(requested_scopes))
    if not isinstance(scope, str):
        raise SignInError(f"{platform} returned an invalid token scope.")
    refresh_token = payload.get("refresh_token")
    if refresh_token is not None and (not isinstance(refresh_token, str) or not refresh_token):
        raise SignInError(f"{platform} returned an invalid refresh token.")
    # Keep what the platform granted; each tool checks the scope it needs when it runs.
    scopes = tuple(scope.replace(",", " ").split())
    return Grant(access_token, time.time() + expires_in, scopes, refresh_token)
