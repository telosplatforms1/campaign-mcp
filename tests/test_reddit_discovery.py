import json
import os
import threading
import time
from datetime import date, timedelta

import httpx
import pytest
from pydantic import ValidationError

from campaign_mcp import board_server
from campaign_mcp import community as c
from campaign_mcp import reddit_data as api
from campaign_mcp import reddit_discovery as rd
from campaign_mcp import reddit_search as rs
from campaign_mcp import reddit_watch as watch
from campaign_mcp.storage import database


def change(**kw):
    return c.Change(action="run", platform="reddit", site="example.org", client="codex", max_rounds=1, **kw)


def item(k, group="repair"):
    return {
        "url": f"https://www.reddit.com/r/{group}/comments/{k}/question/",
        "question": "Where can I buy a replacement?",
        "need": "Replacement",
        "discussion": "Looking for a supplier",
        "location": "Dublin",
        "scope": "service_area",
        "state": "open",
        "deadline": "",
        "posted": str(date.today()),
        "promotion": "allowed",
        "reason": "Open supplier request",
        "community_ban": False,
        "comment_count": 5,
        "locked": False,
        "archived": False,
        "intent_type": "provider",
        "answer_gap": "missing",
        "comment_url": "",
        "rule_evidence": "Replies allowed when solicited",
    }


@pytest.fixture()
def run(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "test.db"))
    records = [
        item(k, name)
        for k, name in zip(
            "abcdefghi",
            ("Repair", "repair", "town", "gear", "local", "parts", "coffee", "diy", "more"),
            strict=True,
        )
    ]
    records[0].update(answer_gap="partial")
    records[-1].update(community_ban=True)
    records[-2].update(promotion="restricted")
    records[-3].update(locked=True)
    calls = []

    def reply(client, prompt, schema, *, web):
        kind = schema["title"]
        calls.append(kind)
        if kind in {"Profile", "Catalog"}:
            catalog = {
                "brand": "Example",
                "facts": [{"claim": "Replacement in Dublin", "url": "https://example.org/store"}],
            }
            if kind == "Profile":
                catalog.update(direct=["services"], adjacent=["spare parts"], evergreen=["watches"])
            return catalog
        if kind == "Plan":
            return {"audiences": [{"audience": "Owners", "queries": ["repairs"], "communities": ["Repair"]}]}
        if kind == "Index":
            assert "site:reddit.com" in prompt and web
            return {
                "hits": [{"url": r["url"], "question": r["question"]} for r in [*records, records[1]]],
                "queries": ["repair"],
                "limitation": "",
            }
        if kind == "Checks":
            return {"leads": [r for r in records if r["url"] in prompt] + [item("fake")], "limitation": ""}
        if kind == "Decisions":
            return {
                "decisions": [
                    {
                        "key": "reddit/" + k,
                        "fit": "direct",
                        "access": "covered",
                        "evidence": [0],
                        "location_evidence": [0],
                        "reason": "Covered",
                    }
                    for k in "abcdefghi"
                ]
            }
        assert kind == "Reply" and not web
        return {
            "answer": "I work at Example. We have replacements.",
            "missing": "",
            "strategy": "Recommendation",
            "rationale": "Stock",
            "disclosure": "I work at Example.",
            "fact_ids": [0],
        }

    monkeypatch.setattr(c.subscription, "structured", reply)
    return calls


def test_five_ranked_subreddits_no_quora(run):
    result = c.queue(change(affiliated=True))
    report = result["report"]
    assert report["stop"] == "target reached" and len(report["communities"]) == 5
    assert report["found"] == 9 and report["duplicates"] == 1 and len(report["skipped"]) == 4
    assert set(report["drafted"]) == {"reddit/" + k for k in "bcdef"}
    assert all(r["score"] == 100 and r["draft"] for r in result["rows"])
    assert run.count("Reply") == 5
    assert c.queue(change(affiliated=True))["report"]["drafted"] == ["reddit/a"]
    assert c.queue(change(affiliated=True))["report"]["selected"] == []


