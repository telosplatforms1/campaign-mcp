import os
import threading

import pytest

from campaign_mcp import board_server, community as c

REDDIT = "https://www.reddit.com/r/tools/comments/abc123/how_to_choose/"
QUORA = "https://www.quora.com/How-to-choose"


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "board.db"))

    def client(name, prompt, schema, *, web):
        assert name == "codex"
        if schema["title"] == "Catalog":
            return dict(brand="Example", facts=[dict(claim="Weekend delivery", url="https://example.org/delivery")])
        if web:
            extra = dict(requirement="Saturday delivery", fact_ids=[0], promotion="unknown",
                         provider_requested=True) if schema["title"] == "ProductResults" else {}
            return dict(threads=[dict(question="Which tool should I choose?", url=url,
                        discussion="Some options", reason="Explain pricing", intent="Buying",
                        fit=100, buying=100, visibility=50, gap=100, activity=50, **extra)
                        for url in [REDDIT, QUORA, REDDIT + "?ref=test", "https://example.org"]])
        assert "Humanizer" in prompt
        return dict(answer="Start with your budget.", missing="", strategy="Educational",
                    rationale="General question", disclosure="", fact_ids=[])
    monkeypatch.setattr(c.subscription, "structured", client)


def test_manual(local):
    change = c.Change(action="add", site="", question="How to choose?", url=QUORA)
    assert c.queue(change)["rows"][0]["score"] is None
    assert c.queue(change)["added"] == 0
    change.url = "https://example.org"
    with pytest.raises(c.DraftError):
        c.queue(change)


def test_queue(local):
    search = c.Change(action="search", site="a", client="codex", topics="tools")
    result = c.queue(search)
    assert result["added"] == 2
    assert c.queue(c.Change(action="list", site="b"))["rows"] == []
    row = next(r for r in result["rows"] if r["platform"] == "Reddit")
    assert row["score"] == 85
    edit = c.Change(action="save", site="a", key=row["key"], revision=1, draft="Edited")
    c.queue(edit)
    with pytest.raises(c.DraftError):
        c.queue(edit)
    edit.action = "answer"
    edit.revision = 2
    edit.permalink = QUORA + "/answer/Someone"
    with pytest.raises(c.DraftError):
        c.queue(edit)
    edit.permalink = REDDIT + "xyz123"
    c.queue(edit)
    again = c.queue(search)
    assert again["added"] == 0
    saved = next(r for r in again["rows"] if r["status"] == "Answered")
    assert saved["draft"] == "Edited" and saved["answered_at"]
    assert c.source(QUORA + "/answer/Someone", reply=True)[1] == c.source(QUORA)[1]


@pytest.mark.parametrize("url", ["javascript:alert(1)", "https://quora.com.evil/How-to",
    "https://quora.com@evil.test/How-to", REDDIT + "../redirect", "https://www.reddit.com/login"])
