from copy import deepcopy
from unittest.mock import Mock

import pytest

from campaign_mcp import catalog, market_research as market, public_report

HOST = "acorn.example"
BRAND = market.Page(url="https://acorn.example/", title="Acorn",
                    excerpt="Turn receipt photos into expense reports on mobile.")
QUESTIONS = ["Which expense apps work on mobile?"]
ASSESSMENT = {
    "campaign": dict(headline="File from the road", audience="Travelling sales reps",
                     contrast="Start with photos instead of bank imports.", channel="Search",
                     test="Upload a receipt", metric="Uploads per visitor", question_id=1, page_id=1,
                     proof="Turn receipt photos into expense reports", rival_ids=[1]),
    "competitors": [dict(source_id=1, pitch="Bank imports", overlap="Expense reporting",
                         proof="bank imports into reports")],
}
RIVAL = market.Page(url="https://birch.example/pricing", title="Birch",
                    excerpt="Turn bank imports into reports for sales reps.")


def areas(prompt):
    assert market.DISCOVERY in prompt
    return {"areas": ["Receipt scanning", "Bank imports", "Expense reports"]}


def test_shared_research(monkeypatch):
    def get(url, **kwargs):
        if url.endswith("robots.txt"):
            return 404, ""
        assert url == RIVAL.url
        return 200, f"<title>Birch</title><main>{RIVAL.excerpt}</main>"
    monkeypatch.setattr("campaign_mcp.editorial_scan._get", get)
    search = Mock(return_value={"sources": [
        BRAND.url, "https://docs.acorn.example", "http://other.example", RIVAL.url,
        "https://www.birch.example/", "https://user@third.example/"]})
    pages = [BRAND.model_dump()]
    rivals = market.discover(HOST, pages, search, ask=areas, questions=QUESTIONS)
    assert [r["url"] for r in rivals] == [RIVAL.url]
    args = (HOST, [BRAND], QUESTIONS)
    assert market.DISCOVERY in market.review_market(*args)["discovery"]
    assert search.call_count == 4 and market.SEARCH_INSTRUCTIONS in search.call_args.args[0]
    evidence = [market.Page(**item) for item in rivals]
    instructions = market.review_market(*args, evidence)["instructions"]
    assert market.WEDGE in instructions
    assert '"actions"' not in instructions
    expected = market.review_market(*args, evidence, ASSESSMENT)
    assert expected["competitors"][0]["domain"] == "birch.example"
    assert expected["page_url"] == BRAND.url
    assert market.evaluate(HOST, pages, rivals, QUESTIONS, ASSESSMENT) == expected
    assert "review_market" in catalog.find_wedge()
    assert "review_market" in catalog.get_started(HOST)


def test_website_and_agent_agree(monkeypatch):
    from types import SimpleNamespace
    questions = QUESTIONS + ["What tools support receipt exports?", "Which apps scan receipts?"]
    selected = [SimpleNamespace(question=q, reason="Research", score=90) for q in questions]
    monkeypatch.setattr(public_report, "plan_checks", lambda *args: (selected, {}, []))
    monkeypatch.setattr(market, "_read", lambda url: RIVAL.model_dump())
    def ask(prompt, search=False):
        if search:
            return dict(question=prompt, answer="See a review.", sources=["https://publisher.example/"])
        if '"areas"' in prompt:
            return areas(prompt)
        assert market.WEDGE in prompt and '"actions"' in prompt
        return dict(ASSESSMENT, actions=["Add pricing", "Show an export", "Show a scan"])
    report = public_report.generate(HOST, {"pages": [BRAND.model_dump()], "read": 1},
                                    ask=ask, search_competitors=lambda prompt: {"sources": [RIVAL.url]})
    assert report["cited"] == 0 and report["total"] == 3
    assert report["campaign"] == market.review_market(HOST, [BRAND], questions, [RIVAL], ASSESSMENT)


