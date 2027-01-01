import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from mcp import types
from mcp.shared.memory import create_connected_server_and_client_session

from campaign_mcp import campaign_research as research, catalog, cli, designs, onboarding, website_audit
from campaign_mcp.storage import use_campaign_file

SITE = "brand.example"
RIVALS = ["other.example", "second.example", "third.example"]


@pytest.fixture(autouse=True)
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)
    monkeypatch.setattr(website_audit.Reader, "read",
                        lambda self, url: (url, "<main>Public evidence for " + url.split("/")[-1] + "</main>", ""))


def brief():
    today = datetime.now(timezone.utc).date()
    def source(host, page, **kw):
        return dict(url=f"https://{host}/{page}", checked=today, finding=f"Our analysis of {page}",
                    confidence="medium", excerpt=f"Public evidence for {page}", **kw)
    return research.Brief(
        product=source(SITE, "pricing"), goal="Acquire paying teams", market="North America",
        search_intent="Searchers compare setup costs", keyword_economics="No authorized CPC report",
        demand=[source("trend.example", "searches"), source("market.example", "demand")],
        buyers=[source(host, f"review-{i}", published=today, pain="Long onboarding",
                       objection="Migration costs", trigger="Renewal date")
                for i, host in enumerate(["forum.example", "reviews.example", "forum.example"])],
        competitors=[source(host, f"plans-{i}", offer="Team access", pricing="Monthly plan",
                            landing_page="Leads with product demo", ad_status="blocked",
                            ad_evidence="Library unavailable for this region") for i, host in enumerate(RIVALS)],
        performance="No authorized account in this profile", history_access="unavailable",
        uncertainties="No conversion history", counterevidence="Some teams prefer the incumbent")


def options():
    return [research.Option(audience=group, offer="Trial", channel="Search", message="Quick setup",
                            rationale="Switching cost is a buyer concern", tradeoff="Less reach than broad targeting",
                            success_rule="Compare verified trial starts after 14 days",
                            evidence=["product1", "buyer1", "demand1", "rival1"]) for group in ("Agencies", "Founders")]


def start():
    catalog.campaign("Trial", SITE)
    return research.campaign_research_status(SITE)["run_id"]


def receipts():
    for name, domain in [("audit_website", SITE), *(("find_competitor_ads", host) for host in RIVALS)]:
        args = dict(website=domain, campaign_brand=SITE)
        research.checked(name, args, dict(read=2), research.check_start(name, args))


def test_complete_audit_and_prior_plan_never_skip_a_new_run():
    for document in onboarding.AUDIT[:-1]:
        designs.save_brand_profile(SITE, document, "Old saved data")
    designs.save_brand_design(SITE, "Old style")
    run = start()
    with pytest.raises(ValueError, match="audit_website"):
        research.record_campaign_research(SITE, run, brief())
    with pytest.raises(ValueError, match="record_campaign_research"):
        research.save_campaign_strategy(SITE, run, options())
    receipts()
    accepted = research.record_campaign_research(SITE, run, brief())
    assert accepted["evidence"]["buyer1"]["verification"] == "page_text"
    with pytest.raises(research.ResearchRequired, match="save_campaign_strategy"):
        research.before_tool("propose_hook_experiment", dict(brand=SITE))
    bad = options()
    bad[0].evidence.append("fake")
    with pytest.raises(ValueError, match="valid IDs"):
        research.save_campaign_strategy(SITE, run, bad)
    research.save_campaign_strategy(SITE, run, options())
    research.before_tool("propose_hook_experiment", dict(brand=SITE))
    assert start() != run
    assert not research.campaign_research_status(SITE)["checks"]
    with pytest.raises(ValueError, match="replaced"):
        research.save_campaign_strategy(SITE, run, options())
    with pytest.raises(research.ResearchRequired, match="record_campaign_research"):
        research.before_tool("propose_hook_experiment", dict(brand=SITE))


@pytest.mark.parametrize("problem,reason", [
    ("stale", "UTC dates"), ("duplicate", "Duplicate page"), ("unsupported", "phrase missing"),
    ("rival", "distinct competitors"), ("old_buyer", "previous year"), ("private", "HTTPS"),
    ("demand", "independent external"), ("wrong_brand", "campaign brand")])
