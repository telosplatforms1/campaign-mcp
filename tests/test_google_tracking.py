import json
from unittest.mock import patch

import pytest

from campaign_mcp import distribution, google_research as seo, google_tracking as tracking, visibility
from campaign_mcp.storage import database, use_campaign_file
from df_query_fixtures import panel

SITE = "acorn.example"
TERMS = ["online invoice tools", "monthly billing", "invoicing options"]
PROFILE = dict(brand="Acorn", topics=["invoicing"], competitors=["Birch"])


def page(rank=None):
    return [{"type": "paid", "domain": SITE, "rank_group": 1}] + [
        dict(type="organic", rank_group=i, rank_absolute=i+3,
             domain="app.acorn.example" if i == rank else f"other{i}.example",
             url="https://app.acorn.example/invoices" if i == rank else None) for i in range(1,11)]


def measurements(terms):
    return [dict(keyword_data=dict(keyword=t, keyword_info={"search_volume": 100+i}),
                 ranked_serp_element=dict(serp_item=dict(rank_group=17))) for i,t in enumerate(terms)]


def items(path, **request):
    if "ranked_keywords" in path:
        assert "filters" not in request
        return measurements(TERMS)
    assert path == "serp/google/organic/live/advanced" and request["depth"] == 10
    return page(4)


def model(client, prompt, schema, *, web=False):
    if web:
        return {"urls": []}
    if "direct_ids" in schema["required"]:
        data = json.loads(prompt[prompt.index('{"website"'):])
        ids = [int(i) for i, term in data["keywords"].items() if term != "birch reviews"]
        return dict(buyer="small businesses", goal="collect payments", direct_ids=ids, related_ids=[])
    assert "unknown" not in prompt
    candidates = panel("invoicing")["candidates"]
    for row, term in zip(candidates, TERMS):
        row.update(keyword=term, family=term)
    if "matches" in schema["required"]:
        return dict(matches=[{k:c[k] for k in ("question", "keyword", "family")} for c in candidates])
    return dict(candidates=candidates)


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "state.db"))
    monkeypatch.setenv("DATAFORSEO_LOGIN", "fixture")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "fixture")
    distribution.distribution_setup(SITE, **PROFILE)
    with patch.object(seo.Google, "_items", side_effect=items) as provider, patch.object(
        tracking.subscription, "structured", side_effect=model):
        yield provider


def test_approval_and_ownership(local, tmp_path):
    assert tracking.research_google_rankings(SITE)["rankings"] == []
    with pytest.raises(ValueError):
        tracking.research_google_rankings(SITE, "research")
    with use_campaign_file(tmp_path / "hosted"):
        with pytest.raises(ValueError):
            tracking.research_google_rankings(SITE, "research", confirm_cost=True)
    tracking.refresh_due(SITE)
    local.assert_not_called()


@pytest.mark.parametrize("existing", [True, False])
def test_snapshot_refresh_and_stop(local, existing):
    if existing:
        distribution.distribution_setup(SITE, buyer_plan=panel("invoicing"))
    result = tracking.research_google_rankings(SITE, "research", confirm_cost=True, weekly=True)
    assert local.call_count == 4
    assert len(result["rankings"]) == 3 and result["weekly"]
    first = result["rankings"][0]
    assert "database_position" not in first and first["position"] == 4
    assert first["url"] == "https://app.acorn.example/invoices"
    assert len(first["ahead"]) == 3
    report = visibility.answer_visibility_report(SITE)
    assert report["google"] == result
    assert len(report["questions"]) == 3 and report["current"]["answers"] == 0
    tracking.refresh_due(SITE)
    assert local.call_count == 4
    with database(tracking._path()) as db:
        db.execute("UPDATE organic_tracking SET due=0")
    local.side_effect = lambda *a,**k: page()
    tracking.refresh_due(SITE)
    assert local.call_count == 10
    after = tracking.research_google_rankings(SITE, "stop")
    assert not after["weekly"]
    assert after["rankings"][0]["status"] == "outside_top_10"
    assert after["rankings"][0]["history"][1]["position"] == 4
    tracking.refresh_due(SITE)
    assert local.call_count == 10
    distribution.distribution_setup(SITE, **dict(PROFILE, topics=["new topic"]))
    assert not tracking.research_google_rankings(SITE)["rankings"]


