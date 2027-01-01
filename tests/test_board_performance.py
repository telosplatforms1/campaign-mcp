import json
from types import SimpleNamespace

import anyio

from campaign_mcp import board_performance as board


def test_live_accounts_survive_partial_reporting_and_page_meta_ads():
    class Session:
        async def call_tool(self, name, args):
            if name == "ad_connections":
                return reply({"connections": [{"platform": p, "status": "connected"}
                                              for p in ("meta", "microsoft", "x", "tiktok")]})
            if name == "microsoft_ads_report":
                return reply({"Entities": [{"AdvertiserAccount": {"Id": 3, "CurrencyCode": "USD"},
                                            "PerformanceData": {"Spend": 0, "Impressions": 0, "Clicks": 0}}]})
            if name == "x_ads_call_tool":
                return reply({"data": [{"id": "4"}] if args["name"] == "list_ads_accounts" else []})
            assert name == "meta_ads_call_tool"
            if args["name"] == "ads_get_ad_accounts":
                return reply({"ad_accounts": [{"ad_account_id": "1"}, {"ad_account_id": "2", "currency": "CAD",
                              "is_ads_mcp_enabled": True, "is_queryable": True}]})
            query = args["arguments"]
            assert query["ad_account_id"] == "2"
            metrics = dict(amount_spent={"value": "1.20"}, impressions="10", clicks="2")
            if query["level"] == "ad_account":
                return reply({"ad_entities": [dict(id="2", link_click="1", **metrics)]})
            if not query.get("cursor"):
                return reply({"ad_entities": "[]", "pagination": {"next_cursor": "second"}})
            ad = dict(id="5", name="Carousel", delivery={"status": "active"}, link_click="1", **metrics)
            return reply({"ad_entities": json.dumps([ad])})

    def reply(data):
        return SimpleNamespace(isError=False, structuredContent=data)

    results = anyio.run(board._connected, Session())
    meta, microsoft, x, tiktok = results["providers"]
    restricted, active = meta["accounts"]
    assert restricted["status"] == "Reporting access unavailable"
    assert active["metrics"][0]["currency"] == "CAD"
    assert active["ads"][0]["name"] == "Carousel"
    assert active["ads"][0]["ctr_pct"] == 10
    assert active["metrics"][0]["clicks"] == active["campaigns"][0]["clicks"] == active["ads"][0]["clicks"] == 1
    assert active["metrics"][0]["cpc"] == active["campaigns"][0]["cpc"] == 1.2
    assert microsoft["accounts"][0]["metrics"][0]["spend"] == 0
    assert x["accounts"][0]["status"] == "Metrics unavailable"
    assert tiktok["status"] == "Reporting unavailable"


def test_overview_updates_as_providers_report_before_ad_details(monkeypatch):
    async def scenario():
        details_started, finish_details = anyio.Event(), anyio.Event()
        overview_ready, full_overview_ready = anyio.Event(), anyio.Event()
        finish_linkedin = anyio.Event()
        snapshots, completed = [], []

        async def connections(*args):
            return {"connections": [{"platform": p, "status": "connected"} for p in ("meta", "linkedin")]}

        async def inventory(platform, *args):
            yield "2", "Meta", {"is_ads_mcp_enabled": True, "is_queryable": True}

        async def delivery(platform, read, call, day, end, account, row):
            if platform == "linkedin":
                await finish_linkedin.wait()
            row.update(metrics=[{"spend": 0, "impressions": 0, "clicks": 0}],
                       daily=[{"date": day, "spend": 0}], status="Reported")

        async def meta_ads(call, account, day, end, ads):
            details_started.set()
            await finish_details.wait()
            ads.append({"id": "ad-2"})

        def publish(data):
            snapshots.append(data)
            overview_ready.set()
            if not data["pending_platforms"]:
                full_overview_ready.set()

        async def refresh():
            completed.append(await board._connected(None, "2026-01-01", on_overview=publish))

        monkeypatch.setattr(board, "_read", connections)
        monkeypatch.setattr(board, "_inventory", inventory)
        monkeypatch.setattr(board, "_delivery", delivery)
        monkeypatch.setattr(board, "_meta_ads", meta_ads)
        with anyio.fail_after(2):
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(refresh)
                await details_started.wait()
                await overview_ready.wait()
                account = snapshots[0]["providers"][0]["accounts"][0]
                assert account["daily"][0]["spend"] == 0
                assert snapshots[0]["pending_platforms"] == ["linkedin"]
                assert not completed
                finish_linkedin.set()
                await full_overview_ready.wait()
                assert [p["platform"] for p in snapshots[1]["providers"]] == ["meta", "linkedin"]
                assert not completed
                finish_details.set()
        assert account["ads"] == []
        assert completed[0]["providers"][0]["accounts"][0]["ads"] == [{"id": "ad-2"}]

    anyio.run(scenario)


