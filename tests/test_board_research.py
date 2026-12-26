from datetime import datetime, timedelta, timezone

import anyio
import httpx
import pytest

from df_query_fixtures import panel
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
async def test_performance_serves_saved_ranges_during_refresh(client, monkeypatch):
    from campaign_mcp import board_performance, board_performance_cache

    await client.get("/?key=private")
    distribution.distribution_setup(SITE, brand="Example", topics=["Storage"], competitors=["Other"])
    scope_key = "example-reporting-profile"
    monkeypatch.setattr(board_performance_cache, "scope", lambda site, profile: scope_key)
    dates = dict(start="2026-01-02", end="2026-01-03")
    params = dict(site=SITE, **dates)
    live_started, finish_live = anyio.Event(), anyio.Event()
    continue_overview, overview_complete = anyio.Event(), anyio.Event()
    old = dict(day=dates["start"], end=dates["end"], providers=[dict(platform="meta", accounts=[])])
    new = dict(old, providers=[dict(platform="google", accounts=[])])
    board_performance_cache.save(scope_key, dates["start"], dates["end"], 1, old)
    calls = []

    async def live(approach, start, end, *, on_overview):
        on_overview(dict(new, pending_platforms=["meta"]))
        calls.append((start, end))
        live_started.set()
        await continue_overview.wait()
        on_overview(new)
        overview_complete.set()
        await finish_live.wait()
        return new

    monkeypatch.setattr(board_performance, "live", live)
    path = API + "live-accounts"
    results = []

    async def refresh():
        results.append((await client.get(path, params=params)).json())

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(refresh)
        await live_started.wait()
        saved = await client.get(path, params=dict(params, cached=1))
        assert saved.json()["report"] == old
        overview = await client.get(path, params=dict(params, overview=1))
        assert overview.json()["report"] == dict(new, pending_platforms=["meta"])
        assert overview.json()["version"] == 1
        continue_overview.set()
        await overview_complete.wait()
        updated = await client.get(path, params=dict(params, overview=1, after=overview.json()["version"]))
        assert updated.json()["report"] == new
        assert updated.json()["version"] == 2
        assert not results
        different_range = await client.get(path, params=dict(params, end="2026-01-04", cached=1))
        assert different_range.json()["report"] is None
        tasks.start_soon(refresh)
        await anyio.wait_all_tasks_blocked()
        assert len(calls) == 1
        finish_live.set()
    assert results == [new, new]
    assert (await client.get(path, params=dict(params, cached=1))).json()["report"] == new

    async def unavailable(*args, **kwargs):
        return {"message": "Could not reach Telos. Refresh to retry."}

    monkeypatch.setattr(board_performance, "live", unavailable)
    assert "message" in (await client.get(path, params=params)).json()
    assert (await client.get(path, params=dict(params, cached=1))).json()["report"] == new
    scope_key = "different-reporting-profile"
    assert (await client.get(path, params=dict(params, cached=1))).json()["report"] is None


@pytest.mark.anyio
async def test_workspace_evidence_and_cross_workflow_updates(client):
    await client.get("/?key=private")
    for site in (SITE, "second.example"):
        distribution.distribution_setup(site, brand="Example", topics=["Storage"], competitors=["Other"], buyer_plan=panel("Storage"))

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


@pytest.mark.anyio
async def test_add_competitor_board(client, monkeypatch):
    await client.get("/?key=private")
    url = API + "add-competitor"
    preview = API + "preview-competitor"
    data = dict(site=SITE, domain="https://www.other.example/signup?ref=private")
    assert (await client.post(preview, json=data)).status_code == 400
    await client.post(API + "websites", json=dict(site=SITE, brand="Example", topics=["Storage"], competitors=["Other"]))
    assert (await client.post(url, json=data | dict(name="Other"))).status_code == 400
    reads, calls = [], []

    def read(reader, target):
        reads.append(target)
        return target, ('<meta property="og:site_name" content="Other">'
                        '<meta name="description" content="Storage tools">'), ""

    monkeypatch.setattr(board_research.website_audit.Reader, "read", read)
    monkeypatch.setattr(board_research.automation, "_discover_ads", lambda *args: calls.append(args))
    for domain in [SITE, "localhost", "user@other.example", "127.0.0.1", "garbage", "file:///tmp/test"]:
        assert (await client.post(preview, json=data | dict(domain=domain))).status_code == 400
    assert not reads
    company = (await client.post(preview, json=data)).json()
    assert reads == ["https://www.other.example/"]
    assert company["name"] == "Other" and company["description"] == "Storage tools"
    assert not company["mismatch"] and not calls
    assert not (await client.get("/api/campaigns")).json()["campaigns"]
    confirm = dict(site=SITE, token=company["token"], name="Forged", domain="wrong.example", search=False)
    saved = (await client.post(url, json=confirm)).json()
    assert saved["found"] == 0
    assert calls[0][:3] == (SITE, "Other", "other.example")
    assert calls[0][3]["board_id"] == saved["board_id"]
    assert (await client.post(url, json=confirm)).status_code == 400
    other = (await client.post(preview, json=data | dict(domain="different.example"))).json()
    assert other["mismatch"]
    assert (await client.post(url, json=dict(site=SITE, token=other["token"]))).status_code == 400
    row, = (await client.get("/api/campaigns")).json()["campaigns"]
    assert row["board_id"] == saved["board_id"] and row["items"] == 0
    assert row["competitor_of"] == SITE and row["brand"] == "Other"
    assert len(calls) == 1


@pytest.mark.parametrize("html", ["", "<title>For sale</title>", "<title>Domain for sale</title><h1>Buy</h1>",
                                  "<title>Gibberish</title><p>Test</p>", "<title>Just a moment...</title>"])
def test_reject_unverified_competitor(monkeypatch, html):
    monkeypatch.setattr(board_research.website_audit.Reader, "read", lambda self, url: (url, html, "" if html else "failed"))
    with pytest.raises(ValueError):
        board_research.competitor_preview.preview(SITE, "gibberish.example")


@pytest.mark.anyio
async def test_confirm_competitor_imports_public_ads(client, monkeypatch):
    from campaign_mcp import competitor_ads
    await client.get("/?key=private")
    await client.post(API + "websites", json=dict(site=SITE, brand="Example", topics=["Books"], competitors=[]))
    html = '<title>Book storage | Rival</title><meta name="description" content="Digital books">'
    monkeypatch.setattr(board_research.website_audit.Reader, "read", lambda self, url: (url, html, ""))
    monkeypatch.delenv(competitor_ads.META_TOKEN, raising=False)
    monkeypatch.setattr(competitor_ads, "_bing_ads", lambda name, domain: [
        dict(headline="Store your books", description="Cloud storage", library_id="12345",
             source_url="https://adlibrary.ads.microsoft.com/")])
    result = await client.post(API + "preview-competitor", json=dict(site=SITE, domain="rival.example"))
    assert result.json()["name"] == "Rival"
    saved = await client.post(API + "add-competitor", json=dict(site=SITE, token=result.json()["token"]))
    assert saved.json()["found"] == 1
    row, = (await client.get("/api/campaigns")).json()["campaigns"]
    assert row["board_id"] == saved.json()["board_id"] and row["platforms"] == ["Microsoft"]
