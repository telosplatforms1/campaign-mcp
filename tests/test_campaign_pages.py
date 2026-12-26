import asyncio
from io import BytesIO
import os
import shutil
import subprocess
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import httpx
import pytest

from campaign_mcp import boards, board_server, campaign_pages as pages, campaign_tracking as tracking
from campaign_mcp import conversion_tracking


@pytest.fixture(autouse=True)
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)
    monkeypatch.delenv("CAMPAIGN_MCP_TRACKING_PROBE", raising=False)


def campaign(destination=""):
    return boards.save_creative_board(boards.Board(
        brand="Example", name="Free trial", destination_url=destination,
        landing_page=dict(site="example.org", signup_url="https://app.example.org/join",
                          page_title="Try it today", page_body="Explore the product with a free trial.", cta="Join now"),
        items=[dict(placement="google_search", hook="Free trial"), dict(placement="linkedin_post", hook="Trial")]))


def test_automatic_build_reuse_and_tags():
    record = campaign()
    draft = record["landing"]
    assert draft["mode"] == "build" and draft["status"] == "review"
    assert draft["public_url"].endswith(record["board_id"])
    assert len(set(draft["links"].values())) == 2
    assert {parse_qs(urlsplit(url).query)["utm_source"][0] for url in draft["links"].values()} == {"google", "linkedin"}
    with ZipFile(BytesIO(pages.bundle(draft))) as z:
        assert b'data-df-signup' in z.read("index.html")
        assert b'campaign-attribution.js' in z.read("index.html")
        assert b'localhost' not in z.read("index.html")
    existing = campaign("https://example.org/trial")["landing"]
    assert existing["mode"] == "reuse" and existing["public_url"] == "https://example.org/trial"
    with ZipFile(BytesIO(pages.bundle(existing))) as z:
        assert "index.html" not in z.namelist()
        assert {"attribution-server.mjs", "campaign-attribution.js"} <= set(z.namelist())
    assert not pages.describe("id", {"competitor_of": "other", "items": []})


def test_private_preview_and_export_require_the_board_cookie():
    record = campaign()
    async def check():
        transport = httpx.ASGITransport(app=board_server.create_app("private"))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8123") as client:
            page = record["landing"]
            for path in (page["preview_path"], page["kit_path"]):
                assert (await client.get(path)).status_code == 403
            preview = await client.get(page["preview_path"] + "?key=private", follow_redirects=True)
            assert preview.status_code == 200 and "Try it today" in preview.text
            assert "campaign-attribution.js" not in preview.text
            kit = await client.get(page["kit_path"])
            assert kit.status_code == 200 and "attachment" in kit.headers["content-disposition"]
            assert "private" not in ZipFile(BytesIO(kit.content)).read("campaign.json").decode()
            assert "Attribution incomplete" in preview.text
    asyncio.run(check())


def test_manual_board_requires_real_evidence_and_invalidates_edits(monkeypatch):
    record = campaign("https://example.org/trial")
    board_id = record["board_id"]
    item = record["board"]["items"][0]["id"]
    record = boards.decide(board_id, record["revision"], [item], "approved")
    monkeypatch.setattr(conversion_tracking, "check_landing_page", lambda _: [])
    monkeypatch.setattr(tracking, "_account", lambda *args: None)
    result = pages.check_board_attribution(board_id, record["revision"], item, "USD", "1234567890", "321")
    assert result["status"] == "unverified" and not result["delivery_authorized"]
    saved = boards.get_creative_board(board_id)["landing"]["tracking"]
    assert saved[item]["status"] == "unverified"
    assert not boards.rename(board_id, "Changed")["landing"]["tracking"]
    with pytest.raises(ValueError, match="changed"):
        pages.check_board_attribution(board_id, record["revision"], item, "USD", "1234567890", "321")