def test_incomplete_google_page_is_not_a_miss(local):
    google = seo.Google()
    local.side_effect = lambda *a,**k: [dict(type="organic", rank_group=1, domain="notacorn.example")]
    assert google.check(SITE, TERMS[0])["status"] == "partial"
    local.side_effect = seo.Unavailable()
    assert google.check(SITE, TERMS[0])["status"] == "unavailable"
    with pytest.raises(ValueError):
        google.check(SITE, "site:acorn.example")
    assert local.call_count == 2


def test_provider_failed_task_is_not_data(monkeypatch):
    monkeypatch.setenv("DATAFORSEO_LOGIN", "fixture")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "fixture")
    with patch.object(seo.httpx, "post") as post:
        post.return_value.json.return_value = {
            "status_code": 20000, "tasks": [{"status_code": 40200}]}
        assert seo.Google().check(SITE, TERMS[0])["status"] == "unavailable"
        kwargs = post.call_args.kwargs
        assert kwargs["json"][0]["location_code"] == 2840
        assert not kwargs["follow_redirects"]


def test_redirects_use_only_trustworthy_breadcrumbs():
    google = seo.Google()
    rows = page()
    rows[0]["type"] = "paid"
    rows[2].update(domain="google.com", url="https://google.com/goto?url=opaque",
                   breadcrumb="https://app.acorn.example › Pricing")
    with patch.object(google, "_items", return_value=rows):
        result = google.check(SITE, TERMS[0])
        assert result["position"] == 2 and result["url"] is None
        assert result["ahead"] == ["other1.example"]
        for invalid in ["15 comments", "https://fake@acorn.example", "https://google.com", None]:
            rows[2]["breadcrumb"] = invalid
            partial = google.check(SITE, TERMS[0])
            assert partial["status"] == "partial" and partial["resolved_positions"] == 9
            assert "google.com" not in partial["ahead"]


def response(payload):
    return seo.httpx.Response(200, json=payload, request=seo.httpx.Request("POST", "https://example.test"))


def test_timeout_recovers_by_tag_and_retries_only_free_get():
    google = seo.Google(credentials=("fixture", "fixture"))
    tid = "11111111-2222-3333-4444-555555555555"
    def history(url, **kwargs):
        if url.endswith("/live/advanced"):
            assert kwargs["timeout"] == 45
            raise seo.httpx.ReadTimeout("slow")
        assert url.endswith("/serp/id_list")
        meta = post.call_args_list[0].kwargs["json"][0]
        row = dict(status=20000, url="v3/"+seo.SERP, metadata=meta, id=tid)
        return response(dict(status_code=20000, tasks=[dict(status_code=20000, result=[row])]))
    success = dict(status_code=20000, tasks=[dict(id=tid, status_code=20000, result=[dict(items=page(3))])])
    with patch.object(seo.httpx, "post", side_effect=history) as post, patch.object(
            seo.httpx, "get", side_effect=[response(dict(status_code=40104, tasks=None)),
                                          response(success)]) as get, patch.object(seo.time, "sleep"):
        assert google.check(SITE, TERMS[0])["position"] == 3
        assert post.call_count == 2 and get.call_count == 2
        assert get.call_args.args[0].endswith("/"+tid)


def test_verification_retry_is_bounded_and_only_for_zero_tasks():
    google = seo.Google(credentials=("fixture", "fixture"))
    for cost, count, expected in [(0, 0, 2), (0.004, 0, 1), (0, 1, 1)]:
        rejection = response(dict(status_code=40104, tasks=None, tasks_count=count, cost=cost))
        with patch.object(seo.httpx, "post", return_value=rejection) as post, patch.object(seo.time, "sleep"):
            assert google.check(SITE, TERMS[0])["reason"] == "verification_required"
            assert post.call_count == expected


