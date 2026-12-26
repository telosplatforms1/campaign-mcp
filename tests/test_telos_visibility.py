import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import httpx
import pytest
from df_query_fixtures import panel
from mcp.server.fastmcp import FastMCP
from campaign_mcp import catalog, collectors, distribution, managed, monitoring, telos_visibility as tv, visibility
from campaign_mcp.storage import use_campaign_file

SITE = "telosplatforms.com"


@pytest.fixture
def hosted(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_COLLECTORS_FILE", raising=False)
    monkeypatch.setenv("TELOS_VISIBILITY_SERVICE_TOKEN", "x"*40)
    monkeypatch.setenv("TELOS_VISIBILITY_ORIGIN", "https://api.example.com")
    assert tv.ENGINE not in [e["engine"] for e in collectors.options(SITE)]
    owner = uuid4()
    path = managed.owner_file(tmp_path, owner)
    with use_campaign_file(path):
        distribution.distribution_setup(SITE, "Telos", ["AI agent memory"], ["Mem0"], approach="telos", buyer_plan=panel("AI agent memory"))
        yield path, owner


def test_every_paid_tool_publishes_the_telos_engine_behind_each_label():
    server = FastMCP("test")
    catalog.register_tools(server, hosted=True, state_enabled=True)
    tools = asyncio.run(server.list_tools())
    paid = {t.name for t in tools if "visibility_max_cost_micros" in t.inputSchema["properties"]}
    assert paid == {"configure_monitoring", "run_ai_research_once"}
    assert {t.name: t.meta["campaignEngines"] for t in tools if "campaignEngines" in (t.meta or {})} == {
        name: tv.ENGINES for name in paid}
    assert all(t.meta["campaignManaged"] for t in tools if t.name in paid)


def test_explicit_charge_and_scheduler(hosted, monkeypatch):
    path, owner = hosted
    assert tv.ENGINE not in monitoring.monitoring_report(SITE)["engines"]
    with pytest.raises(ValueError, match="credit charge"):
        monitoring.configure_monitoring(SITE, True, ["visibility"], engines=[tv.ENGINE])
    calls = []
    def post(url, *, headers, json, **opts):
        assert url == "https://api.example.com/api/internal/campaign/visibility"
        assert headers["X-Campaign-Owner"] == str(owner)
        assert json["max_cost_micros"] == 20000
        calls.append(json["request_id"])
        return httpx.Response(200, json={"request_id": calls[-1], "receipt_id":str(uuid4()),
            "charged_micros":20000, "observed_at":datetime.now(timezone.utc).isoformat(),
            "answer":"Fixture only. Telos and Mem0.", "citations":["https://example.org/page"]})
    monkeypatch.setattr(httpx, "post", post)
    monitoring.configure_monitoring(SITE, True, ["visibility"], engines=[tv.ENGINE],
                                    visibility_max_cost_micros=20000, aeo_budget_micros=150000,
                                    aeo_frequency="daily", run_now=True)
    managed.run_due(path)
    report = monitoring.monitoring_report(SITE)
    check = next(s for s in report["reports"][0]["sections"] if s["key"] == "visibility")
    assert len(set(calls)) == len(calls) == 3, check
    assert "$0.06" in check["summary"]
    assert len(check["metrics"]["engines"][0]["receipts"]) == 3
    assert visibility.answer_visibility_report(SITE)["current"]["answers"] == 3
    monitoring.configure_monitoring(SITE, True, run_now=True)
    managed.run_due(path)
    assert len(calls) == 3
    assert "x"*40 not in str(report)


def test_payment_refusal_pauses_without_fabricating_answers(hosted, monkeypatch):
    path, _ = hosted
    calls = []
    def decline(*a, **kw):
        calls.append(kw['json'])
        return httpx.Response(402)
    monkeypatch.setattr(httpx, "post", decline)
    monitoring.configure_monitoring(SITE, True, ["visibility"], engines=[tv.ENGINE],
                                    visibility_max_cost_micros=20000, aeo_budget_micros=150000,
                                    aeo_frequency="daily", run_now=True)
    managed.run_due(path)
    status = collectors.visibility_collection_status(SITE)["engines"][0]
    assert status["can_resume"] and "credits" in status["stopped"]
    assert len(calls)==1 and status["due"]==3
    assert visibility.answer_visibility_report(SITE)["current"]["answers"]==0
    collectors.resume_visibility_engine(SITE,tv.ENGINE)
    monitoring.configure_monitoring(SITE, True, run_now=True)
    managed.run_due(path)
    assert calls[0] == calls[1]
    monitoring.configure_monitoring(SITE, True, engines=[], run_now=True)
    managed.run_due(path)
    assert len(calls)==2


def test_budget_and_frequency_survive_reapproval_and_month_change(hosted, monkeypatch):
    from datetime import timedelta
    path, _ = hosted
    clock = datetime(2025, 1, 20, 17, tzinfo=timezone.utc)
    monkeypatch.setattr(monitoring.jobs, "_now", lambda: clock)
    calls = []

    def collect(url, *, json, **kwargs):
        calls.append(json["prompt"])
        return httpx.Response(200, json=dict(request_id=json["request_id"], receipt_id=str(uuid4()),
            charged_micros=12000, observed_at=clock.isoformat(), answer="Telos", citations=[]))

    monkeypatch.setattr(httpx, "post", collect)
    args = dict(aeo_only=True, visibility_max_cost_micros=20000, aeo_frequency="weekly")
    with pytest.raises(ValueError, match="budget"):
        monitoring.configure_monitoring(SITE, True, **args)
    for cap, count, days in [(32000, 2, 0), (44000, 2, 6), (44000, 3, 1), (44000, 6, 7)]:
        clock += timedelta(days=days)
        saved = monitoring.configure_monitoring(SITE, True, **args, aeo_budget_micros=cap, run_now=True)
        assert saved["categories"] == ["visibility"]
        managed.run_due(path)
        assert len(calls) == count
        usage = monitoring.monitoring_report(SITE)["aeo_usage"]
        assert usage["used_micros"] == (count if count < 6 else 3) * 12000
    assert len(set(calls[:3])) == 3


def test_uncertain_delivery_reserves_full_cost(hosted, monkeypatch):
    path, _ = hosted
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("timeout")
    monkeypatch.setattr(httpx, "post", timeout)
    monitoring.configure_monitoring(SITE, True, aeo_only=True, visibility_max_cost_micros=20000,
                                    aeo_budget_micros=20000, aeo_frequency="daily", run_now=True)
    managed.run_due(path)
    usage = monitoring.monitoring_report(SITE)["aeo_usage"]
    assert usage["exhausted"] and usage["used_micros"] == 20000


def test_uncapped_schedule_waits_for_approval_and_next_slot(hosted, monkeypatch):
    path, _ = hosted
    calls = []
    clock = datetime(2025, 5, 1, 13, tzinfo=timezone.utc)
    monkeypatch.setattr(monitoring.jobs, "_now", lambda: clock)

    def collect(url, *, json, **kwargs):
        calls.append(json["prompt"])
        return httpx.Response(200, json=dict(request_id=json["request_id"], receipt_id=str(uuid4()),
            charged_micros=20000, observed_at=clock.isoformat(), answer="Telos", citations=[]))

    monkeypatch.setattr(httpx, "post", collect)
    approval = dict(aeo_only=True, visibility_max_cost_micros=20000, aeo_budget_micros=40000, aeo_frequency="daily")
    monitoring.configure_monitoring(SITE, True, **approval)
    with monitoring.jobs._db() as db:
        db.execute("UPDATE sweep_settings SET config=json_remove(config,'$.aeo_budget_micros') WHERE site=?", (SITE,))
    clock = clock.replace(hour=15)
    managed.run_due(path)
    assert not calls
    monitoring.configure_monitoring(SITE, True, **approval)
    managed.run_due(path)
    assert not calls
    clock = clock.replace(hour=20)
    managed.run_due(path)
    assert len(calls) == 2


@pytest.mark.parametrize("budget, expected", [(80000, 4), (120000, 6)])
def test_shared_cap_independent_cadence(hosted, monkeypatch, budget, expected):
    path, _ = hosted
    monkeypatch.setenv("TELOS_VISIBILITY_MULTIMODEL", "1")
    report = monitoring.monitoring_report(SITE)
    assert not report["engines"]
    assert [e["engine"] for e in report["engine_choices"] if e.get("recommended")] == tv.DEFAULTS
    assert len([e for e in report["engine_choices"] if e.get("billing")]) == 9
    calls = []

    def collect(url, *, json, **kwargs):
        engine = json.get("engine", "chatgpt")
        calls.append((engine, json["request_id"]))
        return httpx.Response(200, json=dict(request_id=json["request_id"], receipt_id=str(uuid4()),
            engine=engine, charged_micros=20000, observed_at=datetime.now(timezone.utc).isoformat(),
            answer="Telos", citations=["https://example.org/page"]))

    monkeypatch.setattr(httpx, "post", collect)
    monitoring.configure_monitoring(SITE, True, engines=tv.DEFAULTS, aeo_only=True,
        visibility_max_cost_micros=20000, aeo_budget_micros=budget, aeo_frequency="weekly", run_now=True)
    managed.run_due(path)
    assert len({key for _, key in calls}) == len(calls) == expected
    assert {name for name, _ in calls} == {"chatgpt", "gemini"}
    assert monitoring.monitoring_report(SITE)["aeo_usage"]["used_micros"] == budget
    assert visibility.answer_visibility_report(SITE)["current"]["answers"] == expected
    monitoring.configure_monitoring(SITE, True, run_now=True)
    managed.run_due(path)
    assert len(calls) == expected


def test_new_budget_without_engines_covers_gpt5_only(hosted, monkeypatch):
    monkeypatch.setenv("TELOS_VISIBILITY_MULTIMODEL", "1")
    gemini = next(label for label, key in tv.ENGINES.items() if key == "gemini")
    approval = dict(aeo_only=True, visibility_max_cost_micros=20000, aeo_frequency="weekly")
    monitoring.configure_monitoring(SITE, True, engines=[gemini], aeo_budget_micros=1_000_000, **approval)
    with monitoring.jobs._db() as db:
        db.execute("UPDATE sweep_settings SET config=json_insert(config,'$.engines[#]','Browser engine') WHERE site=?", (SITE,))
    saved = monitoring.configure_monitoring(SITE, True, aeo_budget_micros=50_000_000, **approval)
    assert saved["engines"] == ["Browser engine", tv.ENGINE] and saved["aeo_budget_micros"] == 50_000_000
    saved = monitoring.configure_monitoring(SITE, True, engines=[tv.ENGINE, gemini], aeo_budget_micros=2_000_000, **approval)
    assert saved["engines"] == ["Browser engine", tv.ENGINE, gemini]


def test_pay_per_use_without_schedule(hosted, monkeypatch):
    import asyncio
    monkeypatch.setenv("TELOS_VISIBILITY_MULTIMODEL", "1")
    calls = []
    def collect(url, *, json, **kwargs):
        calls.append(json)
        return httpx.Response(200, json=dict(request_id=json["request_id"], receipt_id=str(uuid4()),
            engine=json.get("engine", "chatgpt"), charged_micros=8100, observed_at=datetime.now(timezone.utc).isoformat(),
            answer="Telos", citations=["https://example.org/page"]))
    monkeypatch.setattr(httpx, "post", collect)
    question = visibility.answer_visibility_report(SITE)["questions"][0]["question"]
    ticket = str(uuid4())

    def run(engines=tv.DEFAULTS, maximum=40000):
        return asyncio.run(collectors.run_ai_research_once(SITE, question, engines, ticket, maximum))

    with pytest.raises(ValueError, match="maximum"):
        run(maximum=20000)
    with pytest.raises(ValueError, match="available"):
        run(engines=[tv.ENGINE, tv.ENGINE])
    assert not calls
    result = run()
    assert result["charged_micros"] == 16200 and result["saved"] == 2
    assert run() == result
    with pytest.raises(ValueError, match="another approval"):
        run(engines=[tv.ENGINE], maximum=20000)
    assert len(calls) == 2 and calls[0]["request_id"] != calls[1]["request_id"]
    status = monitoring.monitoring_report(SITE)
    assert not status["enabled"] and not status["engines"] and not status.get("aeo_budget_micros")


def test_one_time_partial_failure_retains_confirmed_cost(hosted, monkeypatch):
    monkeypatch.setenv("TELOS_VISIBILITY_MULTIMODEL", "1")
    question = visibility.answer_visibility_report(SITE)["questions"][0]["question"]
    ticket = str(uuid4())
    calls = []

    def collect(url, *, json, **kwargs):
        calls.append(json)
        if len(calls) > 1:
            return httpx.Response(502)
        return httpx.Response(200, json=dict(request_id=json["request_id"], receipt_id=str(uuid4()),
            charged_micros=9000, observed_at=datetime.now(timezone.utc).isoformat(),
            answer="Telos", citations=["https://example.org/page"]))

    monkeypatch.setattr(httpx, "post", collect)
    for _ in range(2):
        result = tv.purchase_once(SITE, question, list(tv.ENGINES)[:3], ticket, 60000)
        assert result["completed"] == [tv.ENGINE] and result["charged_micros"] == 9000
        assert result["stopped"] and len(result["receipts"]) == 1
    assert len(calls) == 2
