from datetime import date, timedelta

import pytest

from campaign_mcp import community as c
from campaign_mcp import reddit_workflows as wf
from campaign_mcp.drafts import DraftError


def settings():
    return c.Change(
        action="run",
        platform="reddit",
        client="codex",
        site="example.org",
        affiliated=True,
        max_rounds=1,
        discovery={
            "provider": "parallel",
            "workflows": list(wf.LABELS),
            "require_seller_permission": True,
        },
    )


def profile():
    return {
        "brand": "Acme",
        "checked": str(date.today()),
        "facts": [
            {
                "claim": "We sell replacement valves.",
                "url": "https://example.org/catalog",
            }
        ],
    }


def hit(key="abc"):
    return {
        "key": "reddit/" + key,
        "url": f"https://www.reddit.com/r/repair{key}/comments/{key}/parts/",
        "question": "Which valve should I buy?",
        "rank": None,
        "query": "",
        "sources": ["Client"],
        "lanes": ["demand"],
    }


def audit(key="abc", **kw):
    return wf.Audit(
        **(
            {
                "key": "reddit/" + key,
                "question": "Which valve should I buy?",
                "posted": str(date.today()),
                "comments": 3,
                "open_thread": True,
                "active_need": True,
                "evergreen": False,
                "discussion": "Needs a replacement",
                "gap": "How to check size",
                "rules_url": f"https://www.reddit.com/r/repair{key}/about/rules/",
                "rules": "Replies allowed by request",
                "participation": True,
                "ai_banned": False,
                "solicited": True,
                "vendor_allowed": True,
                "service_fit": True,
                "brand_question": "",
                "support_allowed": False,
                "expertise": True,
                "facts": [0],
                "reason": "Fits documented use",
            }
            | kw
        )
    ).model_dump()


@pytest.mark.parametrize(
    "opts",
    [
        {"open_thread": False},
        {"participation": False},
        {"ai_banned": True},
        {"facts": []},
        {"facts": [-1]},
        {"gap": ""},
        {"comments": 51},
        {"rules_url": "https://www.reddit.com/r/other/about/rules/"},
        {"active_need": False},
    ],
)
def test_hard_exclusions(opts):
    assert wf.qualify(settings(), profile(), hit(), audit(**opts))[0] is None


def test_modes():
    ch = settings()

    def mode(h=None, **kw):
        row, _ = wf.qualify(ch, profile(), h or hit(), audit(**kw))
        return row and row["workflow"]

    assert mode() == "demand"
    assert mode(vendor_allowed=False) == "expert"
    assert mode(service_fit=False) == "expert"
    assert (
        mode(brand_question="Does Acme accept returns?", support_allowed=True)
        == "reputation"
    )
    old = str(date.today() - timedelta(days=120))
    assert not mode(posted=old, evergreen=True)
    assert (
        mode(
            dict(hit(), rank=2, query="valve compatibility"), posted=old, evergreen=True
        )
        == "visibility"
    )
    ch.discovery.workflows = ["demand"]
    assert not mode(vendor_allowed=False)
    assert not mode(service_fit=False)
    ch.affiliated = False
    assert not mode()


