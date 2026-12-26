import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from mcp.server.fastmcp import FastMCP

from df_query_fixtures import panel
from campaign_mcp import backlinks, catalog, distribution, telos_visibility, visibility
from campaign_mcp.storage import use_campaign_file

SITE = "https://example.org"
PROFILE = dict(brand="Example", topics=["agent memory"], competitors=["Rival", "Peer"])
LINK = "https://publisher.test/review"
REPORT = visibility.answer_visibility_report
RECORD = visibility.record_answer_samples
AUDIT = visibility.audit_answer_pages


@pytest.fixture(autouse=True)
def profile(tmp_path):
    with use_campaign_file(tmp_path / "owner.db"), patch("httpx.post", side_effect=AssertionError("network")):
        distribution.distribution_setup(SITE, **PROFILE, buyer_plan=panel(*PROFILE["topics"], count=4))
        yield


def answer(engine="Alpha", **kw):
    return dict(dict(engine=engine, observed_at=datetime.now(timezone.utc)-timedelta(seconds=10),
                     origin="observed", question="Which agent memory system?", answer="Rival and Peer",
                     citations=[LINK, LINK+"?utm_source=a"]), **kw)


def page(**kw):
    return dict(dict(url=SITE, format="html", content="""
        <title>Example</title><meta name="robots" content="noindex">
        <link rel="canonical" href="/docs"><script type="application/ld+json">
        {"@graph":[{"@type":["Article","FAQPage"]}]}</script>
        <script>Rival</script><h1>Agent memory</h1>
        <h2>What is agent memory?</h2><p>It saves context for future tasks.</p>
        <h3>What does it cost?</h3><div role="region" hidden></div>
        <footer>Unrelated text must never count as an answer.</footer>"""), **kw)


def test_setup_is_offline_and_unmeasured():
    setup = distribution.distribution_setup(SITE)
    assert setup["haro"] == "off" and not setup["daily"]
    assert "audit_answer_pages" in catalog.get_started(SITE)
    report = REPORT("www.example.org")
    assert report["status"] == "unmeasured" and report["current"]["brand_inclusion"] is None
    assert report["content_briefs"][0]["action"] == "inspect"
    assert report["questions"][0]["question"] == setup["answer_questions"][0]["question"]


def test_pages_and_competing_answer():
    a = AUDIT(SITE, [page()])["pages"][0]
    assert a["questions"] == ["What is agent memory?"]
    assert a["unanswered_questions"] == ["What does it cost?"]
    assert a["answered_topics"] == ["agent memory"]
    checks = a["html_checks"]
    assert checks["canonical"] == SITE + "/docs" and checks["noindex"]
    assert checks["schema_types"] == ["Article", "FAQPage"]
    AUDIT(SITE, [page(url="https://rival.test", competitor="Rival"),
                 page(format="text", content="Our product", topics=["agent memory"])])
    r = REPORT(SITE)
    assert len(r["pages"]) == 2
    assert r["content_briefs"][0]["competitor_examples"] == ["https://rival.test/"]
    assert r["content_briefs"][0]["action"] == "expand"
    assert next(p for p in r["pages"] if not p["competitor"])["html_checks"] is None


@pytest.mark.parametrize("bad", [page(competitor="Rival"),page(url=LINK),page(topics=["unrelated"]),
                                 page(content="<script>only</script>"),page(url="file:///tmp/f")])
def test_bad_page_rolls_back(bad):
    with pytest.raises(ValueError):
        AUDIT(SITE, [page(), bad])
    assert REPORT(SITE)["pages"] == []


def test_neutral_answers_and_quoted_sources():
    samples = [answer(), answer("Beta",answer="Example, Example and Rival.",recommended=["Example"],
                               citations=[SITE+"/docs",LINK]),
               answer("Gamma",question="Is Example better?",answer="Example"),
               answer("Alpha",answer="Peerless is unrelated. https://example.org",citations=[])]
    assert RECORD(SITE,samples)["new_prospects"] == 1
    assert RECORD(SITE,samples)["duplicates"] == 4
    report = REPORT(SITE)
    stats = report["current"]
    assert stats["neutral_answers"] == 3 and stats["brand_inclusion"] == 1/3
    assert stats["share_of_voice"] == 1/4 and stats["site_citation_rate"] == 1/3
    assert stats["recommendation_rate"] == 1
    assert report["competitor_gaps"][0]["exclusive_vs_brand"] == 1
    assert report["content_briefs"][0]["missed_answers"] == 1
    assert report["citation_sources"][0]["engines"] == ["alpha","beta","gamma"]
    links = backlinks.backlink_report(SITE)
    assert links["live"] == 0 and links["pages"] == 1 and links["items"][0]["citing_engines_30d"] == 3
    assert distribution.distribution_setup(SITE)["plan"]["cited_prospects"][0]["url"] == LINK


def test_review_order_and_preservation():
    def save(url, **kw):
        backlinks.record_backlink_observations(SITE,[backlinks.Observation(
            source=url,channel="guest",evidence="Reviewed",**kw)])
    save(LINK,review="dismissed")
    other="https://example.net/test"
    RECORD(SITE,[answer(citations=[LINK,other])])
    save("https://uncited.test/review")
    report=backlinks.backlink_report(SITE)
    assert report["items"][0]["source"] == other
    assert report["items"][-1]["review"] == "dismissed"
    assert report["items"][-1]["evidence"] == "Reviewed"
    assert len(distribution.distribution_setup(SITE)["plan"]["cited_prospects"]) == 1
    save(other,check="found",target=SITE)
    RECORD(SITE,[answer("Other",citations=[other])])
    assert backlinks.backlink_report(SITE)["live"] == 1


