from datetime import datetime, timedelta, timezone

import httpx
import pytest

from campaign_mcp import board_research, board_server, distribution
from campaign_mcp.storage import use_campaign_file

HOST = "http://127.0.0.1:8123"
SITE = "example.org"
API = "/api/workspace/"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client(tmp_path, anyio_backend):
    with use_campaign_file(tmp_path / "local.db"):
        transport = httpx.ASGITransport(board_server.create_app("private"))
        async with httpx.AsyncClient(transport=transport, base_url=HOST, headers={"origin": HOST}) as http:
            yield http


@pytest.mark.anyio
async def test_workspace_routes_and_isolation(client):
    for page in board_research.PAGES:
        assert (await client.get("/" + page)).status_code == 403
        assert (await client.get(API + page)).status_code == 403
    await client.get("/?key=private")
    data = dict(site=SITE, brand="Example", topics=["Storage"], competitors=["Other"])
    assert (await client.post(API + "websites", headers={"origin": "https://other.example"}, json=data)).status_code == 403
    assert (await client.get(API + "websites")).json()["sites"] == []
    assert (await client.post(API + "websites", json=data)).json()["site"] == SITE
    assert distribution.distribution_setup(SITE)["haro"] == "off"
    assert (await client.post(API + "publish", json=data)).status_code == 404
    assert (await client.get(API + "content", params={"site": "unknown.org"})).status_code == 400
    for page in board_research.PAGES:
        assert (await client.get("/" + page)).status_code == 200
        response = await client.get(API + page, params={"site": SITE})
        assert response.status_code == 200, page
        assert "database_path" not in response.text
    assert (await client.get(API + "websites")).json()["sites"] == [dict(data, approach=None, daily=False, haro="off")]
    for mode in ("telos", "open_source"):
        assert (await client.post(API + "websites", json=dict(data, approach=mode))).is_success
        assert distribution.distribution_setup(SITE)["approach"] == mode
        assert (await client.get(API + "websites")).json()["sites"][0]["approach"] == mode
    assert (await client.post(API + "websites", json=dict(data, approach="other"))).status_code == 400


@pytest.mark.anyio
async def test_workspace_evidence_and_cross_workflow_updates(client):
    await client.get("/?key=private")
    for site in (SITE, "second.example"):
        distribution.distribution_setup(site, brand="Example", topics=["Storage"], competitors=["Other"])

    async def get(key, **params):
        response = await client.get(API + key, params={"site": SITE, **params})
        assert response.status_code == 200
        return response.json()

    async def save(key, **item):
        return await client.post(API + key, json={"site": SITE, "item": item})

    report = await get("aeo-geo")
    assert len(report["questions"]) == 3 and report["current"]["brand_inclusion"] is None
    article = "https://news.example/story"
    sample = dict(engine="Test", question=report["questions"][0]["question"],
                  observed_at=(datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat(),
                  answer="Other is an option.", citations=[article])
    assert (await save("answer", origin="local", **sample)).json()["new_prospects"] == 0
    assert (await get("backlinks"))["pages"] == 0
    assert (await save("answer", origin="observed", **sample)).json()["new_prospects"] == 1
    assert (await get("competitors"))["gaps"][0]["exclusive_vs_brand"] == 1
    assert (await get("content"))["briefs"][0]["missed_answers"] == 1
    assert (await get("backlinks", site="second.example"))["pages"] == 0
    assert (await get("articles"))["queue"]["due"] == 1
    assert (await save("link", source="javascript:bad", channel="citation", evidence="x")).status_code == 400
    result = await save("link", source=article, channel="citation", evidence="Verified link", check="found",
                        target="https://example.org/")
    assert result.status_code == 200
    assert (await get("backlinks"))["live"] == 1
    assert (await save("audit", url="https://example.org/", format="text", content="Storage tips")).status_code == 200
    assert len((await get("content"))["pages"]) == 1
    assert (await save("article", source=article, html='<a href="https://example.org/">Example</a>')).status_code == 200
    assert (await get("articles"))["articles"] == 1
