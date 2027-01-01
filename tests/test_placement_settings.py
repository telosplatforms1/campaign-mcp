import os
import threading

import pytest
from pydantic import ValidationError

from campaign_mcp import boards, board_server, drafts


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)


def example(key):
    if key == "apple_search":
        return boards.save_creative_board(boards.Board(brand="Rival", name="Trial", competitor_of="Example",
            items=[dict(placement=key, hook="discount", library_id="1234", text={"headline":"Rival"})]))
    return boards.save_creative_board(boards.Board(brand="Example", name="Trial",
        destination_url="https://example.org", items=[dict(placement=key, hook="discount")]))


def test_spend_review(isolated):
    data = example("x_post")
    ident, rev = data["board_id"], data["revision"]
    item = data["board"]["items"][0]["id"]
    approved = boards.decide(ident, rev, [item], "approved")
    plan = boards.SpendPlan(amount_minor=1250, currency="CAD", period="daily")
    saved = boards.edit_item(ident, item, approved["revision"], spend=plan)
    assert saved["board"]["items"][0]["status"] == "proposed"
    with pytest.raises(boards.BoardChanged):
        boards.edit_item(ident, item, rev, clear_spend=True)
    saved["board"]["items"][0].pop("spend")
    saved = boards.save_creative_board(boards.Board(**saved["board"]), ident, saved["revision"])
    assert saved["board"]["items"][0]["spend"] == plan.model_dump()
    assert not boards.edit_item(ident, item, saved["revision"], clear_spend=True)["board"]["items"][0].get("spend")
    for invalid in (0, -1, True, 1.5, 10**12):
        with pytest.raises(ValidationError):
            boards.SpendPlan(amount_minor=invalid, currency="USD", period="daily")
    for key in ("instagram_carousel", "apple_search"):
        data = example(key)
        with pytest.raises(drafts.DraftError):
            boards.edit_item(data["board_id"], data["board"]["items"][0]["id"], data["revision"], spend=plan)


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Requires local Chrome")
def test_each_placement(isolated):
    pw = pytest.importorskip("playwright.sync_api")
    server = board_server.BoardServer()
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
            page = browser.new_page(viewport={"width": 1440, "height": 920})
            page.set_default_timeout(4000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            for key in boards._placements():
                data = example(key)
                page.goto(server.link(data["board_id"]))
                panel = page.locator(".panel")
                panel.locator("h2").first.wait_for()
                if key == "apple_search":
                    assert not panel.locator(".budget-row").count()
                    continue
                def expand(title):
                    panel.locator(f'[data-section="{title}"] > summary').click()
                    pw.expect(panel.locator(".editor-section[open]")).to_have_count(1)

                pw.expect(panel.locator(".editor-section[open]")).to_have_count(0)
                expand("Call to action")
                panel.get_by_label("Call to action", exact=True).select_option("Learn More")
                expand("Budget & schedule")
                if key != "instagram_carousel":
                    panel.get_by_label("Currency", exact=True).select_option("CAD")
                    panel.get_by_label("Budget period").select_option("total")
                amount = panel.get_by_label("Planned spend")
                amount.fill("25.75")
                amount.press("Enter")
                page.locator(".notice", has_text="Saved").first.wait_for()
                row = boards.get_creative_board(data["board_id"])["board"]["items"][0]
                assert row["spend"] == dict(currency="CAD", period="total", amount_minor=2575), key
                assert "Learn More" in str(row["text"]), key
                page.reload()
                pw.expect(amount).to_have_value("25.75")
                expand("Budget & schedule")
                start = panel.get_by_label("Start date and time")
                end = panel.get_by_label("End date and time")
                start.fill("2099-01-01T12:00")
                end.fill("2099-01-04T12:00")
                pw.expect(panel.locator(".spend-dates")).to_contain_text("CAD 8.58 per day")
                page.locator(".notice", has_text="Saved").first.wait_for()
                page.reload()
                pw.expect(start).to_have_value("2099-01-01T12:00")
                pw.expect(end).to_have_value("2099-01-04T12:00")
                if key != "instagram_carousel":
                    expand("Budget & schedule")
                    now = panel.get_by_role("button", name="Right away")
                    now.click()
                    pw.expect(start).to_be_hidden()
                    pw.expect(end).to_be_enabled()
                    page.locator(".notice", has_text="Saved").first.wait_for()
                    page.reload()
                    expand("Budget & schedule")
                    pw.expect(now).to_have_attribute("aria-pressed","true")
                    pw.expect(end).to_have_value("2099-01-04T12:00")
                    panel.get_by_role("button", name="Set a time").click()
                    pw.expect(start).to_be_visible()
                    start.fill("2099-01-01T12:00")
                    page.locator(".notice", has_text="Saved").first.wait_for()
                panel.locator(".audience-editor summary").click()
                countries = panel.get_by_role("button", name="Select countries")
                if key.startswith("linkedin_"):
                    estimate = panel.get_by_role("button", name="Estimate LinkedIn audience")
                    page.route("**/api/targeting", lambda r: r.fulfill(json={"count":480000}))
                    pw.expect(panel.get_by_text("Select the United States or Canada to estimate reach.")).to_be_visible()
                    estimate.click()
                else:
                    countries.click()
                canada = panel.get_by_role("checkbox", name="Canada", exact=True)
                canada.check()
                search = panel.get_by_label("Search countries")
                search.fill("united")
                pw.expect(canada).to_be_hidden()
                panel.get_by_role("checkbox", name="United States", exact=True).check()
                search.press("Escape")
                pw.expect(countries).to_have_text("2 selected")
                linkedin = key.startswith("linkedin_")
                if linkedin:
                    pw.expect(panel.get_by_text("480,000 estimated members")).to_be_visible()
                    assert panel.get_by_label("Minimum age").count() == 0
                    page.route("**/api/targeting", lambda r: r.abort() if
                               r.request.post_data_json["facet"] == "staffCountRanges" else r.fulfill(json={"options":[
                        {"label":"Chief Financial Officer","value":"Chief Financial Officer"}]}))
                    panel.get_by_role("button", name="Browse company sizes").click()
                    panel.get_by_role("button", name="51–200 employees", exact=True).click()
                    panel.get_by_role("button", name="Remove 51-200", exact=True).click()
                    panel.get_by_label("Job titles", exact=True).fill("CFO")
                    panel.get_by_role("button", name="Chief Financial Officer", exact=True).click()
                    pw.expect(panel.get_by_role("button", name="Browse seniority")).to_be_disabled()
                else:
                    panel.get_by_label("Minimum age").select_option("25")
                    if key != "instagram_carousel":
                        panel.get_by_label("Language", exact=True).fill("English")
                        panel.locator(".audience-body textarea").fill("software")
                page.locator(".notice", has_text="Saved").first.wait_for()
                page.reload()
                expected = "Job titles: Chief Financial Officer" if linkedin else "25+"
                pw.expect(panel.locator(".audience-summary")).to_contain_text("Canada, United States · " + expected)
                panel.locator(".audience-editor summary").click()
                if linkedin:
                    panel.get_by_role("button", name="Remove Chief Financial Officer").click()
                    pw.expect(panel.get_by_role("button", name="Browse seniority")).to_be_enabled()
                    panel.get_by_label("Job titles", exact=True).fill("CFO")
                    panel.get_by_role("button", name="Chief Financial Officer", exact=True).click()
                elif key != "instagram_carousel":
                    pw.expect(panel.locator(".audience-body textarea")).to_have_value("software")
                countries.click()
                pw.expect(canada).to_be_checked()
                canada.uncheck()
                pw.expect(countries).to_have_text("1 selected")
                canada.press("Escape")
                panel.get_by_role("button", name="Remove United States").click()
                pw.expect(countries).to_have_text("Select countries")
                panel.get_by_role("button", name="Clear targeting").click()
                page.locator(".notice", has_text="Saved").first.wait_for()
                assert not boards.get_creative_board(data["board_id"])["board"]["items"][0].get("targeting")
                if key == "x_post":
                    expand("Destination")
                    target = panel.get_by_label("Target URL", exact=True)
                    pw.expect(target).to_have_value("https://example.org/")
                    target.fill("https://example.org/offer")
                    panel.get_by_role("button", name="Save URL").click()
                    page.locator(".notice", has_text="Target URL saved").first.wait_for()
                    page.reload()
                    pw.expect(target).to_have_value("https://example.org/offer")
                    href = panel.get_by_label("View destination").get_attribute("href")
                    assert href.startswith("https://example.org/offer?utm_source=x&")
                    expand("Call to action")
                    action = panel.get_by_label("Call to action", exact=True)
                    pw.expect(action).to_have_value("Learn More")
                    action.select_option("Get a Quote")
                    pw.expect(panel.get_by_label("Card headline")).to_have_value("Get a Quote")
                    action.select_option("")
                    pw.expect(panel.get_by_label("Card headline")).to_have_value("")
                    expand("Budget & schedule")
                    amount.fill("-10")
                    amount.press("Enter")
                    pw.expect(amount).to_have_value("25.75")
                    with page.expect_response(lambda r: r.request.method == "PATCH" and "items/" in r.url and
                                              "spend" in r.request.post_data_json):
                        amount.fill("")
                        amount.press("Enter")
                    page.reload()
                    pw.expect(amount).to_have_value("")
                assert not errors, (key, errors)
            browser.close()
    finally:
        server.server.should_exit = True
        thread.join(3)


def test_target_url(isolated):
    data = boards.save_creative_board(boards.Board(brand="example.org", name="Trial",
        destination_url="https://example.org", landing_page=dict(site="example.org"),
        items=[dict(placement=key, hook="discount") for key in ("x_post","linkedin_post")]))
    ids = [item["id"] for item in data["board"]["items"]]
    ident = data["board_id"]
    rev = boards.decide(ident, data["revision"], ids, "approved")["revision"]
    for url in ("javascript:alert(1)", "http://example.org", "https://another.org/", "https://example.org/?twclid=x"):
        with pytest.raises(drafts.DraftError):
            boards.set_target(ident, rev, url)
    changed = boards.set_target(ident, rev, "https://example.org/new")
    assert all(item["status"] == "proposed" for item in changed["board"]["items"])
    for key in ids:
        assert changed["landing"]["links"][key] == data["landing"]["links"][key].replace("/?", "/new?")
    with pytest.raises(boards.BoardChanged):
        boards.set_target(ident, rev, "https://example.org/stale")


def test_audience_review(isolated):
    data = example("x_post")
    ident = data["board_id"]
    item = data["board"]["items"][0]["id"]
    rev = boards.decide(ident, data["revision"], [item], "approved")["revision"]
    plan = boards.AudiencePlan(countries=["US","CA","US"], age_min=25, language="English", terms="software")
    edited = boards.edit_item(ident, item, rev, targeting=plan)
    saved = edited["board"]["items"][0]
    assert saved["status"] == "proposed"
    assert saved.pop("targeting")["countries"] == ["US","CA"]
    latest = boards.save_creative_board(boards.Board(**edited["board"]), ident, edited["revision"])
    assert latest["board"]["items"][0]["targeting"] == plan.model_dump()
    for bad in (dict(countries=["ZZ"]), dict(age_min=17), dict(age_min=66), dict(terms="x"*501)):
        with pytest.raises(ValidationError):
            boards.AudiencePlan(**bad)


def test_schedule_reapproval_and_timezone(isolated):
    data = example("facebook_post")
    ident = data["board_id"]
    item = data["board"]["items"][0]["id"]
    plan = boards.SpendPlan(amount_minor=7000, currency="CAD", period="total",
                            schedule={"start":"2099-01-01T08:00:00-05:00","end":"2099-01-04T08:00:00-05:00"})
    data = boards.edit_item(ident, item, data["revision"], spend=plan)
    approved = boards.decide(ident, data["revision"], [item], "approved")
    plan.schedule = drafts.Schedule(start=plan.schedule.start, end="2099-01-05T08:00:00-05:00")
    boards.edit_item(ident, item, approved["revision"], spend=plan)
    updated = boards.get_creative_board(ident)["board"]["items"][0]
    assert updated["status"] == "proposed"
    assert updated["spend"] == plan.model_dump(mode="json")
    with pytest.raises(ValidationError):
        drafts.Schedule(start="2099-01-01T10:00:00")
    with pytest.raises(ValidationError):
        drafts.Schedule(start="2099-01-01T10:00:00-05:00", end="2099-01-01T14:00:00Z")


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Requires local Chrome")
def test_live_controls(isolated, monkeypatch):
    import json
    from campaign_mcp import board_delivery, board_live
    pw = pytest.importorskip("playwright.sync_api")
    data = example("linkedin_post")
    item = data["board"]["items"][0]["id"]
    ident = data["board_id"]
    approved = boards.decide(ident, data["revision"], [item], "approved")
    assert not board_live.launched(approved)
    board_delivery.store(json.dumps([ident,item,approved["revision"]]),None,
                         dict(active=True,finished=True,campaign_id="urn:li:sponsoredCampaign:123"))
    async def read(request):
        query = board_live.Query.model_validate_json(await request.body())
        assert query.item_id == item
        return dict(status="Live",metrics=dict(spend=1.3,currency="CAD",clicks=query.days,impressions=125))
    monkeypatch.setattr(board_live, "handle", read)
    server = board_server.BoardServer()
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
            page = browser.new_page(viewport={"width":1440,"height":900})
            page.goto(server.link(ident))
            panel = page.locator(".panel")
            pw.expect(panel.locator(".delivery-pill")).to_have_text("Live")
            assert not panel.get_by_text("Request changes").count()
            assert not panel.locator(".fields,.decision").count()
            pw.expect(panel.locator(".delivery-metrics")).to_contain_text("CAD 1.30")
            panel.get_by_label("Reporting period").select_option("30")
            pw.expect(panel.locator(".delivery-metrics dd").nth(2)).to_have_text("30")
            panel.get_by_text("Refresh",exact=True).click()
            pw.expect(panel.get_by_text("Refresh",exact=True)).to_be_enabled()
            assert panel.evaluate("el => el.scrollWidth <= el.clientWidth")
            browser.close()
    finally:
        server.server.should_exit = True
        thread.join(3)


@pytest.mark.anyio
async def test_exact_creative_report(monkeypatch):
    from campaign_mcp import board_live
    state = dict(inputs={"account":"1"},campaign_id="urn:li:sponsoredCampaign:123",ad="urn:li:sponsoredCreative:9")
    rows = [dict(pivotValues=["other"],costInLocalCurrency="150",impressions=1500,clicks=33)]
    async def read(session, name, local, **args):
        assert args["account_id"] == "1" and args["campaign_id"] == "123"
        if name.endswith("inventory"):
            return dict(data=[dict(id=state["ad"],campaign=state["campaign_id"],isServing=True)])
        return dict(currency="CAD",data=rows)
    monkeypatch.setattr(board_live.board_performance,"_read",read)
    async def check():
        return await board_live.linkedin(None,state,"2026-12-29","2026-12-30")
    assert await check() == dict(status="Live",metrics=None)
    rows.append(dict(pivotValues=[state["ad"]],costInLocalCurrency="2",impressions=20,clicks=2))
    stats = (await check())["metrics"]
    assert stats["ctr_pct"] == 10 and stats["cpc"] == 1 and stats["spend"] == 2


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Requires local Chrome")
def test_estimate_preserves_legacy_targeting(isolated):
    pw = pytest.importorskip("playwright.sync_api")
    data = example("linkedin_post")
    ident = data["board_id"]
    item = data["board"]["items"][0]["id"]
    plan = boards.AudiencePlan(countries=["US", "CA"], age_min=18,
                               terms="Job titles: Chief Financial Officer\nCompany sizes: 51-200, 201-500")
    saved = boards.edit_item(ident, item, data["revision"], targeting=plan)
    server = board_server.BoardServer()
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
            page = browser.new_page(viewport={"width": 1440, "height": 920})
            writes = []
            page.on("request", lambda r: writes.append(r.url) if r.method == "PATCH" else None)
            page.route("**/api/targeting", lambda route: route.fulfill(json={"count":550000}))
            page.goto(server.link(ident))
            panel = page.locator(".panel")
            panel.locator(".audience-editor summary").click()
            pw.expect(panel.get_by_role("button", name="Fix targeting")).to_be_visible()
            assert not panel.get_by_role("button", name="Approve", exact=True).count()
            pw.expect(panel.get_by_text("Preview only.", exact=False)).to_be_visible()
            with page.expect_request("**/api/targeting", timeout=4000) as req:
                panel.get_by_role("button", name="Estimate LinkedIn audience").click()
            assert req.value.post_data_json["plan"] == dict(countries=plan.countries, language="English", terms=plan.terms)
            pw.expect(panel.get_by_text("550,000 estimated members")).to_be_visible()
            assert not writes
            assert boards.get_creative_board(ident)["revision"] == saved["revision"]
            panel.get_by_role("button", name="Change draft to English and any age").click()
            pw.expect(panel.get_by_role("button", name="Approve", exact=True)).to_be_visible()
            browser.close()
    finally:
        server.server.should_exit = True
        thread.join(3)


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Requires local Chrome")
def test_account_currency_mismatch(isolated):
    pw = pytest.importorskip("playwright.sync_api")
    data = example("linkedin_post")
    ident = data["board_id"]
    item = data["board"]["items"][0]["id"]
    saved = boards.edit_item(ident, item, data["revision"],
        targeting=boards.AudiencePlan(countries=["CA"]),
        spend=boards.SpendPlan(currency="USD", amount_minor=7000, period="daily"))
    approved = boards.decide(ident, saved["revision"], [item], "approved")
    server = board_server.BoardServer()
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
            page = browser.new_page(viewport={"width":1440,"height":920})
            page.route("**/provider-draft", lambda r:r.fulfill(json={
                "accounts":[dict(id="1",name="Example",currency="CAD")],"paid_launch":True}))
            page.goto(server.link(ident))
            panel = page.locator(".panel")
            pw.expect(panel.get_by_text("account bills in USD", exact=False)).to_be_visible()
            pw.expect(panel.get_by_role("button", name="Edit budget currency")).to_be_visible()
            panel.get_by_role("button", name="Edit budget currency").click()
            pw.expect(panel.get_by_label("Currency",exact=True)).to_be_focused()
            assert boards.get_creative_board(ident)["revision"] == approved["revision"]
            browser.close()
    finally:
        server.server.should_exit = True
        thread.join(3)