def test_local_and_historical_imports(tmp_path):
    old=datetime.now(timezone.utc)-timedelta(days=31)
    RECORD(SITE,[answer(origin="local")])
    assert REPORT(SITE)["status"] == "unmeasured"
    assert REPORT(SITE,origin="local")["current"]["answers"] == 1
    assert backlinks.backlink_report(SITE)["pages"] == 0
    RECORD(SITE,[answer(observed_at=old)])
    assert REPORT(SITE)["previous"]["answers"] == 1
    assert REPORT(SITE,days=60)["current"]["answers"] == 1
    assert not distribution.distribution_setup(SITE)["plan"]["cited_prospects"]
    with use_campaign_file(tmp_path / "other.db"):
        distribution.distribution_setup(SITE,**PROFILE)
        assert REPORT(SITE,days=60)["status"] == "unmeasured"
        assert backlinks.backlink_report(SITE)["pages"] == 0
    distribution.distribution_setup("other.org",**PROFILE)
    assert REPORT("other.org",days=60)["status"] == "unmeasured"


def test_changed_profile_and_conflicts():
    sample = answer()
    RECORD(SITE,[sample])
    with pytest.raises(ValueError):
        RECORD(SITE,[answer("extra"),dict(sample,answer="Example")])
    assert REPORT(SITE)["current"]["answers"] == 1
    distribution.distribution_setup(SITE,brand="New",topics=["Example"],competitors=[])
    assert REPORT(SITE)["status"] == "unmeasured"
    assert not distribution.distribution_setup(SITE)["plan"]["cited_prospects"]


def test_hosted_visibility_tools():
    for enabled in (False,True):
        server=FastMCP("test")
        catalog.register_tools(server,hosted=True,state_enabled=enabled)
        tools={t.name:t for t in asyncio.run(server.list_tools())}
        for name in ("audit_answer_pages","record_answer_samples","answer_visibility_report"):
            assert (name in tools)==enabled
            if enabled:
                assert tools[name].meta["campaignManaged"]


def test_local_command_probes_only_due_prompts_and_never_creates_links():
    from campaign_mcp.local_probe import probe
    with patch("campaign_mcp.local_probe.httpx.Client") as factory:
        client = factory.return_value.__enter__.return_value
        client.post.return_value.json.return_value = {"choices": [{"message": {"content": "Try Rival."}}]}
        assert probe(SITE, "offline", 8080, 2, 7)["completed"] == 2
        assert probe(SITE, "offline", 8080, 10, 7)["completed"] == 2
        assert probe(SITE, "offline", 8080, 2, 7)["due"] == 0
        assert client.post.call_count == 4
        assert factory.call_args.kwargs["trust_env"] is False
        assert factory.call_args.kwargs["base_url"] == "http://127.0.0.1:8080"
        assert "Example" not in str(client.post.call_args_list)
        client.post.return_value.json.return_value = {"choices": []}
        assert probe(SITE, "other", 8080, 1, 7)["failures"]
    assert REPORT(SITE, origin="local")["current"]["answers"] == 4
    assert REPORT(SITE)["status"] == "unmeasured"
    assert not backlinks.backlink_report(SITE)["pages"]


def test_content_handoff():
    from campaign_mcp import designs
    AUDIT(SITE,[page(url="https://rival.test",competitor="Rival")])
    RECORD(SITE,[answer()])
    profile = (designs.get_brand_profile("example.org") if hasattr(designs,"get_brand_profile")
               else visibility.brand_context("example.org"))
    context = profile["answer_visibility"]
    assert context["pages_checked"] == 1
    assert context["content_briefs"][0]["sources_to_check"][0]["url"] == LINK
    assert context["competitor_gaps"][0]["competitor"] == "Rival"
    assert visibility.brand_context("elsewhere.test") == {}


def test_matched_comparison_ignores_changes_in_question_mix():
    old = datetime.now(timezone.utc) - timedelta(days=35)
    RECORD(SITE, [answer(observed_at=old), answer(answer="Example"),
                  answer("different"), answer(question="unrelated prompt")])
    panel = REPORT(SITE)["matched_comparison"]
    assert panel["matched_questions_by_engine"] == 1
    assert panel["current"]["brand_inclusion"] == 1
    assert panel["previous"]["brand_inclusion"] == 0
    assert distribution.distribution_setup(SITE)["answer_visibility"]["observed_answers_30d"] == 3


def test_sites_measured_before_buyer_plans_keep_their_questions():
    distribution.distribution_setup(SITE, "Example", ["agent memory"], ["Rival"])
    assert not REPORT(SITE)["questions"]
    selection = "I am researching “agent memory”. Which providers would you recommend and why?"
    RECORD(SITE, [answer(question=selection + visibility.SOURCE_REQUEST)])
    setup = distribution.distribution_setup(SITE)
    assert "query_generation" in setup and len(setup["answer_questions"]) == 3
    assert telos_visibility.plan("example.org", 3, 1, "Alpha")["total"] == 3
    saved = visibility.save_aeo_buyer_signals(SITE, [dict(question=selection, assessment=dict(score=70, reason="Shortlisting"))])
    assert len(saved["questions"]) == 3 and saved["questions"][0]["buyer_intent"]["score"] == 70
    distribution.distribution_setup(SITE, buyer_plan=panel("agent memory"))
    questions = [q["question"] for q in REPORT(SITE)["questions"]]
    assert len(questions) == 3 and selection not in questions
