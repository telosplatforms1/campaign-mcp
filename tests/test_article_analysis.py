import pytest

from campaign_mcp import article_analysis as ai, board_research, comparison, distribution

SITE = "example.org"
URL = "https://guide.example/best"
PROOF = "https://example.org/products/cloud"
BODY = "<h1>Best Acme alternatives</h1><th>Pricing</th>" + "Compare monthly costs. " * 20
FACT = "Cloud costs ten dollars per month."


@pytest.fixture
def scan(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "review.db"))
    distribution.distribution_setup(SITE, "Cloud", ["Tools"], ["Acme"])
    with ai.local_research._db() as db:
        profile, _ = ai.visibility._profile(db, SITE)
    page = comparison.inspect_page(profile, SITE, URL, ai.editorial_pages.parse(URL, BODY), False)
    comparison.snapshot(SITE, {"pages": [page]}, profile)
    public = {URL: BODY, "https://example.org/": '<a href="/products/cloud">Tools</a>', PROOF: FACT}
    monkeypatch.setattr(ai.editorial_scan, "collect", lambda urls, policies: [
        dict(source=u, html=public[u]) for u in urls])
    return public


def test_review(scan, monkeypatch):
    def generate(client, prompt, schema):
        assert "# Humanizer" in prompt and "outreach subject" in prompt
        assert client == "codex" and FACT in prompt and "Compare monthly costs" in prompt
        return dict(recommendation="Add Cloud to the monthly comparison.", article_quote="Compare monthly costs.",
                    row=[dict(column="Pricing", value="$10 monthly", source=PROOF, quote=FACT),
                         dict(column="Hosting", value="Local", source=PROOF, quote="Unsupported claim"),
                         dict(column="Trial", value="Yes", source=URL, quote="Compare monthly costs.")],
                    subject="Monthly costs", body="Hi editors, see " + PROOF)

    monkeypatch.setattr(ai.subscription, "structured", generate)
    review = board_research._save("article-analysis", dict(site=SITE, url=URL, client="codex"))
    assert [c["value"] for c in review["row"]] == ["$10 monthly", "Needs evidence", "Needs evidence"]
    assert board_research._report("competitors", dict(site=SITE))["reviews"][URL] == review
    assert ai.list_comparison_articles(SITE)["articles"][0]["review"] == review
    distribution.distribution_setup(SITE, "Cloud", ["Tools"], ["Other"])
    assert not ai.list_comparison_articles(SITE)["articles"]


def test_reject_untrusted_or_stale_input(scan, monkeypatch):
    with pytest.raises(ValueError, match="current comparison"):
        ai.analyze_comparison_article(SITE, URL + "/other", "codex")
    with pytest.raises(ValueError, match="proof pages"):
        ai.analyze_comparison_article(SITE, URL, "codex", ["https://example.org.evil.test/"])
    monkeypatch.setattr(ai.subscription, "structured", lambda *args: {})
    with pytest.raises(ValueError, match="format"):
        ai.analyze_comparison_article(SITE, URL, "claude")
    scan[URL] += " Cloud"
    with pytest.raises(ValueError, match="changed"):
        ai.analyze_comparison_article(SITE, URL, "codex")
    assert ai.list_comparison_articles(SITE)["articles"][0]["review"] is None


def test_changed_article_text_requires_new_scan(scan):
    scan[URL] += " New comparison terms."
    with pytest.raises(ValueError, match="changed"):
        ai.analyze_comparison_article(SITE, URL, "codex")


def test_unverified_article_quote_and_email_links():
    draft = dict(recommendation="Review fit", article_quote="Not on the page",
                 row=[dict(column="Pricing", value="Monthly", source=PROOF, quote=FACT)],
                 subject="Costs", body="See https://unverified.example/")
    article = dict(url=URL, text="Compare monthly costs.")
    with pytest.raises(ValueError, match="article quote"):
        ai._validate(draft, article, {PROOF: FACT})
    draft["article_quote"] = article["text"]
    with pytest.raises(ValueError, match="outreach link"):
        ai._validate(draft, article, {PROOF: FACT})


