"""One Telos sign-in for a local install, and the ad account tools that run through it."""

import base64
import json
import os
import threading
import time
from concurrent.futures import Future
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

import anyio
import httpx
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken

from . import drafts, oauth, telos

MCP_URL = "https://api.telosplatforms.com/v1/campaign/mcp"
WRITE_SCOPE = "campaign:ads"
WALLET_SCOPE = "campaign:wallet"
SEARCH_SCOPE = "campaign:ai-search"
VISIBILITY_SCOPE = "campaign:gpt5-search"
APPROVAL_SECONDS = 600


class TelosError(ValueError):
    """A Telos sign-in or connection error safe to show in a client."""


class RateLimited(TelosError):
    """Server backoff for read-only callers. Never replay a write automatically."""
    def __init__(self, seconds):
        super().__init__("Telos rate limit reached. Retry later.")
        self.seconds = seconds


def _retry_after(error):
    if isinstance(error, BaseExceptionGroup):
        return max((_retry_after(child) for child in error.exceptions), default=0)
    if isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 429:
        value = error.response.headers.get("retry-after", "5").strip()
        return max(1, int(value)) if value.isdecimal() and len(value) <= 8 else 60
    return 0


async def report_read(saved, name, arguments):
    """Retry a throttled scheduled report read once, respecting Retry-After."""
    try:
        return await call_tool(saved, name, arguments)
    except RateLimited as error:
        if error.seconds > 30:
            raise
        import anyio
        await anyio.sleep(error.seconds + 1)
    return await call_tool(saved, name, arguments)


def mcp_url() -> str:
    return os.getenv("CAMPAIGN_MCP_TELOS_MCP_URL", MCP_URL)


