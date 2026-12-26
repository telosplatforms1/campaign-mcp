import json
from datetime import date, timedelta
from unittest.mock import Mock

import anyio
import httpx
import pytest

from campaign_mcp import cli, oauth, scheduled_reviews, search_console as sc
from campaign_mcp.catalog import register_tools

SITE = "sc-domain:example.com"
BLOG = "https://example.com/blog/"
MAP = "https://example.com/sitemap.xml"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)
    stored = dict(site=SITE, scope=sc.READ, client_id="id", client_secret="private", refresh_token="refresh")
    monkeypatch.setattr(sc.connector_store, "read", lambda name: stored.copy())
    monkeypatch.setattr(sc.connector_store, "save", lambda name, values: stored.update(values))
    monkeypatch.setattr(oauth, "exchange_code", lambda *args, **kw: oauth.Grant(
        "access", 9999999999, kw["requested_scopes"], "new-refresh"))
    mock = Mock()
    monkeypatch.setattr(httpx, "request", mock)
    return stored, mock


def test_consent_and_property_pin(client, monkeypatch):
    stored, mock = client
    monkeypatch.setattr(sc, "_client", lambda: dict(client_id="id", client_secret="private"))
    callback = Mock(return_value=("code", "http://127.0.0.1:1111/callback"))
    monkeypatch.setattr(oauth, "await_authorization", callback)
    mock.return_value = httpx.Response(200, json={"siteEntry": [
        {"siteUrl": SITE, "permissionLevel": "siteOwner"},
        {"siteUrl": "sc-domain:bad.com", "permissionLevel": "siteUnverifiedUser"}]})
    result = sc.search_console_connect(SITE, True, True)
    assert result["properties"] == {SITE: "siteOwner"} and stored["scope"] == sc.WRITE
    assert callback.call_args.args[1]["code_challenge_method"] == "S256"
    assert "private" not in json.dumps(result) and "new-refresh" not in json.dumps(result)
    assert sc.search_console_connect("sc-domain:bad.com")["status"] == "wrong_property"
    assert sc.search_console_inspect_url("sc-domain:bad.com", BLOG)["status"] == "wrong_property"


def test_report(client):
    _, mock = client
    recent = date.today() - timedelta(days=4)
    def query(method, url, **kwargs):
        assert method == "POST" and "sc-domain%3Aexample.com" in url
        assert kwargs["headers"]["Authorization"] == "Bearer access"
        body = kwargs["json"]
        assert body["dataState"] == "final" and body["type"] == "web"
        dim = body.get("dimensions", [None])[0]
        if dim == "date":
            return httpx.Response(200, json={"rows": [{"keys": [str(recent)]}]})
        assert body["dimensionFilterGroups"][0]["filters"][0]["expression"] == r"^https://example\.com/blog/"
        end = date.fromisoformat(body["endDate"])
        assert end - date.fromisoformat(body["startDate"]) == timedelta(days=6)
        assert end in (recent, recent-timedelta(days=7))
        now = end == recent
        if dim == "query" and not now:
            return httpx.Response(200, json={})
        return httpx.Response(200, json={"rows": [dict(keys=[BLOG+"a" if dim == "page" else "term"],
                clicks=0 if now else 1, impressions=40 if now else 10, position=12 if now else 15,
                ctr=0 if now else 0.1)]})
    mock.side_effect = query
    result = sc.search_console_performance(SITE, BLOG)
    assert result["change"] == {"clicks": -1, "impressions": 30, "ctr_pct": -10, "position": -3}
    assert result["queries"][0]["prior"]["clicks"] is None
    assert sc.search_console_keywords(SITE, BLOG)["queries"] == result["queries"]
    assert "clicks_down" in sc.search_console_opportunities(SITE, BLOG)["opportunities"][0]["reasons"]
    assert sc.search_console_performance(SITE, BLOG, str(date.today()))["status"] == "not_final"


def test_write_guards(client):
    stored, mock = client
    assert sc.search_console_submit_sitemap(SITE, MAP)["status"] == "confirmation_required"
    assert sc.search_console_submit_sitemap(SITE, MAP, True)["status"] == "read_only"
    stored["scope"] = sc.WRITE
    for bad in ("https://notexample.com/sitemap.xml", "https://example.com@evil.io/sitemap.xml",
                "http://example.com/sitemap.xml", BLOG+"../sitemap.xml"):
        assert sc.search_console_submit_sitemap(SITE, bad, True)["status"] == "invalid_url"
    mock.assert_not_called()
    mock.return_value = httpx.Response(204)
    assert sc.search_console_submit_sitemap(SITE, MAP, True)["status"] == "submitted"
    assert mock.call_args.args == ("PUT", sc.API+"/sc-domain%3Aexample.com/sitemaps/https%3A%2F%2Fexample.com%2Fsitemap.xml")
    mock.side_effect = httpx.ReadTimeout("sensitive")
    assert sc.search_console_submit_sitemap(SITE, MAP, True)["status"] == "uncertain"
    assert mock.call_count == 2


