"""Setup help stays identical across the private board and MCP tools."""
import json
from unittest.mock import Mock
from urllib.parse import urlsplit

import httpx
import pytest

from campaign_mcp import board_server, cli, connector_guides, connector_store, shared_auth, telos_sign_in


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_agent_and_board_serve_the_same_guides(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("CAMPAIGN_MCP_TELOS_URL", "https://telos.example")
    monkeypatch.setenv("REDDIT_ADS_CLIENT_SECRET", "never-return-this-value")
    monkeypatch.setattr(telos_sign_in, "link", Mock(side_effect=AssertionError("no login")))
    monkeypatch.setattr(connector_store, "_backend", Mock(side_effect=AssertionError("no keychain")))
    host = "http://127.0.0.1:8123"
    transport = httpx.ASGITransport(board_server.create_app("private"))
    async with httpx.AsyncClient(transport=transport, base_url=host) as browser:
        await browser.get("/connectors?key=private")
        guides = (await browser.get("/api/connectors")).json()["guides"]
    assert "connector_setup_guide" in cli.server.instructions
    tools = {tool.name: tool for tool in await cli.server.list_tools()}
    assert tools["connector_setup_guide"].annotations.readOnlyHint
    assert set(guides["open_source"]) == set(connector_guides.NAMES) - {"microsoft"}
    assert set(guides["telos"]) == set(connector_guides.NAMES) - {"xai", "perplexity", "dataforseo", "x_library", "wordpress", "ad_export", "reddit_data", "exa", "parallel"}
    assert set(shared_auth.PROVIDERS) <= set(guides["telos"])
    assert set(connector_store.FIELDS) <= set(guides["open_source"])
    for mode, entries in guides.items():
        for key, item in entries.items():
            result = await cli.server.call_tool("connector_setup_guide", {"provider": key, "approach": mode})
            assert result[1]["guides"] == [item]
            assert "never-return-this-value" not in json.dumps(result[1])
            assert item["links"] and len(item["steps"]) >= 3
            assert item["access"] and item["cost"] and item["troubleshooting"]
            assert "login --provider" not in json.dumps(item)
            for link in item["links"]:
                url = urlsplit(link["url"])
                assert url.hostname and url.scheme == "https" and not url.username and not url.password
            if mode == "telos":
                assert not item["fields"] and item["callback"] is None
            else:
                assert set(item["fields"]) == set(connector_store.FIELDS.get(key, ()))
    assert guides["telos"]["openai"]["links"][0]["url"] == "https://ads.openai.com/"
    for key in (*shared_auth.PROVIDERS, "microsoft"):
        hosted = guides["telos"][key]
        assert "/platform/ad-connections" not in json.dumps(hosted)
        assert "Reporting only" in hosted["steps"][0] and "Refresh" in hosted["steps"][0]
        assert "Connectors" in hosted["steps"][0]
    assert "Connect → Reporting only → Continue" in guides["telos"]["reddit"]["steps"][1]
    assert "Connectors → Open source find Reddit Ads and select Setup" in guides["open_source"]["reddit"]["steps"][0]
    assert guides["open_source"]["reddit"]["callback"] == "http://127.0.0.1:8765/reddit/callback"
    assert "GOOGLE_ADS_DEVELOPER_TOKEN" not in guides["open_source"]["google"]["fields"]
    telos_sign_in.link.assert_not_called()
    connector_store._backend.assert_not_called()


def test_guide_directory_and_unavailable_routes():
    lookup = connector_guides.connector_setup_guide
    assert set(lookup()["providers"]) == {"telos", "open_source"}
    assert len(lookup("ChatGPT Ads")["guides"]) == 2
    assert lookup("microsoft", "open_source")["available"] is False
    assert lookup("xai", "telos")["alternative"] == "research"
    assert "providers" in lookup("unknown")


def test_board_link_targets_the_selected_tab(monkeypatch):
    server = board_server.BoardServer()
    try:
        monkeypatch.setattr(board_server, "_running", server)
        for approach in ("open_source", "telos"):
            result = board_server.open_creative_board(approach=approach)
            url = urlsplit(result["url"])
            assert url.path == "/connectors" and url.fragment == approach
            assert url.query == "key=" + server.token
        assert urlsplit(board_server.open_creative_board()["url"]).path == "/"
        monkeypatch.setattr(board_server.boards, "get_creative_board", lambda _: {"board": {"name": "Saved"}})
        board = board_server.open_creative_board("campaign", "telos")
        assert board["name"] == "Saved" and urlsplit(board["url"]).path == "/campaigns/campaign"
        with pytest.raises(ValueError):
            board_server.open_creative_board(approach="../outside")
    finally:
        server.socket.close()
