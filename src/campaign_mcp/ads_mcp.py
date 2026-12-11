"""Connect Distribution Factory to the ad platforms' own hosted Ads MCP servers."""

import asyncio
import os
from contextlib import asynccontextmanager
from dataclasses import replace
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from . import oauth

CALLBACK_PORT = 8765


class AdsMCPError(ValueError):
    """An ad platform MCP failure safe to show in a client."""

    def __init__(self, message: str, status: str = "ads_mcp_failed"):
        super().__init__(message)
        self.status = status


def _http_status(error: BaseException) -> int | None:
    # The SDK can nest the HTTP error in task-group errors during shutdown.
    pending = [error]
    while pending:
        current = pending.pop()
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)
        elif isinstance(current, httpx.HTTPStatusError):
            return current.response.status_code
    return None


def _well_known(url: str, name: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}/.well-known/{name}{parts.path.rstrip('/')}"


def _get_json(url: str) -> dict:
    try:
        response = httpx.get(url, timeout=10)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        raise oauth.SignInError(f"Could not read the sign-in details at {url}.") from None


def _read_only(tool) -> bool:
    return bool(tool.annotations and tool.annotations.readOnlyHint)


class AdsMCP:
    """One platform's hosted Ads MCP, signed in with OAuth discovery (RFC 9728 and RFC 8414)."""

    def __init__(self, key: str, name: str, url: str, read_scopes: tuple[str, ...],
                 write_scopes: tuple[str, ...], client_id_env: str):
        self.key, self.name, self.url = key, name, url
        self.read_scopes, self.write_scopes = read_scopes, write_scopes
        # Self-hosted installs sign in with the advertiser's own public client from this variable.
        self.client_id_env = client_id_env
        self.login_command = f"campaign-mcp login --provider {key}"

    @property
    def client_id(self) -> str | None:
        return os.environ.get(self.client_id_env)

    def missing_client(self) -> str:
        return f"Set {self.client_id_env} to the client ID of your own {self.name} app, then run {self.login_command}."

    def authorization_server(self) -> dict:
        resource = _get_json(_well_known(self.url, "oauth-protected-resource"))
        try:
            issuer = resource["authorization_servers"][0]
        except (KeyError, IndexError, TypeError):
            raise oauth.SignInError(f"{self.name} did not name its sign-in server.") from None
        return _get_json(_well_known(issuer, "oauth-authorization-server"))

    def login(self, *, write: bool = False) -> dict[str, str]:
        client_id = self.client_id
        if not client_id:
            raise oauth.SignInError(self.missing_client())
        server = self.authorization_server()
        verifier, challenge = oauth.pkce_pair()
        scopes = self.write_scopes if write else self.read_scopes
        code, callback = oauth.await_authorization(
            server["authorization_endpoint"], {"client_id": client_id, "scope": " ".join(scopes),
                                               "code_challenge": challenge, "code_challenge_method": "S256"},
            port=CALLBACK_PORT, path=f"/{self.key}/callback",
        )
        grant = oauth.exchange_code(
            server["token_endpoint"], {"client_id": client_id, "grant_type": "authorization_code",
                                       "code": code, "code_verifier": verifier, "redirect_uri": callback},
            platform=self.name, requested_scopes=scopes,
        )
        if "offline.access" in scopes and not grant.refresh_token:
            raise oauth.SignInError(f"{self.name} did not issue a refresh token. Authorize offline access.")
        oauth.save_grant(self.key, grant)
        return self.check_access(grant)

    def refresh(self, grant: oauth.Grant) -> oauth.Grant:
        if not self.client_id:
            raise oauth.SignInError(self.missing_client())
        updated = oauth.exchange_code(
            self.authorization_server()["token_endpoint"],
            {"client_id": self.client_id, "grant_type": "refresh_token", "refresh_token": grant.refresh_token},
            platform=self.name, requested_scopes=grant.scopes,
        )
        return replace(updated, refresh_token=updated.refresh_token or grant.refresh_token)

    @asynccontextmanager
    async def _session(self, grant: oauth.Grant):
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {grant.access_token}"}, timeout=30,
        ) as client:
            async with streamable_http_client(self.url, http_client=client) as (reader, writer, _):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    yield session

    @staticmethod
    async def _tools(session: ClientSession):
        page = await session.list_tools()
        result = list(page.tools)
        while page.nextCursor:
            page = await session.list_tools(cursor=page.nextCursor)
            result.extend(page.tools)
        return result

    async def discover_tools(self, grant: oauth.Grant):
        async with self._session(grant) as session:
            return await self._tools(session)

    def _run(self, operation):
        try:
            return asyncio.run(operation)
        except AdsMCPError:
            raise
        except Exception as error:
            code = _http_status(error)
            if code in {401, 403}:
                raise AdsMCPError(f"{self.name} MCP returned HTTP {code}. Reconnect {self.name} with the needed access.",
                                  "unauthorized" if code == 401 else "access_denied") from None
            raise AdsMCPError(f"{self.name} MCP request failed{f' (HTTP {code})' if code else ''}.") from None

    def _grant(self) -> oauth.Grant:
        return oauth.load_grant(self.key, self.login_command)

    async def _checked_tool(self, session: ClientSession, name: str, *, read_only: bool):
        tool = next((tool for tool in await self._tools(session) if tool.name == name), None)
        if tool is None:
            raise AdsMCPError(f"{self.name} MCP has no tool named {name}. Use {self.key}_ads_list_tools.")
        if _read_only(tool) != read_only:
            raise AdsMCPError(
                f"{name} can change the ad account. Propose it with prepare_{self.key}_ads_action." if read_only
                else f"{name} is read-only. Run it with {self.key}_ads_call_tool."
            )

    async def _call(self, name: str, arguments: dict, *, read_only: bool | None) -> dict:
        async with self._session(self._grant()) as session:
            if read_only is not None:
                await self._checked_tool(session, name, read_only=read_only)
            result = await session.call_tool(name, arguments)
            return result.model_dump(mode="json", by_alias=True, exclude_none=True)

    def list_tools(self) -> dict:
        tools = self._run(self.discover_tools(self._grant()))
        return {"tools": [
            {"name": tool.name, "description": tool.description, "input_schema": tool.inputSchema,
             "read_only": _read_only(tool)}
            for tool in tools
        ]}

    def call_tool(self, name: str, arguments: dict | None = None) -> dict:
        return self._run(self._call(name, arguments or {}, read_only=True))

    def prepare_action(self, tool: str, arguments: dict | None = None) -> dict:
        from . import drafts

        async def check():
            async with self._session(self._grant()) as session:
                await self._checked_tool(session, tool, read_only=False)

        self._run(check())
        return drafts.save_proposal(self.key, {"tool": tool, "arguments": arguments or {}})

    def run_approved_action(self, action: dict) -> dict:
        return self._run(self._call(action["tool"], action["arguments"], read_only=None))

    def check_access(self, grant: oauth.Grant) -> dict[str, str]:
        try:
            available = asyncio.run(self.discover_tools(grant))
        except Exception as error:
            code = _http_status(error)
            if code is not None:
                return {"status": "access_denied" if code in {401, 403} else "api_error",
                        "message": f"{self.name} MCP returned HTTP {code}."}
            return {"status": "unavailable", "message": f"Could not complete tool discovery on {self.name} MCP."}
        if not available:
            return {"status": "unavailable", "message": f"{self.name} MCP returned an empty tool list."}
        return {"status": "connected", "message": f"Connected to {self.name} MCP. Discovered {len(available)} tools."}

    def connection_status(self) -> dict[str, str]:
        return oauth.connection_status(self.key, self.login_command, self.check_access)

    def tool_descriptions(self) -> dict[str, str]:
        return {
            "auth_status": f"Check the authorized {self.name} MCP connection.",
            "list_tools": (
                f"List the tools {self.name} MCP offers this account, with their input schemas.\n\n"
                f"Run tools marked read_only with {self.key}_ads_call_tool. Any other tool changes the "
                f"ad account: propose it with prepare_{self.key}_ads_action for the advertiser to approve, "
                "then run it with create_approved_ad."
            ),
            "call_tool": f"Run a read-only {self.name} MCP tool from {self.key}_ads_list_tools with its arguments.",
            "prepare_action": (
                f"Save a {self.name} change for the advertiser to approve. Nothing is sent to {self.name}.\n\n"
                f"Use a tool from {self.key}_ads_list_tools that is not read_only, with the exact arguments "
                "to send. Create campaigns, ad sets, line items and ads paused. Show the saved proposal to "
                "the advertiser: it runs exactly as saved and can change live delivery, so Telos asks them to "
                f"approve it as an account change. After they approve this revision for {self.key}, run it "
                "with create_approved_ad."
            ),
        }


PLATFORMS = {
    "x": AdsMCP(
        "x", "X Ads", "https://ads-api.x.com/mcp",
        ("ads.read", "offline.access"), ("ads.read", "offline.access", "ads.write", "media.write"),
        client_id_env="X_ADS_CLIENT_ID",
    ),
    "meta": AdsMCP(
        "meta", "Meta Ads", "https://mcp.facebook.com/ads",
        ("ads_mcp_management", "ads_read"),
        ("ads_mcp_management", "ads_read", "ads_management", "business_management", "pages_show_list",
         "pages_manage_ads", "catalog_management", "instagram_basic"),
        client_id_env="META_ADS_CLIENT_ID",
    ),
}