def platform_page(page: str) -> str:
    base = os.getenv("CAMPAIGN_MCP_TELOS_URL", telos.DEFAULT_ORIGIN).rstrip("/")
    if page == "billing":
        url = urlsplit(base)
        if (not url.hostname or url.username is not None or url.password is not None or "\\" in base
                or url.path or url.query or url.fragment
                or not (url.scheme == "https" or url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1"))):
            return ""
    return base + "/platform/" + page


def deposit_page(reference) -> str:
    # The reference only detects a mismatched browser session. Checkout requires Telos login.
    billing = platform_page("billing")
    if (not billing or not isinstance(reference, str) or len(reference) != 64
            or any(c not in "0123456789abcdef" for c in reference)):
        return ""
    return billing.removesuffix("/platform/billing") + "/distribution-factory/credits?wallet=" + reference


def connections_page() -> str:
    return platform_page("ad-connections")


def isolated():
    return bool(os.getenv("CAMPAIGN_MCP_TEST_PROFILE"))


CONNECTOR_TOOLS = frozenset({"ad_connections", "connect_ad_accounts", "complete_ad_sign_in"})


def connector_grant() -> oauth.Grant | None:
    """Never expose a reset profile's Telos token to general account or campaign tools."""
    if not isolated():
        return grant()
    try:
        return oauth.load_grant("telos-connectors", "Sign in to Telos")
    except oauth.GrantUnavailable:
        return None


def signed_in():
    return bool(connector_grant())


_grant_lock = threading.Lock()


def _save_session(candidate):
    # Re-check at callback time. A slower reporting login may finish after an upgrade.
    with _grant_lock:
        current = grant()
        if current and not set(current.scopes).issubset(candidate.scopes):
            return False
        oauth.save_grant("telos", candidate)
        return True


def grant() -> oauth.Grant | None:
    if isolated():
        return None
    try:
        return oauth.load_grant("telos", "connect_ad_accounts")
    except oauth.GrantUnavailable:
        return None


def wallet_grant() -> oauth.Grant | None:
    if isolated():
        return None
    # Connecting a wallet must never change where local ad operations are sent.
    try:
        saved = oauth.load_grant("telos-wallet", "Wallet")
        return saved if WALLET_SCOPE in saved.scopes else None
    except oauth.GrantUnavailable:
        return None


def disconnect_wallet():
    oauth.credential_path("telos-wallet").unlink(missing_ok=True)


def sign_out() -> bool:
    if isolated():
        saved = signed_in()
        oauth.credential_path("telos-connectors").unlink(missing_ok=True)
        oauth.credential_path("test-login").unlink(missing_ok=True)
        return saved
    wallet_saved = oauth.credential_path("telos-wallet").exists()
    disconnect_wallet()
    path = oauth.credential_path("telos")
    saved = path.exists()
    path.unlink(missing_ok=True)
    return saved or wallet_saved


async def _settled(future: Future):
    while not future.done():
        await anyio.sleep(0.1)
    return future.result()


class _Flow:
    """One approval, from the click on the link to the saved sign-in."""

    def __init__(self, page: "_SignInPage", read_only: bool, wallet=False):
        self.wallet = wallet
        self.deposit = False
        self.page, self.read_only = page, read_only
        self.url, self.answer, self.saved = Future(), Future(), Future()

    # The MCP client reads and saves credentials through these four methods.
    async def get_tokens(self) -> OAuthToken | None:
        return None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self.saved.set_result(tokens)

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self.page.client

    async def set_client_info(self, client: OAuthClientInformationFull) -> None:
        self.page.client = client

    async def _redirect(self, url: str) -> None:
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query))
        requested = query["scope"].split()
        if self.wallet:
            self.wallet_scopes = {WALLET_SCOPE} if self.read_only else {
                WALLET_SCOPE, SEARCH_SCOPE if SEARCH_SCOPE in requested else VISIBILITY_SCOPE}
            scopes = self.wallet_scopes
            requested = [scope for scope in requested if scope in scopes]
            if not scopes.issubset(requested):
                raise TelosError("Update the Telos server before connecting Wallet.")
        else:
            requested = [scope for scope in requested if scope not in (WALLET_SCOPE, VISIBILITY_SCOPE, SEARCH_SCOPE)]
        if isolated():
            requested = [scope for scope in requested if scope == "campaign:read"]
            if not requested:
                raise TelosError("Telos connector access is unavailable.")
        query["scope"] = " ".join(scope for scope in requested if not self.read_only or scope != WRITE_SCOPE)
        self.requested_scopes = set(query["scope"].split())
        self.page.flows[query["state"]] = self
        self.url.set_result(parts._replace(query=urlencode(query)).geturl())

    async def _callback(self) -> tuple[str, str | None]:
        return await _settled(self.answer)

    async def _run(self) -> None:
        provider = OAuthClientProvider(
            mcp_url(),
            OAuthClientMetadata(
                client_name="Distribution Factory", redirect_uris=[f"{self.page.origin}/callback"],
                token_endpoint_auth_method="none", grant_types=["authorization_code"], response_types=["code"],
            ),
            self, self._redirect, self._callback,
        )
        with anyio.fail_after(APPROVAL_SECONDS):
            async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
                await client.post(mcp_url(), json={}, auth=provider)

    def run(self) -> None:
        error = TelosError("Could not reach Telos. Open the link again.")
        try:
            anyio.run(self._run)
        except Exception:  # The cause can contain an authorization code, so report only the plain message.
            pass
        for future in (self.url, self.saved):
            if not future.done():
                future.set_exception(error)


