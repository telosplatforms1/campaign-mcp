import asyncio

import pytest
from mcp.server.fastmcp import FastMCP

from campaign_mcp import catalog, credential_context, microsoft_reporting, oauth

LAUNCH = {"publish_staged_carousel_paused", "prepare_instagram_carousel_launch", "launch_approved_instagram_carousel"}


def test_launch_tools_are_writes_and_microsoft_is_a_report():
    server = FastMCP("test")
    catalog.register_tools(server, hosted=True, state_enabled=True)
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    assert LAUNCH <= tools.keys()
    for name in LAUNCH:
        assert tools[name].meta["campaignWrite"] and not tools[name].annotations.readOnlyHint
    report = tools["microsoft_ads_report"]
    assert report.meta["reportingProvider"] == "microsoft" and report.annotations.readOnlyHint


def test_microsoft_report_needs_a_telos_grant(monkeypatch):
    monkeypatch.setattr(credential_context, "request_grant", lambda provider: None)
    monkeypatch.setattr(microsoft_reporting.client, "_run", lambda *_: pytest.fail("No provider call without a grant."))
    with pytest.raises(oauth.GrantUnavailable):
        microsoft_reporting.microsoft_ads_report()
