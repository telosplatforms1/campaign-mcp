from pathlib import Path
from unittest.mock import AsyncMock
import anyio
import pytest
from mcp.types import CallToolResult

from campaign_mcp import (history_sources, local_research, scheduled_reviews as reviews,
                          telos_sign_in, test_profiles)


@pytest.fixture
def production(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "production"))
    monkeypatch.delenv("CAMPAIGN_MCP_TEST_PROFILE", raising=False)
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)
    ledger = local_research._path()
    ledger.parent.mkdir(parents=True)
    ledger.touch()
    monkeypatch.setattr(telos_sign_in, "grant", lambda: object())
    return reviews.review_server(ledger.parent.parent)


def run(server, name="review_preflight", **kwargs):
    response = anyio.run(server.call_tool, name, kwargs)
    if isinstance(response, list):
        response = CallToolResult(content=response)
    return history_sources.payload(response)


def test_reset_during_review_does_not_switch_ledger(production, monkeypatch):
    first = test_profiles.select_profile()
    assert run(production)["profile"] == "production"
    second = test_profiles.select_profile()
    assert first != second
    assert run(production)["profile"] == "production"
    assert test_profiles.selected() == second
    monkeypatch.setenv("XDG_CONFIG_HOME", str(second))
    with pytest.raises(ValueError, match="profile unavailable"):
        run(production)


def test_cannot_reset_spend_or_escalate(production, monkeypatch):
    remote = AsyncMock(return_value=CallToolResult(content=[]))
    monkeypatch.setattr(telos_sign_in, "call_tool", remote)
    for tool in ("reset_distribution_factory", "disconnect_ad_account", "create_approved_ad"):
        with pytest.raises(ValueError):
            run(production, tool)
    with pytest.raises(ValueError):
        run(production, "connect_ad_accounts", platforms=["google"], read_only=False)
    remote.assert_not_called()
    run(production, "connect_ad_accounts", platforms=["google"])
    assert remote.call_args.args[-1] == {"platforms": ["google"], "read_only": True}


def test_missing_telos_never_uses_local_ads(production, monkeypatch):
    monkeypatch.setattr(telos_sign_in, "grant", lambda: None)
    monkeypatch.setattr(telos_sign_in, "link", lambda read_only: "private" if read_only else "wrong")
    assert run(production)["actions"] == {}
    data = run(production, platforms=["google"])
    assert data["actions"] == {"telos": "reconnect"} and data["sign_in_url"] == "private"
    with pytest.raises(ValueError, match="Reconnect Telos"):
        run(production, "ads_summary")


def test_meta_hourly_uses_only_the_pinned_telos_reporting_grant(production, monkeypatch):
    window = {"starts_at": "2026-12-23T16:00:00Z", "ends_at": "2026-12-24T16:00:00Z"}
    remote = AsyncMock(return_value=CallToolResult(
        content=[], structuredContent={"error_code": "unauthorized"}, isError=True))
    monkeypatch.setattr(telos_sign_in, "call_tool", remote)
    remote.side_effect = [CallToolResult(content=[], structuredContent={"connections": [
        {"platform": "meta", "status": "connected"}]}), remote.return_value]
    result = run(production, "meta_ads_get_hourly_performance", **window)
    assert result["status"] == "reconnect"
    _, tool, args = remote.await_args.args
    assert tool == "meta_ads_call_tool"
    assert args["name"] == "ads_get_ad_accounts"
    assert args["arguments"]["scheduled_task_run"] is True
    monkeypatch.setattr(telos_sign_in, "grant", lambda: None)
    assert run(production, "meta_ads_get_hourly_performance", **window)["status"] == "telos_reconnect"
    assert remote.await_count == 2


