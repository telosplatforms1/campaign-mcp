from campaign_mcp import automation, backlinks, distribution, local_research as jobs, subscription
from campaign_mcp.storage import use_campaign_file
import pytest


def test_local_pass_is_scoped_and_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "local.db"))
    profile = dict(brand="Example", competitors=["Peer"], topics=["Gateways"])
    distribution.distribution_setup("example.org", **profile)
    automation.distribution_setup("example.org", daily=True, daily_source="codex")
    distribution.distribution_setup("other.org", daily=True, **profile)
    jobs.save_topic("Gateways", "codex")
    jobs.save_topic("Other", "providers")
    with jobs._db() as db:
        db.execute("UPDATE research_topics SET next_run=0")
    calls = []

    def search(client, data):
        assert client == "codex"
        calls.append(data["categories"][0])
        return [dict(title="Independent review", detail="Coverage", date="", url="https://review.example/article")]

    monkeypatch.setattr(subscription, "search", search)
    monkeypatch.setattr(distribution.research_sources, "_post", lambda *a: pytest.fail("unexpected paid search"))
    jobs.run_local_clients()
    jobs.run_local_clients()
    assert calls == ["backlinks", "research"]
    assert distribution.distribution_setup("example.org")["last_run"] == "completed"
    assert distribution.distribution_setup("other.org")["last_run"] is None
    assert backlinks.backlink_report("example.org")["pages"] == 1
    assert len(jobs.get_opportunities(None, None, 5, "Gateways")["opportunities"]) == 1
    distribution.distribution_setup("example.org", daily=False)
    assert not distribution.distribution_setup("example.org")["daily"]


def test_hosted_cannot_use_local_clients(tmp_path):
    with use_campaign_file(tmp_path / "host.db"), pytest.raises(ValueError, match="local profile"):
        distribution.distribution_setup("example.org", daily=True, daily_source="codex")


@pytest.mark.parametrize("day,hours", [("2027-03-13", 23), ("2027-11-06", 25)])
def test_daily_discovery_tracks_toronto(day, hours):
    from campaign_mcp import competitor_tracking as tracker
    now = tracker._window(day, 11)
    assert distribution._next_discovery(now, {"daily_hour": 11}) == now + hours * 3600
    assert distribution._next_discovery(now, {}) == now + 86400