class _SignInPage:
    def __init__(self):
        self.client: OAuthClientInformationFull | None = None
        self.flows: dict[str, _Flow] = {}
        page = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 30

            def log_message(self, format, *args):
                # The request URL includes an authorization code. Keep it out of logs.
                pass

            def _redirect(self, url):
                self.send_response(302)
                self.send_header("Location", url)
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

            def _say(self, status, text):
                self.send_response(status)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(text.encode())

            def do_GET(self):
                request = urlsplit(self.path)
                try:
                    if request.path in {"/sign-in", "/read-only", "/wallet", "/wallet-aeo", "/wallet-add"}:
                        if isolated() and request.path != "/read-only":
                            self._say(403, "Only test sign-in is available in this profile.")
                            return
                        if request.path in {"/sign-in", "/wallet-aeo"} and os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") == "1":
                            self._say(403, "Only reporting access is available. Use the read-only link.")
                            return
                        flow = _Flow(page, request.path in {"/read-only", "/wallet", "/wallet-add"}, request.path.startswith("/wallet"))
                        flow.deposit = request.path == "/wallet-add"
                        threading.Thread(target=flow.run, daemon=True).start()
                        self._redirect(flow.url.result(60))
                    elif request.path == "/callback":
                        self._finish({name: values[0] for name, values in parse_qs(request.query).items()})
                    else:
                        self.send_error(404)
                except (TelosError, TimeoutError):
                    self._say(502, "Could not finish the Telos sign-in. Open the link from your chat again.")

            def _finish(self, answer):
                flow = page.flows.pop(answer.get("state", ""), None)
                if flow is None:
                    self._say(400, "This sign-in has ended. Open the link from your chat again.")
                    return
                flow.answer.set_result((answer.get("code", ""), answer["state"]))
                if not answer.get("code"):
                    self._say(400, "You did not approve the Telos sign-in. Open the link from your chat to try again.")
                    return
                tokens = flow.saved.result(60)
                scopes = tuple((tokens.scope or "").split())
                if flow.wallet and set(scopes) != flow.wallet_scopes:
                    self._say(403, "Wallet permissions were not granted. Return to Distribution Factory.")
                    return
                if isolated() and set(scopes) != {"campaign:read"}:
                    self._say(403, "Unexpected Telos permissions. The test sign-in was not saved.")
                    return
                if flow.read_only and (WRITE_SCOPE in scopes or VISIBILITY_SCOPE in scopes or SEARCH_SCOPE in scopes):
                    self._say(403, "Unexpected ad write permission. The sign-in was not saved.")
                    return
                grant = oauth.Grant(tokens.access_token, time.time() + (tokens.expires_in or 3600), scopes)
                if isolated():
                    oauth.save_grant("telos-connectors", grant)
                    self._say(200, "Test sign-in complete. Return to Distribution Factory. Account history stays private.")
                    return
                if flow.wallet and SEARCH_SCOPE in scopes:
                    from .history_sources import payload
                    from dataclasses import replace
                    response = anyio.run(call_tool, grant, "get_campaign_wallet", {})
                    engines = payload(response).get("visibility_engines") if not response.isError else None
                    if not isinstance(engines, list) or not all(isinstance(e, str) for e in engines):
                        self._say(502, "Could not verify available AI engines. Reconnect Wallet.")
                        return
                    grant = replace(grant, visibility_engines=tuple(engines))
                if flow.wallet:
                    oauth.save_grant("telos-wallet", grant)
                else:
                    required = flow.requested_scopes | {"campaign:read"}
                    if not flow.read_only:
                        required.add(WRITE_SCOPE)
                    if not required.issubset(scopes) or set(scopes) - flow.requested_scopes:
                        self._say(403, "Telos permissions differ from the request. Sign-in was not saved. Retry from Connectors.")
                        return
                    if not _save_session(grant):
                        self._say(409, "Your existing access was preserved. To reduce access, sign out in Connectors first.")
                        return
                if flow.deposit:
                    from .history_sources import payload
                    grant = wallet_grant()
                    if grant and grant.access_token == tokens.access_token:
                        response = anyio.run(call_tool, grant, "get_campaign_wallet", {})
                        target = deposit_page(payload(response).get("wallet_ref"))
                        if target and not response.isError:
                            self._redirect(target)
                            return
                    self._say(502, "Wallet connected. Return to Distribution Factory and choose Add credits again.")
                elif flow.wallet:
                    self._say(200, "Telos connected. Close this window to return to Distribution Factory.")
                elif flow.read_only:
                    self._say(200, "You are signed in to Telos. Go back to your chat or select Refresh in Distribution Factory’s Connectors page.")
                else:
                    self._redirect(connections_page())

        from .worker_lifecycle import pin
        pin()
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        self.origin = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()


