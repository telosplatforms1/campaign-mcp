from time import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from campaign_mcp import board_server, connections, linkedin, oauth, shared_auth, telos_sign_in

HOST = "http://127.0.0.1:8123"
API = "/api/connectors"
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client(tmp_path, monkeypatch, anyio_backend):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    for key in ("CAMPAIGN_MCP_REPORTING_ONLY", "CAMPAIGN_MCP_TELOS_URL", "CAMPAIGN_MCP_TELOS_MCP_URL",
                "REDDIT_ADS_CLIENT_ID", "REDDIT_ADS_CLIENT_SECRET", "LINKEDIN_CLIENT_ID"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(telos_sign_in, "call_tool", AsyncMock())
    monkeypatch.setattr(telos_sign_in, "link", Mock(return_value="http://127.0.0.1:1234/read-only"))
    transport = httpx.ASGITransport(board_server.create_app("private"))
    async with httpx.AsyncClient(transport=transport, base_url=HOST, headers={"origin": HOST}) as http:
        yield http


async def test_private_page_and_local_summary(client, monkeypatch):
    for path in ("/connectors", API):
        assert (await client.get(path)).status_code == 403
    await client.get("/connectors?key=private")
    assert (await client.get("/connectors")).status_code == 200
    command = {"action": "telos_login"}
    assert (await client.post(API, headers={"origin": "https://other.example"}, json=command)).status_code == 403
    monkeypatch.setenv("OPENAI_ADS_API_KEY", "hidden-key")
    monkeypatch.setenv("REDDIT_ADS_CLIENT_SECRET", "hidden-secret")
    oauth.save_grant("tiktok", oauth.Grant("hidden-token", time() + 90, ("mcp:tt4b",), "hidden-refresh", True))
    oauth.save_grant("telos", oauth.Grant("hidden-grant", time() + 90, ("campaign:ads",)))
    response = await client.get(API)
    assert response.headers["cache-control"] == "no-store"
    assert "hidden-" not in response.text
    rows = {r["platform"]: r for r in response.json()["local"]}
    assert set(rows) == set(shared_auth.PROVIDERS)
    assert not rows["reddit"]["ready"]
    assert rows["openai"]["status"] == "configured"
    assert rows["tiktok"]["access"] == "read_and_write"
    assert rows["tiktok"]["automatic"]
    assert response.json()["telos"]["can_write"]
    telos_sign_in.call_tool.assert_not_called()
    telos_sign_in.link.assert_not_called()


async def test_reject_unsafe_requests(client, monkeypatch):
    await client.get("/?key=private")
    oauth.save_grant("reddit", oauth.Grant("private", time() + 60))
    monkeypatch.setenv("CAMPAIGN_MCP_REPORTING_ONLY", "1")
    for command in ({"action": "disconnect", "platform": "reddit", "confirm": "true"},
                    {"action": "disconnect", "platform": "reddit"},
                    {"action": "disconnect", "platform": "../reddit", "confirm": True},
                    {"action": "disconnect", "platform": "microsoft", "confirm": True},
                    {"action": "disconnect", "platform": "google", "confirm": True},
                    {"action": "telos_logout"}, {"action": "telos_connect"},
                    {"action": "connect", "platform": "linkedin", "token": "oops"}):
        assert (await client.post(API, json=command)).status_code == 400
    for action in ("telos_login", "connect"):
        assert (await client.post(API, json={"action": action, "read_only": False})).status_code == 403
    assert (await client.post(API, content=b"x" * 1025)).status_code == 413
    assert oauth.credential_path("reddit").exists()
    assert (await client.post(API, json={"action": "disconnect", "platform": "reddit", "confirm": True})).is_success
    assert not oauth.credential_path("reddit").exists()
    telos_sign_in.link.assert_not_called()


async def test_local_consent_and_checks(client, monkeypatch):
    await client.get("/?key=private")
    login = Mock(return_value={"status": "connected", "message": "private"})
    monkeypatch.setattr(linkedin, "login", login)
    command = {"action": "connect", "platform": "linkedin"}
    assert (await client.post(API, json=command)).status_code == 409
    login.assert_not_called()
    monkeypatch.setenv("LINKEDIN_CLIENT_ID", "hidden")
    for read_only in (True, False):
        assert (await client.post(API, json=command)).json() == {"status": "connected"}
        login.assert_called_with("hidden", read_only=read_only)
        command["read_only"] = False
    verify = Mock(return_value={"connections": {"linkedin": {"status": "connected", "account": "hidden"}}})
    monkeypatch.setattr(connections, "complete_ad_sign_in", verify)
    command = {"action": "verify", "platform": "linkedin"}
    assert (await client.post(API, json=command)).json() == {"status": "connected"}
    verify.assert_called_once_with(["linkedin"])
    verify.side_effect = ValueError("hidden")
    response = await client.post(API, json=command)
    assert response.status_code == 502 and "hidden" not in response.text


async def test_telos_consent_and_status(client):
    await client.get("/?key=private")
    assert (await client.post(API, json={"action": "telos_status"})).status_code == 409
    assert (await client.post(API, json={"action": "telos_login"})).json()["url"].endswith("/read-only")
    telos_sign_in.link.assert_called_once_with(read_only=True)
    grant = oauth.Grant("hidden", time() + 300, ("campaign:read",))
    oauth.save_grant("telos", grant)
    result = SimpleNamespace(isError=False, structuredContent={"connections": [
        {"platform": "microsoft", "status": "connected", "access": "read", "message": "hidden"},
        {"platform": "meta", "status": "hidden", "access": "hidden", "expires_at": "hidden"},
        {"platform": "hidden", "status": "connected"}]})
    telos_sign_in.call_tool.return_value = result
    response = await client.post(API, json={"action": "telos_status"})
    assert "hidden" not in response.text
    assert [r["platform"] for r in response.json()["connections"]] == ["microsoft", "meta"]
    telos_sign_in.call_tool.assert_awaited_once_with(grant, "ad_connections", {})
    command = {"action": "telos_connect", "platform": "microsoft"}
    assert (await client.post(API, json={**command, "read_only": False})).status_code == 403
    path = "/api/campaign-mcp/browser/microsoft?state=demo"
    for link in ("https://example.org" + path, "https://api.telosplatforms.com@evil.example" + path,
                 "https://api.telosplatforms.com/redirect", "javascript:alert(1)"):
        result.structuredContent = {"connections": {"microsoft": {"sign_in_url": link}}}
        response = await client.post(API, json=command)
        assert response.status_code == 502 and link not in response.text
    link = "https://api.telosplatforms.com" + path
    result.structuredContent = {"connections": {"microsoft": {"sign_in_url": link}}}
    assert (await client.post(API, json=command)).json() == {"url": link}
    telos_sign_in.call_tool.assert_awaited_with(grant, "connect_ad_accounts", {"platforms": ["microsoft"], "read_only": True})
    assert (await client.post(API, json={"action": "telos_logout", "confirm": True})).is_success
    assert telos_sign_in.grant() is None


EDIT = API + "/credentials"


@pytest.fixture
def device(monkeypatch):
    from campaign_mcp import connector_store

    for names in connector_store.FIELDS.values():
        for name in names:
            monkeypatch.delenv(name, raising=False)
    records = {}
    backend = Mock()
    backend.get_password.side_effect = lambda service, name: records.get((service, name))
    backend.set_password.side_effect = lambda service, name, value: records.update({(service, name): value})
    backend.delete_password.side_effect = lambda service, name: records.pop((service, name))
    monkeypatch.setattr(connector_store, "_backend", lambda: backend)
    return records


async def test_device_save_connect_rotate_delete(client, device, tmp_path, monkeypatch):
    from campaign_mcp import connector_store, reddit

    values = {"REDDIT_ADS_CLIENT_ID": "sample-id", "REDDIT_ADS_CLIENT_SECRET": "sample-secret"}
    command = {"action": "save", "platform": "reddit", "values": values}
    assert (await client.post(EDIT, json=command)).status_code == 403
    await client.get("/?key=private")
    assert (await client.post(EDIT, json=command, headers={"Origin": "http://localhost:4444"})).status_code == 403
    assert (await client.post(EDIT, json=command)).json() == {"status": "saved"}
    assert (await client.get(API)).json()["local"][0]["ready"]

    def approve(client_id, secret, *, write):
        assert (client_id, secret, write) == ("sample-id", "sample-secret", False)
        oauth.save_grant("reddit", oauth.Grant("sample-token", time() + 3600, ("adsread",)))
        return {"status": "connected"}

    monkeypatch.setattr(reddit, "login", approve)
    assert (await client.post(API, json={"action": "connect", "platform": "reddit"})).json()["status"] == "connected"
    assert oauth.load_grant("reddit", "").access_token == "sample-token"
    assert "sample-" not in (await client.get(API)).text
    assert all(b"sample-" not in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    assert (await client.post(EDIT, json=command)).status_code == 409
    values["REDDIT_ADS_CLIENT_SECRET"] = "replacement"
    assert (await client.post(EDIT, json={**command, "confirm": True})).is_success
    assert connector_store.get("REDDIT_ADS_CLIENT_SECRET") == "replacement"
    assert not oauth.credential_path("reddit").exists()
    assert not any("sample-token" in text for text in device.values())
    delete = {"action": "remove", "platform": "reddit"}
    assert (await client.post(EDIT, json=delete)).status_code == 409
    assert (await client.post(EDIT, json={**delete, "confirm": True})).is_success
    assert not device and not connector_store.get("REDDIT_ADS_CLIENT_SECRET")


async def test_untrusted_fields_and_locked_store(client, device, tmp_path, monkeypatch):
    from campaign_mcp import connector_store

    await client.get("/?key=private")
    command = {"action": "save", "platform": "openai"}
    for field, value in (("PATH", "sensitive"), ("OPENAI_ADS_API_KEY", "a\nsensitive"),
                         ("OPENAI_ADS_API_KEY", ""), ("OPENAI_ADS_API_KEY", "sensitive" * 120)):
        response = await client.post(EDIT, json={**command, "values": {field: value}})
        assert response.status_code == 400 and "sensitive" not in response.text
    monkeypatch.setattr(connector_store, "_backend", Mock(side_effect=PermissionError("sensitive")))
    response = await client.post(EDIT, json={**command, "values": {"OPENAI_ADS_API_KEY": "sensitive"}})
    assert response.status_code == 503 and "sensitive" not in response.text
    assert not device and not list(tmp_path.rglob("*.json"))


@pytest.mark.parametrize("platform", ["linkedin", "x", "meta", "tiktok", "openai", "xai", "perplexity", "x_library"])
async def test_live_lookup_profile_isolation_and_env(client, device, tmp_path, monkeypatch, platform):
    from campaign_mcp import ads_mcp, connector_store, credential_context, openai_ads, research_sources

    await client.get("/?key=private")
    key, = connector_store.FIELDS[platform]
    command = {"action": "save", "platform": platform, "values": {key: "personal"}}
    assert (await client.post(EDIT, json=command)).is_success
    if platform in ads_mcp.PLATFORMS:
        assert ads_mcp.PLATFORMS[platform].client_id == "personal"
    elif platform == "openai":
        assert openai_ads._key() == "personal"
    elif platform in ("xai", "perplexity"):
        assert research_sources.provider_key(key) == "personal"
    else:
        assert connector_store.get(key) == "personal"
    with credential_context.use_grants({}):
        assert not connector_store.get(key)
    monkeypatch.setenv(key, "deployment")
    assert connector_store.get(key) == "deployment"
    assert (await client.post(EDIT, json={**command, "confirm": True})).status_code == 400
    monkeypatch.delenv(key)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "other"))
    assert not connector_store.get(key)


