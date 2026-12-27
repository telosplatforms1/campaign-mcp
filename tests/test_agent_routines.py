import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from df_query_fixtures import panel
from df_release_fixtures import answer, preview, prose, verify

from campaign_mcp import article_gate as gate
from campaign_mcp import distribution, publishing, routines, subscription
from campaign_mcp import routine_content as content
from campaign_mcp import routine_usage as usage

SITE = "example.org"
OTHER = "other.example"


@pytest.fixture(autouse=True)
def day(monkeypatch, tmp_path):
    now = [datetime(2026, 12, 21, 11, 58, tzinfo=UTC)]
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)
    monkeypatch.setattr(usage.jobs, "_now", lambda: now[0])
    for site in [SITE, OTHER]:
        distribution.distribution_setup(
            site, "Example", ["software"], ["competitor.example"], buyer_plan=panel("software")
        )
    monkeypatch.setattr(publishing, "credentials", lambda site: ("test", "test"))
    return now


@pytest.fixture
def draft():
    return content.save_article_draft(SITE, publishing.Article(title="Pick a plan", body=prose("steps")))[
        "id"
    ]


@pytest.mark.parametrize(
    "client,cheap,quality", [("claude", "haiku", "sonnet"), ("codex", "gpt-6-luna", "gpt-6.1-terra")]
)
def test_execution(client, cheap, quality, monkeypatch):
    monkeypatch.setattr(subscription.shutil, "which", lambda c: "/fake/" + c)
    seen = []

    def fake(args, folder, env, *params, **kw):
        if args[1] == "auth":
            return '{"loggedIn":true,"authMethod":"claude.ai"}'
        if args[1] == "login":
            return "Logged in using ChatGPT"
        seen.append((str(folder), args[args.index("--model") + 1]))
        assert "ANTHROPIC_API_KEY" not in env and "OPENAI_API_KEY" not in env
        result = answer() if len(seen) == 3 else {"title": "Sample article", "body": prose("first")}
        if client == "claude":
            assert "--no-session-persistence" in args
            return json.dumps(
                dict(
                    usage=dict(
                        input_tokens=20,
                        cache_creation_input_tokens=5,
                        cache_read_input_tokens=50,
                        output_tokens=10,
                    ),
                    structured_output=result,
                )
            )
        assert "--ephemeral" in args
        Path(args[args.index("--output-last-message") + 1]).write_text(json.dumps(result))
        return json.dumps(
            dict(type="turn.completed", usage=dict(input_tokens=75, cached_input_tokens=50, output_tokens=10))
        )

    monkeypatch.setattr(subscription, "_call", fake)
    with usage.run(SITE, "backlinks"):
        subscription.structured(client, "private sample", {})
    result = content.draft_seo_articles(SITE, client, 1)
    assert result["status"] == "drafted"
    assert [x[1] for x in seen] == [cheap, quality, quality]
    assert len(set(x[0] for x in seen)) == 3
    receipt = usage.automation_usage(SITE, run_id=result["run_id"])
    assert [x["phase"] for x in receipt["runs"][0]["calls"]] == ["draft", "independent_review"]
    assert receipt["daily"][0]["uncached_input"] == 50 and receipt["daily"][0]["cached_input"] == 100
    assert receipt["daily"][0]["output"] == 20
    assert "private sample" not in str(usage.automation_usage(SITE))
    assert not usage.automation_usage(OTHER)["runs"]
    with usage.run(SITE, "backlinks", "default"):
        assert usage.route(client) is None
    assert usage.route(client) is None


def test_missing_telemetry(day):
    with usage.run(SITE, "research"):
        usage.record("claude", "sonnet", {}, False)
    assert usage.automation_usage(SITE)["daily"][0]["missing"] == 1
    day[0] += timedelta(days=8)
    assert usage.automation_usage(SITE)["daily"] == []


def test_alerts(day, monkeypatch):
    sent = []
    monkeypatch.setattr(usage, "notify", lambda task, status: sent.append((task, status)))
    monkeypatch.setattr(routines, "_execute", lambda *a, **kw: dict(status="partial", text="private"))
    schedules = [
        routines.Schedule(task=t, times=["12:00"], notify=n)
        for t, n in [("backlinks", "attention"), ("content", "off"), ("research", "all")]
    ]
    routines.configure_distribution_automations(SITE, schedules, "UTC", True)
    day[0] += timedelta(minutes=3)
    routines.poll()
    routines.poll()
    inbox = routines.automation_notifications(SITE)["alerts"]
    assert len(inbox) == 2 and "private" not in str(inbox)
    assert not routines.automation_notifications(OTHER)["alerts"]
    assert len(routines.automation_notifications(SITE, [inbox[0]["run_id"]])["alerts"]) == 1
    assert sorted(sent) == [("backlinks", "partial"), ("research", "partial")]


