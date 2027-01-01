import asyncio
import json

import pytest

from campaign_mcp import board_archive as archive, board_delivery, boards


@pytest.fixture
def make_board(monkeypatch, tmp_path):
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "board.sqlite"))

    def make(*placements):
        record = boards.save_creative_board(boards.Board(
            name="Trial", brand="Example", destination_url="https://example.com",
            items=[dict(placement=p, hook="ease") for p in placements]))
        ident = record["board_id"]
        items = [i["id"] for i in record["board"]["items"]]
        revision = boards.decide(ident, record["revision"], items, "approved")["revision"]
        for index, item in enumerate(items):
            if placements[index] == "instagram_carousel":
                continue
            board_delivery.store(json.dumps([ident, item, revision]), None,
                                 dict(inputs=dict(account="123"), hosted=False, campaign_id=str(index+1), finished=True))
        return ident, revision
    return make


def campaign(status="COMPLETED", cid="1"):
    return dict(id=cid, status=status, spend=13.57, currency="CAD", impressions=500,
                clicks=10, ctr_pct=2.0, name="Example")


def report(link):
    return archive.outcome(link, campaign(cid=link.campaign), "2026-12-01", "2026-12-30")


@pytest.mark.parametrize("status", ["PAUSED", "off", "RUNNING", "DRAFT", "UNKNOWN", None])
def test_wait_for_confirmation(status):
    link = archive.Link("x", "123", "1", False)
    assert not archive.outcome(link, campaign(status), "a", "b")
    assert not archive.outcome(link, dict(campaign(), spend=None), "a", "b")


def test_all_placements_required_and_idempotent(make_board):
    key = make_board("x_post", "facebook_post")
    links = archive.pending()[key]
    first, second = links.values()
    archive.commit(key, links, {first: report(first)})
    assert boards.list_campaigns()[0]["ran"] == 0
    archive.commit(key, links, {second: report(second)})
    row = boards.list_campaigns()[0]
    assert (row["ran"], row["items"], row["status"]) == (2, 2, "past")
    saved = boards.get_creative_board(key[0])
    for item in saved["board"]["items"]:
        assert "CAD 13.57" in item["result"] and "500 impressions" in item["result"]
        assert item["performance_report"]["campaign"]["clicks"] == 10
    archive.commit(key, links, {first: report(first)})
    assert not archive.pending()
    assert boards.get_creative_board(key[0])["revision"] == saved["revision"]


def test_stale_read_cannot_overwrite_board(make_board):
    key = make_board("x_post")
    links = archive.pending()[key]
    boards.decide(*key, list(links), "changes_requested")
    archive.commit(key, links, {link: report(link) for link in links.values()})
    assert boards.list_campaigns()[0]["status"] == "changes"


def test_carousel_receipt_and_meta_report(make_board, monkeypatch):
    key = make_board("instagram_carousel")
    item = boards.get_creative_board(key[0])["board"]["items"][0]["id"]
    with boards._database() as db:
        db.execute("CREATE TABLE instagram_steps(board TEXT, item TEXT, state TEXT)")
        db.execute("INSERT INTO instagram_steps VALUES(?,?,?)", (key[0], item, json.dumps(
            dict(key=["d", "r", key[1]], campaign_id="1", mode="telos"))))
        ad = dict(account_id="123", format="instagram_carousel", extra_creative=dict(board_id=key[0]))
        db.execute("INSERT INTO drafts VALUES('d','r',?,'[]')", (json.dumps(dict(platforms=dict(meta=ad))),))
    link = archive.pending()[key][item]
    assert link == archive.Link("meta", "123", "1", True)

    async def read(session, tool, local, name, arguments):
        if name == "ads_get_ad_accounts":
            return dict(ad_accounts=[dict(ad_account_id=a, currency="CAD", is_ads_mcp_enabled=True,
                                          is_queryable=True) for a in ("123","999")])
        assert name == "ads_get_ad_entities" and arguments["ad_account_id"] == "123"
        return dict(ad_entities=[dict(id="1" if arguments["level"] == "campaign" else "123",
                                      name="Trial", date_start="2026-12-01", date_stop="2026-12-01",
                                      delivery=dict(status="completed"), amount_spent=12, impressions=75, link_click=3)])
    monkeypatch.setattr(archive.performance, "_read", read)
    results = asyncio.run(archive.collect(object(), {link}, "2026-12-01", "2026-12-30"))
    assert "3 link clicks" in results[link]["summary"]


def test_x_read_only_sync(make_board, monkeypatch):
    key = make_board("x_post")
    async def read(session, tool, local, name, arguments):
        if name == "list_ads_accounts":
            return dict(data=[dict(id="123", timezone="UTC")])
        if name == "list_campaigns":
            return dict(data=[dict(id="1", effective_status="COMPLETED", funding_instrument_id="f")])
        if name == "list_funding_instruments":
            return dict(data=[dict(id="f", currency="USD")])
        assert name == "get_account_stats" and arguments["entity_ids"] == "1"
        n = (archive.datetime.fromisoformat(arguments["end_time"]) -
             archive.datetime.fromisoformat(arguments["start_time"])).days
        metrics = dict(billed_charge_local_micro=[1000000]*n, impressions=[10]*n, clicks=[1]*n)
        if arguments["placement"] == "PUBLISHER_NETWORK":
            metrics = {}
        return dict(data=[dict(id="1", id_data=[dict(segment=None, metrics=metrics)])])
    monkeypatch.setattr(archive.performance, "_read", read)
    monkeypatch.setattr(archive.storage, "sandbox_file", lambda: None)
    monkeypatch.setattr(archive.telos_sign_in, "isolated", lambda: False)
    asyncio.run(archive.sync())
    saved = boards.get_creative_board(key[0])["board"]["items"][0]
    assert saved["status"] == "ran"
    assert "USD 30.00" in saved["result"] and "300 impressions" in saved["result"]


def test_archive_in_browser(make_board):
    import os
    import threading
    from campaign_mcp import board_server

    if not (chrome := os.getenv("DF_TEST_CHROMIUM")):
        pytest.skip("Set DF_TEST_CHROMIUM for the local board test")
    pw = pytest.importorskip("playwright.sync_api")
    key = make_board("x_post")
    links = archive.pending()[key]
    server = board_server.BoardServer()
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=chrome)
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            page.set_default_timeout(8000)
            page.goto(server.link().replace("/?key=", "/campaigns?key="))
            name = page.get_by_role("link", name="Trial", exact=True)
            pw.expect(name).to_be_visible()
            archive.commit(key, links, {link: report(link) for link in links.values()})
            pw.expect(name).to_have_count(0, timeout=7000)
            page.get_by_role("link", name="Past ads").click()
            pw.expect(page.locator(".past-result")).to_contain_text("CAD 13.57")
            name.click()
            pw.expect(page.locator(".df-nav [aria-current=page]")).to_have_attribute("href", "/#past")
            pw.expect(page.locator(".outcome").first).to_contain_text("500 impressions")
            browser.close()
    finally:
        server.server.should_exit = True
        thread.join(5)
