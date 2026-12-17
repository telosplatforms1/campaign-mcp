import pytest

from campaign_mcp import backlinks as links
from campaign_mcp.storage import use_campaign_file

SITE = "https://example.com"
SOURCE = "https://www.press.test/review"


@pytest.fixture(autouse=True)
def profile(tmp_path):
    with use_campaign_file(tmp_path / "state.db"):
        yield


def page(source=SOURCE, **kwargs):
    return links.Observation(source=source, channel="roundup", evidence="Reviewed comparison", **kwargs)


def save(**kwargs):
    links.record_backlink_observations(SITE, [page(**kwargs)])
    return links.backlink_report(SITE)


def test_transitions():
    assert save(review="shortlisted")["actionable"] == 1
    assert save(check="found", target=SITE)["live"] == 1
    assert save(check="unavailable")["live"] == 1
    assert save(check="absent")["lost"] == 1
    result = save(check="found", target="https://docs.example.com/api", rel="nofollow")
    assert [c["event"] for c in result["recent_changes"]] == ["recovered", "lost", "gained"]
    assert result["items"][0]["review"] == "shortlisted"
    assert result["items"][0]["rel"] == "nofollow"
    assert links.backlink_report("https://other.test")["pages"] == 0


def test_dedup_and_counts():
    save(source=SOURCE + "?utm_medium=test#fragment", check="found", target=SITE)
    save(check="found", target=SITE)
    save(source=SOURCE + "/two", check="found", target=SITE)
    report = links.backlink_report(SITE, limit=1)
    assert report["live"] == 2 and report["referring_hosts"] == 1 and report["has_more"]
    assert len(report["recent_changes"]) == 2


@pytest.mark.parametrize("invalid", [
    dict(check="found", target=SITE + ".evil.test"), dict(source="https://blog.example.com"),
    dict(check="found"), dict(check="absent", target=SITE), dict(source=SOURCE + "#fragment")
])
def test_atomic_import(invalid):
    with pytest.raises(ValueError):
        links.record_backlink_observations(SITE, [page(), page(**invalid)])
    assert links.backlink_report(SITE)["pages"] == 0


def test_queue_and_plan():
    save(deadline="2020-01-01T00:00:00Z")
    save(source=SOURCE + "/other", review="dismissed")
    result = save(source=SOURCE + "/new", check="unavailable")
    assert result["actionable"] == 1
    assert result["items"][0]["queue"] == "review"
    plan = links.backlink_search_plan(SITE, "Example", ["Rival"], ["AI gateways"])
    assert len(plan["queries"]) == 6
    assert plan["recheck"][0]["source"] == SOURCE + "/new"


def test_onboarding_domain_matches_full_urls():
    plan = links.backlink_search_plan("telosplatforms.com", "Telos", [], ["AI"])
    assert plan["site"] == "telosplatforms.com"
    links.record_backlink_observations("www.telosplatforms.com", [page()])
    assert links.backlink_report("https://telosplatforms.com")["actionable"] == 1
    for site in ("not-a-domain", "me@example.org", "ftp://example.org"):
        with pytest.raises(ValueError):
            links.backlink_report(site)
