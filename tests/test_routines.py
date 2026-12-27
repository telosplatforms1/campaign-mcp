import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from df_query_fixtures import panel
from df_release_fixtures import prose
from df_release_fixtures import verify, answer
from mcp.server.fastmcp import FastMCP

from campaign_mcp import catalog, distribution, publishing, subscription
from campaign_mcp import local_research as jobs
from campaign_mcp import routine_clicks as clicks
from campaign_mcp import routine_content as content
from campaign_mcp import routine_search as search
from campaign_mcp import routines as r
from campaign_mcp.storage import use_campaign_file

SITE = "acme.example"
OTHER = "second.example"
URL = "https://acme.example/blog/test"


@pytest.fixture(autouse=True)
def clock(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)
    monkeypatch.delenv("CAMPAIGN_MCP_REPORTING_ONLY", raising=False)
    now = [datetime(2026, 12, 21, 15, 59, tzinfo=timezone.utc)]
    monkeypatch.setattr(jobs, "_now", lambda: now[0])
    for site in (SITE, OTHER):
        distribution.distribution_setup(
            site, "Acme", ["software"], ["foo.example"], buyer_plan=panel("software")
        )
    return now


def test_native_tools():
    server = FastMCP("DF")
    catalog.register_tools(server)
    names = {t.name for t in asyncio.run(server.list_tools())}
    routines = {t.function.__name__ for t in catalog.ROUTINE_TOOLS}
    assert routines <= names
    hosted = FastMCP("Hosted")
    catalog.register_tools(hosted, hosted=True, state_enabled=True)
    assert not routines.intersection(t.name for t in asyncio.run(hosted.list_tools()))
    raw = asyncio.run(
        server.call_tool(
            "configure_distribution_automations",
            {"website": SITE, "schedules": [{"task": "content", "times": ["11:00"]}], "timezone": "UTC"},
        )
    )
    assert "preview" in str(raw)
    assert not r.distribution_automations(SITE)["scheduled"]
    with use_campaign_file(jobs._path()):
        with pytest.raises(ValueError):
            r.distribution_automations(SITE)


def test_schedule(clock, monkeypatch):
    plan = r.distribution_automations(SITE, "codex")["starter_plan"]
    tasks = [r.Schedule.model_validate(s) for s in plan]
    assert {s.task for s in tasks} == set(r.TASKS)
    r.configure_distribution_automations(SITE, tasks, "America/Toronto")
    subset = [s for s in tasks if s.task in ("content", "research", "sentiment")]
    r.configure_distribution_automations(SITE, subset, "America/Toronto", True)
    assert not r.poll()
    clock[0] += timedelta(minutes=1)
    assert not r.run_due_automations(OTHER)["runs"]

    def execute(site, task, opts, **kw):
        assert r._claim(site, task) is None
        if task == "research":
            raise RuntimeError("private")
        return {"state": "checked"}

    monkeypatch.setattr(r, "_execute", execute)
    assert len(r.poll()) == 3
    assert not r.poll()
    assert "private" not in str(r.automation_history(SITE))
    assert not r.automation_history(OTHER)["runs"]
    r.pause_distribution_automations(SITE, ["sentiment"])
    clock[0] += timedelta(hours=5)
    assert r.poll() == [{"task": "research", "status": "failed"}]


def test_atomic_opt_in():
    for task in ("ad_clicks", "journalist_inbox"):
        with pytest.raises(ValueError):
            r.configure_distribution_automations(
                SITE, [r.Schedule(task=t, times=["09:00"]) for t in ("articles", task)], "UTC", True
            )
        assert not r.distribution_automations(SITE)["scheduled"]


def test_drafts(clock, monkeypatch):
    monkeypatch.setattr(
        subscription, "structured", lambda *a: answer() if "findings" in a[2]["properties"] else {"title": "Choose software", "body": prose("original")}
    )
    monkeypatch.setattr(publishing, "credentials", lambda site: ("user", "secret"))
    draft = content.draft_seo_articles(SITE, "codex", 1)["drafts"][0]
    assert not content.article_queue(OTHER)["articles"]
    assert not content.publish_due_articles(SITE)["published"]
    args = (SITE, draft["id"], clock[0].isoformat(), 1)
    with pytest.raises(ValueError):
        content.schedule_article_publication(*args)
    with pytest.raises(ValueError, match="Hold"):
        content.schedule_article_publication(*args, True)
    verify(SITE, draft["id"], monkeypatch)
    content.schedule_article_publication(*args, True)
    content.cancel_article_publication(SITE, draft["id"])
    content.schedule_article_publication(*args, True)
    calls = []

    def post(*a):
        calls.append(1)
        raise TimeoutError

    monkeypatch.setattr(publishing, "_post", post)
    assert content.publish_due_articles(SITE)["status"] == "uncertain"
    content.publish_due_articles(SITE)
    assert calls == [1]