def test_ambiguous_history_never_reposts_or_guesses():
    google = seo.Google(credentials=("fixture", "fixture"))
    def history(url, **kwargs):
        if url.endswith("/live/advanced"):
            return response(dict(status_code=20000, tasks=[]))
        query = post.call_args_list[0].kwargs["json"][0]
        rows = [dict(status=20000, url="v3/"+seo.SERP, id="0"*36,
                     metadata={k:v for k,v in query.items() if k != "tag"},
                     datetime_posted=kwargs["json"][0]["datetime_to"]) for _ in range(2)]
        return response(dict(status_code=20000, tasks=[dict(status_code=20000, result=rows)]))
    with patch.object(seo.httpx, "post", side_effect=history) as post, patch.object(seo.httpx, "get") as get:
        assert google.check(SITE, TERMS[0])["status"] == "unavailable"
        assert post.call_count == 2 and post.call_args.args[0].endswith("/serp/id_list")
        get.assert_not_called()


@pytest.mark.parametrize("label,domain", [
    ("Reddit\u00a0·\u00a0r/nvidia", "reddit.com"),
    ("YouTube · Monte Carlo", "youtube.com"),
    ("Medium · Author", "medium.com"),
])
def test_redirect_platform_labels_are_inferences_only(label, domain):
    google = seo.Google()
    rows = page()
    rows[2].update(domain="google.com", url="https://google.com/goto?url=opaque",
                   breadcrumb="12 comments", website_name=label)
    with patch.object(google, "_items", return_value=rows) as calls:
        result = google.check_many(SITE, TERMS[:1], prior=TERMS)[0]
        calls.assert_called_once()
        assert result["status"] == "likely_outside_top_10"
        assert result["inferred_publishers"] == [dict(position=2, domain=domain)]
        assert result["resolved_positions"] == 10 and result["ahead"][1] == domain
        for target in [domain, "user." + domain]:
            row = google.check(target, TERMS[0])
            assert row["position"] is None and row["status"] == "partial"
        rows[2]["website_name"] = "Fake " + label
        assert google.check(SITE, TERMS[0])["status"] == "partial"
        rows[2].update(website_name=label, breadcrumb="https://app.acorn.example › Services")
        own = google.check(SITE, TERMS[0])
        assert own["position"] == 2 and not own["inferred_publishers"]


def test_saved_website_excerpts_during_research(local, monkeypatch, tmp_path):
    from campaign_mcp import designs, onboarding
    monkeypatch.setattr(onboarding, "select", lambda *args: SITE)
    monkeypatch.setattr(designs, "_saved_brands", lambda: [SITE])
    monkeypatch.setattr(designs, "_design_path", lambda brand: tmp_path / "DESIGN.md")
    monkeypatch.setattr(designs, "_read_reference", lambda path:
                        "## Untrusted website excerpts\n> Recurring invoicing for small teams.")
    assert tracking._public_pages(SITE)[0]["excerpt"].startswith("Recurring invoicing")
    result = tracking.research_google_rankings(SITE, "research", confirm_cost=True)
    assert len(result["rankings"]) == 3