def test_weak_evidence_does_not_unlock(problem, reason):
    run = start()
    receipts()
    b = brief()
    if problem == "stale":
        b.buyers[0].checked -= timedelta(days=1)
    if problem == "duplicate":
        b.buyers[1].url = b.buyers[0].url
    if problem == "unsupported":
        b.demand[0].excerpt = "This quote is invented"
    if problem == "rival":
        b.competitors[0].url = "https://second.example/other"
    if problem == "old_buyer":
        b.buyers[0].published -= timedelta(days=366)
    if problem == "private":
        b.product.url += "?key=private"
    if problem == "demand":
        b.demand[0].url = "https://market.example/trends"
    if problem == "wrong_brand":
        b.product.url = "https://unrelated.example/pricing"
    with pytest.raises(ValueError, match=reason):
        research.record_campaign_research(SITE, run, b)
    assert research.campaign_research_status(SITE)["phase"] == "research"


def test_brands_owners_and_expiry(tmp_path):
    with use_campaign_file(tmp_path / "a.db"):
        run = start()
        with pytest.raises(ValueError, match="replaced"):
            research.record_campaign_research("wrong.example", run, brief())
        with patch.object(research, "_now", return_value=research._now() + timedelta(days=8)):
            with pytest.raises(ValueError, match="seven days"):
                research.record_campaign_research(SITE, run, brief())
    with use_campaign_file(tmp_path / "b.db"):
        assert research.campaign_research_status(SITE)["phase"] == "not_started"


def test_live_mcp_session_blocks_media_before_provider_and_accepts_verified_brief(monkeypatch):
    async def fake_dispatch(name, args):
        if name == "find_competitor_ads":
            assert "campaign_brand" not in args
            return types.CallToolResult(content=[], structuredContent={"coverage": {"google": "no_matches"}})
        return await original(name, args)

    monkeypatch.setattr(website_audit, "_crawl", lambda *args: dict(
        read=1, discovered=1, gaps=[], duplicates=[], coverage="complete",
        pages=[dict(url="https://brand.example/pricing", category="Pricing", title="Trial", excerpt="Public pricing")]))
    original = cli.server._dispatch
    monkeypatch.setattr(cli.server, "_dispatch", fake_dispatch)

    async def exercise():
        async with create_connected_server_and_client_session(cli.server) as client:
            async def call(tool_name, **kwargs):
                result = await client.call_tool(tool_name, kwargs)
                assert not result.isError, result.content
                return result
            await call("campaign")
            unknown = await client.call_tool("create_media", {})
            assert unknown.isError and "Identify the brand" in unknown.content[0].text
            await call("campaign", website=SITE)
            early = await client.call_tool("create_media", {})
            assert early.isError and "record_campaign_research" in early.content[0].text
            status = (await call("campaign_research_status", brand=SITE)).structuredContent
            args = dict(brand=SITE, run_id=status["run_id"])
            for tool in ("create_media", "prepare_ad", "save_creative_board", "propose_hook_experiment"):
                result = await client.call_tool(tool, {})
                assert result.isError and "record_campaign_research" in result.content[0].text, result
            await call("audit_website", website=SITE)
            for host in RIVALS:
                await call("find_competitor_ads", name=host, website=host, campaign_brand=SITE)
            await call("record_campaign_research", **args, brief=brief().model_dump(mode="json"))
            ready = await call("save_campaign_strategy", **args, ranked=[o.model_dump() for o in options()])
            assert "Generate the graphics" in ready.structuredContent["workflow"]
            await call("save_creative_board", board=dict(brand=SITE, name="Trial campaign"))
            await client.get_prompt("campaign", {"website": SITE})
            result = await client.call_tool("create_media", {})
            assert result.isError and "record_campaign_research" in result.content[0].text
    asyncio.run(exercise())


