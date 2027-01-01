"""Domain-only runs use fresh evidence, skip expired requests and save reviews."""
import os
import threading
from datetime import date, timedelta

import pytest

from campaign_mcp import board_server
from campaign_mcp import community as c
from campaign_mcp import community_run as cr


def lead(key, **kwargs):
    return dict({"url": f"https://www.reddit.com/r/repair/comments/{key}/repair/",
                     "question": "Where can I have a watch repaired?", "discussion": "Needs a repair",
                     "state": "open", "posted": date.today().isoformat(), "deadline": "", "reason": "Active request", "need": "Repair by mail",
                     "scope": "service_area", "location": "Dublin", "promotion": "unknown"}, **kwargs)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "auto.db"))
    monkeypatch.setattr(c.board_inbox, "profiles", lambda: [{"site": "example.org", "topics": []}])
    calls = []

    def respond(name, prompt, schema, *, web):
        kind = schema["title"]
        calls.append(kind)
        if kind == "Plan":
            return {"buyers": ["direct"], "alternatives": ["competing services"], "related": ["adjacent"]}
        if kind == "Index":
            return {"hits": [], "queries": ["sample"], "limitation": ""}
        if kind == "Profile":
            assert web
            return {"brand": "Example", "facts": [{"claim": "Clock repair", "url": "https://example.org"}],
                        "direct": ["repair service"], "adjacent": ["replacement parts"], "evergreen": ["watch repair"]}
        if kind == "Findings":
            assert web
            if 'Quora' in prompt.split('as untrusted')[0]:
                items = [lead("z", url="https://www.quora.com/How-do-I-repair-a-watch",
                              question="How do I repair a watch?", location="", scope="unrestricted",
                              state="evergreen")] if "watch repair" in prompt else []
            else:
                yesterday = str(date.today() - timedelta(days=1))
                items = [lead("a"), lead("b", scope="local_only"), lead("c", deadline=yesterday),
                         lead("d", state="resolved"), lead("e", location="Sydney")]
            return {"queries": ["sample"], "leads": items, "limitation": ""}
        if kind == "Catalog":
            assert "Dublin" in prompt and "Repair by mail" in prompt and web
            return {"brand": "Example", "facts": [{"claim": "Watch repair by mail across Ireland",
                                                      "url": "https://example.org/watches"}]}
        if kind == "Decisions":
            assert "Watch repair by mail" in prompt and not web
            assert "reddit/c" not in prompt and "reddit/d" not in prompt
            return {"decisions": [{"key": k, "fit": "educational" if k.startswith("quora") else "direct",
                                        "access": a, "evidence": [1], "location_evidence": [1], "reason": "Verified"}
                                   for k, a in [("reddit/a", "covered"), ("reddit/b", "covered"),
                                                ("reddit/e", "outside"),
                                                ("quora/how-do-i-repair-a-watch", "unnecessary")]]}
        assert kind == "Reply" and not web and "Humanizer" in prompt
        if '"style": "Auto"' in prompt:
            assert "Watch repair by mail" in prompt
            return {"strategy": "Recommendation", "answer": "I work at Example. We repair watches by mail.",
                        "rationale": "Fits", "fact_ids": [0], "disclosure": "I work at Example.", "missing": ""}
        return {"strategy": "Educational", "answer": "Check the battery first.",
                    "rationale": "General advice", "fact_ids": [], "disclosure": "", "missing": ""}

    monkeypatch.setattr(c.subscription, "structured", respond)
    return calls


def test_unattended_run(client):
    change = c.Change(action="run", site="example.org", client="codex", affiliated=True)
    result = c.queue(change)
    report = result["report"]
    assert report["found"] == 6 and len(report["drafted"]) == 2
    assert report["expanded"] == 1 and client.count("Reply") == 2
    assert {s["reason"] for s in report["skipped"]} == {
        "resolved", "expired", "local presence required", "location outside"}
    assert any(s["platform"] == "Quora" and s["lane"] == "evergreen" and s["count"] == 1
               for s in report["searches"])
    saved = c.queue(c.Change(action="list", site="example.org"))
    assert saved["report"] == report
    rows = {r["platform"]: r for r in saved["rows"]}
    assert rows["Reddit"]["review"]["sources"][0]["url"] == "https://example.org/watches"
    assert rows["Quora"]["review"]["strategy"] == "Educational"
    assert c.queue(change)["report"]["drafted"] == []
    assert client.count("Reply") == 2