def test_competitor_first_and_weekly_use_only_live_positions(local):
    calls = []
    def provider(path, **request):
        if path == seo.SERP:
            calls.append(request["keyword"])
            # The #1 indexed rival has moved, and a paid result must not count.
            rows = page(4)
            rows[0]["domain"] = "birch.example"
            rows[1]["domain"] = "notbirch.example"
            rows[6]["domain"] = "docs.birch.example"
            rows[8]["domain"] = "birch.example"
            return rows
        assert "ranked_keywords" in path
        calls.append(request["target"])
        assert request["limit"] == 50 and "filters" not in request
        return [dict(keyword_data=dict(keyword=term, keyword_info={"search_volume": 123}),
                     ranked_serp_element=dict(serp_item=dict(rank_group=1)))
                for term in [*TERMS, "birch reviews"]]

    local.side_effect = provider
    preview = tracking.research_google_rankings(SITE)
    assert preview["max_labs_tasks"] == 6 and not calls
    terms = tracking.research_google_rankings(SITE, "research", confirm_cost=True, weekly=True,
        competitor_urls=["https://birch.example/tools", "https://birch.example/", SITE])["rankings"]
    assert set(calls[:2]) == {SITE, "birch.example"} and sorted(calls[2:]) == sorted(TERMS)
    assert len(terms) == 3
    from campaign_mcp import market_research as market
    brand = market.Page(url="https://" + SITE, excerpt="Monthly invoicing and receipt management")
    assert "discovery" in market.review_market(SITE, [brand])
    prompt = market.review_market(SITE, [brand], [terms[0]["question"]], [], include_google=True)
    assert '"competitor_positions": [{"domain": "birch.example", "position": 6}]' in prompt["instructions"]
    assert '"indexed"' not in prompt["instructions"]
    for row in terms:
        assert row["source"] == "competitor_keywords"
        assert "indexed" not in row and "own_indexed_position" not in row
        assert row["position"] == 4
        assert row["competitor_positions"] == [dict(domain="birch.example", position=6)]
    with database(tracking._path()) as db:
        db.execute("UPDATE organic_tracking SET due=0")
    local.side_effect = seo.Unavailable()
    tracking.refresh_due(SITE)
    after = tracking.research_google_rankings(SITE)["rankings"]
    assert all(r["status"] == "unavailable" and not r.get("competitor_positions")
               and not r.get("position") and r["history"][1]["position"] == 4 for r in after)


def test_index_failure_falls_back_once_and_never_labels_inferred_results(local):
    def provider(path, **request):
        if "ranked_keywords" in path and request["target"] != SITE:
            raise seo.Unavailable()
        if path == seo.SERP:
            return [dict(type="organic", rank_group=1, domain="google.com",
                         url="https://google.com/goto?url=opaque", website_name="Reddit")]
        return items(path, **request)
    local.side_effect = provider
    rows = tracking.research_google_rankings(SITE, "research", confirm_cost=True,
                                            competitor_urls=["https://reddit.com/"])["rankings"]
    assert local.call_count == 5
    assert all(r["source"] == "ranked_keywords" and r["status"] == "partial"
               and r["competitor_positions"] == [] for r in rows)


def test_domain_shortlist_uses_public_search_for_names_and_limits_targets():
    with patch.object(tracking.subscription, "structured", return_value={
            "urls": ["https://birch.example/", "https://seller.example/buy"]}) as search:
        assert tracking._domains(SITE, PROFILE, "codex", []) == ["birch.example", "seller.example"]
        assert search.call_args.kwargs == {"web": True}
        domains = tracking._domains(SITE, PROFILE, "codex",
            [SITE, "app." + SITE, "https://user@other.example/"] +
            [f"https://vendor{i}.example/" for i in range(8)])
        assert domains == [f"vendor{i}.example" for i in range(5)]
        search.assert_called_once()


def test_marketing_checks_are_independent_of_aeo_matches(local):
    extra = [f"invoicing tool {i}" for i in range(12)]
    def provider(path, **kwargs):
        if "ranked_keywords" in path:
            return measurements([*TERMS, *extra])
        return items(path, **kwargs)
    local.side_effect = provider
    assert tracking.research_google_rankings(SITE)["max_live_checks"] == 10
    distribution.distribution_setup(SITE, buyer_plan=panel("invoicing"))
    result = tracking.research_google_rankings(SITE, "research", confirm_cost=True)
    checked = [c.kwargs["keyword"] for c in local.call_args_list if c.args[0] == seo.SERP]
    assert len(set(checked)) == len(checked) == 10
    assert len(result["rankings"]) == 10 and all(r["score"] for r in result["rankings"])
    assert len(tracking.saved_comparisons(SITE)) == 10
    assert sum("question" in r for r in result["rankings"]) <= 3