def test_x_hourly_uses_the_pinned_telos_reporting_grant(production, monkeypatch):
    remote = AsyncMock(return_value=CallToolResult(content=[], structuredContent={"data": []}))
    monkeypatch.setattr(telos_sign_in, "call_tool", remote)
    remote.side_effect = [CallToolResult(content=[], structuredContent={"connections": [
        {"platform": "x", "status": "connected"}]}), remote.return_value]
    report = run(production, "x_ads_get_hourly_performance",
                 starts_at="2026-12-25T16:00:00Z", ends_at="2026-12-26T16:00:00Z")
    assert remote.await_args.args[1:] == ("x_ads_call_tool", {"name": "list_ads_accounts", "arguments": {}})
    assert report["status"] == "no_accounts"
    assert report["by_currency"] == {}


def test_retry_and_selective_actions(production, monkeypatch):
    rows = [{"platform": p, "status": s} for p, s in
            [("google", "connected"), ("linkedin", "expiring"), ("reddit", "reconnect"), ("meta", "setup_required")]]
    remote = AsyncMock(side_effect=[TimeoutError(), CallToolResult(content=[], structuredContent={"connections": rows})])
    monkeypatch.setattr(telos_sign_in, "call_tool", remote)
    monkeypatch.setattr(anyio, "sleep", AsyncMock())
    result = run(production, platforms=["google", "linkedin", "reddit", "meta"])
    assert remote.await_count == 2
    assert result["actions"] == {"google": "continue", "linkedin": "renew", "reddit": "reconnect", "meta": "check_access"}


def test_outage_does_not_trigger_consent(production, monkeypatch):
    remote = AsyncMock(side_effect=TimeoutError())
    monkeypatch.setattr(telos_sign_in, "call_tool", remote)
    monkeypatch.setattr(anyio, "sleep", AsyncMock())
    assert run(production, platforms=["google"])["actions"] == {"google": "retry"}
    assert remote.await_count == 2


def test_monitoring_alert_has_no_private_link(production, monkeypatch):
    from campaign_mcp import ad_results, sweep_checks
    monkeypatch.setattr(telos_sign_in, "grant", lambda: None)
    monkeypatch.setattr(ad_results, "compare_ad_results", lambda brand: {"ads": 0, "sales_status": "unknown"})
    from campaign_mcp import distribution
    monkeypatch.setattr(distribution, "setup_approach", lambda site: "telos")
    check = sweep_checks.Checks("example.com", {"brand": "Example"}, {"platforms": ["google"]}, 1, [])
    row = check.advertising()
    assert row["action"] == "Reconnect Telos."
    assert row["metrics"]["urgent"] and row["metrics"]["connector"] == "telos"
    assert not row["links"]


def test_local_monitor_retry_and_auth_failure(production, monkeypatch):
    from campaign_mcp import connections, distribution, summary, sweep_checks
    monkeypatch.setattr(telos_sign_in, "grant", lambda: None)
    monkeypatch.setattr(distribution, "setup_approach", lambda site: "open_source")
    monkeypatch.setattr(connections, "ad_connections", lambda platforms: {
        "connections": [{"platform": "google", "status": "managed_outside"}]})
    attempts = iter(["unavailable", "reconnect"])
    def report(**kwargs):
        return dict(by_currency={}, end_date="2026-12-18", partial=True,
                    platforms={"google": {"status": "unavailable", "issues": [{"status": next(attempts)}]}})
    monkeypatch.setattr(summary, "ads_summary", report)
    row = sweep_checks.Checks("example.com", {}, {"platforms": ["google"]}, 1, []).advertising()
    assert row["action"] == "Reconnect Google Ads."
    assert row["metrics"]["connector"] == "open_source"


@pytest.mark.parametrize("code,action", [(401, "reconnect"), (403, "check_access"), (429, "retry"), (503, "retry")])
def test_google_recovery(monkeypatch, code, action):
    import httpx
    from campaign_mcp import google
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: httpx.Response(code))
    assert reviews.recovery(google._check_headers({})["status"]) == action