def test_card_clicks_use_report_dates_and_preserve_unreported_counts():
    async def call(name, args):
        if name == "ads_get_creatives":
            assert args["creative_ids"] == ["creative"]
            return {"ad_creatives": [{"id": "creative", "child_attachments": [{}] * 5}]}
        assert json.loads(args["time_range"]) == {"since": "2026-12-17", "until": "2026-12-23"}
        if "breakdowns" in args:
            assert args["object_ids"] == ["ad"]
            return {"ad_entities": [{"id": "ad", "link_click:1: Same": "4", "link_click:3: Same": "1"}]}
        return {"ad_entities": [{"id": "ad", "creative_id": "creative", "name": "Carousel", "link_click": "5"}]}

    ads = []
    anyio.run(board._meta_ads, call, {"ad_account_id": "123"}, "2026-12-17", "2026-12-23", ads)
    assert ads[0]["cards"] == [4, 0, 1, 0, 0]
    assert board._card_counts({"link_click:3: Same": "1"}, 3, 2) == [None, None, 1]


def test_microsoft_range_includes_both_endpoints():
    class Session:
        async def call_tool(self, name, args):
            assert name == "microsoft_ads_report"
            entity = {"AdvertiserAccount": {"Id": 1, "CurrencyCode": "USD"},
                      "PerformanceData": {"Spend": 1, "Impressions": 10, "Clicks": 1}}
            return SimpleNamespace(isError=False, structuredContent={"Entities": [entity]})

    result = {"accounts": []}
    anyio.run(board._platform, "microsoft", Session(), "2026-12-17", "2026-12-23", result)
    assert result["accounts"][0]["metrics"][0]["clicks"] == 7


def test_campaign_breakdown_keeps_reddit_currency_and_account_scope():
    async def read(name, local, **args):
        assert args["ad_account_id"] == "account"
        if name == "reddit_ads_list_campaigns":
            return {"data": [{"id": "c", "name": "Retargeting", "effective_status": "ACTIVE"}]}
        assert args["breakdowns"] == ["CAMPAIGN_ID"]
        assert args["ends_at"] == "2026-12-24T00:00:00Z"
        return {"data": [{"campaign_id": "c", "spend": 2500000, "impressions": 50, "clicks": 2}]}

    row = {"id": "account", "metrics": [{"currency": "CAD"}]}
    anyio.run(board._campaigns, "reddit", read, None, "2026-12-17", "2026-12-23", row)
    campaign, = row["campaigns"]
    assert campaign["name"] == "Retargeting"
    assert campaign["spend"] == 2.5
    assert campaign["ctr_pct"] == 4


def test_verified_returns_require_matching_spend_and_account(monkeypatch):
    from contextlib import nullcontext
    from campaign_mcp import discovery_history as history

    obs = history.Observation(platform="meta", account="a", campaign="c", ad_id="ad",
                              start="2026-12-17", end="2026-12-23", currency="CAD",
                              source="meta", revenue=20, spend=10, paid_source="billing", window="7d click")
    monkeypatch.setattr(history, "database", nullcontext)
    monkeypatch.setattr(history, "current", lambda db, brand: {"ad": (1, obs)})
    campaign = dict(id="c", currency="CAD", spend=10)
    other = dict(campaign)
    data = dict(day="2026-12-17", end="2026-12-23", providers=[
        dict(platform="meta", accounts=[dict(id="a", campaigns=[campaign]), dict(id="b", campaigns=[other])])])
    board.attach_returns(data, "Example")
    assert campaign["roas"] == 2
    assert "roas" not in other
    other["spend"] = 15
    data["providers"][0]["accounts"] = [dict(id="a", campaigns=[other])]
    board.attach_returns(data, "Example")
    assert "roas" not in other