@pytest.mark.parametrize("field,value", [
    ("question_id", 0), ("question_id", 2), ("page_id", 2), ("rival_ids", [0]),
    ("rival_ids", [2]), ("proof", "A made up quote"), ("rival_ids", [])])
def test_requires_evidence(field, value):
    data = deepcopy(ASSESSMENT)
    data["campaign"][field] = value
    with pytest.raises(ValueError):
        market.review_market(HOST, [BRAND], QUESTIONS, [RIVAL], data)


def test_invalid_vendor_quote_and_foreign_brand_page():
    data = deepcopy(ASSESSMENT)
    data["competitors"][0]["proof"] = "Free for life"
    with pytest.raises(ValueError, match="first-party"):
        market.review_market(HOST, [BRAND], QUESTIONS, [RIVAL], data)
    with pytest.raises(ValueError):
        market.review_market(HOST, [RIVAL], QUESTIONS)
    with pytest.raises(ValueError):
        market.review_market(HOST, [BRAND], QUESTIONS, [BRAND])


def test_unavailable_vendor(monkeypatch):
    get = Mock(return_value=(200, "User-agent: *\nDisallow: /"))
    monkeypatch.setattr("campaign_mcp.editorial_scan._get", get)
    assert not market.discover(HOST, [], lambda prompt: {"sources": [RIVAL.url]}, ask=areas, questions=QUESTIONS)
    get.assert_called_once()
    data = deepcopy(ASSESSMENT)
    data["competitors"] = []
    data["campaign"]["rival_ids"] = []
    result = market.review_market(HOST, [BRAND], QUESTIONS, [], data)
    assert result["competitors"] == [] and result["contrast"] == ""


def test_agent_tool_registration():
    import asyncio
    import json
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("Research test")
    catalog.register_tools(server, allowed_names=frozenset({"review_market"}))
    args = dict(website=HOST, pages=[BRAND.model_dump()], questions=QUESTIONS)

    async def run():
        res = await server.call_tool("review_market", args)
        return res[1] if isinstance(res, tuple) else json.loads(res[0].text)

    assert market.DISCOVERY in asyncio.run(run())["discovery"]
    args["rival_pages"] = [RIVAL.model_dump()]
    assert market.WEDGE in asyncio.run(run())["instructions"]
    args["assessment"] = ASSESSMENT
    assert asyncio.run(run())["competitors"][0]["domain"] == "birch.example"


def test_categories_ranking_and_replacement(monkeypatch):
    args = HOST, [BRAND], QUESTIONS
    briefs = market.review_market(*args, areas=areas(market.DISCOVERY)["areas"])["briefs"]
    searches = [market.Search(area=a, sources=[f"https://site{i + 3*j}.example/pricing" for j in range(7)])
                for i, a in enumerate(briefs)]
    ranked = [12, 2, 7, 5, 6, 3, 8]
    stage = market.review_market(*args, searches=searches)
    assert len(stage["candidates"]) == 15
    assert "ranked_ids" in stage["ranking"]
    result = market.review_market(*args, searches=searches, ranked_ids=ranked)
    assert [x["domain"] for x in result["finalists"]] == [
        f"site{i-1}.example" for i in ranked[:5]]
    with pytest.raises(ValueError):
        market.review_market(*args, searches=searches, ranked_ids=[-1, 2])
    for invalid in (["-1"], ["2.0"], ["16"], [True]):
        with pytest.raises(ValueError):
            market.shortlist(stage["candidates"], invalid)
    def search(prompt):
        return next(s.model_dump() for s in searches if prompt == briefs[s.area])
    def ask(prompt):
        return {"ranked_ids": list(map(str, ranked))} if "ranked_ids" in prompt else areas(prompt)
    def read(url):
        if url == result["finalists"][0]["url"]:
            return None
        return dict(url=url, title="Vendor", excerpt="Turn bank imports into reports")
    monkeypatch.setattr(market, "_read", read)
    discovered = market.discover(HOST, [BRAND.model_dump()], search, ask=ask, questions=QUESTIONS)
    assert [p["url"] for p in discovered] == [
        c["url"] for c in result["finalists"][1:] + result["backups"][:1]]