def test_source(url):
    assert c.source(url) is None


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Optional local Chrome test")
def test_board(local, monkeypatch):
    monkeypatch.setattr(c.board_inbox, "profiles", lambda: [{"site": "example.org", "topics": ["tools"]}])
    from playwright.sync_api import sync_playwright, expect
    board = board_server.BoardServer()
    thread = threading.Thread(target=board.run, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.goto(board.link())
            page.get_by_role("link", name="Community Answers").click()
            page.get_by_label("Public topics").fill("tools")
            page.get_by_label("Local client").select_option("codex")
            def click(name):
                page.get_by_role("button", name=name, exact=True).click()
            click("Research product")
            expect(page.get_by_text("Weekend delivery", exact=True)).to_have_count(1)
            page.get_by_label("Search for product recommendations").check()
            click("Find questions")
            expect(page.locator(".community .ws-list details")).to_have_count(2)
            page.get_by_label("Platform", exact=True).select_option("Quora")
            page.locator(".community .ws-list summary").click()
            expect(page.get_by_label("Product matches only")).to_be_checked()
            expect(page.get_by_text("Saturday delivery", exact=True)).to_be_visible()
            click("Draft reply")
            editor = page.get_by_role("textbox", name="Answer draft")
            expect(editor).to_have_value("Start with your budget.")
            editor.fill("My edit")
            click("Save draft")
            expect(page.locator(".community .ws-notice")).to_have_text("Draft saved.")
            page.reload()
            page.set_viewport_size({"width": 390, "height": 844})
            page.locator(".community .ws-list summary").filter(has_text="Quora").click()
            expect(editor).to_have_value("My edit")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            click("Mark answered")
            click("Answered (1)")
            page.locator(".community .ws-list summary").click()
            expect(page.locator(".ca-answer")).to_have_text("My edit")
            click("Restore")
            click("Open (2)")
            page.locator(".community .ws-list summary").first.click()
            click("Dismiss")
            click("Dismissed (1)")
            page.get_by_text("Add a question by link").click()
            page.get_by_label("Question URL").fill("https://www.quora.com/Which-tool-is-best")
            page.get_by_label("Question title").fill("Which tool is best?")
            click("Add question")
            expect(page.get_by_text("Which tool is best?")).to_be_visible()
            browser.close()
    finally:
        board.server.should_exit = True
        thread.join(5)


def test_index_coverage(local, monkeypatch):
    def search(url, key, payload):
        assert payload["search_domain_filter"] == ["quora.com"]
        return {"results": [{"url": QUORA, "title": "How to choose? - Quora"}]}

    def rank(name, prompt, schema, *, web):
        if web:
            raise c.CampaignResearchError("Reddit unavailable")
        return dict(threads=[dict(question="Incorrect title", url=url, discussion="Read it",
                    reason="Explain pricing", intent="Buying", fit=100, buying=100,
                    visibility=100, gap=100, activity=100) for url in (QUORA, QUORA + "-other")])
    monkeypatch.setattr(c.research_sources, "_post", search)
    monkeypatch.setattr(c.subscription, "structured", rank)
    result = c.queue(c.Change(action="search", site="a", topics="tools", client="codex", quora_index="perplexity"))
    assert result["coverage"] == {"Reddit": "Reddit unavailable", "Quora": 1}
    row, = result["rows"]
    assert row["indexed"] and row["score"] == 75 and row["question"] == "How to choose?"


def test_sourced_drafts(local, monkeypatch):
    def call(action, site="example.org", **kw):
        return c.queue(c.Change(action=action, site=site, client="codex", **kw))

    reply = dict(answer="I work at Example. We rent by the hour.", missing="", strategy="Recommendation",
                 rationale="Requested hourly rental", disclosure="I work at Example.", fact_ids=[0])

    def client(name, prompt, schema, *, web):
        if web:
            return dict(brand="Example", facts=[dict(claim="Hourly rental", url=url) for url in
                        ["https://docs.example.org/rent", "https://example.org.evil.com", "https://evil.test@example.org"]])
        return reply
    monkeypatch.setattr(c.subscription, "structured", client)
    assert len(call("research")["products"]["facts"]) == 1
    assert call("list", site="other.org")["products"] == {}
    row, = call("add", question="Where can I rent by the hour?", url=QUORA)["rows"]
    args = dict(key=row["key"], revision=1)
    with pytest.raises(c.DraftError):
        call("draft", **args)
    assert call("draft", **args, affiliated=True)["sources"][0]["url"] == "https://docs.example.org/rent"
    for invalid in (dict(fact_ids=[-1]), dict(fact_ids=[1]), dict(disclosure=""), dict(strategy="Educational")):
        original = reply.copy()
        reply.update(invalid)
        with pytest.raises(c.DraftError):
            call("draft", **args, affiliated=True)
        reply.update(original)


def test_product_discovery(local, monkeypatch):
    site = "example.org"
    search = c.Change(action="search", site=site, topics="flower delivery", client="codex")
    existing = c.queue(search)["rows"]
    for row in existing:
        action = "dismiss" if row["platform"] == "Reddit" else "save"
        c.queue(c.Change(action=action, site=site, key=row["key"], revision=1, draft="My notes"))
    search.product_focus = True
    with pytest.raises(c.DraftError, match="Research the product"):
        c.queue(search)

    def client(name, prompt, schema, *, web):
        if schema["title"] == "Catalog":
            return dict(brand="Example", facts=[dict(claim="Weekend delivery", url="https://example.org/delivery")])
        assert "Weekend delivery" in prompt
        item = dict(question="Which florist delivers on weekends?", discussion="", reason="Weekend service",
                    intent="Buying", fit=100, buying=97, visibility=60, gap=70, activity=50,
                    requirement="Weekend delivery", fact_ids=[0], provider_requested=True, promotion="allowed")
        invalid = [dict(fact_ids=[]), dict(fact_ids=[1]), dict(promotion="restricted"),
                   dict(provider_requested=False), dict(requirement="")]
        return dict(threads=[dict(item, url=REDDIT), dict(item, url=QUORA)] +
                    [dict(item, url=QUORA + "-" + str(i), **kw) for i, kw in enumerate(invalid)])

    monkeypatch.setattr(c.subscription, "structured", client)
    c.queue(c.Change(action="research", site=site, client="codex"))
    result = c.queue(search)
    assert result["coverage"] == {"Reddit": 1, "Quora": 1}
    assert result["added"] == 0
    reddit, quora = result["rows"]
    assert reddit["status"] == "Dismissed"
    assert quora["evidence"][0]["claim"] == "Weekend delivery"
    assert quora["promotion"] == "unknown" and quora["draft"] == "My notes"
    assert c.queue(search)["rows"] == result["rows"]