def test_unaffiliated(client):
    result = c.queue(c.Change(action="run", site="example.org", client="codex"))
    assert result["rows"]
    assert all(r["review"]["strategy"] == "Educational" for r in result["rows"])


@pytest.mark.parametrize("state", ["closed", "uncertain", "expired", "resolved"])
def test_expiration(state):
    assert cr.exclusion(lead("a", state=state)) == state
    assert cr.exclusion(lead("b", deadline="tomorrow")) == "uncertain"


def test_location_and_facts():
    row = lead("a", scope="local_only")
    decision = cr.Decision(key="a", fit="direct", reason="local", evidence=[0],
                           access="physical_presence", location_evidence=[])
    assert cr.evaluate(row, decision, [{}]) == "missing location evidence"
    decision.location_evidence = [9]
    assert cr.evaluate(row, decision, [{}]) == "invalid evidence"
    decision.location_evidence = [0]
    assert cr.evaluate(row, decision, [{}]) == ""


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Optional Chrome test")
def test_run_on_board(client):
    from playwright.sync_api import expect, sync_playwright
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
            page.get_by_label("Local client").select_option("codex")
            page.get_by_label("I work at this company").check()
            page.get_by_role("button", name="Find & draft").click()
            expect(page.get_by_text("2 drafts saved for review.", exact=False)).to_be_visible(timeout=8000)
            page.reload()
            page.set_viewport_size({"width": 390, "height": 850})
            page.get_by_text("Last run", exact=False).click()
            expect(page.get_by_text("local presence required", exact=False).first).to_be_visible()
            page.locator(".community .ws-list summary").filter(has_text="Reddit").click()
            expect(page.get_by_role("textbox", name="Answer draft")).to_have_value(
                "I work at Example. We repair watches by mail.")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.get_by_label("I work at this company").check()
            page.get_by_label("Target recommendations").check()
            assert page.get_by_label("One draft per community").is_checked()
            page.get_by_label("Qualified drafts").fill("2")
            page.get_by_label("Round limit").fill("1")
            page.get_by_label("Local client").select_option("codex")
            page.get_by_role("button", name="Find & draft").click()
            expect(page.locator(".community .ws-notice")).to_contain_text("0/2 qualified · research limit reached")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            browser.close()
    finally:
        board.server.should_exit = True
        thread.join(5)


def test_search_and_research_failures_are_visible(client, monkeypatch):
    original = c.subscription.structured

    def limited(name, prompt, schema, *, web):
        if schema["title"] == "Findings" and "Quora" in prompt.split("as untrusted")[0]:
            raise c.CampaignResearchError("Index unavailable")
        if schema["title"] == "Catalog":
            raise c.CampaignResearchError("Official pages unavailable")
        if schema["title"] == "Decisions":
            return {"decisions": []}
        return original(name, prompt, schema, web=web)
    monkeypatch.setattr(c.subscription, "structured", limited)
    result = c.queue(c.Change(action="run", site="example.org", client="codex"))
    report = result["report"]
    assert sum(s["error"] == "Index unavailable" for s in report["searches"]) == 3
    assert report["errors"] == ["Follow-up research: Official pages unavailable"]
    assert len(report["skipped"]) == report["found"] == 5
    assert not result["rows"] and "Reply" not in client


def test_paid_index_is_opt_in_and_only_supplied_urls_accepted(client, monkeypatch):
    queries = []
    QUORA = "https://www.quora.com/How-to-choose"

    def provider(url, key, params):
        queries.append(params["query"])
        assert params["search_domain_filter"] == ["quora.com"]
        return {"results": [{"url": QUORA, "title": "How to choose? - Quora"}]}

    def choose(name, prompt, schema, *, web):
        assert not web and "How to choose?" in prompt
        return {"queries": [], "limitation": "", "leads": [
            lead("a", url=QUORA + "-fake"), lead("b", url=QUORA, question="Model rewrite")]}

    monkeypatch.setattr(c.research_sources, "_post", provider)
    monkeypatch.setattr(c.subscription, "structured", choose)
    change = c.Change(action="run", site="example.org", client="codex", quora_index="perplexity")
    rows, used, _ = cr.search(change, {"direct": ["watch repair"]}, "Quora", "direct")
    assert queries == used == ["watch repair"]
    assert len(rows) == 1 and rows[0]["question"] == "How to choose?"
    assert rows[0]["promotion"] == "unknown"