def test_requests(clock, monkeypatch):
    distribution.distribution_setup(SITE, haro="self_managed")
    monkeypatch.setattr(
        r.haro,
        "installed_feed",
        lambda: SimpleNamespace(
            status="connected",
            fetch=lambda: {
                "items": [
                    {"title": "software lead", "body": "private", "address": "private"},
                    {"title": "software old", "due": "2020-01-01T00:00:00Z"},
                ]
            },
        ),
    )
    assert r.journalist_requests(SITE)["matches"] == 1
    r.configure_distribution_automations(
        SITE, [r.Schedule(task="haro", times=["16:00"])], "UTC", True, allow_inbox=True
    )
    clock[0] += timedelta(minutes=1)
    r.poll()
    assert "software lead" not in str(r.automation_history(SITE))
    assert "private" not in str(r.automation_history(SITE))


def test_index_and_audit(monkeypatch):
    def read(self, url, sitemap=False):
        if sitemap:
            return url, f"<urlset><url><loc>{URL}</loc></url></urlset>", ""
        return url, f'<title>Article</title><link rel="canonical" href="{URL}"><main>Copy</main>', ""

    monkeypatch.setattr(search.crawl.Reader, "read", read)
    monkeypatch.setattr(
        search.sc,
        "search_console_inspect_url",
        lambda *a: dict(
            status="ok",
            indexed=False,
            pageFetchState="SUCCESSFUL",
            robotsTxtState="ALLOWED",
            indexingState="INDEXING_ALLOWED",
        ),
    )
    assert search.audit_published_articles(SITE)["pages"][0]["changed"] is None
    assert search.audit_published_articles(SITE)["pages"][0]["changed"] is False
    assert search.check_article_indexing(SITE)["pages"][0]["request"] == "eligible"
    token = search.article_index_request(SITE, URL, "reserve")["reservation"]
    search.check_article_indexing(SITE)
    with pytest.raises(ValueError):
        search.article_index_request(SITE, URL, "reserve")
    search.article_index_request(SITE, URL, "requested", token)
    assert search.check_article_indexing(SITE)["pages"][0]["request"] == "requested"


def test_hourly(monkeypatch):
    monkeypatch.setattr(search.sc, "_token", lambda s: ("access", None))
    monkeypatch.setattr(
        search.sc,
        "_request",
        lambda *a, **kw: {
            "rows": [
                dict(keys=[f"2026-12-21T{h}:00:00Z"], clicks=3, impressions=10, position=2) for h in (14, 15)
            ]
        },
    )
    assert search.search_console_last_day("sc-domain:" + SITE, URL)["clicks"] == 3


def test_posthog(clock, monkeypatch):
    monkeypatch.setenv("DF_POSTHOG_SITE", SITE)
    monkeypatch.setenv("DF_AD_ACCOUNTS", json.dumps([dict(platform="google", account_id="123")]))
    monkeypatch.setenv("DF_POSTHOG_PROJECT_KEY", "phc_example")

    async def reports(*a):
        return {
            "google": {
                "status": "reported",
                "rows": [
                    dict(
                        clicks.event(
                            "df_ad_daily_clicks", "google", SITE, campaign_label="abc", reported_clicks=5
                        ),
                        timestamp="2026-12-20T00:00:00Z",
                    )
                ],
            }
        }

    monkeypatch.setattr(clicks, "reports", reports)
    sends = []

    def send(url, **kwargs):
        sends.append(kwargs["json"]["batch"])
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"status": 1})

    monkeypatch.setattr(clicks.httpx, "post", send)
    assert clicks.sync_ad_clicks(SITE)["events"] == 2
    assert not sends
    clicks.sync_ad_clicks(SITE, send=True)
    assert len(sends) == 1 and "phc_" not in str(sends)
    r.configure_distribution_automations(
        SITE, [r.Schedule(task="ad_clicks", times=["16:00"])], "UTC", True, True
    )
    clock[0] += timedelta(minutes=2)
    monkeypatch.setenv("DF_POSTHOG_PROJECT_KEY", "phc_changed")
    assert r.poll()[0]["status"] == "held"
    assert len(sends) == 1


