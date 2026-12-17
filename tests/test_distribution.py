import asyncio
from unittest.mock import patch

import pytest
from mcp.server.fastmcp import FastMCP

from campaign_mcp import backlinks, catalog, distribution, local_research, research_sources
from campaign_mcp.storage import use_campaign_file

SITE = "https://www.example.org"
PROFILE = dict(brand="Example", topics=["AI gateways"], competitors=[])
setup = distribution.distribution_setup


@pytest.fixture(autouse=True)
def owner(tmp_path):
    with use_campaign_file(tmp_path / "owner.db"):
        yield


def test_default_discovery_and_resume(tmp_path):
    assert "distribution_setup" in catalog.get_started(SITE)
    assert setup("example.org")["haro"] == "off"
    first = setup(SITE, **PROFILE)
    assert first["plan"]["queries"]["directory"]
    assert not first["daily"]
    assert "https://www.helpareporter.com/" in setup(SITE, haro="signup")["haro_instructions"]
    assert setup(SITE, haro="self_managed")["plan"] == first["plan"]
    assert setup("https://example.org/docs")["haro"] == "self_managed"
    assert setup("https://other.org")["haro"] == "off"
    with use_campaign_file(tmp_path / "other.db"):
        assert setup(SITE)["profile"] is None
        assert setup(SITE)["haro"] == "off"
    assert setup(SITE, haro="off")["profile"] == PROFILE
    with pytest.raises(ValueError):
        setup(SITE, haro="shared")


def test_managed_only():
    for enabled in (False, True):
        server = FastMCP("test")
        catalog.register_tools(server, hosted=True, state_enabled=enabled)
        tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
        for name in ("distribution_setup", "backlink_report", "record_backlink_observations"):
            assert (name in tools) == enabled
            if enabled:
                assert tools[name].meta["campaignManaged"]


def test_daily_without_haro():
    with pytest.raises(ValueError):
        setup(SITE, daily=True)
    setup(SITE, **PROFILE)
    url = "https://journal.example/post"
    hit = {"title": "Test page", "url": url}
    with patch.object(research_sources, "_post", return_value={"results": [
        hit, hit, dict(hit, url=SITE), dict(hit, url="file:///tmp/x")
    ]}) as search:
        local_research.run_search(due_only=True)
        search.assert_not_called()
        setup(SITE, daily=True)
        local_research.run_search(due_only=True)
        assert setup(SITE, **PROFILE)["last_run"] == "completed"
        local_research.run_search(due_only=True)
        search.assert_called_once()
        assert backlinks.backlink_report(SITE)["actionable"] == 1
        backlinks.record_backlink_observations(SITE, [backlinks.Observation(
            channel="guest", source=url, evidence="Prior decision", review="dismissed")])
        setup(SITE, daily=False)
        setup(SITE, daily=True)
        distribution.run_due()
        assert backlinks.backlink_report(SITE)["actionable"] == 0
        assert setup(SITE)["haro"] == "off"


def test_turning_off_during_search_discards_results():
    setup(SITE, daily=True, **PROFILE)

    def disable(*args):
        setup(SITE, daily=False)
        return {"results": [{"title": "Late", "url": "https://late.example"}]}

    with patch.object(research_sources, "_post", side_effect=disable):
        distribution.run_due()
    assert backlinks.backlink_report(SITE)["pages"] == 0
    assert not setup(SITE)["daily"]


def test_provider_failure_isolated():
    setup(SITE, **PROFILE, daily=True)
    with patch.object(research_sources, "_post", side_effect=research_sources.CampaignResearchError("failed")):
        distribution.run_due()
    assert setup(SITE)["last_run"] == "search failed"


def test_setup_preference_is_site_and_owner_scoped(tmp_path):
    from campaign_mcp import cli, competitor_tracking
    with patch.object(competitor_tracking, "running", return_value=False):
        welcome = catalog.get_started(SITE, approach="open_source")
        assert "no competitor refresh worker" in welcome
        assert "Setup preference: open_source" in welcome
        assert "Setup preference: open_source" in catalog.get_started("example.org/pricing")
    assert setup(SITE)["approach"] == "open_source"
    assert setup(SITE, **PROFILE, daily=True, haro="signup")["approach"] == "open_source"
    with use_campaign_file(tmp_path / "second.db"):
        assert setup(SITE)["approach"] is None
        assert "Setup preference: telos" in catalog.get_started(SITE)
        assert not setup(SITE)["daily"]
    assert setup("another.org")["approach"] is None
    assert "Setup preference: telos" in catalog.get_started(SITE, approach="telos")
    saved = setup(SITE)
    assert saved["daily"] and saved["haro"] == "signup" and saved["profile"] == PROFILE
    assert saved["approach"] == "telos"
    with pytest.raises(ValueError):
        catalog.get_started(SITE, approach="bogus")
    assert setup(SITE)["approach"] == "telos"
    assert "Do not call ad_connections" in cli.server.instructions


@pytest.mark.parametrize("hosted", [False, True])
def test_catalog_onboarding_choices(hosted):
    server = FastMCP("test")
    catalog.register_tools(server, hosted=hosted, state_enabled=True)
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert "approach" in tools["get_started"].inputSchema["properties"]
    for mode in ("telos", "open_source"):
        result = asyncio.run(server.call_tool("get_started", {"website": SITE, "approach": mode}))
        assert f"Setup preference: {mode}" in str(result)
        assert setup(SITE)["approach"] == mode
        assert not setup(SITE)["daily"] and setup(SITE)["haro"] == "off"
