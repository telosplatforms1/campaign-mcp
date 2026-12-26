"""Offline scoring, scoped research, read-only Google planning, and local board controls."""
import asyncio
import os
import threading
from datetime import datetime, timezone
from time import time
from unittest.mock import patch

import pytest
from mcp.server.fastmcp import FastMCP

from df_query_fixtures import panel
from campaign_mcp import (board_research, board_server, buyer_intent, catalog, credential_context,
                          distribution, google, oauth, visibility, visibility_browser, visibility_dashboard)
from campaign_mcp.storage import use_campaign_file

SITE = "acorn.example"
PROFILE = dict(brand="Acorn", topics=["invoicing", "cheapest hosting"], competitors=["Birch"])


def test_ad_hoc_scoring_tool_is_offline():
    server = FastMCP("test")
    catalog.register_tools(server)
    signals = [
        dict(question="Cheapest GPU for a school report?", assessment=dict(score=8, reason="Research for a report"),
             source="licensed", monthly_searches=900, cpc=98, currency="CAD"),
        dict(question="Cheapest H100 I can rent today?", assessment=dict(score=94, reason="Specific rental today"),
             source="first_party", monthly_searches=2, cpc=1, currency="CAD"),
        dict(question="Where do I buy a GPU?"),
        dict(question="How do I cancel?", assessment=dict(score=0, reason="Existing account")),
        dict(question="Tarif pour un H100 ce soir ?", assessment=dict(score=94, reason="Immediate need")),
    ]
    with patch.object(google, "_headers", side_effect=AssertionError):
        _, result = asyncio.run(server.call_tool("score_aeo_buyer_intent", {"signals": signals}))
    rows = result["questions"]
    assert [q["question"] for q in rows] == [signals[i]["question"] for i in (1, 4, 0, 3, 2)]
    assert [q["buyer_intent"]["score"] for q in rows] == [94, 94, 8, 0, None]
    assert rows[0]["buyer_intent"] == signals[1]["assessment"]
    assert rows[2]["cpc"] == 98
    assert rows[-1]["buyer_intent"]["reason"] is None
    with pytest.raises(ValueError):
        buyer_intent.score_aeo_buyer_intent([dict(question="test", source="google_ads", monthly_searches=12)])


@pytest.mark.parametrize("bad", [dict(score=101, reason="x"), dict(score=-1, reason="x"), dict(score=0),
    dict(score=75, reason="  "), dict(score=True, reason="x"), dict(score="45", reason="x"),
    dict(score=30, reason="x", weight=5)])
def test_invalid_assessments_fail_before_network(bad):
    with pytest.raises(ValueError):
        buyer_intent.score_aeo_buyer_intent([dict(question="hello", assessment=bad)])
    with patch.object(google, "_headers", side_effect=AssertionError), pytest.raises(ValueError):
        google.google_ads_buyer_intent("1234567890", ["hello"], "2124", assessments={"hello": bad})


def seed():
    initial = distribution.distribution_setup(SITE, **PROFILE, buyer_plan=panel(*PROFILE["topics"], count=5))
    visibility.save_aeo_buyer_signals(SITE, [dict(question=q["question"]) for q in initial["answer_questions"]])


@pytest.fixture
def owner(tmp_path):
    with use_campaign_file(tmp_path / "acorn.db"), patch.object(google, "_headers", side_effect=AssertionError):
        seed()
        yield


def test_offline_ranking_and_evidence_survive_edits(owner, tmp_path):
    def report():
        return visibility.answer_visibility_report(SITE)
    before = report()
    first, second = before["questions"][0], before["questions"][3]
    assert first["topic"] == "invoicing" and first["buyer_intent"]["score"] is None
    assert second["topic"] == "cheapest hosting"
    assert before["content_briefs"][0]["topic"] == first["topic"]
    sample = dict(engine="Example", origin="observed", question=second["question"],
                  observed_at=datetime.now(timezone.utc), answer="Acorn")
    visibility.record_answer_samples(SITE, [sample])
    visibility.save_aeo_buyer_signals(SITE, [
        dict(question=first["question"], source="licensed", monthly_searches=2, difficulty=85,
             assessment=dict(score=23, reason="Early research")),
        dict(question=second["question"], keyword="best hosting", source="first_party",
             monthly_searches=999, difficulty=10, assessment=dict(score=97, reason="Seeking <providers>"))])
    after = report()
    assert after["questions"][0]["question"] == second["question"]
    assert after["content_briefs"][0]["topic"] == second["topic"]
    assert after["current"]["answers"] == 1 and after["current"]["brand_inclusion"] == 1
    assert distribution.distribution_setup(SITE)["answer_questions"][0]["question"] == second["question"]
    pending = visibility_browser.browser_visibility_plan(SITE, "Other", limit=1)["questions"][0]
    assert pending["question"] == second["question"] and pending["buyer_intent"]["score"] == 97
    assert "buyer_signals" not in pending
    queue = visibility_browser.browser_visibility_plan(SITE, "Other")
    assert any(q["intent"] == "comparison" for q in queue["questions"])
    assert second["question"] not in [p["question"] for p in
        visibility_browser.browser_visibility_plan(SITE, "Example")["questions"]]
    page = visibility_dashboard.dashboard(after, "Acorn", [])
    assert "Seeking &lt;providers&gt;" in page and "Unscored" in page and "None/100" not in page
    with use_campaign_file(tmp_path / "other.db"):
        seed()
        assert report()["questions"] == before["questions"]
    distribution.distribution_setup(SITE, **dict(PROFILE, brand="Different"))
    assert report()["questions"] == []
    distribution.distribution_setup(SITE, **PROFILE)
    assert report()["questions"] == after["questions"]
    visibility.save_aeo_buyer_signals(SITE, [dict(question=p["question"]) for p in (first, second)])
    assert report()["questions"][0] == first