async def test_google_desktop_refresh(client, device, monkeypatch):
    from campaign_mcp import google

    await client.get("/?key=private")
    values = {"GOOGLE_ADS_CLIENT_ID": "desktop", "GOOGLE_ADS_CLIENT_SECRET": "sensitive"}
    monkeypatch.setattr(oauth, "await_authorization", Mock(return_value=("code", "http://127.0.0.1:4444/callback")))
    exchange = Mock(side_effect=[oauth.Grant("access", time() + 3600, (google.SCOPE,), "refresh"),
                                 oauth.Grant("new-token", time() + 3600)])
    monkeypatch.setattr(oauth, "exchange_code", exchange)
    assert (await client.post(EDIT, json={"action": "save", "platform": "google", "values": values})).is_success
    assert google._headers() == {"Authorization": "Bearer new-token"}
    assert exchange.call_args.args[1]["refresh_token"] == "refresh"
    assert "sensitive" not in (await client.get(API)).text


async def test_dataforseo_login_pair_is_private(client, device, monkeypatch):
    from campaign_mcp import google_tracking
    for name in ["DATAFORSEO_LOGIN", "DATAFORSEO_PASSWORD"]:
        monkeypatch.delenv(name, raising=False)
    await client.get("/?key=private")
    command = {"action": "save", "platform": "dataforseo",
               "values": {"DATAFORSEO_LOGIN": "login@test.invalid"}}
    assert (await client.post(EDIT, json=command)).status_code == 400
    command["values"]["DATAFORSEO_PASSWORD"] = "secret-fixture"
    response = await client.post(EDIT, json=command)
    assert response.is_success and "secret-fixture" not in response.text
    assert google_tracking.credentials() == ("login@test.invalid", "secret-fixture")