def test_temporary_exchange_failure(monkeypatch):
    import httpx
    from campaign_mcp import oauth
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(503))
    with pytest.raises(oauth.TemporarySignInError):
        oauth.exchange_code("https://example.org", {}, platform="Google")


@pytest.mark.parametrize("platform", ["x", "meta"])
def test_hourly_uses_multiple_sign_ins_without_counting_shared_advertisers_twice(production, monkeypatch, platform):
    rows = [{"platform": platform, "connection_id": cid, "label": cid, "status": "connected"}
            for cid in ("Default", "Personal")]
    rows.append({"platform": platform, "connection_id": "old", "label": "Old", "status": "reconnect"})

    async def remote(grant, name, args):
        if name == "ad_connections":
            return CallToolResult(content=[], structuredContent={"connections": rows})
        return CallToolResult(content=[], structuredContent={"label": args["ad_connection_id"]})

    async def read(call, start, end):
        label = (await call("inventory", {}))["label"]
        return {"report": platform, "starts_at": start, "ends_at": end, "status": "ok", "accounts": [
            {"account_id": key, "by_currency": {"CAD": {"spend": 2, "impressions": 10, "clicks": 1}}}
            for key in ("shared", label)]}

    monkeypatch.setattr(telos_sign_in, "call_tool", remote)
    monkeypatch.setattr(reviews.provider_ad_reporting, platform + "_hourly_report", read)
    report = run(production, platform + "_ads_get_hourly_performance",
                 starts_at="2026-12-25T16:00:00Z", ends_at="2026-12-26T16:00:00Z")
    assert report["status"] == "partial" and report["issues"][0]["connection_label"] == "Old"
    assert len(report["accounts"]) == 3
    assert report["by_currency"]["CAD"]["impressions"] == 30
    assert float(report["by_currency"]["CAD"]["spend"]) == 6


def test_daily_monitoring_deduplicates_x_signins(production, monkeypatch):
    from campaign_mcp import routine_reports, provider_ad_reporting

    async def remote(grant, tool, args):
        if tool == "ad_connections":
            data = {"connections": [dict(platform="x", status="connected", connection_id=k, label=k)
                                    for k in ("default", "personal")]}
        else:
            data = {"id": args["ad_connection_id"]}
        return CallToolResult(content=[], structuredContent=data)

    async def report(call, day):
        assert day == "2026-12-26"
        cid = (await call("list_ads_accounts", {}))["id"]
        ids = ["1"] if cid == "default" else ["1", "2"]
        return dict(status="ok", accounts=[dict(account_id=k, by_currency={"CAD": dict(
            clicks=1, impressions=20, spend=2)}) for k in ids], issues=[])

    monkeypatch.setattr(telos_sign_in, "call_tool", remote)
    monkeypatch.setattr(provider_ad_reporting, "x_day_report", report)
    for reader in (reviews.provider_summary, routine_reports.provider_summary):
        data = anyio.run(reader, "x", "telos", "2026-12-26")
        assert data["by_currency"]["CAD"]["clicks"] == 2
        assert [r["connection_label"] for r in data["accounts"]] == ["default", "personal"]


def test_throttled_report_read_retries_once(monkeypatch):
    import httpx
    response = httpx.Response(429, headers={"Retry-After": "3"})
    error = httpx.HTTPStatusError("busy", request=httpx.Request("GET", "https://example.com"), response=response)
    delay = telos_sign_in._retry_after(ExceptionGroup("MCP", [error]))
    assert delay == 3
    remote = AsyncMock(side_effect=[telos_sign_in.RateLimited(delay), "ok"])
    sleep = AsyncMock()
    monkeypatch.setattr(telos_sign_in, "call_tool", remote)
    monkeypatch.setattr(anyio, "sleep", sleep)
    assert anyio.run(telos_sign_in.report_read, object(), "ad_connections", {}) == "ok"
    sleep.assert_awaited_once_with(4)
    assert remote.await_count == 2