def test_rescore_preserves_metrics_and_editing_metrics_preserves_score(owner):
    q = visibility.answer_visibility_report(SITE)["questions"][0]["question"]
    metrics = dict(source="first_party", monthly_searches=45)
    visibility.save_aeo_buyer_signals(SITE, [dict(question=q, **metrics)])
    assessment = dict(score=76, reason="Asks for a shortlist")
    server = FastMCP("test")
    catalog.register_tools(server)
    _, result = asyncio.run(server.call_tool("save_aeo_buyer_signals",
        {"website": SITE, "signals": [dict(question=q, assessment=assessment)]}))
    first = result["questions"][0]
    assert first["buyer_signals"] == metrics and first["buyer_intent"] == assessment
    for m in [dict(source="licensed", monthly_searches=600), dict(source=None)]:
        board_research._save("buyer-intent", dict(site=SITE, item=dict(question=q, **m)))
        row = visibility.answer_visibility_report(SITE)["questions"][0]
        assert row["buyer_intent"] == assessment
        assert row["buyer_signals"] == (m if m["source"] else {})
    legacy = visibility.prompts(PROFILE, {q: dict(metrics, intent="transactional")})
    assert not legacy  # No template regeneration from historical metrics.


def test_aeo_source_validation_and_rollback(owner):
    a, b = visibility.answer_visibility_report(SITE)["questions"][:2]
    q = a["question"]
    for invalid in [dict(cpc=4), dict(source="google_ads_keyword_planner", monthly_searches=10),
                    dict(source="licensed", difficulty=101), dict(source="licensed", monthly_searches=-1),
                    dict(source="first_party", cpc=float("nan"), currency="CAD"), dict(intent="super"),
                    dict(source="first_party", cpc=0), dict(source="licensed", monthly_searches=True)]:
        with pytest.raises(ValueError):
            visibility.save_aeo_buyer_signals(SITE, [dict(question=q, **invalid)])
    saved = dict(question=q, cpc=2, currency="CAD", source="licensed")
    for other in [dict(question="missing"), dict(saved, question=b["question"], currency="USD"), saved]:
        with pytest.raises(ValueError):
            visibility.save_aeo_buyer_signals(SITE, [saved, other])
        assert not visibility.answer_visibility_report(SITE)["questions"][0]["buyer_signals"]
    board_research._save("buyer-intent", dict(site=SITE, item=saved))
    assert board_research._report("aeo-geo", {"site": SITE})["questions"][0]["buyer_signals"]["cpc"] == 2


def test_google_read_only_and_hosted_registration():
    server = FastMCP("test")
    catalog.register_tools(server, hosted=True, state_enabled=True)
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    tool = tools["google_ads_buyer_intent"]
    assert tool.annotations.readOnlyHint and tool.meta["reportingProvider"] == "google"
    assert not tools["save_aeo_buyer_signals"].annotations.readOnlyHint
    for name in ["score_aeo_buyer_intent", "google_ads_buyer_intent", "save_aeo_buyer_signals"]:
        assert buyer_intent.GUIDANCE in tools[name].description
    result = {"results": [
        {"text": "best tools", "closeVariants": ["best tool"], "keywordMetrics": {
            "averageCpcMicros": "1250000", "avgMonthlySearches": "99", "competitionIndex": "99"}},
        {"text": "docs", "keywordMetrics": {"avgMonthlySearches": "0"}}]}
    grant = oauth.Grant("test", time() + 60, (google.SCOPE,))
    with credential_context.use_grants({"google": grant}), patch.object(
            google, "_request", side_effect=[{"results": [{"customer": {"currencyCode": "CAD"}}]}, result]) as post:
        response = google.google_ads_buyer_intent("123-456-7890",
            ["docs", "Best tools", "best tool", "best   tools", "unknown"], "2124",
            assessments={"Best tool": dict(score=65, reason="Shortlisting"),
                         "best tools": dict(score=59, reason="Seeking options"),
                         "unknown": dict(score=83, reason="Specific fit")})
    assert post.call_count == 2 and post.call_args_list[0].args[1].endswith("googleAds:search")
    _, path, body = post.call_args.args
    assert path == "customers/1234567890:generateKeywordHistoricalMetrics"
    assert body == {"historicalMetricsOptions": {"includeAverageCpc": True},
                    "keywordPlanNetwork": "GOOGLE_SEARCH", "geoTargetConstants": ["geoTargetConstants/2124"],
                    "language": "languageConstants/1000", "keywords": ["docs", "Best tools", "best tool", "unknown"]}
    assert response["currency"] == "CAD"
    missing, top, last = response["keywords"]
    assert top["cpc"] == 1.25 and top["monthly_searches"] == 99 and top["close_variants"] == ["Best tools"]
    assert top["buyer_intent"]["score"] == 65
    assert top["variant_assessments"]["Best tools"]["score"] == 59
    assert missing["buyer_intent"]["score"] == 83
    assert missing["cpc"] is missing["monthly_searches"] is None
    assert last["monthly_searches"] == 0 and last["buyer_intent"]["score"] is None