def test_queue(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "test.db"))
    monkeypatch.setattr(c, "product_facts", lambda *a, **kw: profile())
    monkeypatch.setattr(
        wf,
        "collect",
        lambda *args: {"hits": [hit(k) for k in "aabcd"], "searches": [], "errors": []},
    )

    def checks(*args):
        results = [
            audit("a"),
            audit("b", vendor_allowed=False),
            audit("c", brand_question="Acme?", support_allowed=True),
            audit("d", participation=False),
        ]
        return {
            "audit": {r["key"]: r for r in results},
            "attempted": [r["key"] for r in results],
            "errors": [],
        }

    monkeypatch.setattr(wf, "verify", checks)
    monkeypatch.setattr(
        c,
        "compose",
        lambda change, *args: (
            {"draft": "Check the size.", "strategy": "Educational", "sources": []}
            if change.style == "Educational"
            else {
                "draft": "I work at Acme. We sell valves.",
                "strategy": "Recommendation",
                "sources": profile()["facts"],
            }
        ),
    )
    monkeypatch.setattr(
        c,
        "ask",
        lambda *args: wf.Support(
            answer="I work at Acme. We stock valves.",
            disclosure="I work at Acme.",
            missing="",
            strategy="Support",
            fact_ids=[0],
            rationale="Factual",
        ),
    )
    ch = settings()
    result = c.queue(ch)
    assert len(result["rows"]) == 3
    assert result["report"]["workflow_counts"] == {
        "demand": 1,
        "expert": 1,
        "reputation": 1,
        "visibility": 0,
    }
    assert result["report"]["recommendations"] == 1
    assert result["report"]["duplicates"] == 1
    assert not result["watch"]["enabled"]
    assert not c.queue(ch)["report"]["selected"]


def test_bad_config():
    ch = settings()
    ch.discovery.provider = "exa"
    with pytest.raises(DraftError, match="Parallel"):
        wf.run(ch, None, {}, print)


def test_visibility_preserves_absolute_rank(monkeypatch):
    ch = settings()
    ch.discovery.workflows = ["visibility"]
    monkeypatch.setattr(
        wf,
        "plan",
        lambda *args: {"visibility": ["valve repair", "site:reddit.com products"]},
    )

    def public(name, args, key):
        assert name == "parallel" and key is None
        assert args["search_queries"] == ["valve repair"]
        return (
            [{"url": "https://example.org"}] * 5
            + [{"url": hit()["url"], "title": "Which valve?"}] * 5
            + [{"url": hit("b")["url"]}]
        )

    monkeypatch.setattr(wf.rs, "request", public)
    data = wf.collect(ch, profile(), [], lambda msg: None)
    assert len(data["hits"]) == 1
    assert data["hits"][0]["rank"] == 6
    assert data["hits"][0]["query"] == "valve repair"


def test_declines_unsupported_recommendation_and_hidden_brand(monkeypatch):
    ch = settings()
    for vendor, answer in [(True, "Check the size"), (False, "Try ACME")]:
        row, _ = wf.qualify(ch, profile(), hit(), audit(vendor_allowed=vendor))
        monkeypatch.setattr(
            c,
            "compose",
            lambda *a, draft=answer: {
                "draft": draft,
                "strategy": "Educational",
                "sources": [],
            },
        )
        with pytest.raises(DraftError):
            wf.compose(ch, row, profile())


def demand_settings():
    ch = settings()
    ch.discovery.workflows = ["demand"]
    return ch


def test_demand_discovery_merges_buyer_comment(monkeypatch):
    from campaign_mcp import reddit_demand as demand

    ch = demand_settings()
    monkeypatch.setattr(demand, "plan", lambda *a: [("buyers", ["replacement parts"])])

    def indexed(name, args, key):
        assert (
            name == "parallel"
            and key is None
            and " after:" in args["search_queries"][0]
        )
        return [{"url": hit()["url"], "title": "Workshop"}]

    monkeypatch.setattr(demand.rs, "request", indexed)

    def client(*args):
        return demand.cr.Index(
            hits=[{"url": hit()["url"] + "mno/", "question": "Which valve works?"}],
            queries=["valves"],
            limitation="",
        )

    monkeypatch.setattr(demand, "search", client)
    monkeypatch.setattr(demand, "invitations", client)
    data = wf.collect(ch, profile(), [], lambda s: None)
    assert len(data["hits"]) == 1
    assert data["hits"][0]["url"].endswith("/mno/")
    assert set(data["hits"][0]["sources"]) == {"Client", "Parallel", "Invitations"}
    ch.discovery.analyze_comments = False
    assert (
        wf.collect(ch, profile(), [], lambda s: None)["hits"][0]["url"] == hit()["url"]
    )