def test_daily_roas_reconciles_each_day_without_allocating_range_totals(monkeypatch):
    from contextlib import nullcontext
    from campaign_mcp import discovery_history as history

    days = [f"2026-12-{i}" for i in range(17, 22)]
    points = [dict(date=d, currency="CAD", spend=10) for d in days]
    account = dict(id="a", daily=points)
    data = dict(day=days[0], end=days[-1], providers=[dict(platform="meta", accounts=[account])])
    records = {}

    def add(i, spend, revenue, window="7d click", end=None):
        key = str(len(records))
        records[key] = (1, history.Observation(
            platform="meta", account="a", ad_id=key, start=days[i], end=end or days[i],
            currency="CAD", source="meta", spend=spend, revenue=revenue, paid_source="billing", window=window))

    add(0, 2, 12)
    add(0, 8, 8)
    add(1, 10, 0)
    add(2, 9, 10)
    add(3, 5, 10)
    add(3, 5, 10, "1d click")
    add(0, 10, 50, end=days[-1])
    monkeypatch.setattr(history, "database", nullcontext)
    monkeypatch.setattr(history, "current", lambda db, brand: records)
    board.attach_returns(data, "Example")
    assert [p.get("roas") for p in points] == [2, 0, None, None, None]


def test_meta_daily_points_preserve_gaps_and_weight_ctr():
    async def call(name, args):
        if args["level"] == "ad":
            return {"ad_entities": []}
        assert args["time_increment"] == "1"
        assert "link_click" in args["fields"]
        return {"ad_entities": [
            dict(id="1", date_start="2026-12-21", date_stop="2026-12-21",
                 amount_spent={"value": "2.50"}, impressions="10", clicks="2", link_click="1"),
            dict(id="1", date_start="2026-12-23", date_stop="2026-12-23",
                 amount_spent={"value": "3.50"}, impressions="90", clicks="3", link_click="2"),
        ]}

    row = dict(id="1", ads=[])
    account = dict(is_ads_mcp_enabled=True, is_queryable=True, ad_account_id="1", currency="CAD")
    anyio.run(board._delivery, "meta", None, call, "2026-12-21", "2026-12-23", account, row)
    assert [p["date"] for p in row["daily"]] == ["2026-12-21", "2026-12-23"]
    assert row["daily"][0]["ctr_pct"] == 10
    assert row["metrics"][0]["ctr_pct"] == 3
    assert row["metrics"][0]["cpc"] == 2
    assert row["metrics"][0]["spend"] == 6


def test_connected_reads_every_sign_in_and_deduplicates_shared_advertisers():
    class Session:
        async def call_tool(self, name, args):
            if name == "ad_connections":
                return reply({"connections": [
                    dict(platform="microsoft", status="connected", connection_id=cid, label=cid)
                    for cid in ("Work", "Personal")
                ] + [dict(platform="microsoft", status="reconnect", label="Expired")]})
            assert name == "microsoft_ads_report"
            return reply({"Entities": [{"AdvertiserAccount": {"Id": key, "CurrencyCode": "USD"},
                                        "PerformanceData": {"Spend": 0, "Impressions": 0, "Clicks": 0}}
                                       for key in ("shared", args["ad_connection_id"])]})

    def reply(data):
        return SimpleNamespace(isError=False, structuredContent=data)

    result, = anyio.run(board._connected, Session())["providers"]
    assert [a["id"] for a in result["accounts"]] == ["shared", "Work", "Personal"]
    assert result["accounts"][-1]["connection_label"] == "Personal"
    assert "Expired" in result["status"]


def test_x_missing_instrument_clicks_require_matching_daily_campaign_delivery():
    async def check(discrepancy):
        async def call(name, args):
            if name == "list_funding_instruments":
                return {"data": [dict(id="fund", currency="CAD")]}
            if name == "list_campaigns":
                assert args["with_deleted"]
                return {"data": [dict(id="one", funding_instrument_id="fund"),
                                 dict(id="other", funding_instrument_id="different")]}
            assert name == "get_account_stats"
            metrics = {}
            if args["placement"] == "ALL_ON_TWITTER":
                metrics = dict(billed_charge_local_micro=[1000000, 2000000], impressions=[10, 20])
                if args["entity"] == "CAMPAIGN":
                    assert args["entity_ids"] == "one"
                    metrics.update(clicks=[1, 3], impressions=[10 + discrepancy, 20 - discrepancy])
            return {"data": [dict(id=args["entity_ids"], id_data=[dict(segment=None, metrics=metrics)])]}

        row = dict(id="account")
        await board._delivery("x", None, call, "2026-12-25", "2026-12-26",
                              dict(id="account", timezone="America/Toronto"), row)
        assert row["metrics"][0]["clicks"] == 4
        assert [v["clicks"] for v in row["daily"]] == [1, 3]

    anyio.run(check, 0)
    try:
        anyio.run(check, 1)
    except board.provider.Unavailable:
        return
    raise AssertionError("Mismatched daily impressions must not be combined")


