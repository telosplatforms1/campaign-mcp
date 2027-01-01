"""No real advertisers, client subscriptions or paid searches."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import httpx
import pytest

from df_query_fixtures import panel
from df_release_fixtures import prose
from campaign_mcp import autopilot as ap
from campaign_mcp import campaign_tracking as tracking, conversion_tracking
from campaign_mcp import google_search as google
from campaign_mcp import board_server, cli, distribution, landing_pages, subscription
from campaign_mcp import local_research as jobs
from campaign_mcp.storage import use_campaign_file

check_tracking = google._tracking
real_page_check = conversion_tracking.check_landing_page
real_tracking_probe = tracking._probe


def measured(req):
    events, receipts = [], []
    for kind in ("landing", "cta", "signup", "purchase"):
        event = dict(kind=kind, tags=req["tags"].copy(), event_id=kind)
        if kind == "purchase":
            event.update(currency=req["currency"], value="12.55")
        events.append(event)
        if kind in ("signup", "purchase"):
            receipts.append(dict(event, **{k: req[k] for k in ("platform", "account", "campaign_id")},
                                 action_id=req["purchase_action"], receipt_id=kind, click_id=req["challenge"], status="accepted"))
    return dict(challenge=req["challenge"], mode="provider_test", revision=req["revision"],
                destination=req["url"], before_consent=[], consent_granted=True, click_capture=True, events=events, receipts=receipts)


def provider_report(platforms):
    account = "1234567890" if platforms[0] == "google" else "123"
    return {"platforms": {platforms[0]: {"accounts": [dict(account_id=account, status="receiving",
            conversion_events=[dict(id="123", primary=True, category="PURCHASE", last_received_at=jobs._now().isoformat())])]}}}

SITE = "example.org"
SETTINGS = {
    "objective": "Acquire paying customers",
    "channels": ["google"],
    "currency": "CAD",
    "monthly": "500",
    "daily": "90",
    "campaign": "50",
    "target_roas": "3",
    "account": "1234567890",
    "country": "CA",
    "purchase_action": "123",
    "destination": "https://example.org/product",
    "test_confirmed": True,
}
DRAFT = {
    "platform": "google",
    "reason": "Buyer question",
    "audience": "Builders",
    "keyword": "test product",
    "headlines": ["Try a demo", "Test your setup", "See the product"],
    "descriptions": ["Get started today.", "Explore the features."],
    "page_title": "Try the product",
    "page_body": "See how it works.",
    "cta": "Try it",
    "expected": "Measure paid customers",
    "stop_rule": "Stop at cap",
    "amount": "50",
}


@pytest.fixture(autouse=True)
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)
    monkeypatch.delenv("CAMPAIGN_MCP_REPORTING_ONLY", raising=False)
    now = [datetime(2026, 12, 3, 13, tzinfo=UTC)]
    monkeypatch.setattr(jobs, "_now", lambda: now[0])
    monkeypatch.setattr(google, "_client", lambda: pytest.fail("No live accounts in tests"))
    monkeypatch.setattr(google, "_tracking", lambda card: pytest.fail("No live pages in tests"))
    monkeypatch.setattr(subscription, "structured", lambda *_: pytest.fail("No subscription in tests"))
    monkeypatch.setattr(tracking, "_probe", measured)
    monkeypatch.setattr(conversion_tracking, "check_landing_page", lambda url: None)
    monkeypatch.setattr(conversion_tracking, "check_conversion_tracking", provider_report)
    distribution.distribution_setup(SITE, "Example", ["Testing"], ["Other"], buyer_plan=panel("Testing"))
    return now


def status():
    return ap.autopilot_status(SITE)


def act(action, **kw):
    return ap.board_action(SITE, status()["version"], action, confirmation=action, **kw)


def configure(**kw):
    act("configure", settings=dict(SETTINGS, **kw))


def draft(**kw):
    return ap.save_autopilot_draft(SITE, status()["version"], ap.Proposal(**dict(DRAFT, **kw)))


def mock_launch(monkeypatch):
    calls = []
    monkeypatch.setattr(google, "validate", lambda c: {"validated": c["id"]})

    def launch(card, payload):
        assert float(status()["budget"]["committed"]) == sum(
            float(c["amount"]) for c in status()["campaigns"] if c["status"] in ap.HELD)
        assert any(c["id"] == card["id"] and c["status"] == "launching" for c in status()["campaigns"])
        calls.append(payload)
        return "customers/1234567890/campaigns/999"

    monkeypatch.setattr(google, "launch", launch)
    return calls


def test_off_and_mcp_isolation(tmp_path):
    assert not status()["enabled"] and not status()["next_run_at"]
    jobs.run_search(due_only=True, monitoring_only=True)
    assert status()["version"] == 0
    assert ap.start_autopilot("unconfigured.org")["next"].startswith("Run get_started")
    assert "autopilot" in [p.name for p in asyncio.run(cli.server.list_prompts())]
    tools = {t.name for t in asyncio.run(cli.server.list_tools())}
    assert {"start_autopilot", "save_autopilot_draft", "autopilot_brief", "autopilot_status", "prepare_campaign_ad"} <= tools
    assert "board_action" not in tools and "launch" not in tools
    with use_campaign_file(tmp_path / "hosted"), pytest.raises(ValueError):
        status()
    configure()
    assert ap.autopilot_status("other.org")["settings"] is None
    assert ap.autopilot_brief(SITE)["buyer_questions"]


@pytest.mark.parametrize(
    "invalid",
    [
        {"campaign": "-1"},
        {"daily": "0.001"},
        {"reserve_percent": 95},
        {"monthly": "NaN"},
        {"daily": "1000"},
        {"destination": "https://attacker.example/test"},
        {"review": False},
        {"mode": "autonomous", "review": False, "client": "codex", "test_confirmed": False},
        {"web": True},
        {"review": "false"},
        {"account": "abc"},
    ],
)
def test_limits(invalid):
    with pytest.raises(ValueError):
        configure(**invalid)
    assert not status()["enabled"]


def test_supervised_budget_and_stale_edits(monkeypatch):
    calls = mock_launch(monkeypatch)
    configure()
    with pytest.raises(ValueError):
        draft(amount="50.01")
    c = draft()
    assert "utm_source=google" in c["url"]
    version = status()["version"]
    with pytest.raises(ValueError):
        draft()
    act("changes", campaign_id=c["id"], note="Rewrite")
    with pytest.raises(ValueError):
        ap.board_action(SITE, version, "launch", campaign_id=c["id"], confirmation="launch")
    assert not calls
    c = draft()
    act("launch", campaign_id=c["id"])
    assert len(calls) == 1 and status()["budget"]["available"] == "40.00"
    with pytest.raises(ValueError):
        act("launch", campaign_id=c["id"])
    with pytest.raises(ValueError):
        configure(currency="USD")
    with pytest.raises(ValueError):
        draft(amount="40.01")
    monkeypatch.setattr(google, "change", lambda c, enable: None)
    act("pause", campaign_id=c["id"])
    assert status()["budget"]["available"] == "40.00"
    act("resume", campaign_id=c["id"])
    assert status()["campaigns"][0]["status"] == "active"
    act("disable")
    assert not status()["enabled"] and status()["campaigns"][0]["status"] == "active"


def test_worker_lease_model_inputs_and_stop(profile, monkeypatch):
    calls = mock_launch(monkeypatch)
    configure(client="claude", mode="supervised", review=True, optimize=True)

    def suggest(client, prompt, schema):
        assert client == "claude" and "1234567890" not in prompt
        assert "# Humanizer" in prompt and landing_pages.COPY_STYLE in prompt
        ap.run_due()
        return DRAFT

    monkeypatch.setattr(subscription, "structured", suggest)
    jobs.run_search(due_only=True, monitoring_only=True)
    assert not calls and status()["campaigns"][0]["status"] == "review"
    act("launch", campaign_id=status()["campaigns"][0]["id"])
    assert len(calls) == 1
    ap.run_due()
    assert len(calls) == 1
    profile[0] += timedelta(hours=1)
    monkeypatch.setattr(
        google,
        "read",
        lambda c: {"status": "active", "metrics": {"spend": "9.25", "roas": None, "tracking": "unverified"}},
    )
    pauses = []
    monkeypatch.setattr(google, "change", lambda c, enable: pauses.append(enable))
    ap.run_due()
    assert not pauses and status()["budget"]["reported_spend"] == "9.25"
    assert status()["campaigns"][0]["status"] == "active"
    assert any(e.get("actual") for e in status()["history"])


def test_uncertain_no_retry(monkeypatch, profile):
    calls = mock_launch(monkeypatch)
    configure()
    c = draft()

    def timeout(*args):
        calls.append(1)
        raise TimeoutError

    monkeypatch.setattr(google, "launch", timeout)
    assert act("launch", campaign_id=c["id"])["status"] == "uncertain"
    with pytest.raises(ValueError):
        act("launch", campaign_id=c["id"])
    monkeypatch.setattr(google, "read", timeout)
    profile[0] += timedelta(hours=1)
    ap.run_due()
    assert len(calls) == 2 and status()["budget"]["committed"] == "50"


@pytest.mark.anyio
async def test_private_board_origin_and_opt_in(anyio_backend):
    origin = "http://127.0.0.1:8080"
    path = "/api/workspace/autopilot"
    transport = httpx.ASGITransport(board_server.create_app("private"))
    async with httpx.AsyncClient(transport=transport, base_url=origin) as client:
        assert (await client.get(path)).status_code == 403
        await client.get("/autopilot?key=private")
        data = {
            "site": SITE,
            "version": 0,
            "action": "configure",
            "settings": SETTINGS,
            "confirmation": "configure",
        }
        assert (
            await client.post(path, json=data, headers={"origin": "https://example.com"})
        ).status_code == 403
        assert (await client.post(path, json=data, headers={"origin": origin})).status_code == 200
        assert (await client.get(path, params={"site": SITE})).json()["enabled"]
        assert (await client.post(path, json=data, headers={"origin": origin})).status_code == 400
        c = draft()
        page = await client.get(path + "-page", params={"site": SITE, "campaign": c["id"]})
        assert page.status_code == 200 and "html" not in page.json()
        assert page.json()["copy"]["page_title"] == DRAFT["page_title"]


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_total_budget_and_exact_keyword():
    configure()
    c = draft()
    card = dict(c, start="2026-12-03", end="2026-12-09", account=SETTINGS["account"])
    ops = google._operations(card, "geoTargetConstants/2124")
    budget = ops[0]["campaignBudgetOperation"]["create"]
    assert budget["period"] == "CUSTOM_PERIOD" and budget["totalAmountMicros"] == "50000000"
    assert not budget["explicitlyShared"]
    assert ops[1]["campaignOperation"]["create"]["endDateTime"] == "2026-12-09 23:59:59"
    assert ops[4]["adGroupCriterionOperation"]["create"]["keyword"]["matchType"] == "EXACT"
    assert ops[5]["adGroupAdOperation"]["create"]["ad"]["finalUrls"] == [card["url"]]


def preview(**changes):
    return landing_pages.SitePreview(**dict({
        "source": "src/config/campaigns.ts",
        "public_url": SETTINGS["destination"],
        "preview_url": "http://127.0.0.1:4321/product",
        "shared_layout": True, "desktop_checked": True, "mobile_checked": True,
        "cta_and_attribution_checked": True,
    }, **changes))


def test_new_page_requires_shared_site_preview_even_after_rebinding():
    configure(destination="", test_confirmed=False)
    cid = draft()["id"]
    page = ap.autopilot_landing_page(SITE, cid)
    assert page["status"] == "build_required" and "html" not in page
    assert page["workflow"] == landing_pages.LANDING_PAGE_GUIDANCE
    assert "header and footer" in page["workflow"]
    with pytest.raises(ValueError, match="marketing site"):
        act("approve_copy", campaign_id=cid)
    configure()
    with pytest.raises(ValueError, match="marketing site"):
        act("launch", campaign_id=cid)
    with pytest.raises(ValueError, match="Refresh"):
        ap.save_autopilot_preview(SITE, cid, page["version"], preview())
    info = ap.save_autopilot_preview(SITE, cid, status()["version"], preview())
    assert "utm_content=" in info["preview_url"]
    detail = ap.campaign_detail(cid)
    assert detail["page_status"] == "preview_ready"
    assert detail["campaign"]["url"].startswith(SETTINGS["destination"] + "?")
    act("approve_copy", campaign_id=cid)
    configure(destination="https://example.org/other")
    assert ap.campaign_detail(cid)["page_status"] == "build_required"
    with pytest.raises(ValueError, match="match"):
        ap.save_autopilot_preview(SITE, cid, status()["version"], preview())
    with pytest.raises(ValueError):
        ap.autopilot_landing_page("other.org", cid)


@pytest.mark.parametrize("changes", [
    {"preview_url": "http://127.0.0.1:8080/wrong"},
    {"preview_url": "https://example.org.evil.test/product"},
    {"preview_url": "https://example.org/product"},
    {"preview_url": "https://staging.example.org/product?token=private"},
    {"public_url": "https://other.org/product"}, {"public_url": "http://example.org/product"},
    {"source": "../other.html"}, {"mobile_checked": False}, {"shared_layout": False},
    {"desktop_checked": False}, {"cta_and_attribution_checked": False},
])
def test_invalid_preview_stays_blocked(changes):
    configure(destination="")
    cid = draft()["id"]
    with pytest.raises(ValueError):
        ap.save_autopilot_preview(SITE, cid, status()["version"], preview(**changes))
    assert ap.campaign_detail(cid)["page_status"] == "build_required"


def test_private_preview_does_not_publish_enable_or_grant_launch_authority():
    configure(destination="")
    cid = draft()["id"]
    act("disable")
    ap.save_autopilot_preview(SITE, cid, status()["version"], preview(preview_url="https://stage.example.org/product"))
    assert not status()["enabled"]
    assert "url" not in status()["campaigns"][0]
    assert status()["campaigns"][0]["status"] == "review"
    act("approve_copy", campaign_id=cid)
    assert status()["budget"]["committed"] == "0"
    configure()
    assert ap.campaign_detail(cid)["page_status"] == "preview_ready"
    act("edit_landing", campaign_id=cid, landing=dict(page_title="New", page_body="Details", cta="Start"))
    assert "site_preview" not in ap.campaign_detail(cid)["campaign"]
    with pytest.raises(ValueError, match="marketing site"):
        act("approve_copy", campaign_id=cid)


def test_worker_supervised_and_approval_expiration(monkeypatch):
    calls = mock_launch(monkeypatch)
    configure(client="codex")
    monkeypatch.setattr(subscription, "structured", lambda *_: DRAFT)
    ap.run_due()
    c = status()["campaigns"][0]
    assert c["status"] == "review" and not calls
    result = act("validate", campaign_id=c["id"])
    assert "Nothing launched" in result["message"] and not calls
    assert status()["budget"]["committed"] == "0"
    distribution.distribution_setup(SITE, "Changed", ["Other topic"], [])
    with pytest.raises(ValueError):
        act("launch", campaign_id=c["id"])
    assert not calls


def test_worker_invalidated_during_validation(monkeypatch):
    calls = mock_launch(monkeypatch)
    configure(client="claude")
    monkeypatch.setattr(subscription, "structured", lambda *_: DRAFT)
    monkeypatch.setattr(google, "validate", lambda c: act("disable"))
    ap.run_due()
    with pytest.raises(ValueError):
        act("launch", campaign_id=status()["campaigns"][0]["id"])
    assert not calls and not status()["enabled"] and status()["next_run_at"] is None


def test_cap_month_and_disable(profile, monkeypatch):
    calls = mock_launch(monkeypatch)
    configure()
    c = draft()
    profile[0] = profile[0].replace(day=29)
    with pytest.raises(ValueError, match="seven-day"):
        act("launch", campaign_id=c["id"])
    assert not calls
    profile[0] += timedelta(days=5)
    act("launch", campaign_id=c["id"])
    act("disable")
    monkeypatch.setattr(google, "change", lambda *_: None)
    act("pause", campaign_id=c["id"])
    assert status()["next_run_at"] is None
    with pytest.raises(ValueError):
        act("resume", campaign_id=c["id"])


def test_missing_revenue_and_unsupported_channels(monkeypatch):
    configure(client="codex", channels=["linkedin"])
    c = draft(platform="linkedin")
    with pytest.raises(ValueError):
        act("launch", campaign_id=c["id"])
    monkeypatch.setattr(subscription, "structured", lambda *_: {"action": "pause", "reason": "Few clicks"})
    metrics = {"tracking": "verified", "spend": "9", "roas": None}
    assert ap._recommend(ap.Settings(**dict(SETTINGS, client="codex")), metrics, c)[0] == "hold"
    assert (
        ap._recommend(ap.Settings(**dict(SETTINGS, client="codex")), dict(metrics, roas="1"), c)[0] == "pause"
    )


@pytest.mark.parametrize("auto", [False, True])
def test_validated_repeat_is_bounded(profile, monkeypatch, auto):
    calls = mock_launch(monkeypatch)
    if auto:
        autonomous(reallocate=True)
    else:
        configure(client="claude", reallocate=True)
    c = draft()
    act("launch", campaign_id=c["id"])
    profile[0] += timedelta(days=12)
    monkeypatch.setattr(
        google,
        "read",
        lambda c: {"status": "ended", "metrics": {"spend": "45", "roas": "4", "tracking": "inactive"}},
    )
    leader = {
        "scope": {"platform": "google", "account": "1234567890", "currency": "CAD", "audience": "Builders"},
        "review_after_days": 3,
    }

    def supported(site):
        return {
            "action": "scale_limited",
            "leader": leader,
            "comparisons": [
                {
                    "scope": leader["scope"],
                    "findings": [
                        {"trait": "verified", "status": "supported", "validation_campaigns": ["999"]}
                    ],
                }
            ],
            "decision_id": "test",
            "ad_next_step": {},
        }

    leader["trait"] = "verified"
    monkeypatch.setattr(ap.discovery, "discovery_report", supported)
    ap.run_due()
    assert next(row for row in ap.campaign_rows() if row["board_id"] == c["id"])["ran"] == 1
    repeat = status()["campaigns"][0]
    assert repeat["repeat_of"] == c["id"] and repeat["status"] == ("active" if auto else "review"), status()["history"]
    assert len(calls) == (2 if auto else 1)
    assert repeat["bucket"] == "proven" and float(repeat["amount"]) <= 50


def test_account_readback_and_mutation_boundary(monkeypatch):
    from contextlib import nullcontext

    configure()
    c = draft()
    monkeypatch.setattr(google, "_client", lambda: nullcontext(object()))
    monkeypatch.setattr(google, "_tracking", lambda c: None)
    writes = []
    resource = "customers/1234567890/campaigns/999"

    def query(client, account, sql):
        assert account == SETTINGS["account"]
        if "FROM customer" in sql:
            return [{"customer": {"id": account, "currencyCode": "CAD", "timeZone": "America/Toronto"}}]
        if "FROM geo_target_constant" in sql:
            return [{"geoTargetConstant": {"countryCode": "CA", "resourceName": "geoTargetConstants/2124"}}]
        if "metrics.cost_micros" in sql:
            return [{"metrics": {"costMicros": "12500000", "clicks": "100"}}]
        if "segments.conversion_action" in sql:
            return [
                {
                    "segments": {"conversionAction": "customers/1234567890/conversionActions/123"},
                    "metrics": {"conversions": "1", "conversionsValue": 50},
                }
            ]
        if not writes or writes[-1]:
            return []
        return [
            {
                "campaign": {
                    "resourceName": resource,
                    "status": "ENABLED",
                    "startDateTime": "2026-12-03 00:00:00",
                    "endDateTime": "2026-12-09 23:59:59",
                },
                "campaignBudget": {"totalAmountMicros": "50000000"},
            }
        ]

    def mutate(client, path, payload):
        assert not payload["partialFailure"]
        ad = payload["mutateOperations"][-1]["adGroupAdOperation"]["create"]["ad"]
        board = ap.campaign_detail(c["id"])["board"]
        assert ad["finalUrls"] == [board["destination_url"]]
        assert board["items"][0]["text"] == {
            key: [asset["text"] for asset in assets] for key, assets in ad["responsiveSearchAd"].items()
        }
        writes.append(payload.get("validateOnly", False))
        return {"mutateOperationResponses": [{}, {"campaignResult": {"resourceName": resource}}]}

    monkeypatch.setattr(google.google, "_query", query)
    monkeypatch.setattr(google.google, "_request", mutate)
    act("validate", campaign_id=c["id"])
    assert writes == [True]
    assert act("launch", campaign_id=c["id"])["status"] == "active"
    assert writes == [True, True, False]
    assert google.read(status()["campaigns"][0])["metrics"]["roas"] == "4"


def test_tracking_requires_recent_confirmed_purchase_and_live_page(monkeypatch):
    class Reader:
        body = "<a href='/signup'>Start</a>"

        def __init__(self, host):
            assert host == SITE

        def read(self, url):
            return self.body, "HTTP 200"

    event = {"id": "123", "primary": True, "category": "PURCHASE", "last_received_at": "2026-12-02T12:00:00Z"}
    monkeypatch.setattr(conversion_tracking, "check_landing_page", real_page_check)
    monkeypatch.setattr(conversion_tracking.editorial_scan, "Reader", Reader)
    monkeypatch.setattr(google.conversion_tracking, "_google", lambda *_: {"conversion_events": [event]})
    card = dict(SETTINGS, url=SETTINGS["destination"])
    check_tracking(card)
    for field, invalid in (
        ("id", "999"),
        ("primary", False),
        ("category", "PAGE_VIEW"),
        ("last_received_at", "2026-11-01"),
    ):
        original = event[field]
        event[field] = invalid
        with pytest.raises(ValueError):
            check_tracking(card)
        event[field] = original
    Reader.body = "<h1>Missing page</h1>"
    with pytest.raises(ValueError):
        check_tracking(card)


def test_tool_round_trip_and_no_model_spending_authority():
    configure()

    async def call(name, **arguments):
        result = await cli.server.call_tool(name, arguments)
        return json.loads(result[0].text)

    brief = asyncio.run(call("autopilot_brief", website=SITE))
    saved = asyncio.run(call("save_autopilot_draft", website=SITE, version=brief["version"], proposal=DRAFT))
    assert saved["status"] == "review"
    assert (
        asyncio.run(call("autopilot_landing_page", website=SITE, campaign_id=saved["id"]))["status"]
        == "existing_destination"
    )
    assert status()["budget"]["committed"] == "0"


@pytest.mark.anyio
async def test_campaign_list_detail_and_copy_review(anyio_backend, monkeypatch):
    from campaign_mcp import boards

    origin = "http://127.0.0.1:8080"
    monkeypatch.setattr(board_server, "open_creative_board", lambda: {"url": origin + "/?key=private"})
    assert ap.start_autopilot(SITE)["url"] == origin + "/?key=private#automation=" + SITE
    configure()
    first = draft()
    act("reject", campaign_id=first["id"])
    second = draft(keyword="another product")
    path = "/api/campaigns/" + second["id"]
    transport = httpx.ASGITransport(board_server.create_app("private"))
    async with httpx.AsyncClient(transport=transport, base_url=origin, headers={"origin": origin}) as client:
        assert (await client.get(path)).status_code == 403
        await client.get("/?key=private")
        assert (await client.get("/autopilot")).headers["location"] == "/campaigns"
        rows = (await client.get("/api/campaigns")).json()["campaigns"]
        assert {c["board_id"]: c["status"] for c in rows} == {first["id"]: "reject", second["id"]: "review"}
        assert "account" not in json.dumps(rows)
        assert (await client.get("/campaigns/" + second["id"])).status_code == 200
        assert (await client.patch(path, json={"name": "My draft"})).status_code == 200
        detail = (await client.get(path)).json()
        assert detail["board"]["name"] == "My draft"
        assert detail["campaign"]["page_title"] == DRAFT["page_title"]
        assert {e["campaign"] for e in detail["history"]} == {second["id"]}
        review = dict(site=SITE, action="approve_copy", campaign_id=second["id"], version=detail["version"])
        assert (await client.post("/api/workspace/autopilot", json=review)).status_code == 200
        assert (await client.post("/api/workspace/autopilot", json=review)).status_code == 400
        assert (await client.get(path)).json()["campaign"]["status"] == "approved"
        assert (await boards.wait_for_board_review(second["id"]))["finished"]
        assert status()["budget"]["committed"] == "0"
        assert [r["status"] for r in boards.list_campaigns()] == ["approved", "reject"]
        configure(monthly="550")
        assert (await client.get(path)).json()["campaign"]["status"] == "review"


@pytest.mark.anyio
async def test_edit_landing_copy_only(anyio_backend):
    from campaign_mcp import boards

    configure()
    instructions = ap.autopilot_brief(SITE)["copy_instructions"]
    assert "humanizer/SKILL.md" in instructions and "concise" in instructions
    card = draft()
    cid = card["id"]
    act("approve_copy", campaign_id=cid)
    origin = "http://127.0.0.1:8080"
    transport = httpx.ASGITransport(board_server.create_app("private"))
    path = "/api/workspace/autopilot"
    landing = dict(page_title="Compare plans", page_body="Choose your plan & start today.", cta="Get started")
    async with httpx.AsyncClient(transport=transport, base_url=origin, headers={"origin": origin}) as client:
        await client.get("/?key=private")
        edit = dict(site=SITE, campaign_id=cid, version=status()["version"], action="edit_landing")
        for invalid in ({"cta": " "}, {"page_body": "x" * 501}, {"cta": "x" * 61},
                        {"amount": "900"}, {"status": "active"}, {"url": "https://example.org"}):
            assert (await client.post(path, json=dict(edit, landing=landing | invalid))).status_code == 400
        assert (await client.post(path, json=dict(edit, landing=landing))).status_code == 200
        assert (await client.post(path, json=dict(edit, landing=landing))).status_code == 400
        detail = (await client.get("/api/campaigns/" + cid)).json()
        assert detail["campaign"]["status"] == "review"
        assert detail["history"][0]["action"] == "edit_landing"
        for key, value in landing.items():
            assert detail["campaign"][key] == value
        for key in ("url", "amount", "headlines", "descriptions", "keyword"):
            assert detail["campaign"][key] == card[key]
        assert ap.autopilot_landing_page(SITE, cid)["copy"] == landing
        assert detail["page_status"] == "build_required"
        assert boards.list_campaigns()[0]["status"] == "review"
        assert status()["budget"]["committed"] == "0"
        act("reject", campaign_id=cid)
        with pytest.raises(ValueError, match="pending"):
            act("edit_landing", campaign_id=cid, landing=landing)


def test_review_creative_reuses_board_images_and_requires_new_approval(tmp_path):
    from tests_support import PNG
    from campaign_mcp import boards

    configure(channels=["linkedin"])
    proposal = ap.Proposal(**dict(DRAFT, platform="linkedin"))
    path = tmp_path / "creative.png"
    path.write_bytes(PNG)
    media_id = boards.import_media(path)["media_id"]
    with pytest.raises(ValueError, match="Upload this image"):
        ap.save_autopilot_draft(SITE, status()["version"], proposal, image_id="0" * 64)
    card = ap.save_autopilot_draft(SITE, status()["version"], proposal, image_id=media_id)
    cid = card["id"]
    assert boards.list_campaigns()[0]["media"] == [{"id": media_id, "type": "image"}]
    assert boards.get_creative_board(cid)["campaign"]["image_id"] == media_id
    act("approve_copy", campaign_id=cid)
    with pytest.raises(ValueError, match="uploaded image"):
        act("edit_image", campaign_id=cid, image_id="https://example.org/image")
    assert boards.list_campaigns()[0]["status"] == "approved"
    act("edit_image", campaign_id=cid, image_id=None)
    assert boards.list_campaigns()[0]["status"] == "review"
    assert boards.list_campaigns()[0]["media"] == []
    act("edit_image", campaign_id=cid, image_id=media_id)
    assert status()["budget"]["committed"] == "0"
    act("reject", campaign_id=cid)
    with pytest.raises(ValueError, match="pending"):
        act("edit_image", campaign_id=cid, image_id=None)


def test_search_preview_ignores_legacy_images_and_rejects_media():
    from campaign_mcp import boards

    configure()
    with pytest.raises(ValueError, match="media type"):
        ap.save_autopilot_draft(SITE, status()["version"], ap.Proposal(**DRAFT), image_id="1" * 64)
    card = draft()
    with ap._store() as db:
        state = ap._load(db, SITE)
        state["campaigns"][0]["image_id"] = "1" * 64
        ap._save(db, state)
    assert boards.list_campaigns()[0]["media"] == []
    detail = boards.get_creative_board(card["id"])
    assert detail["media"] == {}
    assert "image_id" not in detail["campaign"]
    item = detail["board"]["items"][0]
    assert item["placement"] == "google_search" and item["media_ids"] == []
    assert item["text"] == {k: DRAFT[k] for k in ("headlines", "descriptions")}
    with pytest.raises(ValueError, match="media type"):
        act("edit_image", campaign_id=card["id"], image_id=None)


@pytest.mark.parametrize("platform,placements,fields", [
    ("meta", ["facebook_post", "instagram_post"], ["primary_text", "headline"]),
    ("linkedin", ["linkedin_post"], ["primary_text", "headline"]),
    ("x", ["x_post"], ["primary_text", "headline"]),
    ("reddit", ["reddit_post"], ["headline"]),
    ("openai", ["chatgpt_card"], ["headline", "description"]),
    ("tiktok", ["tiktok_video"], ["primary_text"]),
])
def test_campaign_uses_placement_fields(platform, placements, fields):
    configure(channels=[platform])
    card = draft(platform=platform)
    detail = ap.campaign_detail(card["id"])
    assert [item["placement"] for item in detail["board"]["items"]] == placements
    for item in detail["board"]["items"]:
        assert item["media_ids"] == []
        assert item["text"] == {field: DRAFT["headlines" if field == "headline" else "descriptions"][0]
                                for field in fields}


def test_video_preview_uses_video_only(tmp_path):
    from tests_support import MP4
    from campaign_mcp import boards

    configure(channels=["tiktok"])
    path = tmp_path / "ad.mp4"
    path.write_bytes(MP4)
    media_id = boards.import_media(path)["media_id"]
    proposal = ap.Proposal(**dict(DRAFT, platform="tiktok"))
    with pytest.raises(ValueError, match="media type"):
        ap.save_autopilot_draft(SITE, status()["version"], proposal, image_id=media_id)
    card = ap.save_autopilot_draft(SITE, status()["version"], proposal, video_id=media_id)
    detail = ap.campaign_detail(card["id"])
    assert detail["media"] == {media_id: {"type": "video"}}
    assert detail["board"]["items"][0]["media_ids"] == [media_id]
    act("edit_video", campaign_id=card["id"], video_id=None)
    assert not ap.campaign_detail(card["id"])["media"]


@pytest.mark.parametrize("platform", ["linkedin", "openai"])
def test_create_from_shared_ad_draft(monkeypatch, tmp_path, platform):
    from tests_support import PNG
    from campaign_mcp import boards, drafts, linkedin_ads, openai_ads

    configure(channels=[platform])
    card = draft(platform=platform)
    cid = card["id"]
    inputs = {"account_id": "123", "group_id": "456"}
    with pytest.raises(ValueError, match="image"):
        act("prepare", campaign_id=cid, inputs=inputs)
    path = tmp_path / "image.png"
    path.write_bytes(PNG)
    image = boards.import_media(path)["media_id"]
    act("edit_image", campaign_id=cid, image_id=image)
    if platform == "linkedin":
        with pytest.raises(ValueError, match="existing group"):
            act("prepare", campaign_id=cid, inputs={"account_id": "123"})
    ref = act("prepare", campaign_id=cid, inputs=inputs)
    saved = drafts.get_preview(ref["draft_id"])
    assert not saved["approved_platforms"]
    ad = saved["preview"]["platforms"][platform]
    assert json.loads(ap.campaign_detail(cid)["workflow"]["proposal"]) == ad
    assert ad["image_ids"] == [image] and ad["destination_url"] == card["url"]
    assert ad["placement"]["budget"] == "CAD 7.14/day" and ad["delivery_state"] == "paused"
    assert ad["headline"] == card["headlines"][0] and ad["description"] == card["descriptions"][0]
    calls = []

    def create(draft_id, revision, **options):
        assert status()["campaigns"][0]["status"] == "submitting"
        assert drafts.variant_at(drafts.get_preview(draft_id), revision, platform, approved=True) == ad
        assert options == ({"submit_for_review": True} if platform == "linkedin" else {})
        calls.append(revision)
        return {"campaign_id": "test"}

    monkeypatch.setattr(linkedin_ads if platform == "linkedin" else openai_ads, "create_paused_ad", create)
    act("approve_copy", campaign_id=cid)
    assert not calls and not drafts.get_preview(ref["draft_id"])["approved_platforms"]
    with pytest.raises(ValueError, match="exact"):
        act("submit", campaign_id=cid, revision="old")
    assert act("submit", campaign_id=cid, revision=ref["revision"])["status"] == "created_paused"
    assert status()["campaigns"][0]["provider_ids"] == {"campaign_id": "test"}
    with pytest.raises(ValueError, match="pending"):
        act("submit", campaign_id=cid, revision=ref["revision"])
    assert calls == [ref["revision"]] and status()["budget"]["committed"] == "0"


def test_reddit_uses_the_original_verified_copy(monkeypatch):
    from contextlib import nullcontext
    from campaign_mcp import reddit

    configure(channels=["reddit"])
    cid = draft(platform="reddit")["id"]
    monkeypatch.setattr(reddit.oauth, "load_grant", lambda provider, *_: object() if provider == "reddit" else None)
    monkeypatch.setattr(reddit, "_ads_client", lambda _: nullcontext(None))
    monkeypatch.setattr(reddit, "_copy_preview", lambda _, account, source, name: {
        "ad_account_id": account, "source_ad_id": source, "revision": "original",
        "create": {"name": name, "post_id": "old-post", "configured_status": "PAUSED", "click_url": status()["campaigns"][0]["url"]}})
    calls = []
    monkeypatch.setattr(reddit, "create_paused_copy", lambda *args: calls.append(args) or {"id": "paused"})
    inputs = {"account_id": "123", "source_ad_id": "456"}
    ref = act("prepare", campaign_id=cid, inputs=inputs)
    assert "old-post" in ap.campaign_detail(cid)["workflow"]["proposal"]
    assert act("submit", campaign_id=cid, revision=ref["revision"])["status"] == "created_paused"
    assert calls == [("123", "456", DRAFT["headlines"][0], "original")]


@pytest.mark.parametrize("platform", ["meta", "tiktok", "x"])
def test_shared_provider_action_is_exact_and_one_use(monkeypatch, platform):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from test_ads_mcp import FakeSession
    from campaign_mcp import ads_mcp, drafts

    session = FakeSession()

    @asynccontextmanager
    async def connect(_):
        yield session

    provider = ads_mcp.PLATFORMS[platform]
    monkeypatch.setattr(provider, "_grant", lambda: SimpleNamespace(allow_write=True))
    monkeypatch.setattr(provider, "_session", connect)
    configure(channels=[platform])
    cid = draft(platform=platform)["id"]
    args = {"status": "PAUSED", "account": 10000000000000001, "destination_url": status()["campaigns"][0]["url"]}
    with pytest.raises(ValueError, match="read-only"):
        provider.prepare_action("list_campaigns", {})
    saved = provider.prepare_action("create_campaign", args)
    inputs = {"draft_id": saved["draft_id"], "revision": saved["revision"]}
    assert drafts.list_ad_drafts()["drafts"][0]["pending_action"] == "create_campaign"
    ref = act("prepare", campaign_id=cid, inputs=inputs)
    assert ref["draft_id"] == saved["draft_id"] and len(drafts.list_ad_drafts()["drafts"]) == 1
    assert json.loads(ap.campaign_detail(cid)["workflow"]["proposal"]) == {"tool": "create_campaign", "arguments": args}
    ap.run_due()
    act("approve_copy", campaign_id=cid)
    with pytest.raises(ValueError, match="exact"):
        act("submit", campaign_id=cid, revision=ref["revision"])
    with pytest.raises(ValueError, match="Confirm"):
        ap.board_action(SITE, status()["version"], "submit_action", campaign_id=cid, revision=ref["revision"])
    assert not session.calls
    assert act("submit_action", campaign_id=cid, revision=ref["revision"])["status"] == "submitted"
    assert session.calls == [("create_campaign", args)]
    assert "pending_action" not in drafts.list_ad_drafts()["drafts"][0]
    with pytest.raises(ValueError, match="fresh"):
        drafts.approve_ad(**inputs, platforms=[platform], require_pending=True)
    assert not drafts.get_preview(ref["draft_id"])["approved_platforms"]
    with pytest.raises(ValueError, match="pending"):
        act("submit_action", campaign_id=cid, revision=ref["revision"])


def test_prepared_action_loses_authority_on_edit_and_failure(monkeypatch):
    from campaign_mcp import ads_mcp, drafts

    provider = ads_mcp.PLATFORMS["meta"]
    configure(channels=["meta"])
    cid = draft(platform="meta")["id"]

    def stage():
        saved = drafts.save_proposal("meta", {"tool": "test", "arguments": {"account_id": "a", "url": status()["campaigns"][0]["url"]}})
        return ap.prepare_campaign_ad(SITE, cid, status()["version"], draft_id=saved["draft_id"],
                                      revision=saved["revision"])

    old = stage()
    act("edit_landing", campaign_id=cid, landing=dict(page_title="New", page_body="Details", cta="Start"))
    assert "delivery" not in ap.campaign_detail(cid)["campaign"]
    with pytest.raises(ValueError, match="marketing site"):
        stage()
    ap.save_autopilot_preview(SITE, cid, status()["version"], preview())
    with pytest.raises(ValueError, match="exact"):
        act("submit_action", campaign_id=cid, revision=old["revision"])
    ref = stage()
    with drafts._database() as db:
        db.execute("UPDATE drafts SET revision='different' WHERE id=?", (ref["draft_id"],))
    assert ap.campaign_detail(cid)["workflow"]["stale"]
    with pytest.raises(ValueError, match="changed"):
        act("submit_action", campaign_id=cid, revision=ref["revision"])
    ref = stage()
    monkeypatch.setenv("CAMPAIGN_MCP_REPORTING_ONLY", "1")
    with pytest.raises(ValueError, match="reporting-only"):
        act("submit_action", campaign_id=cid, revision=ref["revision"])
    monkeypatch.delenv("CAMPAIGN_MCP_REPORTING_ONLY")

    def uncertain(draft_id, revision):
        drafts.use_approval(draft_id, revision, "meta")
        raise TimeoutError()

    monkeypatch.setattr(provider, "run_approved_action", uncertain)
    assert act("submit_action", campaign_id=cid, revision=ref["revision"])["status"] == "check_submission"
    with pytest.raises(ValueError, match="pending"):
        act("submit_action", campaign_id=cid, revision=ref["revision"])
    assert not drafts.get_preview(ref["draft_id"])["approved_platforms"]
    act("checked", campaign_id=cid)
    assert status()["campaigns"][0]["status"] == "checked"
    with pytest.raises(ValueError, match="pending"):
        act("submit_action", campaign_id=cid, revision=ref["revision"])


def test_search_reservation_uses_shared_drafts_even_in_one_database(monkeypatch, tmp_path):
    from campaign_mcp import ad_creation, drafts

    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "all.sqlite3"))
    distribution.distribution_setup(SITE, "Example", ["Testing"], ["Other"])
    calls = mock_launch(monkeypatch)
    configure()
    cid = draft()["id"]
    act("validate", campaign_id=cid)
    assert not drafts.list_ad_drafts()["drafts"]
    assert act("launch", campaign_id=cid)["status"] == "active"
    ref = status()["campaigns"][0]["delivery"]
    saved = drafts.get_preview(ref["draft_id"])
    assert not saved["approved_platforms"]
    assert calls == [saved["preview"]["platforms"]["google"]["operations"]]
    drafts.approve_ad(**ref, platforms=["google"])
    with pytest.raises(ValueError, match="launch controls"):
        ad_creation.create_approved_ad(**ref, provider="google")


def test_advisory_and_cross_platform_drafts_cannot_submit():
    from campaign_mcp import drafts
    from campaign_mcp.shared_auth import PROVIDERS

    configure(channels=["x"], mode="advisory")
    assert set(status()["channels"]) == set(PROVIDERS)
    cid = draft(platform="x")["id"]
    action = {"tool": "create_campaign", "arguments": {"status": "PAUSED"}}
    other = ap.workflows.reference(drafts.save_proposal("meta", action))
    with pytest.raises(ValueError, match="platform"):
        act("prepare", campaign_id=cid, inputs=other)
    ref = ap.workflows.reference(drafts.save_proposal("x", action))
    act("prepare", campaign_id=cid, inputs=ref)
    with pytest.raises(ValueError, match="Advisory"):
        act("submit_action", campaign_id=cid, revision=ref["revision"])
    assert not drafts.get_preview(ref["draft_id"])["approved_platforms"]
    configure(channels=["x"])
    assert "delivery" not in ap.campaign_detail(cid)["campaign"]
    drafts.approve_ad(**ref, platforms=["x"])
    with pytest.raises(ValueError, match="fresh"):
        act("prepare", campaign_id=cid, inputs=ref)


@pytest.mark.parametrize("platform", list(ap.workflows.WORKFLOWS))
def test_campaign_specific_proof_for_every_channel(platform, monkeypatch):
    from campaign_mcp.tracking_browser import tagged_visit, observation

    configure(channels=[platform])
    c = draft(platform=platform)
    if platform == "google":
        variant = None
    elif platform == "reddit":
        variant = dict(ad_account_id="123", create={"click_url": c["url"]})
    elif platform in ("linkedin", "openai"):
        variant = dict(account_id="123", destination_url=c["url"])
    else:
        variant = dict(arguments={"account_id": "123", "url": c["url"]})
    settings = status()["settings"]
    seen = []

    def collect(req):
        assert observation(req, "landing", tagged_visit(req))["tags"] == req["tags"]
        assert req["tags"][tracking.CLICK_KEYS[platform]] == req["challenge"]
        assert req["tags"]["utm_source"] == platform
        seen.append(req)
        return measured(req)

    monkeypatch.setattr(tracking, "_probe", collect)
    report = tracking.run(c, settings, variant)
    assert report["status"] == "verified"
    assert "receipt_id" not in json.dumps(report)
    original = measured(seen[0])
    monkeypatch.setattr(tracking, "_probe", lambda _: original)
    assert tracking.run(c, settings, variant)["status"] == "unverified"

    def wrong_account(req):
        data = measured(req)
        data["receipts"][0]["account"] = "another"
        return data

    monkeypatch.setattr(tracking, "_probe", wrong_account)
    assert tracking.run(c, settings, variant)["status"] == "broken"


@pytest.mark.parametrize("fault,expected", [
    ("tag", "broken"), ("amount", "broken"), ("currency", "broken"), ("duplicate", "broken"),
    ("wrong_campaign", "broken"), ("replay", "broken"), ("negative", "broken"), ("consent", "broken"),
    ("action", "broken"), ("missing", "unverified"), ("simulated", "unverified"), ("unavailable", "unverified"),
])
def test_tracking_warns_before_approved_spend(monkeypatch, fault, expected):
    configure()
    c = draft()
    calls = mock_launch(monkeypatch)
    assert act("check_tracking", campaign_id=c["id"])["status"] == "verified"

    def changed(req):
        data = measured(req)
        if fault == "tag":
            data["events"][2]["tags"].pop("gclid")
        elif fault == "amount":
            data["receipts"][1]["value"] = "1.0"
        elif fault == "currency":
            data["receipts"][1]["currency"] = "USD"
        elif fault == "duplicate":
            data["receipts"].append(data["receipts"][0])
        elif fault == "wrong_campaign":
            data["receipts"][0]["campaign_id"] = "other"
        elif fault == "replay":
            data["receipts"][1]["click_id"] = "stale"
        elif fault == "negative":
            data["events"][3]["value"] = "-1"
        elif fault == "consent":
            data["before_consent"] = ["advertising"]
        elif fault == "action":
            data["receipts"][1]["action_id"] = "another"
        elif fault == "missing":
            data["receipts"] = []
        elif fault == "simulated":
            data["mode"] = "simulation"
        else:
            raise TimeoutError("Private adapter details")
        return data

    monkeypatch.setattr(tracking, "_probe", changed)
    assert act("validate", campaign_id=c["id"])["tracking"]["status"] == expected
    assert not calls
    act("launch", campaign_id=c["id"])
    report = ap.campaign_detail(c["id"])["campaign"]["tracking"]
    assert report["status"] == expected and "Private adapter" not in str(report)
    assert len(calls) == 1
    assert list(ap.campaign_rows())[0]["tracking"] == expected


def test_edit_and_test_race_and_expiry(profile, monkeypatch):
    configure()
    cid = draft()["id"]
    act("check_tracking", campaign_id=cid)
    profile[0] += timedelta(hours=1)
    assert ap.campaign_detail(cid)["campaign"]["tracking"]["status"] == "unverified"
    act("check_tracking", campaign_id=cid)

    def concurrent_edit(req):
        act("edit_landing", campaign_id=cid, landing=dict(page_title="Changed", page_body="New", cta="Try"))
        return measured(req)

    monkeypatch.setattr(tracking, "_probe", concurrent_edit)
    with pytest.raises(ValueError, match="Refresh"):
        act("check_tracking", campaign_id=cid)
    assert ap.campaign_detail(cid)["campaign"]["tracking"]["status"] == "unverified"


def test_bad_tracking_warns_on_resume(monkeypatch):
    configure()
    cid = draft()["id"]
    mock_launch(monkeypatch)
    act("launch", campaign_id=cid)
    monkeypatch.setattr(tracking, "_probe", lambda _: {})
    changes = []
    monkeypatch.setattr(google, "change", lambda c, enabled: changes.append(enabled))
    act("pause", campaign_id=cid)
    act("resume", campaign_id=cid)
    assert changes == [False, True] and status()["campaigns"][0]["status"] == "active"
    assert status()["campaigns"][0]["tracking"]["status"] == "unverified"


def test_live_account_health_cannot_hide_signup_failure(monkeypatch, profile):
    monkeypatch.setattr(subscription, "structured", lambda *_: DRAFT)
    configure(client="codex", optimize=True)
    mock_launch(monkeypatch)
    cid = draft()["id"]
    act("launch", campaign_id=cid)
    monkeypatch.setattr(google, "read", lambda _: dict(status="active", metrics=dict(tracking="verified", spend="1")))
    monkeypatch.setattr(tracking, "_probe", lambda r: dict(measured(r), click_capture=False))
    changes = []
    monkeypatch.setattr(google, "change", lambda c, enable: changes.append(enable))
    profile[0] += timedelta(hours=1)
    ap.run_due()
    assert not changes
    assert status()["campaigns"][0]["tracking"]["status"] == "broken"


@pytest.mark.parametrize("platform", ["meta", "x", "tiktok"])
def test_mismatched_provider_destination_cannot_spend_or_consume_approval(platform):
    from campaign_mcp import ad_creation, drafts

    configure(channels=[platform])
    cid = draft(platform=platform)["id"]
    action = {"tool": "create_ad", "arguments": {"account_id": "A", "url": "https://unrelated.test", "status": "ACTIVE"}}
    ref = ap.workflows.reference(drafts.save_proposal(platform, action))
    act("prepare", campaign_id=cid, inputs=ref)
    with pytest.raises(ValueError, match="different URL"):
        act("submit_action", campaign_id=cid, revision=ref["revision"])
    drafts.check_pending_action(**ref)
    drafts.approve_ad(**ref, platforms=[platform])
    with pytest.raises(drafts.DraftError, match="reviewed campaign"):
        ad_creation.create_approved_ad(**ref, provider=platform)


def test_preview_never_verifies_even_with_full_trace():
    configure(destination="")
    cid = draft()["id"]
    act("disable")
    ap.save_autopilot_preview(SITE, cid, status()["version"], preview())
    report = act("check_tracking", campaign_id=cid)
    assert report["status"] == "unverified"
    assert not status()["enabled"] and not status()["campaigns"][0].get("url")
    assert "check_campaign_tracking" in {tool.name for tool in asyncio.run(cli.server.list_tools())}


def test_autonomous_failures_keep_review_without_reserving_budget(monkeypatch):
    calls = mock_launch(monkeypatch)
    with pytest.raises(ValueError, match="requires approval"):
        configure(client="codex", mode="autonomous", review=False)
    configure(client="codex")
    monkeypatch.setattr(subscription, "structured", lambda *_: DRAFT)
    monkeypatch.setattr(tracking, "_probe", lambda _: {})
    ap.run_due()
    card = status()["campaigns"][0]
    assert card["status"] == "review" and card["tracking"]["status"] == "unverified"
    assert not calls and status()["budget"]["committed"] == "0"


def test_hourly_recheck_finds_independent_signup_change(profile, monkeypatch):
    configure()
    cid = draft()["id"]
    ap.run_due()
    assert ap.campaign_detail(cid)["campaign"]["tracking"]["status"] == "verified"
    profile[0] += timedelta(hours=1, minutes=1)
    monkeypatch.setattr(tracking, "_probe", lambda req: dict(measured(req), click_capture=False))
    ap.run_due()
    assert ap.campaign_detail(cid)["campaign"]["tracking"]["status"] == "broken"


def test_account_wide_events_are_not_proof_and_no_confirmation_override(monkeypatch):
    configure()
    cid = draft()["id"]
    monkeypatch.setattr(tracking, "_probe", lambda _: {})
    assert act("check_tracking", campaign_id=cid)["status"] == "unverified"
    act("approve_copy", campaign_id=cid)
    assert ap.campaign_detail(cid)["campaign"]["tracking"]["status"] == "unverified"
    calls = mock_launch(monkeypatch)
    act("launch", campaign_id=cid)
    assert calls and status()["campaigns"][0]["tracking"]["status"] == "unverified"


def test_wrong_live_google_action_overrides_valid_probe(monkeypatch):
    configure(purchase_action="999")
    cid = draft()["id"]
    result = act("check_tracking", campaign_id=cid)
    assert result["status"] == "broken" and "primary purchase" in result["issues"][0]


def test_real_probe_contract_does_not_store_raw_data(monkeypatch, tmp_path):
    configure()
    cid = draft()["id"]
    program = tmp_path / "fixture"
    program.write_text("""#!/bin/sh