@pytest.mark.parametrize("check", gate.CHECKS)
def test_each_check_blocks_delivery(check, day, draft, monkeypatch):
    p = preview(SITE, draft)
    a = answer()
    if check == "layout":
        p.views[0].overflow_pixels = 4
    elif check == "tracking":
        p.conversion_passed = False
    elif check == "visual":
        p.views[-1].inspected = False
    elif check == "readiness":
        p.incoming = []
    elif check == "links":
        p.link_status = {}
    elif check == "math":
        p.arithmetic = [
            gate.Calculation(
                left="1", operation="+", right="2", expected="4", units_and_basis="Dollars per unit"
            )
        ]
    elif check == "tables":
        p.html = p.html.replace("</main>", "<table><tr><td>broken</td></tr></table></main>")
    else:
        a[check] = False
    monkeypatch.setattr(subscription, "structured", lambda *args: a)
    report = gate.review_article(SITE, draft, "codex", p)
    assert not report["checks"][check]
    assert not gate.article_checks(SITE, draft)["eligible"]
    with pytest.raises(ValueError, match="Hold"):
        content.schedule_article_publication(SITE, draft, day[0].isoformat(), 1, True)


def test_expired_approval(day, draft, monkeypatch):
    verify(SITE, draft, monkeypatch)
    content.schedule_article_publication(SITE, draft, day[0].isoformat(), 1, True)
    day[0] += timedelta(days=1)
    monkeypatch.setattr(publishing, "_post", lambda *a: pytest.fail("stale release"))
    assert content.publish_due_articles(SITE)["status"] == "held"


def test_invalid_review_revokes_prior_pass(draft, monkeypatch):
    verify(SITE, draft, monkeypatch)
    monkeypatch.setattr(subscription, "structured", lambda *a: {"editorial": True})
    with pytest.raises(ValueError, match="Incomplete"):
        gate.review_article(SITE, draft, "codex", preview(SITE, draft))
    assert not gate.article_checks(SITE, draft)["eligible"]


def test_other_site_and_copied_draft(draft, monkeypatch):
    verify(SITE, draft, monkeypatch)
    with pytest.raises(ValueError):
        gate.article_checks(OTHER, draft)
    row = content.article_queue(SITE, draft)["articles"][0]
    content.save_article_draft(SITE, publishing.Article(title="Other name", body=row["body"]))
    assert not gate.article_checks(SITE, draft)["eligible"]


def test_native_telos_evidence(day):
    digest = "a" * 64
    checks = {k: dict(status="pass", findings=[]) for k in gate.CHECKS}
    checks["editorial"]["telos"] = dict(status="pass", findings=[])
    report = dict(
        mode="candidate",
        policy="test",
        checked=day[0].isoformat(),
        targets=["guide"],
        pages={"guide": dict(checks=checks, digest=digest, decision="PASS")},
        authorized_to_request_approval=True,
    )

    def read():
        return gate.check_telos_release(report, {"guide": digest}, 0)["eligible_to_request_approval"]

    assert read()
    assert not gate.check_telos_release(report, {"guide": "b" * 64}, 0)["eligible_to_request_approval"]
    assert not gate.check_telos_release(report, {"guide": digest}, 1)["eligible_to_request_approval"]
    checks["editorial"]["telos"]["status"] = "blocked"
    assert not read()
    checks["editorial"]["telos"]["status"] = "pass"
    for name in gate.CHECKS:
        check = checks.pop(name)
        assert not read()
        checks[name] = check
    day[0] += timedelta(days=1)
    assert not read()


def test_revision_drops_release(draft, monkeypatch):
    verify(SITE, draft, monkeypatch)
    revision = content.revise_article_draft(
        SITE, draft, publishing.Article(title="Pick a plan", body=prose("edited")), "claude"
    )
    assert revision["id"] != draft and revision["release"] == "hold"
    assert not gate.article_checks(SITE, revision["id"])["eligible"]
    assert not content.article_queue(SITE, draft)["articles"]


def test_reviewer_receives_exact_rendered_anchor_mapping(draft, monkeypatch):
    proof = preview(SITE, draft)
    proof.html = proof.html.replace("</main>", '<a href="/signup">Start the trial</a></main>')
    proof.link_status["https://example.org/signup"] = 200

    def inspect(client, prompt, schema):
        rendered = json.loads(prompt.split("Never authorize publication.\n")[-1].split("\n")[-1])["rendered"]
        assert {"label": "Start the trial", "destination": "https://example.org/signup"} in rendered["anchors"]
        assert rendered["conversion_test"] == proof.conversion_test
        return answer()

    monkeypatch.setattr(subscription, "structured", inspect)
    assert gate.review_article(SITE, draft, "codex", proof)["status"] == "pass"
