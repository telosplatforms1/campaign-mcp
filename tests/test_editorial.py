import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from campaign_mcp import backlinks, catalog, distribution, visibility
from campaign_mcp import editorial as ed
from campaign_mcp import editorial_scan as scan
from campaign_mcp import editorial_view as view
from campaign_mcp.storage import use_campaign_file
from mcp.server.fastmcp import FastMCP

SITE = "example.org"
HOST = "publisher.test"
URL = "https://" + HOST + "/review"
ROUTE = "https://" + HOST + "/suggest"
FACT = {
    "topic": "data tools",
    "competitors": ["Rival"],
    "fact": "Example exports CSV.",
    "proof": "https://example.org/docs",
}
SETTINGS = {"domains": {"Rival": "rival.test"}, "products": [FACT]}
HTML = """<title>Data tools</title><meta name="author" content="Writer">
<a href="https://www.rival.test/path">Rival</a><a href="/suggest">Submit a product</a>
<a href="mailto:support@example.test">Support</a><a href="/demo">Contact sales</a>"""


@pytest.fixture(autouse=True)
def profile(tmp_path):
    with use_campaign_file(tmp_path / "local.db"):
        setup = distribution.distribution_setup(
            SITE, brand="Example", topics=["data tools"], competitors=["Rival"]
        )
        assert "editorial_plan" in setup["next"]
        yield


def save(html=HTML, **kw):
    return ed.record_editorial_research(
        SITE, [dict({"source": URL, "html": html, "complete": True}, **kw)], SETTINGS
    )


def packet():
    return ed.editorial_report(SITE)["groups"][0]


def decide(action="approved", route=ROUTE, confirmed=True, revision=None):
    return ed.editorial_decision(
        SITE, HOST, revision or packet()["revision"], action, route, confirmed
    )


def test_integration_and_isolation(tmp_path):
    visibility.record_answer_samples(
        SITE,
        [
            {
                "engine": "Engine",
                "origin": "observed",
                "question": "What data tools exist?",
                "answer": "Rival",
                "observed_at": datetime.now(UTC) - timedelta(minutes=1),
                "citations": [URL],
            }
        ],
    )
    assert ed.editorial_plan(SITE)["pages"][0]["cited_answers"] == 1
    save()
    save(source=URL + "2")
    save(source=URL + "?utm_source=test")
    g = packet()
    assert g["stage"] == "review" and g["eligible"] == 2 and g["authors"] == ["Writer"]
    a = g["articles"][0]
    assert a["competitor_links"] == {"Rival": "https://www.rival.test/path"}
    assert a["questions"] == ["What data tools exist?"]
    assert a["draft"]["entry"] == FACT["fact"]
    assert "support@example" not in json.dumps(g)
    assert ed.editorial_plan(SITE)["due"] == 0
    with use_campaign_file(tmp_path / "other.db"), pytest.raises(ValueError):
        ed.editorial_report(SITE)
    distribution.distribution_setup(
        SITE, brand="New", topics=["data tools"], competitors=["Rival"]
    )
    assert ed.editorial_report(SITE)["articles"] == 0


def test_approval_expires_and_reopen():
    save()
    original = packet()["revision"]
    for route in (
        None,
        "https://elsewhere.test/post",
        "https://publisher.test/demo",
        "http://publisher.test/edit",
        "https://publisher.test/contact-sales",
    ):
        with pytest.raises(ValueError):
            decide(route=route)
    with pytest.raises(ValueError):
        decide(confirmed=False)
    with pytest.raises(ValueError):
        decide("submitted", None)
    assert not decide()["external_action"]
    save()
    assert packet()["stage"] == "approved"
    save(HTML.replace("Writer", "Editor"))
    assert packet()["stage"] == "review"
    with pytest.raises(ValueError):
        decide(revision=original)
    save()
    assert packet()["stage"] == "review"
    decide()
    decide("submitted", None)
    with pytest.raises(ValueError):
        decide()
    decide("reopen", None)
    decide("hold", None)
    assert packet()["stage"] == "hold"


def test_policy_and_fit():
    save(HTML + '<a href="/terms">Editorial policy</a>')
    assert packet()["stage"] == "evidence"
    save(
        policy_url="https://publisher.test/terms",
        policy_html="<p>Paid sponsored posts only</p>",
    )
    assert packet()["stage"] == "paid"
    with pytest.raises(ValueError):
        decide()
    ed.record_editorial_research(
        SITE,
        [{"source": URL, "html": HTML, "complete": True}],
        dict(SETTINGS, products=[dict(FACT, fit_pending=True)]),
    )
    assert packet()["stage"] == "evidence"
    with pytest.raises(ValueError):
        decide()