def test_demand_scoped_fallback(monkeypatch):
    from campaign_mcp import reddit_demand as demand

    def ask(ch, prompt, schema, **kwargs):
        if schema is demand.LocalPlan:
            return schema(groups=[{"community": "repairabc", "terms": ["parts"]}])
        return schema(
            hits=[
                {"url": hit(k)["url"], "question": "Where can I buy?"}
                for k in ("abc", "def")
            ],
            queries=["parts"],
            limitation="",
        )

    monkeypatch.setattr(c, "ask", ask)

    def limited(*args):
        raise DraftError("rate limit reached")

    monkeypatch.setattr(demand.rs, "request", limited)
    data = demand.local(demand_settings(), profile(), [], lambda s: None)
    assert data["errors"] == ["rate limit reached"]
    assert [h["key"] for h in data["hits"]] == ["reddit/abc"]


def test_demand_never_reuses_grant():
    from campaign_mcp import reddit_demand as demand

    ch = demand_settings()
    prior = {
        "date": str(date.today()),
        "platform": "reddit",
        "policies": [
            {"decision": "allowed", "subreddit": "repairabc"},
            {"decision": "unknown", "subreddit": "town"},
        ],
    }
    assert demand.prior_communities(ch, prior) == ["repairabc"]
    prior["date"] = str(date.today() - timedelta(days=1))
    assert not demand.prior_communities(ch, prior)
    row, why = wf.qualify(ch, profile(), hit(), audit(vendor_allowed=False))
    assert not row and why == "seller reply not authorized"


def test_demand_expansion_no_ban_override(monkeypatch):
    ch = demand_settings()
    candidates = [hit("abc"), hit("def")]
    for h in candidates:
        h["sources"] = ["Invitations"]
    checks = {
        "audit": {
            "reddit/abc": audit(service_fit=False),
            "reddit/def": audit("def", ai_banned=True, service_fit=False),
        },
        "errors": [],
    }

    def inspect(ch, p, batch, *, expanded):
        assert expanded and batch == candidates[:1]
        return wf.Audits(items=[wf.Audit(**audit()), wf.Audit(**audit("def"))])

    monkeypatch.setattr(wf, "inspect", inspect)
    wf.review_expansion(ch, profile(), candidates, checks, lambda s: None)
    assert checks["audit"]["reddit/abc"]["service_fit"]
    assert checks["audit"]["reddit/def"]["ai_banned"]


def test_future_pass_respects_selected_age_and_destination(monkeypatch):
    from campaign_mcp import reddit_demand as demand

    ch = demand_settings()
    ch.discovery.subreddits = ["repairabc"]
    ch.discovery.auto_discover_subreddits = False

    def ask(ch, prompt, schema, **kw):
        assert "before:" in prompt
        return schema(
            hits=[
                {"url": hit(k)["url"], "question": "Where to order in advance?"}
                for k in ("abc", "def")
            ],
            queries=["upcoming"],
            limitation="",
        )

    monkeypatch.setattr(c, "ask", ask)
    assert demand.future(ch, profile(), [], print)["hits"] == []
    ch.filters.max_age_days = 90
    hits = demand.future(ch, profile(), [], print)["hits"]
    assert len(hits) == 1 and hits[0]["future_order"] and hits[0]["key"] == "reddit/abc"


def test_demand_run_falls_back_after_limit(tmp_path, monkeypatch):
    from campaign_mcp import reddit_demand as demand

    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "test.db"))
    monkeypatch.setattr(c, "product_facts", lambda *a, **kw: profile())
    flags = []

    def collect(*args, index=True):
        flags.append(index)
        return {
            "hits": [],
            "searches": [],
            "errors": ["rate limit reached"] if index else [],
        }

    monkeypatch.setattr(demand, "collect", collect)
    monkeypatch.setattr(demand, "local", collect)
    ch = demand_settings()
    ch.max_rounds = 3
    report = c.queue(ch)["report"]
    assert flags == [True, False, False]
    assert report["index_paused"]
    assert report["recommendations"] == 0