def test_repeat_history_scoped_by_site_and_provider(run):
    ch = change(affiliated=True)
    result = c.queue(ch)
    saved = rd.history(c._path(), ch)
    assert "reddit/i" in saved["ids"] and "more" in saved["limited"]
    assert not any(row["draft"] in json.dumps(saved) for row in result["rows"])
    assert not rd.history(c._path(), ch.model_copy(update={"site": "another.example"}))
    assert not rd.history(c._path(), change(discovery={"provider": "reddit_api"}))


def test_search_without_drafting(run):
    result = c.queue(change(output={"auto_draft": False, "target_opportunities": 2}))
    assert result["report"]["drafted"] == [] and len(result["rows"]) == 2 and "Reply" not in run


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Optional Chrome test")
def test_reddit_only_board(run, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr(c.board_inbox, "profiles", lambda: [{"site": "example.org", "topics": []}])
    board = board_server.BoardServer()
    thread = threading.Thread(target=board.run, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
            page = browser.new_page()
            page.set_default_timeout(8000)
            page.goto(board.link())
            page.get_by_role("link", name="Community Answers").click()
            page.set_viewport_size({"width": 390, "height": 850})
            page.get_by_label("Local client").select_option("codex")
            page.get_by_label("Discovery mode").select_option("reddit")
            expect(page.get_by_label("Quora search")).to_be_disabled()
            page.get_by_text("Reddit discovery settings").click()
            for provider in ("parallel", "exa", "combined"):
                page.get_by_label("Reddit source").select_option(provider)
                expect(page.get_by_label("Search access")).to_have_value("public")
            page.get_by_label("Reddit source").select_option("parallel")
            page.get_by_label("I work at this company").check()
            for label in ("Demand capture", "Expert participation", "Reputation management", "Search visibility"):
                page.get_by_label(label).check()
                expect(page.get_by_label(label)).to_be_checked()
                page.get_by_label(label).uncheck()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.get_by_label("I have Reddit’s written approval").check()
            page.get_by_role("button", name="Start monitoring").click()
            expect(page.get_by_text("Reddit monitor · every 6h")).to_be_visible()
            page.get_by_role("button", name="Pause monitoring").click()
            expect(page.get_by_role("button", name="Start monitoring")).to_be_visible()
            page.get_by_label("Reddit source").select_option("client")
            expect(page.get_by_label("Search access")).to_be_hidden()
            page.get_by_label("Maximum comments").fill("")
            page.get_by_label("I work at this company").check()
            page.get_by_role("button", name="Find & draft").click()
            expect(page.locator(".community .ws-notice")).to_contain_text(
                "5/5 qualified · target reached", timeout=10000
            )
            page.locator(".community .ws-list summary").first.click()
            expect(page.get_by_text("buyer intent 30", exact=False).first).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            browser.close()
    finally:
        board.server.should_exit = True
        thread.join(5)


@pytest.mark.parametrize(
    "field,value",
    [
        ("locked", True),
        ("archived", True),
        ("promotion", "restricted"),
        ("state", "resolved"),
        ("comment_count", 51),
        ("comment_count", None),
        ("posted", str(date.today() - timedelta(days=31))),
        ("intent_type", "general"),
        ("answer_gap", "answered"),
        ("rule_evidence", ""),
    ],
)
def test_rejections(field, value):
    row = {**item("a"), "platform": "Reddit"}
    assert not rd.rejection(row, change())
    row[field] = value
    assert rd.rejection(row, change())


def test_rank_and_comment_links():
    row = {**item("a"), "fit_type": "direct", "evidence": ["test"], "comment_count": 0}
    rd.rank(row, change(ranking={"engagement": 60}))
    assert row["score"] == 60
    hit = {"key": "reddit/a", "url": row["url"]}
    lead = rd.Observation(**item("a"))
    lead.comment_url = lead.url + "abc/"
    assert rd.as_row(hit, lead, change())["url"] == lead.comment_url
    assert not rd.as_row(hit, lead, change(discovery={"analyze_comments": False}))
    lead.comment_url = item("b")["url"] + "abc/"
    assert not rd.as_row(hit, lead, change())


def test_no_unsupported_automation_or_implicit_provider(run, monkeypatch):
    for param in (
        {"output": {"auto_publish": True}},
        {"filters": {"exclude_locked": False}},
        {"discovery": {"provider": "unknown"}},
    ):
        with pytest.raises(ValidationError):
            change(**param)
    monkeypatch.setattr(api.connector_store, "bundle", lambda p: {})
    with pytest.raises(c.DraftError, match="written approval"):
        c.queue(change(affiliated=True, discovery={"provider": "reddit_api"}))
    assert run == []


def test_finish_reviews_only_incomplete_permitted_threads(run, monkeypatch):
    from campaign_mcp.storage import database

    setup = change(affiliated=True, target=5)
    data = c.queue(setup.model_copy(update={"action": "list"}))
    assert not data["rows"]
    report = {
        "skipped": [],
        "checks": [],
        "selected": [],
        "selected_groups": [],
        "banned": ["blocked"],
        "target": 5,
        "rounds": 1,
        "drafted": [],
        "communities": [],
        "errors": [],
        "expanded": 0,
    }
    for key, why, group in [
        ("a", "verification limit", "Repair"),
        ("b", "uncertain", "blocked"),
        ("c", "promotion restricted", "town"),
        ("d", "resolved", "gear"),
        ("e", "expired", "local"),
    ]:
        rd.record_skip(report, item(key, group), why)
    rd.complete(setup, c._path(), c.product_facts(setup, plan=True), report, rd.Web(setup), lambda _: None)
    assert report["additional_review"]["count"] == 1
    assert report["drafted"] == ["reddit/a"]
    assert len(report["skipped"]) == 4
    with database(c._path()) as db:
        assert db.execute("SELECT count(*) FROM community_answers").fetchone()[0] == 1


def test_adapter_stops_on_rate_limit(monkeypatch):
    monkeypatch.setattr(
        api.connector_store, "bundle", lambda p: {k: "demo" for k in api.connector_store.FIELDS[p]}
    )
    monkeypatch.setattr(api, "_next", 0)
    requests = []

    def limited(url, **kwargs):
        requests.append(url)
        return httpx.Response(429, request=httpx.Request("GET", url))

    monkeypatch.setattr(api.httpx, "get", limited)
    source = api.RedditAPI(change())
    with pytest.raises(c.DraftError, match="429"):
        source.get("/new")
    with pytest.raises(c.DraftError, match="stopped"):
        source.get("/new")
    assert len(requests) == 1


def test_approved_adapter_paging_and_comments(monkeypatch, run):
    token = "fake@example"
    monkeypatch.setattr(
        api.connector_store, "bundle", lambda p: {k: token for k in api.connector_store.FIELDS["reddit_data"]}
    )
    monkeypatch.setattr(api.time, "sleep", lambda _: None)
    monkeypatch.setattr(api, "_next", 0)
    seen = []

    def listing(kind, *items, after=None):
        return {"data": {"children": [{"kind": kind, "data": r} for r in items], "after": after}}

    def get(url, headers, params, **kw):
        assert url.startswith("https://oauth.reddit.com/") and headers["Authorization"] == "Bearer " + token
        seen.append(url)
        post = {
            "id": "a",
            "title": "Where can I buy a replacement?",
            "permalink": "/r/Repair/comments/a/question/",
            "num_comments": 6,
            "created_utc": time.time(),
            "selftext": "repairs",
        }
        if url.endswith("/subreddits/search"):
            data = listing("t5", {"display_name": "repair"})
        elif url.endswith("/about/rules"):
            data = {"rules": [{"short_name": "Stay on topic"}]}
        elif url.endswith("/comments/a"):
            data = [
                listing("t3", post),
                listing("t1", {"id": "xx", "body": "[deleted]", "created_utc": time.time()}),
            ]
        elif url.endswith("/new") or "after" in params:
            data = listing("t3", post)
        else:
            data = listing("t3", after="t3_page")
        return httpx.Response(200, json=data, request=httpx.Request("GET", url))

    monkeypatch.setattr(api.httpx, "get", get)
    result = c.queue(change(affiliated=True, discovery={"provider": "reddit_api"}))
    assert len(result["rows"]) == 1 and result["rows"][0]["comment_count"] == 6, result["report"]
    assert len([u for u in seen if "/r/" in u and u.endswith("/search")]) == 2
    assert "Index" not in run and token not in json.dumps(result)


@pytest.mark.parametrize("provider", ["parallel", "exa", "combined"])
def test_external_indexes(run, monkeypatch, provider):
    seen = []
    monkeypatch.setattr(rs.connector_store, "get", lambda name: pytest.fail("no paid fallback"))

    async def search(name, args):
        seen.append(name)
        if name == "parallel":
            assert args["search_queries"] == ["site:reddit.com repairs"]
        else:
            assert args["includeDomains"] == ["reddit.com"] and args["startPublishedDate"]
        return {
            "results": [
                {"url": item("a", "Repair")["url"] + "?utm_source=test", "title": "Where? : r/repair"},
                {"url": item("b", "repair")["url"], "title": "Other"},
                {"url": "https://www.reddit.com.evil.example/r/repair/comments/5/"},
                {"url": "https://www.reddit.com/r/repair/"},
                {"url": "https://www.quora.com/Some-question"},
                {"url": "https://reddit.com/r/repair/comments/c/question/"},
                {"url": 1},
                None,
            ]
        }

    monkeypatch.setattr(rs, "public_search", search)
    result = c.queue(change(affiliated=True, discovery={"provider": provider}))
    report = result["report"]
    expected = ["parallel", "exa"] if provider == "combined" else [provider]
    assert seen == expected
    assert report["found"] == 3 and report["duplicates"] == 3 * (len(expected) - 1)
    assert report["source_counts"] == dict.fromkeys(expected, 3)
    assert len(result["rows"]) == 1 and result["rows"][0]["sources"] == expected
    assert "Index" not in run and "Checks" in run
    assert "utm_source" not in json.dumps(report)


def test_combined_rate_limit(monkeypatch, run):
    calls = []

    def request(name, args, key):
        calls.append(name)
        if name == "exa":
            raise c.DraftError("rate limit reached")
        return [{"url": item("a", "Repair")["url"]}]

    monkeypatch.setattr(rs, "request", request)
    result = c.queue(
        change(affiliated=True, discovery={"provider": "combined"}).model_copy(update={"max_rounds": 2})
    )
    assert calls == ["parallel", "exa", "parallel"]
    assert result["report"]["errors"] == ["Exa · rate limit reached"]
    assert result["report"]["source_counts"] == {"parallel": 1, "exa": 0}
    assert result["rows"][0]["sources"] == ["parallel"]
    result = c.queue(change(affiliated=True, discovery={"provider": "exa"}))
    assert result["report"]["stop"] == "search providers paused" and not result["report"]["drafted"]


def test_api_opt_in(monkeypatch, run):
    ch = change(affiliated=True, discovery={"provider": "combined", "search_access": "api"})
    monkeypatch.setattr(rs.connector_store, "get", lambda k: "")
    with pytest.raises(c.DraftError, match="Connectors"):
        c.queue(ch)
    assert not run
    monkeypatch.setattr(rs.connector_store, "get", lambda k: "secret-" + k)

    def post(url, *, headers, json, timeout):
        if url == rs.ENDPOINTS["parallel"]:
            assert headers["x-api-key"] == "secret-PARALLEL_API_KEY"
            policy = json["advanced_settings"]["source_policy"]
            assert policy["after_date"] and policy["include_domains"] == ["reddit.com"]
            assert json["mode"] == "fast"
        else:
            assert url == rs.ENDPOINTS["exa"]
            assert headers["x-api-key"] == "secret-EXA_API_KEY"
            assert "textMaxCharacters" not in json
        return httpx.Response(
            200, request=httpx.Request("POST", url), json={"results": [{"url": item("a")["url"]}]}
        )

    monkeypatch.setattr(rs.httpx, "post", post)
    result = c.queue(ch)
    assert result["report"]["source_counts"] == {"parallel": 1, "exa": 1}
    assert "secret-" not in json.dumps(result)


def test_mcp_formats():
    from types import SimpleNamespace

    def result(text, error=False):
        return SimpleNamespace(isError=error, structuredContent=None, content=[SimpleNamespace(text=text)])

    assert rs.decode(result('{"requestId":"1","searchTime":15}'))["results"] == []
    assert rs.decode(result('{"results":[{"url":"a"}]}'))["results"][0]["url"] == "a"
    with pytest.raises(c.DraftError, match="rate limit"):
        rs.decode(result("429 free quota", True))
    assert rs.normalize({"url": "https://reddit.com/r/group/comments/123/"})["question"] == "Reddit thread"


def test_priority_only_reorders_existing_threads(monkeypatch):
    monkeypatch.setattr(c, "ask", lambda *args: rs.Priority(candidates=[2, 2, -1, 800]))
    hits = [{"url": item(k)["url"], "question": k} for k in "abc"]
    result = rs.prioritize(change(), {"catalog": []}, hits, 2)
    assert result == [hits[2], hits[0], hits[1]]


def test_previous_results_get_lower_priority():
    provider = rs.Search(change(discovery={"provider": "parallel"}))
    hits = [{"key": "reddit/a"}, {"key": "reddit/b"}]
    assert provider.prioritize({"previous": {"ids": ["reddit/a"]}}, hits, 1) == hits[::-1]


def test_paid_failure_never_uses_public_search(monkeypatch, run):
    def post(url, **kwargs):
        req = httpx.Request("POST", url)
        return httpx.Response(429, request=req, text="do not log this")

    monkeypatch.setattr(rs.connector_store, "get", lambda key: "private-key")
    monkeypatch.setattr(rs.httpx, "post", post)
    monkeypatch.setattr(rs, "public_search", lambda *args: pytest.fail("no public fallback"))
    result = c.queue(change(affiliated=True, discovery={"provider": "parallel", "search_access": "api"}))
    assert result["report"]["errors"] == ["Parallel · HTTP 429"]
    assert "private-key" not in json.dumps(result)
    assert "do not log" not in json.dumps(result)


def monitored(**kw):
    return change(
        affiliated=True, commercial_approval=True, discovery={"provider": "parallel"}, **kw
    ).model_copy(update={"action": "monitor"})


def test_watch_pauses_without_approval_or_paid_fallback(run):
    ch = monitored()
    for alt in (
        {"commercial_approval": False},
        {"affiliated": False},
        {"client": None},
        {"discovery": c.Discovery(provider="parallel", search_access="api")},
    ):
        with pytest.raises(c.DraftError):
            c.queue(ch.model_copy(update=alt))
    assert not watch.status(ch.site, c._path())["enabled"] and not run


def test_watch_requires_official_citation(monkeypatch):
    candidates = [{"subreddit": g} for g in ("tools", "kit", "abc", "xyz")]

    def check(ch, group):
        return watch.Policies(
            checks=[
                watch.Rules(
                    subreddit=name,
                    decision="allowed",
                    evidence="Vendor replies on request",
                    source=link,
                    scope="specific_thread" if name == "abc" else "requests",
                    thread="",
                )
                for name, link in [
                    ("tools", "https://www.reddit.com/r/tools/about/rules/"),
                    ("kit", "https://reddit.com.evil.example/r/kit/rules"),
                    ("abc", "https://reddit.com/r/abc/"),
                    ("xyz", "https://reddit.com/r/kit/rules"),
                ]
            ]
        )

    monkeypatch.setattr(watch, "check_rules", check)
    result = watch.screen(change(), candidates, lambda s: None)
    assert [p["decision"] for p in result] == ["allowed", "unknown", "unknown", "unknown"]


def test_watch_durable_eligibility_and_dedup(run, monkeypatch):
    ch = monitored()
    groups = {"Repair": "a", "town": "c", "gear": "d", "local": "e", "parts": "f", "blocked": "g"}
    calls = []

    def search(name, args, key):
        assert name == "parallel" and not key
        if args["objective"].startswith("Identify"):
            calls.append("discover")
            return [{"url": f"https://www.reddit.com/r/{g}/"} for g in groups]
        assert "checked" in calls
        g = args["objective"].split("r/")[1].split()[0]
        assert g != "blocked"
        calls.append(g)
        real = next(k for k in groups if k.lower() == g)
        return [{"url": item(groups[real], real)["url"]}] * 5 + [{"url": item("g", "blocked")["url"]}]

    def check(ch, batch):
        calls.append("checked")
        return watch.Policies(
            checks=[
                watch.Rules(
                    subreddit=g,
                    decision="allowed" if g != "blocked" else "restricted",
                    source=f"https://reddit.com/r/{g}/about/rules/",
                    evidence="direct requests",
                    scope="requests",
                    thread="",
                )
                for g in [v["subreddit"] for v in batch]
            ]
        )

    monkeypatch.setattr(watch, "check_rules", check)
    monkeypatch.setattr(watch, "local_index", lambda *args: rd.cr.Index(hits=[], queries=[], limitation=""))
    monkeypatch.setattr(
        watch, "plan", lambda *args: [rd.Audience(audience="Repair", communities=[], queries=["parts"])]
    )
    monkeypatch.setattr(watch, "buyer_queries", lambda *args: {g.lower(): ["parts"] for g in groups})
    monkeypatch.setattr(rs, "request", search)
    assert c.queue(ch)["watch"]["enabled"]
    watch.run_due()
    get = ch.model_copy(update={"action": "list"})
    result = c.queue(get)
    assert len(result["rows"]) == 5, result["watch"]
    assert result["report"]["outside_scope"] == 5
    assert len(result["report"]["eligible"]) == 5 and "blocked" not in calls
    assert calls.count("discover") == 1 and calls.count("checked") == 2
    watch.run_due()
    assert len(calls) == 8
    with database(c._path()) as db:
        db.execute("UPDATE reddit_watches SET due=0")
    watch.run_due()
    repeat = c.queue(get)
    assert (
        repeat["report"]["found"] == 0 and len(repeat["rows"]) == 5 and repeat["report"]["reused_rules"] == 6
    )
    assert calls.count("discover") == 1 and calls.count("checked") == 2
    assert not c.queue(ch.model_copy(update={"action": "pause_monitor"}))["watch"]["enabled"]
    watch.run_due()
    assert len(calls) == 13 and run.count("Reply") == 5


def test_lease_prevents_duplicate_runs_and_pause_cancels_write(run, monkeypatch):
    ch = monitored()
    calls = []

    def intercept(change, path, state, progress, *, commit_guard):
        calls.append(1)
        watch.run_due()
        c.queue(ch.model_copy(update={"action": "pause_monitor"}))
        with database(path) as db:
            commit_guard(db)
        pytest.fail("Should have cancelled")

    monkeypatch.setattr(watch, "cycle", intercept)
    c.queue(ch)
    watch.run_due()
    assert calls == [1] and not watch.status(ch.site, c._path())["enabled"]


def test_private_check_no_eligible_communities(run, monkeypatch):
    ch = change(affiliated=True, discovery={"provider": "parallel", "eligible_first": True})
    monkeypatch.setattr(watch, "discover", lambda *a: [])
    monkeypatch.setattr(watch, "buyer_queries", lambda *a: pytest.fail("no eligible group"))
    obj = c.queue(ch)
    assert obj["report"]["stop"] == "no eligible communities"
    assert not obj["watch"]["enabled"] and not obj["rows"]
    assert "Reply" not in run and "Checks" not in run


def test_watch_rechecks_permission_next_day(run, monkeypatch):
    prior = {
        "subreddit": "parts",
        "decision": "allowed",
        "url": "https://www.reddit.com/r/parts/",
        "audience": "buyers",
    }
    state = {"date": "2001-01-01", "policies": [prior]}
    checked = []

    def screen(change, batch, progress):
        checked.extend(batch)
        return [dict(v, decision="restricted") for v in batch]

    monkeypatch.setattr(watch, "screen", screen)
    monkeypatch.setattr(watch, "discover", lambda *args: [])
    monkeypatch.setattr(watch, "buyer_queries", lambda *args: pytest.fail("expired permission"))
    r = watch.cycle(monitored(), c._path(), state, lambda stage: None)
    assert len(checked) == 1 and not r["eligible"] and state["policies"][0]["decision"] == "restricted"
    assert "decision" not in checked[0]


def test_watch_filters_unconfirmed_replies(monkeypatch):
    items = [
        {"key": "a", "policy": {"scope": "requests"}},
        {"key": "b", "policy": {"scope": "specific_thread"}},
    ]
    rows = [{"key": "a", "promotion": "unknown"}, {"key": "b", "promotion": "allowed", "comment_url": ""}]
    monkeypatch.setattr(rd, "verify", lambda *args: rows)
    skipped = []
    assert not watch.eligible_checks(monitored(), {}, items, lambda row, why: skipped.append(why))
    assert skipped == ["permission not confirmed on thread", "needs an actual buyer comment"]