def test_mcp_stdio_profile(tmp_path, monkeypatch):
    import os
    import sys

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    monkeypatch.setenv("HOME", str(tmp_path))
    env = {k: os.environ[k] for k in ("HOME", "XDG_CONFIG_HOME", "PATH")}
    env["PYTHONPATH"] = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "../src")
    )
    params = StdioServerParameters(
        command=sys.executable,
        env=env,
        args=["-c", "from campaign_mcp.cli import main; main()", "serve"],
    )

    async def run():
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            names = {t.name for t in (await client.list_tools()).tools}
            assert {t.function.__name__ for t in catalog.ROUTINE_TOOLS} <= names
            for name, kwargs in [
                ("distribution_automations", {}),
                (
                    "configure_distribution_automations",
                    dict(schedules=[dict(task="research", times=["12:00"])], timezone="UTC", confirm=True),
                ),
                ("automation_digest", {}),
                ("pause_distribution_automations", dict(tasks=["research"])),
                ("content_briefs", {}),
                ("run_distribution_automation", dict(task="research")),
            ]:
                response = await client.call_tool(name, dict(website=SITE, **kwargs))
                assert not response.isError, response.content[0].text

    asyncio.run(asyncio.wait_for(run(), 30))


def test_rolling_ads(clock, monkeypatch):
    from campaign_mcp import routine_ads as ads

    monkeypatch.setattr(ads.telos_sign_in, "grant", lambda: None)
    monkeypatch.setattr(
        ads.connections,
        "ad_connections",
        lambda: {"connections": [dict(platform=key, status="connected") for key in ("google", "reddit", "x")]},
    )
    monkeypatch.setattr(ads.google, "connection_status", lambda: {"accounts": ["customers/123"]})

    def google(customer_id, query):
        if "time_zone" in query:
            return {"results": [{"customer": {"timeZone": "UTC", "currencyCode": "USD"}}]}
        return {
            "results": [
                dict(
                    segments=dict(date="2026-12-21", hour=h),
                    campaign=dict(id="123"),
                    metrics=dict(costMicros="1500000", impressions=30, clicks=4),
                )
                for h in (14, 15)
            ]
        }

    monkeypatch.setattr(ads.google, "search", google)
    monkeypatch.setattr(ads.reddit, "list_businesses", lambda: {"data": [dict(id="a")]})
    monkeypatch.setattr(
        ads.reddit, "list_ad_accounts", lambda business_id: {"data": [dict(id="b", currency="CAD")]}
    )
    monkeypatch.setattr(
        ads.reddit,
        "get_performance",
        lambda **kw: {
            "data": [
                dict(hour="2026-12-20T15:00:00Z", campaign_id="one", spend=1000000, impressions=10, clicks=2)
            ]
        },
    )
    result = ads.ad_performance_last_day(SITE)
    assert result["by_currency"]["USD"]["spend"] == 1.5
    assert result["by_currency"]["CAD"]["clicks"] == 2
    assert result["platforms"]["x"]["status"] == "hourly_unavailable"
    assert result["status"] == "partial"


def test_page_queue(clock, monkeypatch):
    monkeypatch.setattr(publishing, "credentials", lambda s: ("test", "test"))
    item = content.save_article_draft(
        SITE, publishing.Article(title="About software", body=prose("body")), kind="page"
    )
    verify(SITE, item["id"], monkeypatch)
    with pytest.raises(ValueError):
        content.schedule_article_publication(SITE, item["id"], clock[0].isoformat(), 1, True)
    content.schedule_article_publication(SITE, item["id"], clock[0].isoformat(), confirm=True)

    def post(url, **kwargs):
        assert url.endswith("/pages") and "categories" not in kwargs["json"]
        return SimpleNamespace(status_code=201, json=lambda: dict(link=URL, status="publish", type="page"))

    monkeypatch.setattr(publishing.httpx, "post", post)
    assert content.publish_due_articles(SITE)["published"] == [URL]
    assert not content.publish_due_articles(SITE)["published"]


def test_real_worker_dispatch(clock, monkeypatch):
    monkeypatch.setattr(r.sweep_checks.editorial_scan, "collect", lambda *a, **k: [])
    monkeypatch.setattr(r.automation, "competitor_reviews", lambda *args: None)
    for task in (
        "research",
        "sentiment",
        "competitors",
        "competitor_ads",
        "visibility",
        "backlinks",
        "articles",
        "content",
        "website",
        "track_ads",
    ):
        assert isinstance(r.run_distribution_automation(SITE, task), dict)