async def test_automation_bundles_are_private(client, device, monkeypatch):
    from campaign_mcp import connector_store, publishing, routine_clicks

    values = {
        "wordpress": {"DF_WP_SITE": "example.org", "DF_WP_USER": "author", "DF_WP_APP_PASSWORD": "fixturepass"},
        "ad_export": {"DF_POSTHOG_SITE": "example.org", "DF_POSTHOG_REGION": "eu",
                      "DF_POSTHOG_PROJECT_KEY": "phc_fixture", "DF_AD_ACCOUNTS": '[{"platform":"google","account_id":"123"}]'},
    }
    await client.get("/?key=private")
    for platform, data in values.items():
        for key in data:
            monkeypatch.delenv(key, raising=False)
        response = await client.post(EDIT, json={"action": "save", "platform": platform, "values": data})
        assert response.is_success
        snapshot = (await client.get(API)).text
        assert "phc_fixture" not in snapshot and "fixturepass" not in snapshot
    assert publishing.credentials("example.org") == ("author", "fixturepass")
    assert routine_clicks.binding("example.org")
    monkeypatch.setenv("DF_WP_SITE", "other.org")
    with pytest.raises(ValueError):
        publishing.credentials("other.org")


async def test_add_named_telos_connection_and_reconnect_only_that_row(client):
    await client.get("/?key=private")
    grant = oauth.Grant("hidden", time() + 300, ("campaign:read",))
    oauth.save_grant("telos", grant)
    cid = "1400793f-0eda-4c30-be9b-694c7f88b35e"
    result = SimpleNamespace(isError=False, structuredContent={"connections": [
        {"platform": "x", "connection_id": cid, "label": "Personal", "status": "connected", "access_token": "hidden"}]})
    telos_sign_in.call_tool.return_value = result
    response = await client.post(API, json={"action": "telos_status"})
    assert "hidden" not in response.text
    assert response.json()["connections"][0]["label"] == "Personal"
    link = "https://api.telosplatforms.com/api/campaign-mcp/browser/x?state=demo"
    result.structuredContent = {"connections": {"x": {"sign_in_url": link}}}
    for target in ({"add_label": "Personal"}, {"connection_id": cid}):
        command = {"action": "telos_connect", "platform": "x", **target}
        assert (await client.post(API, json=command)).json() == {"url": link}
        telos_sign_in.call_tool.assert_awaited_with(grant, "connect_ad_accounts",
                                                    {"platforms": ["x"], "read_only": True, **target})
