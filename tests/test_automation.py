import json
import pytest
from df_query_fixtures import panel
from campaign_mcp import article_analysis, local_research as jobs
from campaign_mcp import automation, autopilot, monitoring, visibility, board_research, sweep_checks, subscription

SITE = "example.org"
PROFILE = dict(brand="Example", topics=["Shipping"], competitors=["Peer"])
URL = "https://review.example/best"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "profile.db"))
    monkeypatch.setattr(subscription.shutil, "which", lambda name: "/bin/codex")
    board_research._save("websites", dict(site=SITE, **PROFILE))


def test_setup_and_pause(setup):
    for _ in range(2):
        m = monitoring.monitoring_report(SITE)
        assert m["status"] == "off" and m["engines"] == [] and not m["platforms"]
        assert not m["next_run_at"] and m["source"] == "public"
        assert not autopilot.autopilot_status(SITE)["enabled"]
        assert not article_analysis.automatic_client(SITE)
        assert not monitoring.run_due()
        automation.distribution_setup(SITE, **PROFILE)
    saved = monitoring.configure_monitoring(SITE, True, ["website"], source="public")
    automation.distribution_setup(SITE, **dict(PROFILE, topics=["Other"]))
    assert monitoring.monitoring_report(SITE)["next_run_at"] == saved["next_run_at"]
    assert not monitoring.run_due()
    monitoring.configure_monitoring(SITE, False)
    automation.distribution_setup(SITE, **PROFILE)
    assert monitoring.monitoring_report(SITE)["status"] == "off"


def test_old_setup_is_retired_before_claim(setup):
    with autopilot._store() as db:
        state = autopilot._load(db, SITE)
        autopilot._configure(state, dict(objective="Test the strongest buyer question for Example",
            client="codex", mode="advisory", channels=["google"], currency="USD", monthly=0,
            daily=0, campaign=0, target_roas=1, review=True))
        autopilot._save(db, state)
        article_analysis._automation(db)
        db.execute("INSERT INTO comparison_automation(site,client) VALUES (?, 'codex')", (SITE,))
        monitoring._tables(db)
        config = dict(monitoring._config(), enabled=True, automatic=True, profile_version="old",
                      connected_reports=True, engines=[], source="codex")
        db.execute("INSERT INTO sweep_settings(site,config,due,request) VALUES (?,?,1,1)", (SITE,json.dumps(config)))
        config.update(connected_reports=False, categories=["website"])
        db.execute("INSERT INTO sweep_settings(site,config,due) VALUES (?,?,?)", ("other.org",json.dumps(config),9999999999))
    assert monitoring.run_due() == []
    assert not monitoring.monitoring_report(SITE)["enabled"]
    assert monitoring.monitoring_report("other.org")["enabled"]
    assert not autopilot.autopilot_status(SITE)["enabled"]
    assert not article_analysis.automatic_client(SITE)
    assert monitoring.configure_monitoring(SITE, True, ["website"])["enabled"]


def test_public_report_once(setup, monkeypatch):
    monkeypatch.setattr(sweep_checks.editorial_scan, "collect", lambda *a, **kw: [])
    monkeypatch.setattr(subscription, "search", lambda *a: pytest.fail("unrequested search"))
    report = board_research._save("report-once", {"site": SITE})
    assert report["trigger"] == "requested"
    assert not monitoring.run_due()
    status = monitoring.monitoring_report(SITE)
    assert not status["enabled"] and not status["next_run_at"] and len(status["reports"]) == 1


def test_research_persists_without_ui(setup, monkeypatch):
    def ai(client, prompt, schema, **kwargs):
        if "candidates" in schema["required"]:
            return panel("Shipping")
        if "scores" in schema["required"]:
            return dict(scores=[dict(index=i,score=60+i,reason="Comparing options") for i in range(3)])
        if "comments" in schema["required"]:
            assert "# Humanizer" in prompt and "expert comment" in prompt
            return dict(comments=["Compare delivery lead times."])
        return dict(answer="Peer offers shipping.", citations=[])
    monkeypatch.setattr(subscription, "structured", ai)
    monkeypatch.setattr(subscription,"search",lambda *_: [dict(category="articles",title="Best",url=URL,detail="Guide")])
    monkeypatch.setattr(article_analysis,"resume_reviews",lambda *a, **kw: {})
    monkeypatch.setattr(automation,"competitor_reviews",lambda *args:None)
    monkeypatch.setattr(sweep_checks.editorial_scan, "collect", lambda urls, policies:
        [dict(source=u, status="HTTP 200",html='<h1>Best Peer alternatives</h1>'+ "Shipping logistics. "*30 +
              ('<a href="https://example.org/">Example</a>' if u==URL else '<a href="/products/a">Product</a>')) for u in urls])
    monitoring.configure_monitoring(SITE,True,source="codex",platforms=[],run_now=True)
    assert monitoring.run_due()[0]["status"] == "completed"
    sections=monitoring.monitoring_report(SITE)["reports"][0]["sections"]
    assert not [r["key"] for r in sections if r["state"]=="failed"]
    assert visibility.answer_visibility_report(SITE,origin="local")["current"]["answers"]==1
    report=visibility.answer_visibility_report(SITE)
    assert report["current"]["answers"]==0
    assert report["questions"][0]["buyer_intent"]["score"]==62
    assert len(report["pages"])>=2
    assert board_research._report("backlinks", dict(site=SITE))["live"]==1
    assert board_research._report("articles", dict(site=SITE))["articles"]==1
    assert automation.comments(SITE)["Shipping"]
    assert not monitoring.run_due()


def test_competitor_intelligence_is_worker_driven(setup, monkeypatch):
    from campaign_mcp import competitor_intelligence as ci
    url = "https://peer.example/pricing"
    pages = {url: dict(owner="Peer", text="Pro $10/month", digest="a")}
    calls = []

    def ai(client, prompt, schema):
        calls.append(prompt)
        return dict(pages=[dict(url=url, pricing=pages[url]["text"], positioning="Not in the source",
                                pricing_changed=True, positioning_changed=True, suggestion="Test annual billing.")])

    monkeypatch.setattr(subscription, "structured", ai)
    ci.observe(SITE, PROFILE, "codex", pages, "2026-01-01")
    ci.observe(SITE, PROFILE, "codex", pages, "2026-01-02")
    first = board_research._report("competitors", {"site": SITE})
    assert len(calls) == 1 and "queries" not in first
    assert first["insights"][url]["quotes"] == {"pricing": "Pro $10/month"}
    assert first["insights"][url]["changes"] == {}
    pages[url].update(text="Pro $15/month", digest="b")
    ci.observe(SITE, PROFILE, "codex", pages, "2026-01-03")
    assert ci.saved(SITE, PROFILE)[url]["changes"]["pricing"]["before"] == "Pro $10/month"
    assert not ci.saved(SITE, dict(PROFILE, topics=["Other"]))


def test_intelligence_distinguishes_recommendations(setup):
    from campaign_mcp import local_research as jobs
    visibility.record_answer_samples(SITE, [
        dict(origin="observed", engine="test", question=question, observed_at=jobs._now(),
             answer=answer, recommended=picks, citations=[])
        for question, answer, picks in [
            ("Who ships quickly?", "Try Peer instead of Example", ["Peer"]),
            ("Who ships cheaply?", "Peer offers shipping", None),
            ("Is Peer good?", "Try Peer", ["Peer"])]])
    gap = visibility.answer_visibility_report(SITE)["competitor_gaps"][0]
    assert [item["recommended"] for item in gap["examples"]] == [True, False]
    assert gap["exclusive_vs_brand"] == 1