_page: _SignInPage | None = None


def link(read_only: bool = False, *, wallet: bool = False, deposit: bool = False) -> str:
    """The one link to sign in to Telos. Nothing contacts Telos until the user opens it."""
    global _page
    if _page is None:
        _page = _SignInPage()
    if wallet and read_only and deposit:
        return _page.origin + "/wallet-add"
    if wallet:
        return _page.origin + ("/wallet" if read_only else "/wallet-aeo")
    return f"{_page.origin}/{'read-only' if read_only else 'sign-in'}"


@asynccontextmanager
async def mcp_session(endpoint: str, token: str):
    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {token}"}, timeout=httpx.Timeout(240, connect=8), trust_env=False,
    ) as client:
        async with streamable_http_client(endpoint, http_client=client) as (reader, writer, _):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                yield session


async def _send_images(session: ClientSession, arguments: dict) -> None:
    """Give Telos the local pictures an ad uses. Image IDs are content hashes, so they match on both sides."""
    for image_id, data in drafts.images_named_in(json.dumps(arguments)):
        offset = 0
        while offset < len(data):
            chunk = data[offset:offset + drafts.MAX_IMAGE_CHUNK]
            result = await session.call_tool("upload_ad_image", {
                "upload_id": image_id, "content_base64": base64.b64encode(chunk).decode(),
                "offset": offset, "final": offset + len(chunk) == len(data),
            })
            if result.isError:
                raise TelosError("Telos could not save the ad's image. Try again.")
            offset = json.loads(result.content[0].text)["next_offset"]


async def call_tool(saved: oauth.Grant, name: str, arguments: dict):
    """Run one ad account tool with the platform sign-ins Telos keeps."""
    if isolated():
        if name not in CONNECTOR_TOOLS or saved != connector_grant():
            raise TelosError("Only connector setup is available in this test profile.")
        allowed = {"platforms", "read_only"}
        if name == "connect_ad_accounts":
            allowed.update(("add_label", "connection_id"))
        elif name == "complete_ad_sign_in":
            allowed.add("connection_id")
        if set(arguments) - allowed:
            raise TelosError("Choose only the platforms and sign-ins to connect.")
        if name == "connect_ad_accounts":
            if arguments.get("read_only", True) is not True:
                raise TelosError("Only reporting access is available in this test profile.")
            arguments = dict(arguments, read_only=True)
    try:
        async with mcp_session(mcp_url(), saved.access_token) as session:
            if not isolated():
                await _send_images(session, arguments)
            return await session.call_tool(name, arguments)
    except TelosError:
        raise
    except (httpx.HTTPError, ExceptionGroup) as error:
        if _unauthorized(error):
            if WALLET_SCOPE in saved.scopes:
                if wallet_grant() == saved:
                    disconnect_wallet()
                raise TelosError("Reconnect Telos in Wallet.") from None
            if isolated():
                if connector_grant() == saved:
                    sign_out()
            else:
                oauth.credential_path("telos").unlink(missing_ok=True)
            raise TelosError("The Telos sign-in has ended. Use connect_ad_accounts for a new link.") from None
        if seconds := _retry_after(error):
            raise RateLimited(seconds) from None
        raise TelosError("Could not reach Telos. Check the result before repeating a change.") from None


def _unauthorized(error: BaseException) -> bool:
    if isinstance(error, BaseExceptionGroup):
        return any(_unauthorized(inner) for inner in error.exceptions)
    return isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 401