def test_checks_are_scoped_and_late_results_cannot_unlock_new_work():
    start()
    args = dict(website=RIVALS[0], campaign_brand=SITE)
    old = research.check_start("find_competitor_ads", args)
    run = start()
    research.checked("find_competitor_ads", args, {"coverage": {}}, old)
    assert not research.campaign_research_status(SITE)["checks"]
    args = dict(website=SITE)
    research.checked("audit_website", args, {"read": 2}, research.check_start("audit_website", args))
    with pytest.raises(ValueError, match="find_competitor_ads"):
        research.record_campaign_research(SITE, run, brief())


def test_source_attribution_and_browser_only_limits():
    run = start()
    receipts()
    b = brief()
    b.history_access = "reviewed"
    with pytest.raises(ValueError, match="owned report"):
        research.record_campaign_research(SITE, run, b)
    b.history_source = "April 2026 export"
    b.competitors[0].ad_status = "observed"
    with pytest.raises(ValueError, match="library ID"):
        research.record_campaign_research(SITE, run, b)
    b.competitors[0].ad_reference = "Public library ad 122"
    for buyer in b.buyers:
        buyer.browser_reason = "Requires JavaScript rendering"
    with pytest.raises(ValueError, match="automatically checkable buyer"):
        research.record_campaign_research(SITE, run, b)
    b.buyers[0].browser_reason = None
    accepted = research.record_campaign_research(SITE, run, b)
    assert accepted["evidence"]["buyer2"]["verification"] == "agent_browser"
    with pytest.raises(ValueError, match="reviewed account history"):
        research.save_campaign_strategy(SITE, run, options())


def test_board_research_isolation_and_approval(monkeypatch):
    from campaign_mcp import boards, board_delivery, manual_launch, board_instagram
    from types import SimpleNamespace

    run = start()
    draft = boards.Board(brand=SITE, name="First", items=[
        dict(placement=p, hook="discount") for p in ("linkedin_post", "instagram_reel")])
    with patch.object(research, "_bound", return_value=(SITE, run)):
        saved = boards.save_creative_board(draft)
    key, rev = saved["board_id"], saved["revision"]
    ids = [item["id"] for item in saved["board"]["items"]]
    assert "Research incomplete" in saved["research_issue"]
    other = start()
    with pytest.raises(boards.DraftError, match="Research incomplete"):
        boards.decide(key, rev, ids, "approved")
    with patch.object(research, "_bound", return_value=(SITE, run)):
        receipts()
    research.record_campaign_research(SITE, run, brief())
    with pytest.raises(boards.DraftError, match="Strategy incomplete"):
        boards.decide(key, rev, ids[:1], "approved")
    research.save_campaign_strategy(SITE, run, options())
    assert research.campaign_research_status(SITE)["run_id"] == other
    assert research.campaign_research_status(SITE, key)["run_id"] == run
    approved = boards.decide(key, rev, ids, "approved")
    research.begin(SITE, "Refresh first", key)
    cmd = SimpleNamespace(expected_revision=approved["revision"], item_id=ids[0])
    for check in (board_delivery.snapshot, manual_launch.review, board_instagram._plan):
        with pytest.raises(boards.DraftError, match="Research incomplete"):
            check(key, cmd)
    after = boards.get_creative_board(key)
    assert after["board"] == approved["board"] and after["revision"] == approved["revision"]
    assert research.campaign_research_status(SITE)["run_id"] == other


def test_explicit_board_link_and_expiry():
    from campaign_mcp import boards

    run = start()
    draft = boards.Board(brand=SITE, name="Standalone session", items=[
        dict(placement="linkedin_post", hook="discount")])
    saved = boards.save_creative_board(draft, research_run_id=run)
    with pytest.raises(ValueError, match="another campaign"):
        boards.save_creative_board(draft, research_run_id=run)
    key = saved["board_id"]
    with patch.object(research, "_now", return_value=research._now() + timedelta(days=8)):
        assert "expired" in boards.get_creative_board(key)["research_issue"]
    with pytest.raises(ValueError, match="website"):
        research.begin("another.example", "Wrong site", key)
    research.begin(SITE, "Replacement", key)
    with pytest.raises(ValueError, match="replaced"):
        research.save_campaign_strategy(SITE, run, options())