def test_demand_second_pass_only_unreviewed(tmp_path, monkeypatch):
    from campaign_mcp import reddit_demand as demand

    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "test.db"))
    monkeypatch.setattr(c, "product_facts", lambda *a, **kw: profile())
    monkeypatch.setattr(
        demand,
        "collect",
        lambda *a: {"hits": [hit("abc"), hit("def")], "searches": [], "errors": []},
    )
    monkeypatch.setattr(
        c,
        "ask",
        lambda *a: demand.Remaining(
            keys=["reddit/abc", "reddit/def", "reddit/unknown"]
        ),
    )
    calls = []

    def check(change, p, items, progress):
        calls.append([i["key"] for i in items])
        key = items[0]["key"]
        return {
            "attempted": [key],
            "audit": {
                key: audit(key.split("/")[1], vendor_allowed=key == "reddit/def")
            },
            "errors": [],
        }

    monkeypatch.setattr(wf, "verify", check)
    monkeypatch.setattr(
        c,
        "compose",
        lambda *a: {
            "strategy": "Recommendation",
            "draft": "I work for Acme and we sell replacement valves.",
            "sources": profile()["facts"],
        },
    )
    result = c.queue(demand_settings())
    assert calls == [["reddit/abc", "reddit/def"], ["reddit/def"]]
    assert result["report"]["recommendations"] == 1
    assert result["report"]["selected"] == ["reddit/def"]
    assert not result["watch"]["enabled"]


def test_private_fit_ignores_permission_and_keeps_purchase_gates():
    ch = demand_settings()
    ch.discovery.require_seller_permission = False
    scores = []
    for fields in (
        {"vendor_allowed": True},
        {"vendor_allowed": False},
        {"ai_banned": True},
        {"participation": False},
        {"rules_url": ""},
    ):
        row, why = wf.qualify(ch, profile(), hit(), audit(**fields))
        assert not why and row["private_review"] and row["promotion"] == "unknown"
        scores.append(row["score"])
    assert len(set(scores)) == 1
    for fields in (
        {"active_need": False},
        {"solicited": False},
        {"service_fit": False},
        {"open_thread": False},
        {"gap": ""},
        {"facts": []},
        {"posted": str(date.today() - timedelta(days=91))},
    ):
        assert wf.qualify(ch, profile(), hit(), audit(**fields))[0] is None


@pytest.mark.parametrize(
    ("seller", "ai", "status"),
    [
        ("allowed", "no_ban_found", "allowed"),
        ("allowed", "unknown", "unknown"),
        ("allowed", "prohibited", "restricted"),
        ("conditional", "no_ban_found", "conditional"),
        ("restricted", "limited", "restricted"),
        ("unknown", "no_ban_found", "unknown"),
    ],
)
def test_private_permissions(monkeypatch, seller, ai, status):
    from campaign_mcp import reddit_fit as fit

    row = hit()
    data = fit.Policy(
        seller=seller,
        ai=ai,
        source=audit()["rules_url"],
        evidence="Rule on supplier replies",
    )
    monkeypatch.setattr(c, "ask", lambda *a, **kw: data)
    fit.annotate(settings(), row)
    assert row["reply_permission"] == status
    assert row["private_only"] == (status != "allowed")
    data.source = "https://www.reddit.com/r/elsewhere/about/rules/"
    fit.annotate(settings(), row)
    assert row["reply_permission"] == "unknown" and not row["rules_url"]


