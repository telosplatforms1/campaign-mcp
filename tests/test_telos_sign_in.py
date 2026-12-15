import json
import socket
import stat
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest
import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Mount, Route

from campaign_mcp import cli, connections, drafts, oauth, telos_sign_in

SCOPES = "campaign:preview campaign:read campaign:research campaign:ads"
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 400_000


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def hosted(tmp_path, monkeypatch):
    """A stand-in Telos: browser approval, then tools that need the resulting token."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    state = {"registered": 0, "approve": True, "token": "telos-secret", "scope": None, "images": {}, "calls": []}
    tools = FastMCP("Telos", stateless_http=True, json_response=True, streamable_http_path="/mcp")

    @tools.tool()
    def find_competitor_ads(name: str, website: str) -> dict:
        return {"source": "hosted", "website": website}

    @tools.tool()
    def complete_ad_sign_in() -> dict:
        state["calls"].append("complete_ad_sign_in")
        return {"connections": {"reddit": {"status": "connected"}}}

    @tools.tool(meta={"campaignConnection": "begin"})
    def connect_ad_accounts(read_only: bool = False, platforms: list[str] | None = None) -> dict:
        """Hosted sign-in includes TikTok Ads."""
        return {"through": "telos"}

    @tools.tool()
    def upload_ad_image(upload_id: str, content_base64: str, offset: int, final: bool) -> dict:
        state["images"].setdefault(upload_id, []).append((offset, final))
        return {"next_offset": offset + len(telos_sign_in.base64.b64decode(content_base64))}

    @tools.tool()
    def prepare_ad(brief: dict, platforms: dict) -> dict:
        return {"draft_id": "on-telos"}

    async def resource(request):
        return JSONResponse({"resource": f"{base}/mcp", "authorization_servers": [f"{base}/mcp"],
                             "scopes_supported": SCOPES.split()})

    async def server(request):
        return JSONResponse({"issuer": f"{base}/mcp", "authorization_endpoint": f"{base}/authorize",
                             "token_endpoint": f"{base}/token", "registration_endpoint": f"{base}/register",
                             "response_types_supported": ["code"], "code_challenge_methods_supported": ["S256"]})

    async def register(request):
        state["registered"] += 1
        return JSONResponse({**await request.json(), "client_id": "local"}, status_code=201)

    async def authorize(request):
        query = request.query_params
        state["scope"] = query["scope"]
        assert query["code_challenge_method"] == "S256" and query["resource"] == f"{base}/mcp"
        answer = {"code": "one-time"} if state["approve"] else {"error": "access_denied"}
        return RedirectResponse(query["redirect_uri"] + "?" + urlencode({**answer, "state": query["state"]}))

    async def token(request):
        form = parse_qs((await request.body()).decode())
        assert form["code"] == ["one-time"] and form["code_verifier"]
        return JSONResponse({"access_token": state["token"], "token_type": "Bearer", "expires_in": 7776000,
                             "scope": state.get("returned_scope", state["scope"])})

    inner = tools.streamable_http_app()

    async def guarded(scope, receive, send):
        if scope["type"] == "http" and scope["path"] == "/mcp":
            if dict(scope["headers"]).get(b"authorization") != f"Bearer {state['token']}".encode():
                refusal = JSONResponse({"detail": "Missing bearer token"}, 401, {
                    "WWW-Authenticate": f'Bearer resource_metadata="{base}/resource", scope="{SCOPES}"'})
                return await refusal(scope, receive, send)
        await inner(scope, receive, send)

    app = Starlette(routes=[
        Route("/resource", resource), Route("/.well-known/oauth-authorization-server/mcp", server),
        Route("/register", register, methods=["POST"]), Route("/authorize", authorize),
        Route("/token", token, methods=["POST"]), Mount("/", guarded),
    ], lifespan=lambda app: tools.session_manager.run())
    web = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))
    thread = threading.Thread(target=web.run, daemon=True)
    thread.start()
    while not web.started:
        time.sleep(0.02)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("CAMPAIGN_MCP_TELOS_MCP_URL", f"{base}/mcp")
    monkeypatch.setenv("CAMPAIGN_MCP_TELOS_URL", "https://telos.example")
    monkeypatch.setattr(telos_sign_in, "_page", None)
    yield state
    web.should_exit = True
    thread.join(5)


def approve(url):
    """Follow the link like a browser, stopping before the Telos page."""
    with httpx.Client(trust_env=False) as browser:
        response = browser.get(url)
        while response.has_redirect_location and "telos.example" not in response.headers["location"]:
            response = browser.get(response.headers["location"])
        return response


def payload(result):
    if isinstance(result, tuple):
        return result[1]
    return json.loads(getattr(result, "content", result)[0].text)


@pytest.mark.anyio
async def test_local_catalog_follows_hosted_sign_in_and_logout(hosted):
    async def connection():
        tools = await cli.server.list_tools()
        return next(t for t in tools if t.name == "connect_ad_accounts")

    local = await connection()
    oauth.save_grant("telos", oauth.Grant(hosted["token"], time.time() + 900, tuple(SCOPES.split())))
    signed_in = await connection()
    assert "TikTok Ads" in signed_in.description
    assert signed_in.inputSchema != local.inputSchema
    assert signed_in.annotations == local.annotations
    assert payload(await cli.server.call_tool("connect_ad_accounts", {"platforms": ["tiktok"], "read_only": True})) == {"through": "telos"}
    assert telos_sign_in.sign_out()
    assert (await connection()).inputSchema == local.inputSchema


@pytest.mark.anyio
async def test_one_approval_signs_in_this_chat(hosted):
    option = payload(await cli.server.call_tool("connect_ad_accounts", {}))["telos_option"]
    assert hosted["registered"] == 0  # Offering Telos contacts nobody.
    landed = approve(option["sign_in_url"])
    assert landed.headers["location"] == "https://telos.example/platform/ad-connections"
    assert hosted["scope"] == SCOPES

    result = payload(await cli.server.call_tool("complete_ad_sign_in", {}))
    assert result == {"connections": {"reddit": {"status": "connected"}}}
    assert payload(await cli.server.call_tool("connect_ad_accounts", {})) == {"through": "telos"}
    path = oauth.credential_path("telos")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert hosted["token"] not in json.dumps(result)

    approve(option["sign_in_url"])
    assert hosted["registered"] == 1
    assert telos_sign_in.sign_out()
    local = payload(await cli.server.call_tool("complete_ad_sign_in", {"platforms": ["reddit"]}))
    assert local["connections"]["reddit"]["status"] == "signed_out"


def test_read_only_refuses_unexpected_ad_permission(hosted):
    hosted["returned_scope"] = SCOPES
    done = approve(connections.connect_ad_accounts(read_only=True)["telos_option"]["sign_in_url"])
    assert done.status_code == 403
    assert not telos_sign_in.grant()


@pytest.mark.anyio
async def test_read_only_sign_in_leaves_out_ad_changes_until_asked(hosted):
    done = approve(connections.connect_ad_accounts(read_only=True)["telos_option"]["sign_in_url"])
    assert done.status_code == 200 and "Go back to your chat" in done.text
    assert "campaign:ads" not in hosted["scope"].split()
    found = await cli.server.call_tool("find_competitor_ads", {"name": "Rival", "website": "rival.com"})
    assert payload(found) == {"source": "hosted", "website": "rival.com"}
    assert payload(await cli.server.call_tool("connect_ad_accounts", {"read_only": True})) == {"through": "telos"}
    assert "telos_option" in payload(await cli.server.call_tool("connect_ad_accounts", {}))


def test_declined_or_unknown_approvals_save_nothing(hosted):
    hosted["approve"] = False
    link = telos_sign_in.link()
    assert "did not approve" in approve(link).text
    parts = urlsplit(link)
    assert approve(f"http://{parts.netloc}/callback?code=stolen&state=guess").status_code == 400
    assert telos_sign_in.grant() is None


@pytest.mark.anyio
async def test_ended_sign_in_gives_a_new_link(hosted):
    oauth.save_grant("telos", oauth.Grant("revoked", time.time() + 900, tuple(SCOPES.split())))
    with pytest.raises(telos_sign_in.TelosError, match="Use connect_ad_accounts"):
        await cli.server.call_tool("complete_ad_sign_in", {})
    assert "telos_option" in payload(await cli.server.call_tool("connect_ad_accounts", {}))


@pytest.mark.anyio
async def test_local_pictures_go_with_the_draft(hosted, tmp_path):
    approve(telos_sign_in.link())
    picture = tmp_path / "ad.png"
    picture.write_bytes(PNG)
    image_id = drafts.import_image(picture)["image_id"]
    result = await cli.server.call_tool("prepare_ad", {"brief": {"image_id": image_id}, "platforms": {}})
    assert payload(result) == {"draft_id": "on-telos"}
    size = drafts.MAX_IMAGE_CHUNK
    assert hosted["images"] == {image_id: [(0, False), (size, False), (size * 2, True)]}


@pytest.mark.anyio
async def test_browser_startup_failure_keeps_hosted_results_and_uses_local_preview(monkeypatch):
    from campaign_mcp import competitor_ads, google_library
    from mcp import types
    from unittest.mock import AsyncMock
    search = AsyncMock(return_value=({"google_ads": [{"preview_number": 1}]}, [b"preview"]))
    monkeypatch.setattr(google_library, "search", search)
    found = {"google_browser_unavailable": True, "google_error": "startup", "meta_ads": [{"id": "1"}]}
    remote = types.CallToolResult(content=[], structuredContent=found)
    result = await competitor_ads.complete_hosted_lookup(remote, "Rival", "rival.com")
    assert result.structuredContent["coverage"]["google"] == "found"
    assert result.structuredContent["api_coverage"]["meta"] == "found"
    assert result.content[1].type == "image"
    remote.structuredContent["google_blocked"] = True
    assert await competitor_ads.complete_hosted_lookup(remote, "Rival", "rival.com") is remote
    search.assert_awaited_once_with("rival.com")


@pytest.mark.anyio
async def test_missing_research_scope_cannot_fall_back_to_a_local_account(monkeypatch):
    from campaign_mcp import competitor_ads, google_library, library_browser
    from unittest.mock import AsyncMock, Mock
    monkeypatch.setattr(library_browser, "_run", AsyncMock())
    grant = oauth.Grant("test", time.time() + 100, ("campaign:read",))
    monkeypatch.setattr(telos_sign_in, "grant", lambda: grant)
    monkeypatch.setattr(google_library, "search", AsyncMock(return_value=({"google_ads": []}, [])))
    monkeypatch.setattr(competitor_ads, "_bing_ads", lambda *_: [])
    monkeypatch.setattr(competitor_ads.sources, "apple_search", lambda *_: [])
    local_grant = Mock(side_effect=AssertionError("Unexpected local account lookup"))
    monkeypatch.setattr(oauth, "_read_grant", local_grant)
    result = await cli.server.call_tool("find_competitor_ads", {"name": "Rival", "website": "rival.com"})
    assert payload(result)["coverage"]["meta"] == "browser_pending"
    local_grant.assert_not_called()
