import json
import os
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

from df_query_fixtures import panel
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
    def ad_connections() -> dict:
        if "providers" in state:
            return {"connections": [{"platform": p, "status": "not_connected"} for p in state["providers"]]}
        return {"connections": [{"platform": "reddit", "status": "connected", "access": "read",
                                  "connection_id": "00000000-0000-0000-0000-000000000000", "label": "Default"}]}

    @tools.tool()
    def complete_ad_sign_in() -> dict:
        state["calls"].append("complete_ad_sign_in")
        return {"connections": {"reddit": {"status": "connected"}}}

    @tools.tool(meta={"campaignConnection": "begin"})
    def connect_ad_accounts(read_only: bool = False, platforms: list[str] | None = None) -> dict:
        """Hosted sign-in includes TikTok Ads."""
        if "providers" in state:
            state["calls"].append((platforms, read_only))
            provider, = platforms
            url = (f"{base}/distribution-factory/connect?connect_key=openai" if provider == "openai"
                   else f"{base}/api/campaign-mcp/browser/{provider}?state=fixture")
            return {"connections": {provider: {"status": "awaiting_consent", "sign_in_url": url}}}
        return {"through": "telos"}

    @tools.tool()
    def upload_ad_image(upload_id: str, content_base64: str, offset: int, final: bool) -> dict:
        state["images"].setdefault(upload_id, []).append((offset, final))
        return {"next_offset": offset + len(telos_sign_in.base64.b64decode(content_base64))}

    @tools.tool()
    def prepare_ad(brief: dict, platforms: dict) -> dict:
        return {"draft_id": "on-telos"}

    @tools.tool()
    def get_campaign_wallet() -> dict:
        return dict(wallet_ref="a" * 64, balance_micros=state.get("balance", 14250000), status="active", auto_reload=True, low_balance=False,
                    chatgpt_cost_micros=20000, **({"visibility_engines": ["chatgpt", "gemini", "claude"]} if state.get("multi") else {}), sensitive="private-field",
                    entries=[dict(entry_type="debit", feature="ai_visibility", created_at="2026-12-16T14:00:00Z",
                                  amount_usd=-0.02, usage_event_id="test-receipt"),
                             dict(entry_type="purchase", created_at="2026-12-15T10:00:00Z", amount_usd=15)])

    @tools.tool()
    def collect_chatgpt_visibility(request_id: str, prompt: str, max_cost_micros: int) -> dict:
        from datetime import datetime, timezone
        from uuid import uuid4
        state.setdefault("queries", []).append(prompt)
        return dict(request_id=request_id, charged_micros=1200, receipt_id=str(uuid4()),
                    observed_at=datetime.now(timezone.utc).isoformat(), answer="Test fixture.", citations=[])

    @tools.tool()
    def collect_ai_visibility(request_id: str, prompt: str, max_cost_micros: int, engine: str = "chatgpt") -> dict:
        return dict(collect_chatgpt_visibility(request_id, prompt, max_cost_micros), engine=engine)

    def wallet_scopes():
        return " campaign:wallet campaign:gpt5-search" + (" campaign:ai-search" if state.get("multi") else "")

    async def resource(request):
        return JSONResponse({"resource": f"{base}/mcp", "authorization_servers": [f"{base}/mcp"],
                             "scopes_supported": (SCOPES + wallet_scopes()).split()})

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

    async def checkout(request):
        return JSONResponse({"hosted": True})

    state["base"] = base
    inner = tools.streamable_http_app()

    async def guarded(scope, receive, send):
        if scope["type"] == "http" and scope["path"] == "/mcp":
            if dict(scope["headers"]).get(b"authorization") != f"Bearer {state['token']}".encode():
                refusal = JSONResponse({"detail": "Missing bearer token"}, 401, {
                    "WWW-Authenticate": f'Bearer resource_metadata="{base}/resource", scope="{SCOPES}{wallet_scopes()}"'})
                return await refusal(scope, receive, send)
        await inner(scope, receive, send)

    app = Starlette(routes=[
        Route("/api/campaign-mcp/browser/{provider}", checkout),
        Route("/distribution-factory/connect", checkout),
        Route("/distribution-factory/credits", checkout),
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
    option = payload(await cli.server.call_tool("connect_ad_accounts", {"read_only": False}))["telos_option"]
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
    assert payload(await cli.server.call_tool("connect_ad_accounts", {})) == {"through": "telos"}
    assert "telos_option" in payload(await cli.server.call_tool("connect_ad_accounts", {"read_only": False}))


@pytest.mark.anyio
@pytest.mark.parametrize("tool", ["prepare_meta_ads_action", "prepare_ad", "list_ad_drafts", "create_approved_ad"])
async def test_reporting_grant_explains_missing_ads_access_before_upload(tool, monkeypatch):
    grant = oauth.Grant("reporting", time.time() + 900, ("campaign:preview", "campaign:read"))
    monkeypatch.setattr(telos_sign_in, "grant", lambda: grant)
    monkeypatch.setattr(telos_sign_in, "call_tool", lambda *args: pytest.fail("Must not forward a restricted request"))
    with pytest.raises(telos_sign_in.TelosError, match="campaign:ads.*read_only=false"):
        await cli.server._dispatch(tool, {})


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


@pytest.mark.anyio
async def test_board_telos_handoff_round_trip(hosted):
    from campaign_mcp import board_server, connector_store

    host = "http://127.0.0.1:8123"
    transport = httpx.ASGITransport(board_server.create_app("test"))
    async with httpx.AsyncClient(transport=transport, base_url=host, headers={"origin": host}) as board:
        await board.get("/connectors?key=test")
        link = await board.post("/api/connectors", json={"action": "telos_login", "read_only": True})
        assert hosted["registered"] == 0
        assert approve(link.json()["url"]).status_code == 200
        response = await board.get("/api/connectors")
        assert response.json()["telos"]["signed_in"] and not response.json()["telos"]["can_write"]
        assert hosted["token"] not in response.text
        assert not any(connector_store.saved(k) for k in connector_store.FIELDS)


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Set DF_TEST_CHROMIUM for the board browser test")
def test_connectors_in_chrome(hosted, monkeypatch):
    """Exercise both tabs with an in-memory credential store and the local OAuth provider."""
    from unittest.mock import Mock
    from campaign_mcp import board_server, connector_store, reddit

    browser_api = pytest.importorskip("playwright.sync_api")
    records = {}
    backend = Mock()
    backend.get_password.side_effect = lambda service, name: records.get((service, name))
    backend.set_password.side_effect = lambda service, name, value: records.update({(service, name): value})
    backend.delete_password.side_effect = lambda service, name: records.pop((service, name))
    monkeypatch.setattr(connector_store, "_backend", lambda: backend)
    for key in connector_store.FIELDS["reddit"]:
        monkeypatch.delenv(key, raising=False)
    login = Mock(return_value={"status": "connected"})
    monkeypatch.setattr(reddit, "login", login)
    board = board_server.BoardServer()
    thread = threading.Thread(target=board.run, daemon=True)
    thread.start()
    try:
        with browser_api.sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
            page = browser.new_page()
            page.set_default_timeout(8000)
            from campaign_mcp import distribution
            distribution.distribution_setup("telosplatforms.com", brand="Telos", topics=["AI"], competitors=[], approach="telos")
            page.goto(board.link().replace("/?key=", "/connectors?key="))
            browser_api.expect(page.get_by_role("button", name="Telos", exact=True)).to_have_attribute("aria-pressed", "true")
            assert hosted["registered"] == 0
            page.goto(board.link(approach="open_source"))
            browser_api.expect(page.get_by_role("button", name="Open source", exact=True)).to_have_attribute("aria-pressed", "true")
            row = page.locator("tbody tr").filter(has_text="Reddit Ads")
            page.get_by_role("button", name="Setup guides").click()
            provider = page.get_by_label("Provider guide")
            provider.select_option("reddit")
            guide = page.locator(".cx-guide")
            browser_api.expect(guide.locator("ol li").first).to_contain_text("Connectors → Open source")
            browser_api.expect(guide.locator("ol li").last).to_contain_text("opens automatically")
            browser_api.expect(guide.locator("code")).to_have_text("http://127.0.0.1:8765/reddit/callback")
            page.get_by_role("button", name="Open setup").click()
            browser_api.expect(guide.get_by_text("Reddit Developer Portal")).to_have_attribute(
                "href", "https://ads.reddit.com/business/developer-applications")
            guide.get_by_text("Step-by-step instructions").click()
            browser_api.expect(guide.locator("ol")).to_be_visible()
            page.get_by_label("Client ID").fill("test-app")
            page.get_by_label("Client secret").fill("test-secret")
            page.get_by_text("Save credentials", exact=True).click()
            page.get_by_text("Continue", exact=True).click()
            browser_api.expect(page.locator(".cx-notice")).to_contain_text("Access verified")
            login.assert_called_once_with("test-app", "test-secret", write=False)
            page.reload()
            row.get_by_text("Manage").click()
            browser_api.expect(page.get_by_label("Client secret")).to_have_value("")
            page.get_by_text("Remove credentials", exact=True).click()
            page.get_by_text("Remove", exact=True).click()
            browser_api.expect(page.locator(".cx-notice")).to_contain_text("credentials removed")
            assert not records
            page.goto(board.link(approach="telos"))
            page.get_by_role("button", name="Microsoft Advertising", exact=True).click()
            browser_api.expect(provider).to_have_value("microsoft")
            browser_api.expect(guide.locator("code")).to_have_count(0)
            browser_api.expect(guide.locator('a[href*="/platform/ad-connections"]')).to_have_count(0)
            browser_api.expect(guide.locator("ol")).to_contain_text("Reporting only → Continue")
            browser_api.expect(guide.locator("ol")).not_to_contain_text("select Refresh")
            page.get_by_role("button", name="Close", exact=True).click()
            page.get_by_label("Access", exact=True).select_option("read")
            with page.expect_popup() as popup:
                page.get_by_text("Sign in to Telos", exact=True).click()
            browser_api.expect(popup.value.locator("body")).to_contain_text("You are signed in to Telos")
            assert popup.value.evaluate("window.opener === null")
            popup.value.close()
            assert not page.get_by_text("Refresh", exact=True).count()
            browser_api.expect(row).to_contain_text("Connected")
            row.get_by_role("button", name="Add account").click()
            page.get_by_label("Account label").fill("Personal")
            browser_api.expect(page.get_by_label("Access", exact=True)).to_have_value("read")
            page.get_by_role("button", name="Cancel", exact=True).click()
            browser_api.expect(page.get_by_text("Manage in Telos", exact=True)).to_have_count(0)
            assert hosted["registered"] == 1 and "campaign:ads" not in hosted["scope"]
            browser.close()
    finally:
        board.server.should_exit = True
        thread.join(5)


def test_signup_to_deposit(hosted):
    result = approve(telos_sign_in.link(wallet=True, read_only=True, deposit=True))
    assert result.headers["location"] == "https://telos.example/distribution-factory/credits?wallet=" + "a" * 64
    assert result.headers["referrer-policy"] == "no-referrer"
    assert hosted["scope"] == "campaign:wallet"
    assert not hosted.get("queries")
    assert telos_sign_in.deposit_page("https://wrong.example") == ""


def test_wallet_and_local_schedule(hosted):
    from campaign_mcp import distribution, monitoring, telos_visibility as tv, collectors
    site = "telosplatforms.com"
    distribution.distribution_setup(site, "Telos", ["AI agent memory", "sandbox", "MCP", "AI gateway"], ["Mem0"], buyer_plan=panel("AI agent memory", "sandbox", "MCP", "AI gateway", count=6))
    assert approve(telos_sign_in.link(wallet=True, read_only=True)).status_code == 200
    assert hosted["scope"] == "campaign:wallet"
    assert not tv.available()
    assert approve(telos_sign_in.link(wallet=True)).status_code == 200
    assert hosted["scope"] == "campaign:wallet campaign:gpt5-search"
    assert not telos_sign_in.grant()
    assert tv.available()
    with pytest.raises(ValueError):
        monitoring.configure_monitoring(site, True, ["visibility"], engines=[tv.ENGINE])
    config = monitoring.configure_monitoring(site, True, ["visibility"], engines=[tv.ENGINE],
                                            visibility_max_cost_micros=20000, aeo_budget_micros=150000,
                                    aeo_frequency="daily", run_now=True)
    assert "wallet_binding" not in config and not hosted.get("queries")
    monitoring.run_due()
    report = monitoring.monitoring_report(site)["reports"][0]
    assert len(hosted["queries"]) == 3, str(report)
    assert "$0.0036" in str(report)
    grant = telos_sign_in.wallet_grant()
    oauth.save_grant("telos-wallet", oauth.Grant("other", grant.expires_at, grant.scopes))
    assert "sign-in changed" in collectors._run(site, collectors._load(site, engine=tv.ENGINE)[0])["stopped"]
    telos_sign_in.disconnect_wallet()
    assert not tv.available() and len(hosted["queries"]) == 3


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Set DF_TEST_CHROMIUM to test the wallet")
def test_wallet_browser(hosted, monkeypatch):
    hosted["multi"] = True
    monkeypatch.setenv("CAMPAIGN_MCP_TELOS_URL", hosted["base"])
    from campaign_mcp import board_server
    pw = pytest.importorskip("playwright.sync_api")
    board = board_server.BoardServer()
    thread = threading.Thread(target=board.run, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
            page = browser.new_page()
            page.set_default_timeout(8000)
            page.goto(board.link().replace("/?key=", "/wallet?key="))
            page.get_by_text("Connect your wallet", exact=True).wait_for()
            price = page.locator(".wallet-price")
            pw.expect(price.locator("div").first).to_have_text("AI visibility checks")
            pw.expect(price).to_contain_text("Up to $0.06 per engine for 3 questions")
            with page.expect_popup() as first:
                page.get_by_role("button", name="Add credits").click()
            first.value.wait_for_url(hosted["base"] + "/distribution-factory/credits?wallet=" + "a" * 64)
            assert first.value.evaluate("window.opener === null")
            assert hosted["scope"] == "campaign:wallet"
            first.value.close()
            page.get_by_text("$14.25", exact=True).wait_for()
            with page.expect_popup() as popup:
                page.get_by_role("button", name="Authorize AI checks").click()
            popup.value.get_by_text("Telos connected.", exact=False).wait_for()
            popup.value.close()
            assert not page.get_by_role("button", name="Refresh").count()
            page.get_by_text("$14.25", exact=True).wait_for()
            page.get_by_role("link", name="Monitoring", exact=True).last.wait_for()
            page.get_by_text("-$0.02", exact=True).wait_for()
            with page.expect_popup() as deposit:
                page.get_by_role("button", name="Add credits").click()
            deposit.value.wait_for_url(hosted["base"] + "/distribution-factory/credits?wallet=" + "a" * 64)
            hosted["balance"] = 24250000
            deposit.value.close()
            page.get_by_text("$24.25", exact=True).wait_for()
            assert hosted["scope"] == "campaign:wallet campaign:ai-search"
            assert "private-field" not in page.request.get(page.url.replace("/wallet", "/api/workspace/wallet")).text()
            for width in (1280, 390):
                page.set_viewport_size({"width": width, "height": 820})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                if out := os.getenv("DF_WALLET_PREVIEW"):
                    page.screenshot(path=f"{out}/wallet-{width}.png", full_page=True)
            from campaign_mcp import distribution, monitoring, telos_visibility as tv
            site = "telosplatforms.com"
            distribution.distribution_setup(site, "Telos", ["AI agent memory"], ["Mem0"], buyer_plan=panel("AI agent memory"))
            page.set_viewport_size({"width": 1280, "height": 820})
            page.get_by_role("link", name="Monitoring", exact=True).last.click()
            page.get_by_role("button", name="Set up monitoring").click()
            check = page.get_by_role("checkbox", name="GPT-5 Search via Telos", exact=False)
            assert not check.is_checked()
            check.check()
            assert next(e["limit"] for e in monitoring.monitoring_report(site)["engine_choices"] if e["engine"] == tv.ENGINE) == 3
            gemini = page.get_by_role("checkbox", name="Gemini", exact=False)
            assert not gemini.is_checked()
            gemini.check()
            assert not page.get_by_role("checkbox", name="Claude API", exact=False).is_checked()
            page.get_by_role("checkbox", name="I approve recurring").check()
            page.get_by_role("button", name="Enable monitoring").click()
            page.get_by_role("button", name="Edit checks").wait_for()
            saved = monitoring.monitoring_report(site)
            assert saved["engines"] == tv.DEFAULTS and saved["visibility_max_cost_micros"] == 20000
            assert not hosted.get("queries")
            page.goto(board.link().replace("/?key=", "/aeo-geo?key="))
            page.get_by_role("button", name="Edit budget and frequency").click()
            page.get_by_label("Monthly budget (USD)").fill("0.12")
            page.get_by_label("Monitoring frequency").select_option("weekly")
            page.get_by_role("button", name="Approve budget and frequency").click()
            page.get_by_text("Automatic AEO scheduled", exact=False).wait_for()
            edited = monitoring.monitoring_report(site)
            assert edited["aeo_budget_micros"] == 120000 and edited["aeo_frequency"] == "weekly"
            assert edited["categories"] == saved["categories"] and not hosted.get("queries")
            page.get_by_role("button", name="Run once", exact=True).click()
            dialog = page.get_by_role("dialog")
            pw.expect(dialog).to_contain_text("US$0.04")
            assert dialog.get_by_role("checkbox", name="ChatGPT").is_checked()
            assert dialog.get_by_role("checkbox", name="Gemini").is_checked()
            for width in (375, 1360):
                page.set_viewport_size({"width": width, "height": 810})
                assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
                picker = dialog.get_by_role("combobox")
                picker.select_option(index=1)
                pw.expect(dialog.locator(".ws-question")).to_have_text(picker.input_value())
            dialog.get_by_role("checkbox", name="Claude API").check()
            pw.expect(dialog).to_contain_text("US$0.06")
            assert not hosted.get("queries")
            dialog.get_by_role("button", name="Approve and run once").click()
            page.get_by_text("3 answers saved", exact=False).wait_for()
            assert len(hosted["queries"]) == 3
            assert monitoring.monitoring_report(site)["engines"] == tv.DEFAULTS
            assert monitoring.monitoring_report(site)["aeo_usage"]["used_micros"] == 0
            page.get_by_role("link", name="Wallet", exact=True).first.click()
            page.get_by_role("button", name="Disconnect wallet").click()
            page.get_by_text("Connect your wallet", exact=True).wait_for()
            browser.close()
    finally:
        board.server.should_exit = True
        thread.join(4)


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Set DF_TEST_CHROMIUM for welcome tests")
@pytest.mark.parametrize("isolated", [False, True])
def test_web_onboarding(hosted, monkeypatch, isolated, tmp_path):
    if isolated:
        hosted["providers"] = ["google", "reddit", "linkedin", "x", "meta", "tiktok", "microsoft", "openai"]
        monkeypatch.setenv("CAMPAIGN_MCP_TELOS_URL", hosted["base"])
        monkeypatch.setenv("CAMPAIGN_MCP_TEST_PROFILE", str(tmp_path))
    import asyncio
    from campaign_mcp import board_server, welcome
    pw = pytest.importorskip("playwright.sync_api")
    monkeypatch.setattr(board_server, "_running", None)
    opened = []
    monkeypatch.setattr(welcome.webbrowser, "open_new_tab", lambda url: opened.append(url) or True)
    local = welcome.start_distribution_factory()
    remote = welcome.start_distribution_factory()
    board = board_server._running
    try:
        assert opened == [local["url"], remote["url"]]
        with pw.sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
            page = browser.new_page(viewport={"width": 375, "height": 740})
            page.set_default_timeout(6000)
            page.goto(local["url"])
            assert "key=" not in page.url
            pw.expect(page.locator(".subheading")).to_contain_text([
                "Sign in for free.",
                "Best for developers.",
            ])
            pw.expect(page.locator("main")).to_contain_text("US$0.04")
            pw.expect(page.locator(".label, #intro, #description, #scope, #local-note")).to_have_count(0)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.get_by_role("button", name="Set up apps locally").click()
            page.wait_for_url("**/connectors#open_source")
            tabs = page.get_by_role("group", name="Ad account setup").get_by_role("button")
            pw.expect(tabs).to_have_text(["Telos", "Open source"])
            pw.expect(tabs.nth(1)).to_have_attribute("aria-pressed", "true")
            page.goto(page.url.split("#")[0])
            page.reload()
            pw.expect(tabs.first).to_have_attribute("aria-pressed", "true")
            assert board.welcome.choice(local["session"]) == "open_source"
            assert board.welcome.choice(remote["session"]) is None
            assert not hosted["registered"]
            page.set_viewport_size({"width": 1280, "height": 800})
            page.goto(remote["url"])
            assert page.evaluate("fetch(location.pathname+'?choice=telos',{method:'POST'}).then(r=>r.status)") == 400
            if not isolated:
                pw.expect(page.locator("#access")).to_have_value("ads")
                page.locator("#access").select_option("read")
            with page.expect_popup() as popup:
                page.get_by_role("button", name="Sign in with Telos").click()
            text = "Test sign-in complete" if isolated else "You are signed in to Telos"
            pw.expect(popup.value.locator("body")).to_contain_text(text)
            page.wait_for_url("**/connectors#telos")
            assert board.welcome.choice(remote["session"]) == "telos"
            if isolated:
                pw.expect(page.get_by_text("Test profile.", exact=False)).to_be_visible()
                table = page.get_by_role("table", name="Signed in to Telos")
                pw.expect(table.get_by_role("button", name="Connect", exact=True)).to_have_count(8)
                pw.expect(table.get_by_role("button", name="Setup", exact=True)).to_have_count(0)
                assert hosted["scope"] == "campaign:read"
                for index, provider in enumerate(hosted["providers"]):
                    table.get_by_role("button", name="Connect", exact=True).nth(index).click()
                    dialog = page.get_by_role("dialog")
                    pw.expect(dialog).to_contain_text("Telos")
                    pw.expect(dialog.locator("input")).to_have_count(0)
                    with page.expect_popup() as consent:
                        dialog.get_by_role("button", name="Continue").click()
                    target = ("/distribution-factory/connect?connect_key=openai" if provider == "openai"
                              else f"/api/campaign-mcp/browser/{provider}?state=fixture")
                    consent.value.wait_for_url(hosted["base"] + target)
                    consent.value.close()
                assert hosted["calls"] == [([p], True) for p in hosted["providers"]]
                tabs.nth(1).click()
                pw.expect(page.get_by_text("Telos is active.", exact=False)).to_have_count(0)
                assert telos_sign_in.grant() is None
                browser.close()
                return
            pw.expect(page.get_by_role("table", name="Signed in to Telos")).to_be_visible()
            pw.expect(page.get_by_role("button", name="Enable ad management")).to_be_visible()
            pw.expect(page.get_by_role("button", name="Allow ads")).to_have_count(0)
            assert hosted["registered"] == 1 and "campaign:ads" not in hosted["scope"]
            returning = welcome.start_distribution_factory()
            page.goto(returning["url"])
            with page.context.expect_page() as preview:
                page.get_by_role("button", name="Set up apps locally").click()
            preview.value.wait_for_url("**/connectors#open_source")
            pw.expect(preview.value.get_by_role("button", name="Sign out", exact=True)).to_be_visible()
            assert board.welcome.choice(returning["session"]) is None
            preview.value.close()
            page.get_by_role("button", name="Continue with Telos").click()
            page.wait_for_url("**/connectors#telos")
            assert hosted["registered"] == 1
            browser.close()
        assert asyncio.run(welcome.wait_for_setup(local["session"]))["approach"] == "open_source"
        assert asyncio.run(welcome.wait_for_setup(remote["session"]))["approach"] == "telos"
    finally:
        board.server.should_exit = True


def test_multi_wallet_limits_choices_and_records_separate_answers(hosted):
    from campaign_mcp import distribution, monitoring, telos_visibility as tv, visibility
    hosted["multi"] = True
    site = "telosplatforms.com"
    distribution.distribution_setup(site, "Telos", ["AI agent memory"], ["Mem0"], buyer_plan=panel("AI agent memory"))
    assert approve(telos_sign_in.link(wallet=True)).status_code == 200
    engines = tv.available_engines()
    assert [tv.ENGINES[e] for e in engines] == ["chatgpt", "gemini", "claude"]
    monitoring.configure_monitoring(site, True, aeo_only=True, engines=engines[1:],
        visibility_max_cost_micros=20000, aeo_budget_micros=120000, aeo_frequency="daily", run_now=True)
    monitoring.run_due()
    report = visibility.answer_visibility_report(site)
    assert set(report["by_engine"]) == {e.casefold() for e in engines[1:]}
    assert len(hosted["queries"]) == 6


@pytest.mark.anyio
async def test_reset_sign_in_is_connector_only(hosted, tmp_path, monkeypatch):
    from campaign_mcp import board_connectors, catalog
    monkeypatch.setenv("CAMPAIGN_MCP_TEST_PROFILE", str(tmp_path))
    assert not telos_sign_in.signed_in()
    done = approve(telos_sign_in.link(read_only=True))
    assert done.status_code == 200 and telos_sign_in.signed_in()
    assert not oauth.credential_path("telos").exists()
    assert oauth.credential_path("telos-connectors").stat().st_mode & 0o077 == 0
    saved = telos_sign_in.connector_grant()
    assert saved and saved.scopes == ("campaign:read",)
    for name in ("get_campaign_wallet", "discovery_report", "get_creative_board", "disconnect_ad_account"):
        with pytest.raises(telos_sign_in.TelosError):
            await telos_sign_in.call_tool(saved, name, {})
    with pytest.raises(telos_sign_in.TelosError):
        await telos_sign_in.call_tool(saved, "connect_ad_accounts", {"read_only": False})
    assert payload(await cli.server.call_tool("connect_ad_accounts", {"platforms": ["reddit"]})) == {"through": "telos"}
    assert telos_sign_in.wallet_grant() is None
    assert telos_sign_in.grant() is None
    assert board_connectors._snapshot()["telos"]["isolated"]
    assert "Ask only" in catalog.get_started(approach="telos")
    assert approve(telos_sign_in.link(wallet=True)).status_code == 403
    assert approve(telos_sign_in.link()).status_code == 403
    assert telos_sign_in.sign_out() and not telos_sign_in.signed_in()


def test_management_requires_granted_scope(hosted):
    hosted["returned_scope"] = SCOPES.replace(" campaign:ads", "")
    assert approve(telos_sign_in.link(False)).status_code == 403
    assert not telos_sign_in.grant()


def test_reporting_cannot_replace_management(hosted):
    assert approve(telos_sign_in.link(False)).is_redirect
    assert approve(telos_sign_in.link(True)).status_code == 409
    assert telos_sign_in.WRITE_SCOPE in telos_sign_in.grant().scopes


@pytest.mark.anyio
async def test_reporting_catalog_hides_management(hosted):
    from campaign_mcp.catalog import AD_MANAGEMENT_TOOLS
    assert approve(telos_sign_in.link(True)).status_code == 200
    names = {t.name for t in await cli.server.list_tools()}
    assert names.isdisjoint(AD_MANAGEMENT_TOOLS)
    assert "connect_ad_accounts" in names
    with pytest.raises(telos_sign_in.TelosError, match="campaign:ads"):
        await cli.server.call_tool("prepare_ad", {})