def test_private_queue_retains_draft_when_rules_unavailable(tmp_path, monkeypatch):
    from campaign_mcp import reddit_fit as fit

    ch = demand_settings()
    ch.discovery.require_seller_permission = False
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "test.db"))
    monkeypatch.setattr(c, "product_facts", lambda *a, **kw: profile())
    monkeypatch.setattr(
        wf, "collect", lambda *args: {"hits": [hit()], "searches": [], "errors": []}
    )

    def client(change, prompt, schema, **kwargs):
        if schema is fit.Buyers:
            source = audit(vendor_allowed=False, ai_banned=True)
            source.update(
                buyer_request="A replacement valve", destination="Covered market"
            )
            return fit.Buyers(
                items=[fit.Buyer(**{k: source[k] for k in fit.Buyer.model_fields})]
            )
        if schema is fit.Stores:
            return fit.Stores(stores=[])
        if schema is fit.Policy:
            raise DraftError("Search unavailable")
        assert schema is c.Reply
        return c.Reply(
            answer="I work for Acme. We sell replacement valves.",
            disclosure="I work for Acme.",
            strategy="Recommendation",
            missing="",
            fact_ids=[0],
            rationale="Replacement",
        )

    monkeypatch.setattr(c, "ask", client)
    result = c.queue(ch)
    row = result["rows"][0]
    assert row["draft"] and row["private_only"] and row["reply_permission"] == "unknown"
    assert result["report"]["reply_permissions"]["unknown"] == 1
    assert result["report"]["recommendations"] == 1 and not result["watch"]["enabled"]


def test_private_dates_only_apply_to_exact_thread(monkeypatch):
    from campaign_mcp import reddit_fit as fit

    ch = demand_settings()
    ch.discovery.require_seller_permission = False
    checks = {"audit": {"reddit/abc": audit(posted="")}, "errors": []}
    posted = fit.Posted(
        key="reddit/abc", date_iso=str(date.today()), source=hit("def")["url"]
    )
    monkeypatch.setattr(c, "ask", lambda *a, **kw: posted)
    fit.recover_dates(ch, [hit()], checks, print)
    assert not checks["audit"]["reddit/abc"]["posted"]
    posted.source = hit()["url"] + ".json"
    fit.recover_dates(ch, [hit()], checks, print)
    assert checks["audit"]["reddit/abc"]["posted"] == str(date.today())


def test_storefront_checks_brand_and_listing_host(monkeypatch):
    from campaign_mcp import reddit_fit as fit

    proof = fit.Store(
        market="UK",
        brand="Acme",
        official_page="https://example.org/stores",
        country_link="https://example.co.uk",
        facts=[
            c.Fact(claim="Price", url="https://example.co.uk/product"),
            c.Fact(claim="No", url="https://unrelated.org/product"),
        ],
    )
    monkeypatch.setattr(c, "ask", lambda *a, **kw: fit.Stores(stores=[proof]))
    review = {"k": audit() | {"destination": "UK", "buyer_request": "valves"}}
    assert len(fit.market_catalog(settings(), profile(), review)) == 1
    proof.official_page = "https://example.org.forged.example/stores"
    assert not fit.market_catalog(settings(), profile(), review)


def test_expanded_catalog_cannot_reopen_solved_request(monkeypatch):
    from campaign_mcp import reddit_fit as fit

    ch = demand_settings()
    ch.discovery.require_seller_permission = False
    newly = fit.Match(
        key="reddit/def", facts=[0], gap="Dimensions", reason="Matches dimensions"
    )
    monkeypatch.setattr(
        c,
        "ask",
        lambda *a, **kw: fit.Matches(
            matches=[newly, newly.model_copy(update={"key": "reddit/abc"})]
        ),
    )
    geo = {"destination": "UK", "buyer_request": "valves"}
    checks = {
        "audit": {
            "reddit/abc": audit(active_need=False, service_fit=False) | geo,
            "reddit/def": audit("def", service_fit=False) | geo,
        }
    }
    fit.recheck(ch, profile(), [hit(), hit("def")], checks, print)
    assert checks["audit"]["reddit/def"]["service_fit"]
    assert not checks["audit"]["reddit/abc"]["service_fit"]