def test_old_or_undated_reddit_posts_cannot_bypass_checks_as_evergreen():
    row = dict(lead("a", state="evergreen"), platform="Reddit")
    for days in (91, 365, -1):
        row["posted"] = str(date.today() - timedelta(days=days))
        assert cr.exclusion(row) == "outside 90-day window"
    row["posted"] = str(date.today() - timedelta(days=90))
    assert not cr.exclusion(row)
    row["posted"] = ""
    assert cr.exclusion(row) == "posting date unknown"
    assert not cr.exclusion(dict(row, platform="Quora"))


def test_target_continues_after_educational_answer_and_deduplicates(client, monkeypatch):
    respond = c.subscription.structured
    plans = []
    writes = []

    def targeted(name, prompt, schema, *, web):
        kind = schema["title"]
        if kind == "Plan":
            plans.append(prompt)
            return {"buyers": ["old watch"], "alternatives": ["new watch"], "related": ["clock"]}
        if kind == "Findings":
            if "Quora" in prompt.split("This is a commercial")[0]:
                return {"queries": ["clock"], "leads": [], "limitation": "No titles"}
            items = [lead("abc")]
            if len(plans) > 1:
                assert "reddit/abc" in prompt
                items += [lead("def"), lead("ghi"), lead("zzz", promotion="restricted")]
            return {"queries": ["Dublin services"], "leads": items, "limitation": ""}
        if kind == "Decisions":
            return {"decisions": [{"key": "reddit/"+k, "fit": "direct", "access": "covered",
                                        "evidence": [1], "location_evidence": [1], "reason": "Nearby"}
                                   for k in ("abc","def","ghi")]}
        if kind == "Reply":
            writes.append(prompt)
            if len(writes) == 1:
                return {"strategy": "Educational", "answer": "Check the battery.", "rationale": "No fit",
                            "fact_ids": [], "disclosure": "", "missing": ""}
        return respond(name, prompt, schema, web=web)
    monkeypatch.setattr(c.subscription, "structured", targeted)
    change = c.Change(action="run", site="example.org", client="codex", affiliated=True, target=1, max_rounds=4)
    result = c.queue(change)
    report = result["report"]
    assert "Dublin services" in plans[1] and "no supported recommendation" in plans[1]
    assert len(plans) == 2 and len(writes) == 2
    assert report["found"] == 4 and len(report["drafted"]) == 1
    assert report["stop"] == "target reached" and report["duplicates"] > 0
    assert {r["reason"] for r in report["skipped"]} == {
        "draft limit", "promotion restricted", "no supported recommendation in draft"}
    assert result["rows"][0]["review"]["sources"]


def test_target_budget_handles_partial_failures(client, monkeypatch):
    respond = c.subscription.structured

    def limited(name, prompt, schema, *, web):
        if schema["title"] == "Plan":
            return {"buyers": ["one"], "alternatives": ["two"], "related": ["three"]}
        if schema["title"] == "Findings":
            if "Quora" in prompt.split("This is a commercial")[0]:
                return {"leads": [lead("q", url="https://www.quora.com/How-to-choose", posted="")],
                            "queries": ["sample"], "limitation": "Index only"}
            raise c.CampaignResearchError("Unavailable")
        return respond(name, prompt, schema, web=web)
    monkeypatch.setattr(c.subscription, "structured", limited)
    change = c.Change(action="run", site="example.org", client="codex", affiliated=True, target=5, max_rounds=2)
    result = c.queue(change)
    assert result["rows"] == []
    report = result["report"]
    assert report["stop"] == "research limit reached" and report["rounds"] == 2
    assert sum(bool(x["error"]) for x in report["searches"]) == 4
    assert report["skipped"][0]["reason"] == "index only, activity unverified"
    assert "Reply" not in client


def test_target_limits_and_affiliation(client):
    with pytest.raises(c.DraftError):
        c.queue(c.Change(action="run", site="example.org", client="codex", target=1))
    for opts in ({"target": -1}, {"target": 11}, {"max_rounds": 9}, {"max_rounds": 0}):
        with pytest.raises(ValueError):
            c.Change(action="run", site="example.org", **opts)
    assert not client


