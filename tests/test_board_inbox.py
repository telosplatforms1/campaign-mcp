from unittest.mock import Mock, patch

import httpx
import pytest

from campaign_mcp import board_server, distribution, haro
from campaign_mcp.storage import use_campaign_file

HOST = "http://127.0.0.1:8123"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client(tmp_path, anyio_backend):
    with use_campaign_file(tmp_path / "local.db"):
        app = board_server.create_app("secret", haro_topics=["Fallback"])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=HOST,
                                     headers={"origin": HOST}) as http:
            yield http


@pytest.mark.anyio
async def test_private_inbox(client):
    with patch.object(haro, "installed_feed", return_value=None) as plugin:
        for path in ("/haro/", "/haro/app.js", "/haro/oauth/callback"):
            assert (await client.get(path)).status_code == 403
        assert (await client.post("/haro/config")).status_code == 403
        await client.get("/?key=secret")
        assert (await client.get("/haro/")).status_code == 200
        assert (await client.get("/haro/fonts/lato-700-latin.woff2")).status_code == 200
        assert (await client.get("/haro/haro.py")).status_code == 404
        assert (await client.post("/haro/sync", headers={"origin": "https://other.invalid"})).status_code == 403
        plugin.assert_not_called()
        config = (await client.post("/haro/config")).json()
        assert config["topics"] == ["Fallback"] and not config["feed"]
        assert (await client.post("/haro/paste", content=b"a" * (haro.LIMIT + 1))).status_code == 413
        result = await client.post("/haro/paste", content="Summary: A question\nQuery: How does the project work?")
        assert len(result.json()["items"]) == 1
        assert (await client.post("/haro/feed/submit")).status_code == 404


@pytest.mark.anyio
async def test_profile_and_consent(client):
    feed = Mock(status="off")
    feed.name = "Example"
    feed.begin.return_value = "https://example.invalid/login"
    feed.finish.return_value = True
    with patch.object(haro, "installed_feed", return_value=feed), patch.object(haro, "apple_mail") as mail:
        distribution.distribution_setup("example.org", brand="Example", topics=["Software"], competitors=["Acme"])
        await client.get("/?key=secret")
        config = (await client.post("/haro/config")).json()
        assert config["site"] == "example.org" and config["topics"] == ["Software", "Acme"]
        assert distribution.distribution_setup("example.org")["haro"] == "off"
        distribution.distribution_setup("other.example")
        config = (await client.post("/haro/config")).json()
        assert not config["site"] and len(config["sites"]) == 2
        assert not feed.mock_calls
        assert (await client.post("/haro/feed/connect")).status_code == 200
        feed.begin.assert_called_once_with(HOST + "/haro/oauth/callback")
        assert (await client.get("/haro/oauth/callback?state=x&code=test")).status_code == 200
        feed.finish.assert_called_once_with({"state": ["x"], "code": ["test"]})
        mail.assert_not_called()