@pytest.mark.parametrize("code,status", [(401,"reconnect"),(403,"access_denied"),(429,"rate_limited"),(503,"unavailable")])
def test_errors(client, code, status):
    _, mock = client
    mock.return_value = httpx.Response(code, text="sensitive")
    result = sc.search_console_performance(SITE,BLOG)
    assert result["status"] == status and "sensitive" not in str(result)


def test_inspect(client):
    _, mock = client
    for verdict, canonical, expected in [("PASS", BLOG+"a", True), ("PASS", BLOG+"b", None),
                                         ("NEUTRAL", None, False), ("VERDICT_UNSPECIFIED", None, None)]:
        mock.return_value = httpx.Response(200, json={"inspectionResult":{"indexStatusResult":{
            "verdict":verdict, "googleCanonical":canonical}}})
        assert sc.search_console_inspect_url(SITE, BLOG+"a")["indexed"] is expected
        assert mock.call_args.args == ("POST",sc.INSPECT)
    mock.return_value = httpx.Response(200,json={"isPending":True})
    assert sc.search_console_sitemap_status(SITE, MAP)["isPending"] is True


def test_registration(client, monkeypatch):
    monkeypatch.setattr(cli.telos_sign_in, "connector_grant", lambda: None)
    names = lambda srv: {t.name for t in anyio.run(srv.list_tools) if t.name.startswith("search_console_")}
    local = names(cli.server)
    assert "search_console_last_day" in local
    assert len(local) == 8
    assert local - scheduled_reviews.TOOLS == {"search_console_connect", "search_console_submit_sitemap"}
    hosted = cli.FastMCP("hosted")
    register_tools(hosted, hosted=True, state_enabled=True)
    assert not names(hosted)
    client[1].return_value = httpx.Response(200, json={"rows":[]})
    result = anyio.run(cli.server.call_tool, "search_console_performance", dict(site=SITE,prefix=BLOG))
    from campaign_mcp.history_sources import payload
    from mcp.types import CallToolResult
    assert payload(CallToolResult(content=result) if isinstance(result, list) else result)["status"] == "no_data"


def test_production_read_only(tmp_path, monkeypatch, client):
    from campaign_mcp import local_research, telos_sign_in
    from campaign_mcp.history_sources import payload
    from mcp.types import CallToolResult
    monkeypatch.setattr(sc.oauth.Path, "home", lambda: tmp_path)
    monkeypatch.delenv("CAMPAIGN_MCP_TEST_PROFILE", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "production"))
    monkeypatch.setattr(telos_sign_in, "connector_grant", lambda: None)
    ledger = local_research._path()
    ledger.parent.mkdir(parents=True)
    ledger.touch()
    server = scheduled_reviews.review_server(ledger.parent.parent)
    client[1].return_value = httpx.Response(200, json={"path":MAP,"isPending":False})
    response = anyio.run(server.call_tool, "search_console_sitemap_status", {"site":SITE, "sitemap":MAP})
    assert payload(CallToolResult(content=response) if isinstance(response, list) else response)["path"] == MAP
    with pytest.raises(ValueError, match="Unavailable"):
        anyio.run(server.call_tool, "search_console_submit_sitemap", {"site":SITE, "sitemap":MAP, "confirm":True})
    assert client[1].call_count == 1


def test_no_credential_fallback_in_hosted_requests(client):
    with sc.credential_context.use_grants({}):
        assert sc.search_console_performance(SITE, BLOG)["status"] == "unavailable"
    client[1].assert_not_called()


def test_client_configuration_excludes_ads_grant(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    identity = dict(client_id="sample.apps.googleusercontent.com", client_secret="example")
    oauth.save_private_json(oauth.credential_path("google-ads-adc"),
                            dict(identity, type="authorized_user", refresh_token="ads-only"))
    assert sc._client() == identity
    custom = dict(identity, client_id="custom.apps.googleusercontent.com")
    oauth.save_private_json(oauth.credential_path("search-console-client"), {"installed":custom})
    assert sc._client() == custom