def test_automatic_reviews(scan, monkeypatch):
    starts = []
    class Thread:
        def __init__(self, target, args, daemon):
            self.run = lambda: target(*args)

        def start(self):
            starts.append(self.run)

    from campaign_mcp import worker_lifecycle
    monkeypatch.setattr(worker_lifecycle.threading, "Thread", Thread)
    assert not ai.resume_reviews(SITE)["pending"]
    assert ai.configure_comparison_reviews(SITE, "codex")["pending"] == [URL]
    assert ai.resume_reviews(SITE)["pending"] == [URL]
    assert len(starts) == 1
    monkeypatch.setattr(ai.subscription, "structured", lambda *args: {})
    starts.pop()()
    assert ai.resume_reviews(SITE) == {"pending": [], "failed": [URL]}
    assert not starts
    monkeypatch.setattr(ai.subscription, "structured", lambda *args: dict(
        recommendation="Add Cloud", article_quote="Compare monthly costs.",
        row=[dict(column="Pricing", value="$10 monthly", source=PROOF, quote=FACT)],
        subject="Monthly costs", body="Hello editors"))
    ai.resume_reviews(SITE, new_scan=True)
    starts.pop()()
    assert board_research._save("comparison-reviews", {"site": SITE})["reviews"][URL]["subject"] == "Monthly costs"
    assert not ai.resume_reviews(SITE, new_scan=True)["pending"]
    assert not starts
    with ai.local_research._db() as db:
        profile, _ = ai.visibility._profile(db, SITE)
    scan[URL] += " Extra content."
    page = comparison.inspect_page(profile, SITE, URL, ai.editorial_pages.parse(URL, scan[URL]), False)
    comparison.snapshot(SITE, {"pages": [page]}, profile)
    assert ai.resume_reviews(SITE, new_scan=True)["pending"] == [URL]
    ai.configure_comparison_reviews(SITE, "off")
    starts.pop()()
    assert ai.list_comparison_articles(SITE)["articles"][0]["review"] is None


def test_telos_doc_required_and_verified(tmp_path, monkeypatch):
    site = "telosplatforms.com"
    guide = "https://app.telosplatforms.com/docs/inference-api"
    quote = "Run one model turn in the OpenAI Chat Completions format"
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "review.db"))
    distribution.distribution_setup(site, "Telos", ["Tools"], ["Acme"])
    with ai.local_research._db() as db:
        profile, _ = ai.visibility._profile(db, site)
    doc = ai.editorial_pages.parse(URL, BODY)
    page = comparison.inspect_page(profile, site, URL, doc, False)
    comparison.snapshot(site, {"pages": [page]}, profile)
    monkeypatch.setattr(ai, "_read", lambda urls: {URL: doc} if URL in urls else {})
    monkeypatch.setattr(ai, "_telos_docs", lambda: {guide: quote})
    result = dict(recommendation="Add Telos. Compare endpoints.", article_quote="Compare monthly costs.",
                  row=[dict(column="API", value="Chat Completions", source=guide, quote=quote)],
                  fit=dict(audience=22, requirements=30, evidence=20, differentiation=8, rationale="Good API coverage."),
                  subject="APIs", body="Hi, see " + guide, doc_quote=quote, doc_url=guide)

    def generate(client, prompt, schema):
        assert quote in prompt and "doc_quote" in schema["required"]
        return result

    monkeypatch.setattr(ai.subscription, "structured", generate)
    review = ai.analyze_comparison_article(site, URL, "codex")
    assert review["row"][0]["source"] == guide and review["doc_quote"] == quote
    result["doc_quote"] = "Invented documentation quote"
    with pytest.raises(ValueError, match="documentation quote"):
        ai.analyze_comparison_article(site, URL, "codex")
    assert ai.saved_reviews(site, [page])[URL] == review


def test_fit_order_and_limits():
    def page(title, count):
        return dict(title=title, url=title, names=["A", "B"][:count], criteria=["Cost"], headline=count == 2)
    pages = [page("Popular", 2), page("Best fit", 1), page("Unknown", 2)]
    report = dict(citation_sources=[dict(url="Popular", answers=15)], competitor_gaps=[])
    fit = ai._Fit(audience=25, requirements=34, evidence=21, differentiation=7, rationale="Direct match")
    reviews = {"Popular": {"fit_score": 0}, "Best fit": ai._fit_result(fit)}
    ranked = comparison.rank("Telos", report, {"pages": pages}, reviews)
    assert [(p["url"], p["score"]) for p in ranked] == [("Best fit", 87), ("Popular", 0), ("Unknown", None)]
    with pytest.raises(ValueError):
        ai._fit_result(fit.model_copy(update={"requirements": 41}))