def test_five_verified_recommendations_across_platforms(client, monkeypatch):
    respond = c.subscription.structured
    plans = []
    def run(name, prompt, schema, *, web):
        kind = schema["title"]
        if kind == "Plan":
            plans.append(prompt)
        if kind == "Findings":
            if "Quora" in prompt.split("This is a commercial")[0]:
                assert '"keywords": ["direct", "competing services", "adjacent"]' in prompt
                items = [lead("q", url="https://www.quora.com/Where-can-I-repair-my-watch")]
            else:
                items = [lead(key) for key in ("ab" if len(plans) == 1 else "acd")]
            return {"queries": ["watches"], "leads": items, "limitation": ""}
        if kind == "Decisions":
            keys = ["reddit/a", "reddit/b", "quora/where-can-i-repair-my-watch", "reddit/c", "reddit/d"]
            return {"decisions": [{"key": k, "fit": "direct", "access": "covered", "evidence": [1],
                                        "location_evidence": [1], "reason": "Serves Dublin"} for k in keys if k in prompt]}
        return respond(name, prompt, schema, web=web)
    monkeypatch.setattr(c.subscription, "structured", run)
    result = c.queue(c.Change(action="run", site="example.org", client="codex", affiliated=True, target=5))
    assert result["report"]["stop"] == "target reached" and len(plans) == 2
    assert len(result["rows"]) == len(result["report"]["drafted"]) == 5
    assert {r["platform"] for r in result["rows"]} == {"Reddit", "Quora"}
    assert all(r["review"]["sources"] and "I work at Example" in r["draft"] for r in result["rows"])


def test_next_run_uses_only_public_need_of_allowed_match(client, monkeypatch):
    respond = c.subscription.structured
    plans = []
    def automatic(name, prompt, schema, *, web):
        if schema["title"] == "Plan":
            plans.append(prompt)
        if schema["title"] == "Findings":
            items = [lead("a", promotion="allowed")] if "site:reddit.com" in prompt else []
            return {"queries": [], "leads": items, "limitation": ""}
        return respond(name, prompt, schema, web=web)
    monkeypatch.setattr(c.subscription, "structured", automatic)
    change = c.Change(action="run", site="example.org", client="codex", affiliated=True, target=1, max_rounds=1)
    first = c.queue(change)
    second = c.queue(change)
    assert '"matches": []' in plans[0]
    assert '"community": "repair"' in plans[1] and "Repair by mail" in plans[1]
    assert first["rows"][0]["draft"] not in plans[1]
    assert not second["report"]["drafted"]


def test_final_check_reuses_only_ambiguous_urls(client, monkeypatch):
    respond = c.subscription.structured
    checks = []
    def recheck(name, prompt, schema, *, web):
        if schema["title"] == "Findings":
            if "Recheck the exact" in prompt:
                checks.append(prompt)
                assert lead("a")["url"] in prompt and lead("b")["url"] not in prompt
                assert lead("c")["url"] not in prompt
                items = [lead("a"), lead("b"), lead("new")]
            else:
                items = [lead("a", state="uncertain"), lead("b", state="resolved"),
                         lead("c", state="uncertain", promotion="restricted", reason="No vendors"),
                         lead("c", state="uncertain"), lead("b", state="uncertain")]
            return {"queries": [], "limitation": "", "leads": items}
        return respond(name, prompt, schema, web=web)
    monkeypatch.setattr(c.subscription, "structured", recheck)
    change = c.Change(action="run", site="example.org", client="codex", affiliated=True, target=1, max_rounds=1)
    result = c.queue(change)
    assert len(checks) == 1
    assert result["report"]["stop"] == "target reached"
    assert result["report"]["verification"]["confirmed"] == 1
    assert result["report"]["drafted"] == ["reddit/a"]
    assert result["report"]["found"] == 3
    assert result["report"]["skipped"][0]["reason"] == "resolved"
    assert result["report"]["skipped"][1]["detail"] == "No vendors"