def test_browser_tags_require_consent_and_survive_the_signup_handoff():
    if not os.getenv("DF_TEST_CHROMIUM"):
        pytest.skip("Set DF_TEST_CHROMIUM for local browser tests")
    from playwright.sync_api import sync_playwright
    data = campaign()["landing"]
    url = next(iter(data["links"].values())) + "&gclid=test-click"
    files = ZipFile(BytesIO(pages.bundle(data)))

    def route(r):
        path = urlsplit(r.request.url).path
        if path.endswith(".js"):
            r.fulfill(content_type="text/javascript", body=files.read("campaign-attribution.js"))
        elif path.endswith(".css"):
            r.fulfill(content_type="text/css", body=files.read("campaign-landing.css"))
        elif path == "/join":
            r.fulfill(content_type="text/html", body="<p>Signup</p>")
        else:
            r.fulfill(content_type="text/html", body=files.read("index.html"))

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
        page = browser.new_page(viewport=dict(width=375, height=740))
        page.route("**/*", route)
        page.goto(url)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert page.evaluate("window.dataLayer") is None
        page.locator("[data-df-deny]").click()
        assert "?" not in page.locator("a").first.get_attribute("href")
        page.reload()
        page.locator("[data-df-allow]").click()
        assert page.evaluate("window.dataLayer.map(x=>x.event)") == ["df_landing"]
        page.reload()
        page.locator("[data-df-allow]").click()
        assert page.evaluate("window.dataLayer") is None
        page.evaluate("document.querySelector('a').addEventListener('click',e=>e.preventDefault())")
        page.locator("a").first.click(click_count=2)
        assert page.evaluate("window.dataLayer.map(x=>x.event)") == ["df_cta"]
        page.locator("a").last.click()
        assert urlsplit(page.url).hostname == "app.example.org"
        assert parse_qs(urlsplit(page.url).query) == parse_qs(urlsplit(url).query)
        browser.close()


def test_handoff_to_server_deduplicates_signup_and_first_payment():
    if not shutil.which("node"):
        pytest.skip("Node is required to exercise the integration module")
    url = next(iter(campaign()["landing"]["links"].values())) + "&gclid=test-click"
    script = """
import {capture, conversion} from './attribution-server.mjs';
import assert from 'node:assert/strict';
const url = process.argv[1], tags = capture(url,true), jobs = new Map();
assert.equal(capture(url,false),null);
assert.equal(capture(url+'&gclid=dup',true),null);
assert.equal(tags.gclid,'test-click');
const send = (kind, consent, payment) => conversion({accountId:'local',kind,consent,payment,tags},
  e=>jobs.set(e.event_id,e));
await send('signup',false);
await send('purchase',true,{settled:false,first:true});
assert.equal(jobs.size,0);
for(let i=0;i<2;i++) {
 await send('signup',true);
 await send('purchase',true,{settled:true,first:true,value:42,currency:'CAD'});
}
assert.deepEqual([...jobs.values()].map(e=>e.kind),['signup','purchase']);
assert.ok([...jobs.values()].every(e=>e.tags.gclid==='test-click'));
"""
    subprocess.run(["node", "--input-type=module", "-e", script, url], cwd=pages.ROOT, check=True)


def test_existing_markup_consent_targets_only_the_signup_link():
    if not os.getenv("DF_TEST_CHROMIUM"):
        pytest.skip("Set DF_TEST_CHROMIUM for local browser tests")
    from playwright.sync_api import sync_playwright
    data = campaign("https://example.org/trial")["landing"]
    assets = pages.site_files(data)
    url = next(iter(data["links"].values())) + "&gclid=existing-click"
    markup = ('<a href="https://app.example.org/join?plan=pro">Start</a>'
              '<a href="https://other.example.org/join">Other</a>' + assets["tracking-snippet.html"])

    def route(r):
        script = urlsplit(r.request.url).path.endswith(".js")
        r.fulfill(content_type="text/javascript" if script else "text/html",
                  body=assets["campaign-attribution.js"] if script else markup)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
        page = browser.new_page()
        page.route("**/*", route)
        page.goto(url)
        links = page.locator("a")
        assert page.evaluate("window.dfAttribution.tags()") is None
        page.evaluate("window.dfAttribution.consent(true)")
        target = parse_qs(urlsplit(links.first.get_attribute("href")).query)
        assert target["plan"] == ["pro"] and target["gclid"] == ["existing-click"]
        assert "?" not in links.last.get_attribute("href")
        page.evaluate("window.dfAttribution.consent(false)")
        assert links.first.get_attribute("href") == "https://app.example.org/join?plan=pro"
        browser.close()