def test_partial_search_and_duplicates(monkeypatch):
    def search(prompt):
        if "Receipt scanning" in prompt and "additional" not in prompt:
            raise OSError("Search unavailable")
        return dict(sources=["https://acorn.example/", "https://birch.example/",
                             "https://www.birch.example/pricing", "https://docs.birch.example/"])
    reader = Mock(return_value=RIVAL.model_dump())
    monkeypatch.setattr(market, "_read", reader)
    hits = market.discover(HOST, [BRAND.model_dump()], search, ask=areas, questions=QUESTIONS)
    assert hits == [RIVAL.model_dump()]
    reader.assert_called_once_with("https://birch.example/")


def test_distinct_angle_and_verified_rivals():
    other = RIVAL.model_copy(update={"url": "https://willow.example/"})
    data = deepcopy(ASSESSMENT)
    data["competitors"].append(dict(data["competitors"][0], source_id=2))
    plan = market.review_market(HOST, [BRAND], QUESTIONS, [RIVAL, other], data)
    assert len(plan["competitors"]) == 2
    data["campaign"]["headline"] = "Save up to 90%"
    with pytest.raises(ValueError, match="testable angle"):
        market.review_market(HOST, [BRAND], QUESTIONS, [RIVAL], data)


def test_structured_areas_and_expansion():
    areas = [{"category": "Invoicing", "job": "Collect payment", "alternatives": ["Birch"]},
             {"category": "Expenses"}, "Receipts", "Invoicing"]
    args = HOST, [BRAND], QUESTIONS
    briefs = market.review_market(*args, areas=areas)["briefs"]
    assert len(briefs) == 3 and "Birch" in next(iter(briefs))
    searches = [market.Search(area=a, sources=[RIVAL.url]) for a in briefs]
    extra = market.review_market(*args, searches=searches)["additional_search"]
    assert HOST in extra and "birch.example" in extra


def test_missing_vendor_requires_explicit_exclusion():
    other = RIVAL.model_copy(update={"url": "https://unrelated.example/"})
    args = HOST, [BRAND], QUESTIONS, [RIVAL, other]
    with pytest.raises(ValueError, match="each rival"):
        market.review_market(*args, ASSESSMENT)
    data = dict(ASSESSMENT, excluded=[dict(source_id=2, reason="No related product on this page")])
    assert len(market.review_market(*args, data)["competitors"]) == 1


def test_experiment_must_match_buyer_product():
    other = market.Page(url="https://acorn.example/team", title="Team", excerpt="Invite your team")
    args = HOST, [BRAND, other], QUESTIONS, [RIVAL]
    evidence = ["receipt photos"]
    instructions = market.review_market(*args, question_evidence=evidence)["instructions"]
    assert "Invite your team" not in instructions
    wrong = deepcopy(ASSESSMENT)
    wrong["campaign"].update(page_id=2, proof="Invite your team")
    with pytest.raises(ValueError, match="product evidence"):
        market.review_market(*args, wrong, question_evidence=evidence)
    assert market.review_market(*args, ASSESSMENT, question_evidence=evidence)["page"] == "Acorn"


def test_marketing_next_step_and_legacy_reports():
    args = HOST, [BRAND], QUESTIONS, [RIVAL]
    assert "next_step" in market.review_market(*args)["instructions"]
    assert "next_step" not in market.review_market(*args, ASSESSMENT)
    assessment = deepcopy(ASSESSMENT)
    step = "Offer a receipt scan and measure uploads per visitor."
    assessment["campaign"]["next_step"] = step
    assert market.review_market(*args, assessment)["next_step"] == step
