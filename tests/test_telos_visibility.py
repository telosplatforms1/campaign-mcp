from datetime import datetime, timezone
from uuid import uuid4

import httpx
import pytest
from campaign_mcp import collectors, distribution, managed, monitoring, telos_visibility as tv, visibility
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
        distribution.distribution_setup(SITE, "Telos", ["AI agent memory"], ["Mem0"], approach="telos")
        yield path, owner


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