printf '{"challenge":"old","user":"redacted-contact"}'
""")
    program.chmod(0o700)
    monkeypatch.setenv("CAMPAIGN_MCP_TRACKING_PROBE", str(program))
    monkeypatch.setattr(tracking, "_probe", real_tracking_probe)
    result = act("check_tracking", campaign_id=cid)
    assert result["status"] == "unverified"
    assert "redacted-contact" not in str(status())


def test_script_detection_cannot_verify_conversion_delivery(monkeypatch):
    class Reader:
        status = "HTTP 200"

        def read(self, url):
            return "<button>Join</button><script>posthog.init('private');fbq('init', 'secret')</script>", self.status

    monkeypatch.setattr(conversion_tracking.editorial_scan, "Reader", lambda _: Reader())
    monkeypatch.setattr(conversion_tracking, "check_landing_page", real_page_check)
    monkeypatch.setattr(tracking, "_probe", lambda _: {})
    configure()
    cid = draft()["id"]
    report = act("check_tracking", campaign_id=cid)
    assert report["scripts"] == ["Meta Pixel", "PostHog"]
    assert report["status"] == "unverified"
    Reader.status = "HTTP 404"
    assert act("check_tracking", campaign_id=cid)["status"] == "broken"


@pytest.mark.parametrize("extra", ["utm_campaign=second", "gclid=fixed"])
def test_ambiguous_click_attribution_blocks_delivery(extra):
    configure()
    card = draft()
    card["url"] += "&" + extra
    assert tracking.run(card, status()["settings"])["status"] == "broken"


def test_landing_kit_for_generated_and_reused_destinations():
    configure(destination="", signup_url="https://app.example.org/signup")
    cid = draft()["id"]
    page = ap.campaign_detail(cid)["landing"]
    assert page["mode"] == "build" and page["signup_url"] == "https://app.example.org/signup"
    assert page["title"] == DRAFT["page_title"]
    configure()
    assert ap.campaign_detail(cid)["landing"]["mode"] == "reuse"


def test_launch_warns_on_wrong_source_and_out_of_order_receipts(monkeypatch):
    configure()
    card = draft()
    calls = mock_launch(monkeypatch)
    wrong = dict(card, url=card["url"].replace("utm_source=google", "utm_source=meta"))
    assert tracking.run(wrong, status()["settings"])["status"] == "broken"

    def shuffled(req):
        result = measured(req)
        result["events"].reverse()
        return result

    monkeypatch.setattr(tracking, "_probe", shuffled)
    act("launch", campaign_id=card["id"])
    assert calls and status()["campaigns"][0]["tracking"]["status"] == "broken"


def test_account_changes_invalidate_proof():
    configure()
    card = draft()
    card["tracking_check"] = tracking.run(card, status()["settings"])
    card.update(account=SETTINGS["account"], purchase_action=SETTINGS["purchase_action"], currency="CAD")
    tracking.require_current(card)
    card["account"] = "9876543210"
    with pytest.raises(ValueError, match="destination and account"):
        tracking.require_current(card)


def test_google_resume_rechecks_exact_remote_destination(monkeypatch):
    from contextlib import nullcontext
    configure()
    card = draft()
    card.update(account=SETTINGS["account"], purchase_action="123", currency="CAD",
                end="2026-12-09", resource="customers/1234567890/campaigns/777")
    card["tracking_check"] = tracking.run(card, status()["settings"])
    monkeypatch.setattr(google, "_client", lambda: nullcontext(object()))
    monkeypatch.setattr(google, "_account", lambda *_: jobs._now().date())
    monkeypatch.setattr(google, "_lookup", lambda *_: {"status": "PAUSED"})
    monkeypatch.setattr(google.google, "_query", lambda *_: [
        {"adGroupAd": {"ad": {"finalUrls": ["https://example.org/changed"]}}}])
    monkeypatch.setattr(google.google, "mutate", lambda *_args, **_kw: pytest.fail("Must not deliver"))
    with pytest.raises(ValueError, match="destination changed"):
        google.change(card, True)
    with pytest.raises(ValueError, match="verified landing page"):
        google.launch(card, [{"adGroupAdOperation": {"create": {"ad": {"finalUrls": ["wrong"]}}}}])


def test_missing_purchase_action_does_not_stop_approved_campaign(monkeypatch):
    configure(purchase_action="")
    calls = mock_launch(monkeypatch)
    card = draft()
    result = act("launch", campaign_id=card["id"])
    assert calls and result["tracking"]["status"] != "verified"
    assert "purchase action" in str(result["tracking"]["issues"])


def test_budget_still_takes_priority_over_tracking_warning():
    assert ap._recommend(None, dict(tracking="unverified", spend="10"), dict(amount="10"))[0] == "pause"


def test_trusted_sandbox_transport_requires_matching_receipts(monkeypatch):
    from campaign_mcp import provider_test

    configure()
    card = draft()
    host = urlsplit(card["url"]).netloc
    monkeypatch.setenv("DF_PROVIDER_TEST_HOSTS", host)
    monkeypatch.setenv("DF_PROVIDER_TEST_URL", "https://sandbox.example/api")
    monkeypatch.setenv("DF_PROVIDER_TEST_TOKEN", "private-test")
    monkeypatch.delenv("CAMPAIGN_MCP_TRACKING_PROBE", raising=False)
    monkeypatch.setattr(tracking, "_probe", real_tracking_probe)
    runs = {}
    def respond(request):
        assert request.headers["Authorization"] == "Bearer private-test"
        assert request.url.host == "sandbox.example"
        if request.method == "POST":
            data = json.loads(request.content)
            assert data["mode"] == "provider_test"
            runs[data["challenge"]] = measured(data)
            return httpx.Response(202, json={"challenge": data["challenge"]})
        trace = runs[request.url.path.split("/")[-1]]
        if len(runs) > 1:
            trace["receipts"][0]["click_id"] = "other"
        return httpx.Response(200, json=trace)

    client = httpx.Client
    monkeypatch.setattr(provider_test.httpx, "Client", lambda **kwargs: client(
        transport=httpx.MockTransport(respond), **kwargs))
    assert tracking.run(card, SETTINGS)["status"] == "verified"
    assert tracking.run(card, SETTINGS)["status"] == "broken"
    monkeypatch.setenv("DF_PROVIDER_TEST_HOSTS", "other.example")
    assert tracking.run(card, SETTINGS)["status"] == "unverified"
    assert len(runs) == 2


def test_execution_prefers_heartbeat_and_recovers(profile, monkeypatch):
    from campaign_mcp.execution import check_in

    def tick(trigger=None, **caps):
        return check_in(SITE, "Agent", caps.get("heartbeat", False), caps.get("scheduled", False), trigger)

    assert tick("scheduled")["action"] == "stop"
    act("configure", settings=SETTINGS, execution="auto")
    assert tick()["action"] == "local"
    assert tick(scheduled=True)["preferred"] == "scheduled"
    plan = tick(heartbeat=True, scheduled=True)
    assert plan["preferred"] == "heartbeat"
    assert status()["execution_status"]["mode"] == "local"
    # A real local review can beat registration. Hand its draft to the first agent only.
    ap.run_due()
    assert status()["last_trigger"] == "local"
    assert tick("scheduled")["action"] == "draft"
    assert tick("scheduled")["action"] == "idle"
    assert tick("heartbeat")["action"] == "idle"
    assert tick("scheduled")["action"] == "standby"
    assert tick(heartbeat=True)["action"] == "connected"
    draft()
    calls = []
    def cycle(site, token):
        calls.append(site)
        assert tick("heartbeat")["action"] == "idle"
        ap.run_due()
    monkeypatch.setattr(ap, "_cycle", cycle)
    profile[0] += timedelta(hours=5)
    assert tick("heartbeat")["action"] == "reviewed"
    assert calls == [SITE]
    assert status()["last_trigger"] == "heartbeat"
    profile[0] += timedelta(hours=5)
    assert status()["execution_status"]["mode"] == "local"
    ap.run_due()
    assert calls == [SITE, SITE]
    act("disable")
    assert tick("heartbeat")["action"] == "stop"


def test_execution_manual_and_legacy(monkeypatch):
    from campaign_mcp.execution import check_in

    configure()
    assert status()["execution_status"]["mode"] == "local"
    assert check_in(SITE, "Agent", True, True, "heartbeat")["action"] == "stop"
    with pytest.raises(ValueError):
        act("configure", settings=SETTINGS, execution="unexpected")
    act("configure", settings=SETTINGS, execution="manual")
    calls = []
    monkeypatch.setattr(ap, "_cycle", lambda site, token: calls.append(site))
    ap.run_due()
    assert not calls and not status()["next_run_at"]
    act("run")
    ap.run_due()
    ap.run_due()
    assert calls == [SITE] and not status()["next_run_at"]


def test_execution_handshake():
    from types import SimpleNamespace
    from campaign_mcp.execution import marketing_check_in

    act("configure", settings=SETTINGS, execution="auto")
    params = SimpleNamespace(clientInfo=SimpleNamespace(name="Proactive"),
                             capabilities=SimpleNamespace(experimental={
                                 "distributionFactory": {"scheduled": True, "heartbeat": True}}))
    ctx = SimpleNamespace(session=SimpleNamespace(client_params=params))
    assert asyncio.run(marketing_check_in(ctx, SITE))["preferred"] == "heartbeat"
    tools = {t.name: t for t in asyncio.run(cli.server.list_tools())}
    assert "ctx" not in tools["marketing_check_in"].inputSchema["properties"]
    result = asyncio.run(cli.server.call_tool("marketing_check_in", {"website": SITE, "scheduled": True}))
    assert json.loads(result[0].text)["preferred"] == "scheduled"


def test_execution_mcp_session():
    from mcp.shared.memory import create_connected_server_and_client_session
    from mcp.types import Implementation

    async def run():
        client = Implementation(name="Example Agent", version="1")
        async with create_connected_server_and_client_session(cli.server, client_info=client) as session:
            async def call(**args):
                result = await session.call_tool("marketing_check_in", args)
                assert not result.isError, result.content
                return json.loads(result.content[0].text)

            assert (await call())["sites"] == {}
            act("configure", settings=SETTINGS, execution="auto")
            plan = (await call(scheduled=True))["sites"][SITE]
            assert plan["action"] == "register"
            callback = plan["callback"]
            assert callback.pop("tool") == "marketing_check_in"
            response = await call(**callback)
            assert response["host"] == "Example Agent"
            assert response["action"] == "draft"
            assert (await call(**callback))["action"] == "idle"
            act("disable")
            assert (await call(**callback))["action"] == "stop"
    asyncio.run(run())


def test_execution_board(monkeypatch):
    import os
    import threading
    from playwright.sync_api import sync_playwright

    if not (chrome := os.getenv("DF_TEST_CHROMIUM")):
        pytest.skip("Set DF_TEST_CHROMIUM for the local board test")
    configure()
    board = board_server.BoardServer()
    thread = threading.Thread(target=board.run, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=chrome)
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.goto(board.link() + "#automation=" + SITE)
            page.get_by_role("button", name="Settings", exact=True).click()
            field = page.locator('[name="execution"]')
            assert field.input_value() == "local"
            field.select_option("manual")
            assert not page.locator('[name="launch"]').is_visible()
            page.locator('[name="mode"]').select_option("autonomous")
            page.locator('[name="client"]').select_option("codex")
            page.locator('[name="launch"]').check()
            page.locator('[name="reallocate"]').check()
            page.get_by_role("button", name="Save settings").click()
            page.locator("dialog.automation-dialog").wait_for(state="hidden")
            assert status()["execution_status"]["mode"] == "manual"
            assert status()["authority"]["launch"] and status()["settings"]["reallocate"]
            page.get_by_role("button", name="Automation settings", exact=True).click()
            page.get_by_role("button", name="Run now", exact=True).click()
            page.locator("dialog").get_by_role("button", name="Run now", exact=True).click()
            page.locator("dialog.automation-dialog").wait_for(state="hidden")
            with ap._store() as db:
                state = ap._load(db, SITE)
                assert state["run_once"]
                state["posts"] = [dict(day="2026-12-26", title="A guide", hash="h", category=1, status="uncertain")]
                ap._save(db, state)
            page.get_by_role("button", name="Automation settings", exact=True).click()
            page.get_by_role("button", name="I checked WordPress", exact=True).click()
            page.locator("dialog").get_by_role("button", name="I checked WordPress", exact=True).click()
            page.locator("dialog.automation-dialog").wait_for(state="hidden")
            assert status()["posts"][0]["status"] == "checked"
            browser.close()
    finally:
        board.server.should_exit = True
        thread.join(5)


def autonomous(**changes):
    act("configure", settings=dict(SETTINGS, client="codex", mode="autonomous", review=False, **changes),
        standing={"launch": True}, execution="auto")


def test_standing_search_launch_and_reservation(monkeypatch):
    calls = mock_launch(monkeypatch)
    monkeypatch.setattr(subscription, "structured", lambda *_: DRAFT)
    autonomous()
    ap.run_due()
    ap.run_due()
    assert len(calls) == 1, status()["history"]
    assert status()["campaigns"][0]["status"] == "active"
    assert status()["budget"]["committed"] == "50"
    assert status()["budget"]["available"] == "40.00"
    monkeypatch.setattr(google, "read", lambda _: dict(status="paused", metrics=dict(spend="0")))
    act("run")
    ap.run_due()
    assert len(calls) == 1
    act("disable")
    assert not status().get("authority")


@pytest.mark.parametrize("fault", ["tracking", "limit", "disabled", "reporting", "chat", "profile"])
def test_standing_search_blocks_unsafe_launch(monkeypatch, fault):
    calls = mock_launch(monkeypatch)
    autonomous()
    monkeypatch.setattr(subscription, "structured", lambda *_: DRAFT)
    if fault == "tracking":
        monkeypatch.setattr(tracking, "_probe", lambda _: {})
    if fault == "limit":
        monkeypatch.setattr(subscription, "structured", lambda *_: dict(DRAFT, amount="51"))
    if fault == "disabled":
        monkeypatch.setattr(google, "validate", lambda _: act("disable"))
    if fault == "reporting":
        monkeypatch.setenv("CAMPAIGN_MCP_REPORTING_ONLY", "1")
    if fault == "chat":
        draft()
    if fault == "profile":
        distribution.distribution_setup(SITE, "Changed", ["Other topic"], [])
    ap.run_due()
    assert not calls and status()["budget"]["committed"] == "0"


def finish_rendered_review(monkeypatch):
    from campaign_mcp import routine_content
    from df_release_fixtures import verify
    pending = routine_content.article_queue(SITE)["articles"][0]
    assert pending["status"] == "draft"
    with monkeypatch.context() as patch:
        verify(SITE,pending["id"],patch)
    act("run")
    ap.run_due()


def wordpress(monkeypatch):
    monkeypatch.setenv("DF_WP_SITE", SITE)
    monkeypatch.setenv("DF_WP_USER", "test")
    monkeypatch.setenv("DF_WP_APP_PASSWORD", "dummy")
    act("configure", settings=dict(SETTINGS, mode="autonomous", client="claude"),
        standing=dict(posts_daily=1, category=23, topic="Testing"))
    def generate(client, prompt, schema):
        if "findings" in schema["properties"]:
            from df_release_fixtures import answer
            return answer()
        if "body" in schema["properties"]:
            assert "# Humanizer" in prompt and "WordPress title" in prompt
            return dict(title="A guide to testing", body=prose("practical"))
        return DRAFT
    monkeypatch.setattr(subscription, "structured", generate)


@pytest.mark.parametrize("fault", ["none", "timeout", "disabled", "scope", "markup"])
def test_wordpress_authority(monkeypatch, fault):
    wordpress(monkeypatch)
    calls = []
    def submit(url, **kw):
        calls.append((url, kw))
        if fault == "timeout":
            raise TimeoutError()
        return httpx.Response(201, json=dict(link="https://example.org/post", status="publish", categories=[23]))
    monkeypatch.setattr(httpx, "post", submit)
    if fault == "disabled":
        monkeypatch.setattr(subscription, "structured", lambda *_: act("disable") or DRAFT)
    if fault == "scope":
        monkeypatch.setenv("DF_WP_SITE", "wrong.example")
    if fault == "markup":
        monkeypatch.setattr(subscription, "structured", lambda *_: dict(title="Not allowed", body="[embed]" * 30))
    ap.run_due()
    if fault in ("disabled", "scope", "markup"):
        assert not calls
        return
    assert not calls
    finish_rendered_review(monkeypatch)
    assert len(calls) == 1, status()["history"]
    assert calls[0][0] == "https://example.org/wp-json/wp/v2/posts"
    assert calls[0][1]["json"]["categories"] == [23]
    assert not calls[0][1]["follow_redirects"]
    assert "dummy" not in json.dumps(status())
    assert status()["posts"][0]["status"] == ("uncertain" if fault == "timeout" else "published")
    if fault == "timeout":
        act("resolve_post")
        assert status()["posts"][0]["status"] == "checked"


def test_daily_publication_limit_persists_across_reconfiguration(profile, monkeypatch):
    from campaign_mcp import publishing
    wordpress(monkeypatch)
    sent = []
    def submit(site, category, article):
        sent.append(article.title)
        return "https://example.org/article"
    monkeypatch.setattr(publishing, "_post", submit)
    ap.run_due()
    assert sent == []
    finish_rendered_review(monkeypatch)
    wordpress(monkeypatch)
    monkeypatch.setattr(subscription, "structured", lambda *_:
                        dict(title="A second guide", body=prose("independent")))
    ap.run_due()
    assert sent == ["A guide to testing"]
    profile[0] += timedelta(days=1)
    ap.run_due()
    finish_rendered_review(monkeypatch)
    assert sent == ["A guide to testing", "A second guide"]


def test_standing_permissions_require_explicit_scope(monkeypatch):
    with pytest.raises(ValueError):
        act("configure", settings=SETTINGS, standing={"launch": True})
    with pytest.raises(ValueError):
        autonomous(purchase_action="")
    with pytest.raises(ValueError):
        autonomous(daily="0")
    with pytest.raises(ValueError):
        act("configure", settings=dict(SETTINGS, client="claude"), standing={"posts_daily": 1})
    assert not status()["enabled"]