def test_x_drilldown_retries_moving_totals_and_joins_promoted_posts():
    class Session:
        reads = 0

        async def call_tool(self, name, args):
            assert name == "x_ads_call_tool" and args["ad_connection_id"] == "personal"
            tool, query = args["name"], args["arguments"]
            if tool == "list_ads_accounts":
                data = [dict(id="a", timezone="America/Toronto")]
            elif tool == "list_funding_instruments":
                data = [dict(id="f", currency="CAD")]
            elif tool == "list_campaigns":
                data = [dict(id="c", funding_instrument_id="f", name="Carousel", effective_status="RUNNING")]
            elif tool == "list_line_items":
                data = [dict(id="l", campaign_id="c")]
            elif tool == "list_promoted_posts":
                data = [dict(id="p", line_item_id="l", entity_status="ACTIVE"),
                        dict(id="other", line_item_id="unrelated")]
            else:
                assert tool == "get_account_stats"
                assert query["entity_ids"] == {"FUNDING_INSTRUMENT": "f", "CAMPAIGN": "c",
                                               "PROMOTED_TWEET": "p"}[query["entity"]]
                assert query["start_time"] == "2026-12-25T05:00:00+00:00"
                assert query["end_time"] == "2026-12-26T05:00:00+00:00"
                metrics = dict(impressions=[10], billed_charge_local_micro=[1250000])
                if query["entity"] == "FUNDING_INSTRUMENT":
                    self.reads += 1
                    if self.reads == 1:
                        metrics["impressions"] = [9]
                else:
                    metrics["clicks"] = [2]
                data = [dict(id=query["entity_ids"], id_data=[dict(segment=None, metrics=metrics)])]
            return SimpleNamespace(isError=False, structuredContent={"data": data})

    result = {"accounts": []}
    session = Session()
    anyio.run(board._platform, "x", session, "2026-12-25", "2026-12-25", result, None, "personal")
    row, = result["accounts"]
    assert session.reads == 3
    for field in ("metrics", "campaigns", "ads"):
        item, = row[field]
        assert (item["currency"], item["spend"], item["impressions"], item["clicks"]) == ("CAD", 2.5, 20, 4)
    assert row["ads"][0]["campaign_id"] == row["campaigns"][0]["id"] == "c"
    assert row["ads"][0]["id"] == "p"


def test_linkedin_and_chatgpt_ads_join_their_campaigns():
    async def read(name, local, **args):
        if name == "linkedin_ads_list_inventory":
            return dict(data=[dict(id="urn:li:sponsoredCreative:42", campaign="urn:li:sponsoredCampaign:7")])
        if name == "linkedin_ads_get_performance":
            assert args["pivot"] == "CREATIVE"
            return dict(data=[dict(pivotValues=["urn:li:sponsoredCreative:42"], costInLocalCurrency="3",
                                   clicks=4, impressions=50)])
        if name == "openai_ads_list_inventory":
            if args["level"] == "ad_group":
                return dict(data=[dict(id="group", campaign_id="7")])
            return dict(data=[dict(id="42", ad_group_id="group")])
        assert args["level"] == "ad"
        return dict(account_id="a", data=[{"ad.id": "42", "spend": 3, "clicks": 4, "impressions": 50}])

    for platform in ("linkedin", "openai"):
        row = dict(id="a", metrics=[dict(currency="USD")], campaigns=[dict(id="7", name="Demo")], ads=[])
        anyio.run(board._campaign_ads, platform, read, "2026-12-25", "2026-12-26", row)
        ad, = row["ads"]
        assert (ad["id"], ad["campaign_id"], ad["clicks"]) == ("42", "7", 4)


def test_microsoft_campaigns_sum_days_and_explain_ad_coverage():
    async def read(name, local, **args):
        assert args["customer_id"] == 9 and args["account_id"] == 7
        return dict(Entities=[dict(Campaign=dict(Id=8, Name="Demo", Status="Active"),
                                   PerformanceData=dict(Spend="1.25", Impressions=10, Clicks=1))])

    row = dict(id="7", metrics=[dict(currency="USD")])
    days = {day: dict(AdvertiserAccount=dict(ParentCustomerId=9)) for day in ("2026-12-25", "2026-12-26")}
    anyio.run(board._campaigns, "microsoft", read, None, min(days), max(days), row, days)
    campaign, = row["campaigns"]
    assert (campaign["id"], campaign["clicks"], campaign["spend"]) == ("8", 2, 2.5)
    assert "campaign reporting only" in row["ad_warning"]