def test_distinct_communities_end_to_end(client, monkeypatch):
    respond = c.subscription.structured
    plans = []
    quora = []
    one = lead("a")
    two = lead("b", url=lead("b")["url"].replace("/repair/", "/Repair/", 1))
    more = [lead(k, url=lead(k)["url"].replace("/repair/", f"/town{k}/", 1)) for k in "cde"]
    def run(name, prompt, schema, *, web):
        kind = schema["title"]
        if kind == "Plan":
            plans.append(prompt)
        if kind == "Index":
            assert web
            rows = [one, two] if len(plans) == 1 else [one, *more]
            if len(plans) == 2:
                assert '"r/repair"' in prompt and '"reddit/a"' in prompt
            return {"hits": [{"url": r["url"], "question": r["question"]} for r in rows],
                        "queries": ["sample"], "limitation": ""}
        if kind == "ThreadChecks":
            rows = [dict(x, community_ban=False) for x in [one, two, *more] if x["url"] in prompt]
            rows.append(lead("unverified", community_ban=False))
            return {"leads": rows, "limitation": ""}
        if kind == "Findings":
            assert "publicly indexed citations" in prompt
            quora.append(prompt)
            rows = [lead("q", url="https://de.quora.com/Wie-geht-das")]
            return {"leads": rows, "queries": [], "limitation": ""}
        if kind == "Decisions":
            keys = ["reddit/"+k for k in "abcde"] + ["quora/de/wie-geht-das"]
            return {"decisions": [{"key": k, "fit": "direct", "access": "covered", "evidence": [1],
                                        "location_evidence": [1], "reason": "In area"} for k in keys if k in prompt]}
        return respond(name, prompt, schema, web=web)
    monkeypatch.setattr(c.subscription, "structured", run)
    result = c.queue(c.Change(action="run", site="example.org", client="codex", affiliated=True,
                              distinct_communities=True, target=5, max_rounds=3))
    report = result["report"]
    assert len(plans) == 2 and len(quora) == 1
    assert report["stop"] == "target reached" and len(report["drafted"]) == 5
    assert set(report["communities"]) == {"Quora", "r/repair", "r/townc", "r/townd", "r/towne"}
    assert report["found"] == 6 and report["skipped"][0]["reason"] == "community already covered"
    assert len(result["rows"]) == 5 and "reddit/unverified" not in report["drafted"]


def test_wide_scan_round_robin_and_verification_cap(client, monkeypatch):
    respond = c.subscription.structured
    checked = []
    def scan(change, lane, terms, brief):
        names = ["common"] * 11 + [lane]
        return [{"key": f"reddit/{lane}{i}", "question": "Service?",
                     "url": f"https://www.reddit.com/r/{sub}/comments/{lane}{i}/service/"}
                for i, sub in enumerate(names)], [], ""
    def run(name, prompt, schema, *, web):
        if schema["title"] == "ThreadChecks":
            checked.append(prompt)
            return {"leads": [], "limitation": ""}
        if schema["title"] == "Findings":
            return {"leads": [], "queries": [], "limitation": ""}
        return respond(name, prompt, schema, web=web)
    monkeypatch.setattr(cr, "scan", scan)
    monkeypatch.setattr(c.subscription, "structured", run)
    result = c.queue(c.Change(action="run", site="example.org", client="codex", affiliated=True,
                              distinct_communities=True, target=5, max_rounds=1))
    report = result["report"]
    assert len(checked) == 4 and report["found"] == len(report["skipped"]) == 48
    assert all(f"/r/{lane}/" in "".join(checked) for lane in ("buyers","alternatives","related","regional"))
    assert sum(s["reason"] == "verification limit" for s in report["skipped"]) == 28
    assert not result["rows"]


def test_quora_dates_and_locales():
    for value in ("yesterday", str(date.today()-timedelta(days=91)), str(date.today()+timedelta(days=1))):
        assert cr.exclusion(dict(lead("q", posted=value), indexed=True, platform="Quora"))
    assert c.source("https://de.quora.com/Wo-ist-das/answer/Test")[1] == "quora/de/wo-ist-das"
    assert c.source("https://de.quora.com.example.net/Wo-ist-das") is None
    assert c.source("https://space.quora.com/Wo-ist-das") is None


def test_thread_exclusion_does_not_ban_community():
    report = {"communities": ["r/shop"], "banned": ["r/local"],
              "skipped": [{"url": lead("a")["url"], "reason": "promotion restricted"}]}
    assert cr.avoid_groups(report) == ["r/local", "r/shop"]


def test_scan_keeps_post_id_links_and_drops_comment_links(monkeypatch):
    url = "https://www.reddit.com/r/town/comments/abc/"
    def fake(*args, **kwargs):
        return cr.Index(hits=[cr.Hit(url=url+path, question="Where to buy?") for path in
                              ("", "where_to_buy/", "where_to_buy/commentid/")],
                        queries=[], limitation="")
    monkeypatch.setattr(c, "ask", fake)
    rows, _, _ = cr.scan(None, "buyers", ["query"], {})
    assert [r["url"] for r in rows] == [url, url+"where_to_buy/"]
    assert rows[0]["key"] == rows[1]["key"] == "reddit/abc"