def test_sitemap_approval_and_uncertain(monkeypatch):
    urls = [URL]
    monkeypatch.setattr(search, "inventory", lambda *a: (urls, [], []))
    assert search.review_article_sitemap(SITE)["status"] == "baseline"
    urls.append(URL + "2")
    assert search.review_article_sitemap(SITE)["added"] == 1
    calls = []

    def submit(*a, **kw):
        calls.append(a)
        return {"status": "uncertain"}

    monkeypatch.setattr(search.sc, "search_console_submit_sitemap", submit)
    assert search.review_article_sitemap(SITE, submit=True)["status"] == "uncertain"
    search.review_article_sitemap(SITE, submit=True)
    assert len(calls) == 1
    with pytest.raises(ValueError):
        r.configure_distribution_automations(
            SITE, [r.Schedule(task="sitemap_updates", times=["16:00"])], "UTC", True
        )


def test_calendar_end(clock, monkeypatch):
    schedule = r.Schedule(task="research", times=["11:00"], starts_on="2026-12-21", ends_on="2026-12-21")
    r.configure_distribution_automations(SITE, [schedule], "America/Toronto", True)
    clock[0] += timedelta(days=1)
    monkeypatch.setattr(r, "_execute", lambda *a, **kw: pytest.fail("expired window"))
    assert r.poll()[0]["status"] == "expired"
    assert r.automation_digest(SITE)["tasks"][0]["next_run"] is None


def test_ad_export_google_reader(monkeypatch):
    account = clicks.Account(platform="google", account_id="123", labels={"44": "summer"})
    day = jobs._now().date()

    async def call(s, tool, **params):
        assert params["customer_id"] == "123"
        return {
            "results": [{"campaign": {"id": "44"}, "metrics": {"clicks": "3"}, "segments": {"date": str(day)}}]
        }

    monkeypatch.setattr(clicks, "call", call)
    rows = asyncio.run(clicks.collect(clicks.google, None, day, day, account, SITE))
    assert rows[0]["properties"]["campaign_label"] == "summer"
    assert rows[0]["properties"]["reported_clicks"] == 3


def test_connected_advertising(monkeypatch):
    from campaign_mcp import connections, summary, telos_sign_in

    monkeypatch.setattr(telos_sign_in, "grant", lambda: None)
    monkeypatch.setattr(distribution, "setup_approach", lambda site: "open_source")
    monkeypatch.setattr(
        connections,
        "ad_connections",
        lambda platforms: {
            "connections": [
                {"platform": "google", "status": "connected"},
                {"platform": "reddit", "status": "not_connected"},
            ]
        },
    )

    def report(days, platforms):
        assert days == 1 and platforms == ["google"]
        return dict(
            end_date="2026-12-20",
            by_currency={"CAD": {"spend": 20}},
            partial=False,
            platforms={"google": {"status": "ok"}},
        )

    monkeypatch.setattr(summary, "ads_summary", report)
    result = r.run_distribution_automation(SITE, "advertising")
    assert "CAD 20" in result["summary"]
    assert result["metrics"]["coverage"] == {"google": "ok"}


def test_sync_x_routes_only_selected_accounts_once(monkeypatch):
    from datetime import date
    import asyncio
    seen = []

    async def call(session, tool, **params):
        if tool == "ad_connections":
            return dict(connections=[dict(platform="x", connection_id=k, status="connected") for k in ("a", "b")])
        cid, name, args = params["ad_connection_id"], params["name"], params["arguments"]
        if name == "list_ads_accounts":
            return dict(data=[dict(id=i, timezone="UTC") for i in (["1", "3"] if cid == "a" else ["1", "2"])])
        if name == "list_campaigns":
            seen.append((cid, args["account_id"]))
            return dict(data=[dict(id=cid)])
        metrics = dict(clicks=[2]) if args["placement"] == "ALL_ON_TWITTER" else {}
        return dict(request=dict(params=args), data=[dict(id=cid, id_data=[dict(segment=None, metrics=metrics)])])

    monkeypatch.setattr(clicks, "call", call)
    day = date(2026, 12, 20)
    configs = [clicks.Account(platform="x", account_id=i) for i in ("1", "2")]

    async def run():
        return [row async for row in clicks.x_campaign_clicks(None, day, day, configs)]

    assert asyncio.run(run()) == [(str(day), "a", 2), (str(day), "b", 2)]
    assert seen == [("a", "1"), ("b", "2")]
