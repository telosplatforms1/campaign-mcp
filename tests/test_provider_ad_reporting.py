from datetime import datetime, timezone
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import anyio
import pytest

from campaign_mcp import provider_ad_reporting as reporting


def test_meta_hourly_filters_in_the_account_timezone_and_follows_pagination():
    def row(day, hour, spend, impressions, clicks):
        return {"id": "42", "name": "Carousel", "date_start": day, "date_stop": day,
                reporting.META_HOUR: f"{hour:02}:00:00 - {hour:02}:59:59",
                "amount_spent": {"value": spend, "unit": "CAD"},
                "impressions": impressions, "clicks": clicks}

    call = AsyncMock(side_effect=[
        {"ad_accounts": [
            {"ad_account_id": "1", "is_ads_mcp_enabled": True, "is_queryable": True, "currency": "CAD"},
            {"ad_account_id": "2", "is_ads_mcp_enabled": False},
        ]},
        {"ad_entities": '[{"id":"1","timezone_name":"America/Dawson","currency":"CAD"}]'},
        {"ad_entities": [row("2026-12-23", 8, "50.00", 999, 20), row("2026-12-23", 9, "1.25", 40, 2)],
         "pagination": {"next_cursor": "p2"}},
        {"ad_entities": [row("2026-12-24", 8, "2.75", 60, 3), row("2026-12-24", 9, "50.00", 999, 20)]},
    ])
    result = anyio.run(reporting.meta_hourly_report, call, "2026-12-23T11:00:00-05:00", "2026-12-24T11:00:00-05:00")
    assert result["status"] == "partial"
    totals = result["by_currency"]["CAD"]
    assert (totals["spend"], totals["impressions"], totals["clicks"], totals["cpc"]) == (4.0, 100, 5, 0.8)
    assert result["accounts"][0]["hours_with_rows"] == 2
    assert result["issues"][0]["account_id"] == "2"
    _, args = call.await_args.args
    assert args["cursor"] == "p2"
    assert args["breakdowns"] == [reporting.META_HOUR]


def test_meta_hourly_rejects_ambiguous_fall_back_buckets():
    start = datetime(2026, 11, 1, 0, tzinfo=timezone.utc)
    with pytest.raises(reporting.Unavailable, match="cannot be aligned"):
        reporting._meta_hours(start, ZoneInfo("America/Toronto"))


def test_meta_rolls_up_only_accounts_with_usable_metrics():
    call = AsyncMock(side_effect=[
        {"ad_accounts": [
            {"ad_account_id": "1", "is_ads_mcp_enabled": True, "is_queryable": True, "currency": "CAD"},
            {"ad_account_id": "2", "is_ads_mcp_enabled": False},
        ]},
        {"ad_entities": '[{"id":"1","amount_spent":{"value":"1.25"},"impressions":100,"clicks":2}]'},
    ])
    result = anyio.run(reporting.read, "meta", call, "2026-12-21")
    assert result["status"] == "partial"
    assert result["by_currency"]["CAD"]["spend"] == 1.25
    assert call.await_count == 2


def test_x_reads_each_placement_and_uses_funding_currency_and_micros():
    def stats(spend, impressions, clicks):
        return {"data": [{"id": "fund", "id_data": [{"segment": None, "metrics": {
            "billed_charge_local_micro": [spend], "impressions": [impressions], "clicks": [clicks],
        }}]}]}
    call = AsyncMock(side_effect=[
        {"data": [{"id": "account", "timezone": "America/Toronto"}]},
        {"data": [{"id": "fund", "currency": "CAD"}]},
        stats(1250000, 100, 2),
        stats(2500000, 150, 3),
    ])
    result = anyio.run(reporting.read, "x", call, "2026-12-21")
    assert result["status"] == "ok"
    assert result["by_currency"]["CAD"]["spend"] == 3.75
    assert result["by_currency"]["CAD"]["impressions"] == 250
    assert call.await_args_list[2].args[1]["start_time"] == "2026-12-21T05:00:00+00:00"
    assert [c.args[1]["placement"] for c in call.await_args_list[2:]] == ["ALL_ON_TWITTER", "PUBLISHER_NETWORK"]


def test_x_hourly_checks_the_echoed_window_and_keeps_missing_placement_visible():
    start = "2026-12-25T16:00:00Z"
    end = "2026-12-26T16:00:00Z"

    def stats(placement, metrics, ends_at=end):
        return {"request": {"params": {"start_time": start, "end_time": ends_at,
                                       "granularity": "HOUR", "placement": placement}},
                "time_series_length": 24,
                "data": [{"id": "fund", "id_data": [{"segment": None, "metrics": metrics}]}]}

    accounts = {"data": [{"id": "personal", "name": "Personal ad account"}]}
    instruments = {"data": [{"id": "fund", "currency": "CAD"}]}
    active = {"billed_charge_local_micro": [2_000_000] + [0] * 23,
              "impressions": [30] + [0] * 23, "clicks": [2] + [0] * 23}
    call = AsyncMock(side_effect=[accounts, instruments, stats("ALL_ON_TWITTER", active),
                                  stats("PUBLISHER_NETWORK", {})])
    result = anyio.run(reporting.x_hourly_report, call, start, end)
    assert result["status"] == "partial"
    assert result["accounts"][0]["account_id"] == "personal"
    assert result["issues"][0]["placements_with_missing_metrics"] == ["PUBLISHER_NETWORK"]
    assert result["by_currency"]["CAD"]["spend"] == 2
    assert result["by_currency"]["CAD"]["clicks"] == 2

    call = AsyncMock(side_effect=[accounts, instruments,
                                  stats("ALL_ON_TWITTER", active, "2026-12-26T17:00:00Z")])
    result = anyio.run(reporting.x_hourly_report, call, start, end)
    assert result["status"] == "unavailable"
    assert result["by_currency"] == {}
    assert "requested hourly window" in result["issues"][0]["message"]


@pytest.mark.parametrize("fault", [None, "window", "shift", "missing"])
def test_hourly_campaign_clicks_must_reconcile_per_hour(fault):
    start, end = "2026-12-25T16:00:00Z", "2026-12-26T16:00:00Z"

    async def call(name, args):
        if name == "list_ads_accounts":
            return {"data": [{"id": "account"}]}
        if name == "list_funding_instruments":
            return {"data": [{"id": "fund", "currency": "CAD"}]}
        if name == "list_campaigns":
            return {"data": [{"id": "one", "funding_instrument_id": "fund"},
                             {"id": "other", "funding_instrument_id": "another"}]}
        params = dict(args)
        metrics = dict(billed_charge_local_micro=[100000] * 24, impressions=[10] * 24)
        if args["entity"] == "CAMPAIGN":
            assert args["entity_ids"] == "one"
            metrics["clicks"] = [1] * 24
            if fault == "shift":
                metrics["impressions"][:2] = [9, 11]
            if fault == "window":
                params["start_time"] = end
            if fault == "missing":
                metrics["clicks"].pop()
        elif args["placement"] == "PUBLISHER_NETWORK":
            metrics = {}
        return dict(request=dict(params=params), time_series_length=24, data=[
            dict(id=args["entity_ids"], id_data=[dict(segment=None, metrics=metrics)])])

    result = anyio.run(reporting.x_hourly_report, call, start, end)
    if fault:
        assert result["by_currency"] == {}
    else:
        assert result["status"] == "partial"
        assert result["by_currency"]["CAD"]["clicks"] == 24
        assert result["by_currency"]["CAD"]["spend"] == 2.4