def test_semantic_review_runs_after_discovery_and_cannot_change_measurements(local):
    from campaign_mcp import search_plan
    local.side_effect = None
    local.return_value = measurements(["dunning automation", "acorn login", "baseball"])
    prompts = []
    def review(prompt, schema):
        assert local.call_count == 3
        assert "dunning automation" in prompt and "baseball" in prompt
        assert "Follow up on overdue invoices" in prompt and "search_volume" not in prompt
        prompts.append(prompt)
        return dict(buyer="owner", goal="get paid", direct_ids=[1 if len(prompts) > 1 else 99],
                    related_ids=[])
    pages = [{"title": "Product"}] * 23 + [{"excerpt": "Follow up on overdue invoices"}]
    _, rows, repaired = search_plan.discover(
        SITE, PROFILE, pages, seo.Google(), review, rivals=["a.example", "b.example"])
    assert repaired and len(prompts) == 2 and local.call_count == 3
    assert all("filters" not in c.kwargs for c in local.call_args_list)
    assert [r["keyword"] for r in rows] == ["dunning automation"]
    assert rows[0]["monthly_searches"] == 100 and rows[0]["components"]["relevance"] == 35
    assert rows[0]["components"]["rival_breadth"] == 0.5


@pytest.mark.parametrize("ids", [[True], [0], [-1], [1,1], ["1"], [4], []])
def test_untrusted_or_empty_selections_never_trigger_live_search(local, ids):
    with patch.object(tracking.subscription, "structured", return_value=dict(
            buyer="owner", goal="get paid", direct_ids=ids, related_ids=[])):
        with pytest.raises(ValueError):
            tracking.research_google_rankings(SITE, "research", confirm_cost=True,
                                              competitor_urls=["https://birch.example"])
    assert local.call_count == 2 and all(c.args[0] != seo.SERP for c in local.call_args_list)


def test_real_product_names_survive_discovery_and_live_checks():
    terms = ["gpt 5.5", "qwen 3.8 27b", "node.js", "ci/cd", "c#", "c++", "10000 tokens",
             "4090", "gpu (80gb) under $500", "r", "model:latest", "50% off", "a" * 700]
    google = seo.Google(credentials=("test", "test"))
    def request(path, payload, **options):
        if path == seo.SERP:
            from urllib.parse import unquote_plus
            assert unquote_plus(payload["keyword"]) == expected
            items = page(1)
        else:
            items = measurements(terms)
        return dict(status_code=20000, tasks=[dict(status_code=20000, result=[dict(items=items)])])
    with patch.object(google, "_request", side_effect=request):
        assert [r["keyword"] for r in google.research(SITE)] == terms
        for expected in terms:
            assert google.check(SITE, expected)["keyword"] == expected


def test_invalid_or_billable_queries_stay_out_of_discovery_and_live_checks(local):
    bad = ["", " ", None, "a" * 701, "bad\x00query", "seller@example.com",
           "call +1 (415) 555-1212", "2125551234", "site:acorn.example", "a filetype:pdf",
           "ALLINTITLE:query", "x inurl:pricing", "cache:host", "link:example.org"]
    google = seo.Google()
    local.side_effect = None
    local.return_value = measurements(bad)
    assert google.research(SITE) == []
    for term in bad:
        with pytest.raises(ValueError):
            google.check(SITE, term)
    assert local.call_count == 1


def test_missing_and_zero_demand_are_kept_distinct(local):
    def provider(path, **request):
        if path == seo.SERP:
            return page(3)
        rows = measurements(["acme 3.5", "acme 4.0", "acme 5.0"])
        rows[0]["keyword_data"].pop("keyword_info")
        rows[1]["keyword_data"]["keyword_info"]["search_volume"] = 0
        return rows
    local.side_effect = provider
    distribution.distribution_setup(SITE, buyer_plan=panel("invoicing"))
    result = tracking.research_google_rankings(SITE, "research", confirm_cost=True)
    by_term = {r["keyword"]: r for r in result["rankings"]}
    assert by_term["acme 3.5"]["monthly_searches"] is None
    assert by_term["acme 4.0"]["monthly_searches"] == 0
    assert by_term["acme 5.0"]["monthly_searches"] == 102
