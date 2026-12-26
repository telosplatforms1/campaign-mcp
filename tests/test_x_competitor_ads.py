import json

import httpx
import pytest
from bs4 import BeautifulSoup

from campaign_mcp import board_server, boards, competitor_ads, website_audit, x_competitor_ads as x
from campaign_mcp.storage import use_campaign_file


def test_company_handles():
    def parse(html):
        return x.handle(BeautifulSoup(html, "html.parser"), {})
    assert parse('<footer><a href="https://twitter.com/Other/"></a></footer>') == "other"
    assert not parse('<footer><a href="https://x.com/intent/share"></a></footer>')
    assert not parse('<meta name="twitter:site" content="@one"><footer><a href="https://x.com/two"></a></footer>')
    assert not parse('<footer><a href="https://x.com.example.org/Other"></a></footer>')
    assert not x._rows("Post ID,Impressions\n12,100\n12,100", "1", "other")


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
@pytest.mark.parametrize("mode", ["import", "denied", "empty", "unconfigured"])
async def test_confirmed_ad_search(tmp_path, monkeypatch, mode, anyio_backend):
    requests = []
    def handler(request):
        requests.append(request.url.host)
        if request.url.host == "ton.x.com":
            assert "authorization" not in request.headers
            return httpx.Response(200, text="" if mode == "empty" else
                "Tweet URL,Impressions,Reach\nhttps://twitter.com/other/status/42,200,50\n"
                "https://x.com/other/status/43,50,10")
        assert request.headers["authorization"] == "Bearer test"
        if "username" in request.url.path:
            assert request.url.path.endswith("/other")
            if mode == "denied":
                return httpx.Response(403)
            data = {"id": "710", "username": "Other"}
        elif request.method == "POST":
            variables = json.loads(request.content)["variables"]
            assert variables["user"] == "710" and variables["geoLocation"] in x.MARKETS
            data = {"exportId": "export"}
        elif request.url.path == "/2/tweets":
            assert request.url.params["ids"] == "42,43"
            data = [{"id": "42", "text": "Test post", "author_id": "710"},
                    {"id": "43", "text": "Wrong author", "author_id": "705"}]
        else:
            data = {"downloadUrl": "https://ton.x.com/report"}
        return httpx.Response(200, json={"data": data})

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.delenv(competitor_ads.META_TOKEN, raising=False)
    monkeypatch.setenv("CAMPAIGN_MCP_X_LIBRARY_TOKEN", "" if mode == "unconfigured" else "test")
    monkeypatch.setattr(competitor_ads, "_bing_ads", lambda *args: [
        dict(headline="Keep me", description="Storage", library_id="155", source_url="https://adlibrary.ads.microsoft.com/")])
    html = '<title>Other</title><meta name="twitter:site" content="@Other"><main>Storage</main>'
    monkeypatch.setattr(website_audit.Reader, "read", lambda self, url: (url, html, ""))
    host = "http://127.0.0.1:8123"
    site = "example.org"
    with use_campaign_file(tmp_path / "campaign.db"):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(board_server.create_app("private")),
                                     base_url=host, headers={"origin": host}) as browser:
            await browser.get("/?key=private")
            await browser.post("/api/workspace/websites", json=dict(site=site, brand="Example", topics=["Books"], competitors=[]))
            preview = (await browser.post("/api/workspace/preview-competitor", json=dict(site=site, domain="other.example"))).json()
            assert preview["x_handle"] == "other" and not requests
            result = (await browser.post("/api/workspace/add-competitor",
                                         json=dict(site=site, token=preview["token"], x_handle="forged"))).json()
            saved = boards.get_creative_board(result["board_id"])
            items = saved["board"]["items"]
            assert any(i["placement"] == "bing_search" for i in items)
            if mode == "import":
                assert result["found"] == 2 and requests.count("ton.x.com") == 3
                item, = [i for i in items if i["placement"] == "x_post"]
                assert item["x_user_id"] == "710" and item["market"] == "DE"
                assert item["source_url"] == "https://x.com/other/status/42"
                assert saved["performance"][item["id"]]["history"][0]["metrics"]["reach"] == 50
            else:
                assert result["found"] == 1
                assert {"denied": "unavailable", "empty": "No X ads", "unconfigured": "skipped"}[mode] in result["x_status"]
                if mode == "unconfigured":
                    assert not requests