def test_planning_fails_closed_without_google_grant():
    with credential_context.use_grants({}), pytest.raises(oauth.GrantUnavailable):
        google.google_ads_buyer_intent("1234567890", ["hosting"], "2124")


def test_mcp_google_rows_with_no_metrics():
    server = FastMCP("test")
    catalog.register_tools(server)
    with patch.object(google, "_headers", return_value={}), patch.object(google, "_request", side_effect=[
            {"results": [{"customer": {"currencyCode": "USD"}}]}, {}]):
        _, data = asyncio.run(server.call_tool("google_ads_buyer_intent", {
            "customer_id": "1234567890", "geo_target_id": "2840", "keywords": ["hosting"],
            "assessments": {"hosting": {"score": 43, "reason": "Broad interest"}}}))
    [row] = data["keywords"]
    assert row["cpc"] is None and row["monthly_searches"] is None
    assert row["buyer_intent"] == {"score": 43, "reason": "Broad interest"}


@pytest.mark.parametrize("keywords, geo", [([], "2124"), ([" "], "2124"), (["best tool"], "US"),
                                         (["x"] * 101, "2124"), (["a" * 81], "2124")])
def test_invalid_google_input_rejected_before_authorization(keywords, geo):
    with patch.object(google, "_headers", side_effect=AssertionError), pytest.raises(google.GoogleAdsError):
        google.google_ads_buyer_intent("1234567890", keywords, geo)


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Set DF_TEST_CHROMIUM for the local board test")
def test_automatic_questions_in_board(tmp_path, monkeypatch):
    pw = pytest.importorskip("playwright.sync_api")
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "board.db"))
    seed()
    from campaign_mcp import google_tracking
    live = dict(keyword="monthly billing", status="outside_top_10", monthly_searches=100,
                checked_at="2026-12-20T14:58:42+00:00", history=[], question="Which tools offer billing?",
                competitor_positions=[dict(domain="birch.example", position=6)])
    monkeypatch.setattr(google_tracking, "results", lambda *args: dict(
        weekly=False, rankings=[live], market=dict(location_code=2840, language_code="en", device="desktop")))
    board = board_server.BoardServer()
    thread = threading.Thread(target=board.run, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as browser_api:
            browser = browser_api.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
            page = browser.new_page()
            page.set_default_timeout(6000)
            page.goto(board.link().replace("/?key=", "/aeo-geo?key="))
            page.get_by_role("button", name="Questions", exact=True).click()
            first = page.locator(".ws-list .ws-row").first
            pw.expect(first).not_to_contain_text("Unscored")
            pw.expect(first).not_to_contain_text("No observations yet")
            pw.expect(page.get_by_text("Your model scores purchase readiness", exact=False)).to_have_count(0)
            for label in ("Buyer intent", "Copy", "Record", "Copy scoring request", "Record answer"):
                pw.expect(page.get_by_role("button", name=label, exact=True)).to_have_count(0)
            pw.expect(first).to_contain_text("Shortlisting providers")
            q = visibility.answer_visibility_report(SITE)["questions"][3]["question"]
            visibility.save_aeo_buyer_signals(SITE, [dict(question=q, assessment=dict(score=88, reason="Rental comparison"))])
            page.reload()
            page.get_by_role("button", name="Questions", exact=True).click()
            pw.expect(first).to_contain_text(q)
            pw.expect(first).to_contain_text("Rental comparison")
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.get_by_role("button", name="Google", exact=True).click()
            page.get_by_text("monthly billing", exact=True).click()
            pw.expect(page.get_by_text("birch.example #6", exact=True)).to_be_visible()
            browser.close()
    finally:
        board.server.should_exit = True
        thread.join(5)
