from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from df_query_fixtures import panel
from campaign_mcp import (backlinks, board_inbox, catalog, distribution, haro, local_research as jobs,
                          managed, monitoring as monitor, research, subscription, summary, sweep_checks, telos_sign_in)
from campaign_mcp.storage import use_campaign_file

SITE = "telosplatforms.com"
START = datetime(2026, 12, 16, 15, 59, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def clock(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)
    monkeypatch.delenv("CAMPAIGN_MCP_RESEARCH_BACKEND", raising=False)
    monkeypatch.delenv("CAMPAIGN_MCP_MANAGED_PUBLIC_READS", raising=False)
    monkeypatch.setattr(sweep_checks.editorial_scan, "collect", lambda urls, policies: [])
    now = [START]
    monkeypatch.setattr(jobs, "_now", lambda: now[0])
    setup()
    return now


def setup():
    distribution.distribution_setup(SITE, "Telos", ["Agent memory"], ["Other"], buyer_plan=panel("Agent memory"))


def rows():
    return {s["key"]: s for s in monitor.monitoring_report(SITE)["reports"][0]["sections"]}


def lead(title="A source"):
    return dict(title=title, category="research", url="https://example.org/article",
                detail="Verify this lead.", date="", tone="")


@pytest.mark.parametrize("mode", ["open_source", "telos"])
def test_onboarding_and_consent(mode):
    guide = catalog.get_started(SITE, mode)
    assert "configure_monitoring" in guide and "11 AM" in guide and "4 PM" in guide
    assert not monitor.monitoring_report(SITE)["enabled"]
    with pytest.raises(ValueError):
        monitor.configure_monitoring(SITE, True, categories=[])
    with pytest.raises(ValueError):
        monitor.configure_monitoring("other.org", True)
    with pytest.raises(ValueError):
        monitor.configure_monitoring(SITE, True, source="managed")
    assert jobs.run_search(due_only=True) is None


def test_calendar_carry_changes_retries_and_feed(clock, monkeypatch):
    calls = []
    def search(client, data):
        calls.append((client, data["categories"]))
        return [lead(str(len(calls)))]
    monkeypatch.setattr(subscription, "search", search)
    setting = monitor.configure_monitoring(SITE, True, ["competitors", "research", "website", "sentiment"], "codex")
    assert setting["next_run_at"] == "2026-12-16T16:00:00+00:00"
    assert jobs.run_search(due_only=True) is None
    clock[0] += timedelta(minutes=1)
    assert jobs.run_search(due_only=True)["reports"][0]["status"] == "completed"
    assert calls == [("codex", ["research", "competitors", "sentiment"])]
    assert rows()["research"]["change"] == "baseline"
    assert jobs.run_search(due_only=True) is None
    clock[0] += timedelta(hours=5)
    jobs.run_search(due_only=True)
    assert calls[-1][1] == ["research", "sentiment"]
    assert rows()["competitors"]["carried"] and rows()["website"]["carried"]
    assert rows()["research"]["change"] == "changed"
    assert rows()["sentiment"]["state"] == "unmeasured"
    assert rows()["advertising"]["state"] == "off"
    assert research.list_campaign_opportunities()["monitoring"][0]["changes"] == ["Research topics"]
    assert "monitoring" not in research.list_campaign_opportunities(until=START)
    assert "monitoring" not in research.list_campaign_opportunities(topic="Other")
    clock[0] += timedelta(hours=19)
    jobs.run_search(due_only=True)
    assert not rows()["competitors"]["carried"] and rows()["website"]["carried"]
    clock[0] += timedelta(days=6)
    jobs.run_search(due_only=True)
    assert not rows()["website"]["carried"]
    assert len(monitor.monitoring_report(SITE, 8)["reports"]) == 4
    monitor.configure_monitoring(SITE, False)
    clock[0] += timedelta(days=1)
    assert jobs.run_search(due_only=True) is None


def test_managed_account_isolation_and_missing_sources(tmp_path, monkeypatch):
    path = tmp_path / "user.sqlite3"
    monkeypatch.setattr(subscription, "search", lambda *_: pytest.fail("personal client on server"))
    def provider(*args):
        raise RuntimeError("private provider details")
    monkeypatch.setattr(sweep_checks.research_sources, "_post", provider)
    with use_campaign_file(path):
        setup()
        with pytest.raises(ValueError):
            monitor.configure_monitoring(SITE, True, source="codex")
        with pytest.raises(ValueError):
            monitor.configure_monitoring(SITE, True, platforms=["google"])
        with pytest.raises(research.CampaignResearchError):
            research.set_campaign_research_topic("Example", "claude")
        monitor.configure_monitoring(SITE, True, run_now=True)
    assert managed.run_due(path)["reports"][0]["status"] == "completed"
    assert managed.run_due(path) is None
    with use_campaign_file(path):
        assert rows()["research"]["state"] == "partial"
        assert rows()["website"]["state"] == "unavailable"
        assert "private provider details" not in json.dumps(rows())
    with use_campaign_file(tmp_path / "other.sqlite3"):
        assert not monitor.monitoring_report(SITE)["reports"]
    assert not monitor.monitoring_report(SITE)["reports"]


def test_lease_pause_and_error_isolation(monkeypatch):
    monitor.configure_monitoring(SITE, True, ["research", "haro"], run_now=True)
    def broken(self):
        assert not monitor.run_due()
        raise RuntimeError("do not log")
    monkeypatch.setattr(sweep_checks.Checks, "research", broken)
    monitor.run_due()
    assert rows()["research"]["state"] == "failed" and rows()["haro"]["state"] == "off"
    def pause(self):
        monitor.configure_monitoring(SITE, False)
        return sweep_checks.result("discard this")
    monkeypatch.setattr(sweep_checks.Checks, "research", pause)
    monitor.configure_monitoring(SITE, True, run_now=True)
    assert monitor.run_due() == []
    assert "discard this" not in json.dumps(rows())


def test_public_publisher_sample_and_blocked_read(monkeypatch):
    backlinks.record_backlink_observations(SITE, [
        backlinks.Observation(source=f"https://example.org/{i}", channel="roundup", evidence="Research")
        for i in range(3)])
    def collect(urls, policies):
        for url in urls:
            body = {"0": "", "1": "Telos", "2": '<a href="https://telosplatforms.com/">Site</a>'}[url[-1]]
            yield {"source": url, "html": "<p>" + "Long text " * 50 + body + "</p>" if body else ""}
    monkeypatch.setattr(sweep_checks.editorial_scan, "collect", collect)
    monitor.configure_monitoring(SITE, True, ["backlinks", "articles"], run_now=True)
    monitor.run_due()
    assert rows()["backlinks"]["metrics"]["observed"] == ["https://example.org/2"]
    assert rows()["backlinks"]["state"] == "partial"
    assert "unlinked mentions · 1" in rows()["articles"]["summary"]
    assert backlinks.backlink_report(SITE)["lost"] == 0


def test_feed_and_platform_consent(monkeypatch):
    feed = SimpleNamespace(name="local", status="connected", fetch=lambda: {"items": [
        dict(id="example-request", title="Agent memory", body="Private discussion",
             due=(START+timedelta(hours=2)).isoformat())]})
    inbox = haro.Inbox({}, feed=feed)
    monkeypatch.setitem(board_inbox._inboxes, str(jobs._path()), inbox)
    monkeypatch.setattr(telos_sign_in, "grant", lambda: None)
    calls = []
    def reports(days, platforms):
        calls.append((days, platforms))
        return dict(end_date="2026-12-15", by_currency={"CAD": {"spend": 20}}, partial=False,
                    platforms={"google": {"status": "ok"}})
    monkeypatch.setattr(summary, "ads_summary", reports)
    monitor.configure_monitoring(SITE, True, ["haro", "advertising"], connected_reports=False, run_now=True)
    monitor.run_due()
    assert not calls and rows()["haro"]["state"] == "off"
    distribution.distribution_setup(SITE, haro="self_managed")
    monitor.configure_monitoring(SITE, True, platforms=["google"], run_now=True)
    monitor.run_due()
    assert calls == [(1, ["google"])] and "CAD 20" in rows()["advertising"]["summary"]
    assert rows()["haro"]["metrics"]["urgent"] == 1
    assert "Private discussion" not in json.dumps(rows())


def test_telos_report_saves_live_account_totals(monkeypatch):
    from unittest.mock import AsyncMock
    from mcp.types import CallToolResult
    from campaign_mcp import board_research, reporting

    distribution.setup_approach(SITE, "telos")
    monkeypatch.setattr(telos_sign_in, "grant", lambda: object())
    totals = {"CAD": reporting.delivery_metrics(20, 200, 10)}
    remote = AsyncMock(side_effect=[
        CallToolResult(content=[], structuredContent={"connections": [
            {"platform": "google", "status": "connected"},
            {"platform": "reddit", "status": "expiring"},
            {"platform": "linkedin", "status": "not_connected"},
            {"platform": "microsoft", "status": "connected"},
        ]}),
        CallToolResult(content=[], structuredContent={
            "by_currency": totals, "start_date": "2026-12-15", "end_date": "2026-12-15",
            "partial": False, "platforms": {"google": {"status": "ok"}, "reddit": {"status": "ok"}},
        }),
    ])
    monkeypatch.setattr(telos_sign_in, "call_tool", remote)
    settings = monitor.configure_monitoring(SITE, True, ["advertising"], run_now=True)
    assert settings["connected_reports"] is True
    monitor.run_due()

    assert [call.args[1:] for call in remote.await_args_list] == [
        ("ad_connections", {}),
        ("ads_summary", {"days": 1, "platforms": ["google", "reddit"]}),
    ]
    assert rows()["advertising"]["metrics"]["totals"] == totals
    assert rows()["advertising"]["metrics"]["end_date"] == "2026-12-15"
    assert board_research._report("performance", {"site": SITE})["totals"] == totals
    assert rows()["advertising"]["metrics"]["coverage"]["microsoft"] == "reporting_not_available"


@pytest.mark.parametrize("source", ["codex", "claude"])
def test_subscription_web_leads_without_provider_fallback(monkeypatch, source):
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    monkeypatch.setattr(subscription.shutil, "which", lambda _: "/opt/client")
    def call(args, folder, env, *params, **kwargs):
        assert "secret" not in env.values()
        if args[1] == "login":
            return "Logged in using ChatGPT"
        if args[1] == "auth":
            return '{"loggedIn":true,"authMethod":"claude.ai"}'
        result = {"findings": [lead(), dict(lead(), url="javascript:alert(1)"), dict(lead(), category="wrong")]}
        if source == "codex":
            assert "--ignore-user-config" in args and "read-only" in args
            Path(args[args.index("--output-last-message")+1]).write_text(json.dumps(result))
            return '{"item":{"type":"web_search"}}'
        assert "--strict-mcp-config" in args and args[args.index("--tools")+1] == "WebSearch"
        return json.dumps({"usage": {"server_tool_use": {"web_search_requests": 1}}, "structured_output": result})
    monkeypatch.setattr(subscription, "_call", call)
    research.set_campaign_research_topic("Agent memory", source)
    assert research.set_campaign_research_topic("Agent memory")["source"] == source
    assert jobs.run_search()["saved"] == 1
    assert jobs.run_search()["saved"] == 0
    assert research.list_campaign_opportunities()["opportunities"][0]["kind"] == "web_lead"
    monkeypatch.setattr(subscription, "_call", lambda *a, **k: "{}")
    assert not jobs.run_search()["successful_sources"]



def test_managed_search_isolates_one_provider_error(tmp_path, monkeypatch):
    def provider(url, key, payload):
        if "reviews" in payload["query"]:
            raise RuntimeError("not for display")
        return {"results": [dict(url="https://example.org/news", title="Release", snippet="A news lead.")]}
    monkeypatch.setattr(sweep_checks.research_sources, "_post", provider)
    with use_campaign_file(tmp_path / "owner.sqlite3"):
        setup()
        monitor.configure_monitoring(SITE, True, ["research", "sentiment"], run_now=True)
        monitor.run_due()
        assert rows()["research"]["links"][0]["title"] == "Release"
        assert rows()["sentiment"]["state"] == "unmeasured"
        assert "not for display" not in json.dumps(rows())


def test_only_authorized_observed_engine_is_selected(monkeypatch):
    calls = []
    async def collect(site, engine):
        calls.append((site, engine))
        return {"saved": 0}
    def status(site):
        return {"engines": [
            dict(engine="Private", origin="local", next="collect"),
            dict(engine="Guided", origin="observed", next="review"),
            dict(engine="Recent", origin="observed", next="collect", last_run="2026-12-15"),
            dict(engine="Ready", origin="observed", next="collect", last_run=None)]}
    monkeypatch.setattr(sweep_checks.collectors, "visibility_collection_status", status)
    monkeypatch.setattr(sweep_checks.collectors, "collect_visibility_answers", collect)
    monitor.configure_monitoring(SITE, True, ["visibility"], run_now=True)
    monitor.run_due()
    assert calls == [(SITE, "Ready"), (SITE, "Recent")]
    assert rows()["visibility"]["state"] == "unmeasured"


def test_expired_claim_can_be_recovered(clock):
    monitor.configure_monitoring(SITE, True, ["research"], run_now=True)
    assert monitor._claim(SITE, clock[0].timestamp())
    assert not monitor.run_due()
    clock[0] += timedelta(minutes=31)
    assert len(monitor.run_due()) == 1
    assert rows()["research"]["state"] == "saved"
    assert not monitor.run_due()


def test_topic_failure_does_not_block_monitored_site(clock):
    research.set_campaign_research_topic("Agent memory")
    monitor.configure_monitoring(SITE, True, ["research"])
    clock[0] += timedelta(minutes=2)
    def offline(*args):
        raise research.CampaignResearchError("Offline")
    run = jobs.run_search(due_only=True, fetch=offline)
    assert run["source_errors"] == ["Offline"]
    assert run["reports"][0]["status"] == "completed"
    assert rows()["research"]["state"] == "saved"


def test_packaged_engines_are_per_owner_opt_in(clock, monkeypatch, tmp_path):
    from campaign_mcp import collectors
    monkeypatch.delenv("CAMPAIGN_MCP_COLLECTORS_FILE", raising=False)
    monkeypatch.delenv("CAMPAIGN_MCP_MANAGED_COLLECTORS", raising=False)
    assert not collectors.visibility_collection_status(SITE)["engines"]
    choices = monitor.monitoring_report(SITE)["engine_choices"]
    labels = [e["engine"] for e in choices if e["available"]]
    assert labels == ["Gemini | en-CA"]
    guided = [e["engine"] for e in choices if e["guided"]]
    assert len(guided) == 11 and "ChatGPT Search | en-CA" in guided
    for approach in ("telos", "open_source"):
        welcome = catalog.get_started(SITE, approach)
        assert "GPT-5 Search" in welcome and "API costs" in welcome and "Wallet" in welcome
        assert not any(name in welcome for name in guided + labels)
    assert not any("MiniSearch" in e["engine"] for e in choices)
    with pytest.raises(ValueError):
        monitor.configure_monitoring(SITE, True, engines=["https://other.example"])
    monitor.configure_monitoring(SITE, True, ["visibility"], engines=labels + guided)
    active = collectors.visibility_collection_status(SITE)["engines"]
    assert len(active) == 12
    assert all(e["next"] == "review" and e["home"].startswith("https://") for e in active[1:])
    distribution.distribution_setup("other.org", "Other", ["Storage"], [], buyer_plan=panel("Storage"))
    assert not collectors.visibility_collection_status("other.org")["engines"]
    with use_campaign_file(tmp_path / "managed.db"):
        setup()
        assert not monitor.monitoring_report(SITE)["engines"]
        assert not any(e["available"] for e in collectors.options(SITE))
        with pytest.raises(ValueError):
            monitor.configure_monitoring(SITE, True, engines=labels)
        monkeypatch.setenv("CAMPAIGN_MCP_MANAGED_COLLECTORS", "1")
        monitor.configure_monitoring(SITE, True, ["visibility"], engines=labels[:1])
        assert len(collectors.visibility_collection_status(SITE)["engines"]) == 1
    monitor.configure_monitoring(SITE, False)
    assert monitor.monitoring_report(SITE)["engines"] == labels + guided
    monitor.configure_monitoring(SITE, True, engines=[])
    assert not collectors.visibility_collection_status(SITE)["engines"]


def test_paused_and_fresh_engines_keep_distinct_history(clock, monkeypatch):
    from campaign_mcp import collectors, visibility
    monkeypatch.setenv("CAMPAIGN_MCP_COLLECTORS_FILE", str(Path(__file__).resolve().parents[1] / "examples/live-engines.json"))
    labels = [e["engine"] for e in collectors.options(SITE)]
    monitor.configure_monitoring(SITE, True, ["visibility"], engines=labels, run_now=True)
    calls = []
    def fake(args, adapter, review, version):
        calls.append(adapter.engine)
        if adapter.engine == labels[0]:
            return dict(saved=0, sessions=1, skipped=0, new_prospects=0, stopped="Provider unavailable")
        question = visibility.answer_visibility_report(SITE)["questions"][0]["question"]
        sample = visibility.Answer(engine=adapter.engine, question=question, origin="observed",
            observed_at=datetime.now(timezone.utc)-timedelta(seconds=1), answer="Telos offers an option.",
            citations=["https://telosplatforms.com/"])
        visibility._record(SITE, [sample], "browser", version)
        return dict(saved=1, sessions=1, skipped=0, new_prospects=0, stopped=None)
    monkeypatch.setattr(collectors.browser, "run_browser", fake)
    jobs.run_search(due_only=True)
    assert calls == labels
    r = rows()["visibility"]
    assert r["state"] == "partial" and r["metrics"]["captured"] == 1
    assert "Provider unavailable" in r["summary"]
    assert collectors.visibility_collection_status(SITE)["engines"][0]["next"] == "review"
    clock[0] += timedelta(hours=1)
    jobs.run_search(due_only=True)
    assert calls == labels and rows()["visibility"]["carried"]
    assert rows()["visibility"]["metrics"]["captured"] == 0
    assert collectors.resume_visibility_engine(SITE, labels[0])["status"] == "resumed"
    assert calls == labels
    distribution.distribution_setup(SITE, "Telos", ["Cloud"], ["Other"], buyer_plan=panel("Cloud"))
    report = visibility.answer_visibility_report(SITE)
    assert report["status"] == "unmeasured"
    previous, = report["history"]
    assert not previous["active"] and previous["answers"] == previous["cited"] == 1
    assert visibility.answer_visibility_evidence(SITE, series=previous["version"])["answers"][0]["mentions"] == ["Telos"]
    assert visibility.answer_visibility_evidence(SITE, origin="local", series=previous["version"])["answers"] == []
    setup()
    assert visibility.answer_visibility_report(SITE)["current"]["brand_inclusion"] == 1


def test_guided_queues_coverage_and_legacy_history(clock, monkeypatch):
    from campaign_mcp import collectors, visibility
    monkeypatch.delenv("CAMPAIGN_MCP_COLLECTORS_FILE", raising=False)
    guided = "Claude | en-CA"
    auto = "Gemini | en-CA"
    monitor.configure_monitoring(SITE, True, ["visibility"], engines=[guided], run_now=True)
    def unexpected(*a, **kw):
        pytest.fail("Guided schedules must not launch browsers")
    monkeypatch.setattr(collectors.browser, "run_browser", unexpected)
    jobs.run_search(due_only=True)
    section = rows()["visibility"]
    assert section["state"] == "unmeasured"
    assert section["metrics"]["engines"][0]["sessions"] == 0
    plan = collectors.browser.browser_visibility_plan(SITE, auto)
    question = plan["questions"][0]["question"]
    assert question.endswith(visibility.SOURCE_REQUEST)
    record = dict(question=question, origin="observed", observed_at=datetime.now(timezone.utc),
                  answer="Other offers this.", source_labels=["Telos"], citations_complete=False)
    visibility.record_answer_samples(SITE, [dict(record, engine=auto),
        dict(record, engine="Previous engine", answer="Telos offers this.", citations_complete=True)])
    report = visibility.answer_visibility_report(SITE, engines=[auto])
    assert len(report["history"]) == 2
    assert report["current"]["answers"] == 1 and report["current"]["brand_inclusion"] == 0
    assert report["current"]["site_citation_rate"] is None
    assert len(visibility.answer_visibility_evidence(SITE, engines=[auto])["answers"]) == 1
    assert collectors.browser.browser_visibility_plan(SITE, auto)["due"] == plan["due"] - 1
    def worksheet(args, adapter, review, version):
        assert adapter.engine == guided and review and not args.executable_path
        return dict(saved=0, sessions=1, skipped=1, new_prospects=0, stopped=None)
    monkeypatch.setattr(collectors.browser, "run_browser", worksheet)
    assert collectors.private_review(SITE, guided)["next"] == "review"


def test_guided_consent_cannot_be_upgraded_by_host(clock, monkeypatch, tmp_path):
    from campaign_mcp import collectors
    config = tmp_path / 'engines.json'
    monkeypatch.setenv("CAMPAIGN_MCP_COLLECTORS_FILE", str(config))
    item = dict(engine="Search", url="https://search.example/", mode="manual")
    config.write_text(json.dumps(dict(site="*", engines=[item])))
    monitor.configure_monitoring(SITE, True, ["visibility"], engines=["Search"])
    item.update(authorized=True, mode="browser")
    config.write_text(json.dumps(dict(site="*", engines=[item])))
    assert monitor.monitoring_report(SITE)["engine_choices"][0]["guided"]
    monitor.configure_monitoring(SITE, True, engines=["Search"])
    assert collectors.visibility_collection_status(SITE)["engines"][0]["next"] == "review"
    monitor.configure_monitoring(SITE, True, engines=[])
    assert monitor.monitoring_report(SITE)["engine_choices"][0]["available"]
    monitor.configure_monitoring(SITE, True, engines=["Search"])
    assert collectors.visibility_collection_status(SITE)["engines"][0]["next"] == "collect"


@pytest.mark.parametrize("managed_owner", [False, True])
def test_engine_access_guidance_and_scoped_link(clock, tmp_path, monkeypatch, managed_owner):
    from urllib.parse import urlsplit, parse_qs
    from campaign_mcp import collectors, visibility
    monkeypatch.delenv("CAMPAIGN_MCP_COLLECTORS_FILE", raising=False)
    with use_campaign_file(tmp_path / "isolated.sqlite3" if managed_owner else None):
        setup()
        guided = [item for item in collectors.options(SITE) if item["guided"]]
        assert len(guided) == 11
        assert all(e["review"]["policy"].startswith("https://") and e["reason"] == e["review"]["reason"] for e in guided)
        monitor.configure_monitoring(SITE, True, ["visibility"], source="public", run_now=True,
                                     engines=[e["engine"] for e in guided])
        engines = collectors.visibility_collection_status(SITE)["engines"]
        assert len(engines) == 11
        assert all(e["next"] == "review" for e in engines)
        for e in engines:
            info = e["review"]
            plan = collectors.browser.browser_visibility_plan(SITE, e["engine"])
            assert info == plan["review"] and plan["instructions"] == info["instruction"]
            if info["method"] in {"permission", "account"}:
                assert not e["private_review"]
                with pytest.raises(ValueError):
                    collectors.private_review(SITE, e["engine"])
            else:
                assert e["private_review"] != managed_owner
        chat, = [e for e in engines if "question_link" in e]
        url = urlsplit(chat["question_link"])
        assert url.scheme == "https" and url.netloc == "chatgpt.com" and url.path == "/"
        assert parse_qs(url.query) == dict(q=[chat["questions"][0]["question"]], hints=["search"])
        assert SITE not in chat["question_link"]
        assert not visibility.answer_visibility_evidence(SITE)["answers"]
        def no_launch(*args, **kwargs):
            pytest.fail("The worker must never open a guided question link")
        monkeypatch.setattr(collectors.browser, "run_browser", no_launch)
        if managed_owner:
            managed.run_due(tmp_path / "isolated.sqlite3")
        else:
            jobs.run_search(due_only=True)
        section = rows()["visibility"]
        assert section["state"] == "unmeasured" and section["metrics"]["captured"] == 0
        assert len(section["metrics"]["engines"]) == len(guided)
        assert all(e["policy"] and e["sessions"] == 0 and e["saved"] == 0 for e in section["metrics"]["engines"])


def test_custom_review_cannot_inject_url_or_policy(clock, tmp_path, monkeypatch):
    from campaign_mcp import collectors
    config = tmp_path / "private.json"
    config.write_text(json.dumps({"site": "*", "engines": [{
        "engine": "ChatGPT Search | en-CA", "url": "https://private.example/",
        "review": {"method": "question_link", "policy": "https://private.example/secret",
                   "instruction": "private details", "reason": "private reason"}}]}))
    monkeypatch.setenv("CAMPAIGN_MCP_COLLECTORS_FILE", str(config))
    status = collectors.visibility_collection_status(SITE)
    assert "private.example" not in json.dumps(status)
    assert "private details" not in json.dumps(status)
    assert "question_link" not in status["engines"][0]
    assert not collectors.browser._question_link("https://private.example/", "hello", {"method": "question_link"})
