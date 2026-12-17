"""No real advertisers, client subscriptions or paid searches."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from campaign_mcp import autopilot as ap
from campaign_mcp import autopilot_google as google
from campaign_mcp import board_server, cli, distribution, subscription
from campaign_mcp import local_research as jobs
from campaign_mcp.storage import use_campaign_file

check_tracking = google._tracking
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
    distribution.distribution_setup(SITE, "Example", ["Testing"], ["Other"])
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
        assert status()["budget"]["committed"] == card["amount"]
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
    assert {"start_autopilot", "save_autopilot_draft", "autopilot_brief", "autopilot_status"} <= tools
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
    configure(client="claude", mode="autonomous", review=False, optimize=True)

    def suggest(client, prompt, schema):
        assert client == "claude" and "1234567890" not in prompt
        assert "# Humanizer" in prompt and ap.COPY_STYLE in prompt
        ap.run_due()
        return DRAFT

    monkeypatch.setattr(subscription, "structured", suggest)
    jobs.run_search(due_only=True, monitoring_only=True)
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
    assert pauses == [False] and status()["budget"]["reported_spend"] == "9.25"
    assert status()["campaigns"][0]["status"] == "paused"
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
        assert page.status_code == 200 and "attachment" in page.headers["content-disposition"]
        assert DRAFT["page_title"] in page.text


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


def test_draft_page_escapes_model_text_and_attaches_reviewed_destination():
    configure(destination="", test_confirmed=False)
    c = draft(page_body="<script>bad()</script>")
    page = ap.autopilot_landing_page(SITE, c["id"])
    assert "<script>" not in page["html"] and "&lt;script&gt;" in page["html"]
    assert "utm_content=" in page["html"] and "noindex" in page["html"]
    configure()
    card = status()["campaigns"][0]
    assert card["id"] == c["id"] and card["status"] == "review"
    assert card["url"].startswith(SETTINGS["destination"] + "?")
    with pytest.raises(ValueError):
        ap.autopilot_landing_page("other.org", c["id"])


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
    configure(client="claude", mode="autonomous", review=False)
    monkeypatch.setattr(subscription, "structured", lambda *_: DRAFT)
    monkeypatch.setattr(google, "validate", lambda c: act("disable"))
    ap.run_due()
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


def test_validated_repeat_is_bounded(profile, monkeypatch):
    mock_launch(monkeypatch)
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
    repeat = status()["campaigns"][0]
    assert repeat["repeat_of"] == c["id"] and repeat["status"] == "review"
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
    monkeypatch.setattr(google.editorial_scan, "Reader", Reader)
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
        == "private_draft"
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
        assert (await client.get("/autopilot")).headers["location"] == "/"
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
        assert "Choose your plan &amp; start today." in ap.autopilot_landing_page(SITE, cid)["html"]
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
def test_manual_handoff_uses_placement_fields(platform, placements, fields):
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