def test_link_changes():
    save(HTML + '<a href="https://docs.example.org/help" rel="nofollow">Here</a>')
    assert packet()["stage"] == "monitor"
    assert packet()["articles"][0]["rel"] == "nofollow"
    save("", status="HTTP 403")
    assert packet()["articles"][0]["backlink_state"] == "live"
    save(HTML + "text " * 90, complete=False)
    assert packet()["articles"][0]["backlink_state"] == "live"
    save()
    assert packet()["articles"][0]["backlink_state"] == "lost"
    backlinks.record_backlink_observations(
        "https://example.org",
        [
            backlinks.Observation(
                source=URL, channel="roundup", evidence="No fit", review="dismissed"
            )
        ],
    )
    save()
    assert not packet()["eligible"]


def test_inputs_and_exports():
    for bad in (
        {"source": "https://example.org/test"},
        {"policy_url": "https://other.test"},
        {"source": "https://user:pass@publisher.test"},
    ):
        with pytest.raises(ValueError):
            save(**bad)
    with pytest.raises(ValueError):
        ed.record_editorial_research(
            SITE,
            [{"source": URL, "html": HTML}],
            dict(SETTINGS, products=[dict(FACT, proof=URL)]),
        )
    save(HTML.replace("Data tools", "=1+1&lt;script&gt;"))
    data = ed.editorial_report(SITE)
    assert "'=1+1" in view.table(data)
    assert "=1+1&lt;script&gt;" in view.dashboard(data)
    assert not ed.editorial_report(SITE, offset=1)["groups"]


def test_reader_respects_robots_and_public_hosts():
    for address in (
        "127.0.0.1",
        "::1",
        "169.254.169.254",
        "10.0.0.1",
        "::ffff:127.0.0.1",
    ):
        with (
            patch.object(
                scan.socket, "getaddrinfo", return_value=[(0, 0, 0, 0, (address, 443))]
            ),
            pytest.raises(ValueError),
        ):
            scan._address(HOST)
    with patch.object(
        scan, "_get", return_value=(200, "User-agent: *\nDisallow: /review")
    ) as read:
        assert not next(iter(scan.collect([URL])))["html"]
        read.assert_called_once()
    for bad in (
        "http://host.test/a",
        "https://host.test:999/a",
        "https://user@host.test/",
    ):
        with pytest.raises(ValueError):
            scan._get(bad)


def test_cli(tmp_path):
    parser = argparse.ArgumentParser()
    view.add_cli(parser.add_subparsers())

    def run(*args):
        return view.command(parser.parse_args(["editorial", SITE, *args]), StringIO())

    sources = tmp_path / "input.csv"
    sources.write_text("Source URL\n" + URL + "\n" + URL + "\n")
    config = tmp_path / "config.json"
    config.write_text(json.dumps(SETTINGS))
    body = HTML + "text " * 90 + '<a href="/write-for-us">Write for us</a>'
    with (
        patch.object(scan, "sleep"),
        patch.object(
            scan,
            "_get",
            side_effect=[
                (404, ""),
                (200, body),
                (200, "<title>Policy</title>Paid listing"),
            ],
        ),
    ):
        response = run("scan", "--sources", str(sources), "--settings", str(config))
    assert json.loads(response)["saved"] == 1
    assert json.loads(run("report"))["stages"] == {"paid": 1}
    assert URL in run("csv")
    assert "Paid signal" in run("dashboard")


def test_registration():
    for enabled in (True, False):
        server = FastMCP("test")
        catalog.register_tools(server, hosted=True, state_enabled=enabled)
        tools = {tool.name for tool in asyncio.run(server.list_tools())}
        for name in (
            "editorial_report",
            "editorial_plan",
            "editorial_decision",
            "record_editorial_research",
        ):
            assert (name in tools) == enabled
        assert "editorial_scan" not in tools


def test_queue_skips_insecure_without_blocking_others():
    insecure = "http://publisher.test/old"
    backlinks.record_backlink_observations(
        "https://example.org",
        [
            backlinks.Observation(
                source=u, channel="citation", evidence="Observed article"
            )
            for u in (URL, insecure)
        ],
    )
    parser = argparse.ArgumentParser()
    view.add_cli(parser.add_subparsers())
    args = parser.parse_args(["editorial", SITE, "scan", "--from-queue"])
    with patch.object(
        scan, "_get", side_effect=[(404, ""), (200, HTML + "text " * 90)]
    ) as get:
        result = json.loads(view.command(args, StringIO()))
        assert result["checks"] == {"not_seen": 1, "unavailable": 1}
        assert get.call_count == 2 and get.call_args.args[0] == URL
    assert ed.editorial_plan(SITE)["due"] == 0
