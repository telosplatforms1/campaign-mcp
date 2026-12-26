"""Test browser collection without contacting any external provider."""
import asyncio
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from threading import Thread
from unittest.mock import patch

import pytest
from mcp.server.fastmcp import FastMCP

from df_query_fixtures import panel
from campaign_mcp import backlinks, catalog, collectors as c, distribution, visibility
from campaign_mcp.storage import use_campaign_file

SITE = "acorn.example"
PROFILE = dict(brand="Acorn", topics=["invoicing"], competitors=["Birch"])
WEB = dict(engine="Allowed | en-CA", mode="browser", authorized=True, url="https://search.example/")
MANUAL = dict(engine="Manual", url="https://public.example/")
CHROME = os.environ.get("DF_TEST_CHROMIUM")


@pytest.fixture(autouse=True)
def profile(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    config.write_text(json.dumps(dict(site=SITE, engines=[WEB, MANUAL])))
    monkeypatch.setenv("CAMPAIGN_MCP_COLLECTORS_FILE", str(config))
    monkeypatch.delenv("CAMPAIGN_MCP_MANAGED_COLLECTORS", raising=False)
    with use_campaign_file(tmp_path / "one.sqlite3"):
        distribution.distribution_setup(SITE, **PROFILE, buyer_plan=panel(*PROFILE["topics"]))
        yield config


@pytest.mark.parametrize("change", [
    {"authorized": False}, {"authorized": "true"}, {"url": "http://public.example"},
    {"url": "https://name:secret@public.example/"}, {"url": "https://public.example/?token=secret"},
    {"url": "file:///private"}, {"headers": {"X": "foo"}}, {"mode": "local"},
    {"limit": 0}, {"days": 400}, {"selectors": {"submit": ""}},
])
def test_validation(change):
    with pytest.raises(ValueError):
        c.Engine(**{**WEB, **change})


def test_config_boundaries(profile, monkeypatch):
    assert not c._load("other.example")
    with pytest.raises(ValueError):
        asyncio.run(c.collect_visibility_answers(SITE, "https://other.example"))
    with pytest.raises(ValueError):
        asyncio.run(c.collect_visibility_answers(SITE, WEB["engine"]))
    status = c.visibility_collection_status(SITE)
    assert status["engines"][0]["next"] == "review"
    assert "search.example" not in json.dumps(status)
    monkeypatch.setenv("CAMPAIGN_MCP_MANAGED_COLLECTORS", "1")
    assert c.visibility_collection_status(SITE)["engines"][0]["next"] == "collect"
    profile.write_text(json.dumps(dict(site="*", engines=[WEB, WEB])))
    with pytest.raises(ValueError):
        c._load(SITE)
    monkeypatch.delenv("CAMPAIGN_MCP_COLLECTORS_FILE")
    assert c.visibility_collection_status(SITE)["engines"] == []


def test_managed_ownership(tmp_path, monkeypatch):
    server = FastMCP("test")
    catalog.register_tools(server, hosted=True, state_enabled=True)
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    t = tools["collect_visibility_answers"]
    assert set(t.inputSchema["properties"]) == {"engine", "website"}
    assert t.meta["campaignManaged"] and t.annotations.openWorldHint
    assert "visibility_collection_status" in catalog.get_started(SITE)
    item = c.Engine(**WEB)
    monkeypatch.setenv("CAMPAIGN_MCP_MANAGED_COLLECTORS", "1")
    c._state(SITE, item, claim="another")
    assert asyncio.run(c.collect_visibility_answers(SITE, item.engine))["next"] == "running"
    c._state(SITE, item, finish="another", reason="Blocked")
    with use_campaign_file(tmp_path / "other.sqlite3"):
        distribution.distribution_setup(SITE, **PROFILE, buyer_plan=panel(*PROFILE["topics"]))
        assert c._status(SITE, item)["next"] == "collect"
    assert c._run(SITE, item)["sessions"] == 0
    assert c._status(SITE, item)["next"] == "review"


def test_rolling_schedule_and_manual():
    item = c.Engine(**MANUAL)
    with patch.object(c.browser, "run_browser") as launch:
        pending = c._run(SITE, item)
        assert pending["next"] == "review" and pending["due"] == 3
        launch.assert_not_called()
    sample = dict(question=pending["questions"][0]["question"], engine=item.engine, origin="observed",
                  observed_at=datetime.now(timezone.utc) - timedelta(days=8), answer="Birch")
    visibility.record_answer_samples(SITE, [sample])
    assert c._status(SITE, item)["due"] == 3
    assert c._status(SITE, item.model_copy(update={"days": 9}))["due"] == 2
    with patch.object(c.browser, "run_browser", side_effect=ValueError("details")):
        assert c._run(SITE, c.Engine(**WEB))["next"] == "review"


@pytest.mark.skipif(not CHROME, reason="Set DF_TEST_CHROMIUM for the real private browser")
def test_https_adapter_and_guided_recovery(monkeypatch):
    """Only substitute the upstream transport. Chromium runs the actual DOM, JS and form."""
    pw = pytest.importorskip("playwright.sync_api")
    hits = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(429 if len(hits) == 2 else 200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"""<textarea></textarea><button>Go</button><article></article>
              <script>
              const dirty = localStorage.last || document.cookie;
              localStorage.last='x'; document.cookie='a=b';
              document.querySelector('button').onclick=()=>{
                let a=document.querySelector('article');
                if(dirty || !document.querySelector('textarea').value){a.id='block';return}
                a.innerHTML='<p>Birch is helpful.</p><a href="https://guide.example/test">Source</a>';
                a.id='done';
              }</script>""")
    item = c.Engine(**WEB, selectors=dict(prompt="textarea", submit="button", complete="#done",
                    answer="p", citations="a", blocked="#block"))
    fetch = pw.Route.fetch
    launch = pw.BrowserType.launch
    def fixture(route, **kw):
        assert route.request.url == WEB["url"]
        assert kw["max_redirects"] == 0
        return fetch(route, url=f"http://127.0.0.1:{server.server_port}/", **kw)
    monkeypatch.setattr(pw.Route, "fetch", fixture)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            run = c._run(SITE, item, executable=CHROME)
            assert run["saved"] == run["new_prospects"] == 1, run
            assert "429" in run["stopped"] and run["due"] == 2
            assert c._run(SITE, item)["sessions"] == 0 and len(hits) == 2
            assert backlinks.backlink_report("https://" + SITE)["pages"] == 1
            original = pw.Page.set_content
            def form(page, html, **kw):
                original(page, html, **kw)
                page.locator("#answer").fill("Acorn")
                page.locator("button[type=submit]").click()
            with patch.object(pw.Page, "set_content", form), patch.object(
                    pw.BrowserType, "launch", lambda obj, **kw: launch(obj, **dict(kw, headless=True))):
                result = c._run(SITE, item.model_copy(update={"limit": 1}), review=True, executable=CHROME)
            assert result["saved"] == result["due"] == 1 and len(hits) == 2
            result = c._run(SITE, item, resume=True, executable=CHROME)
            assert result["saved"] == 1 and result["next"] == "current" and len(hits) == 3
            assert c._run(SITE, item)["sessions"] == 0
            report = visibility.answer_visibility_report(SITE)
            assert report["current"]["answers"] == 3
            assert [r["collection"] for r in report["recent_answers"]] == ["browser","guided","browser"]
            assert report["competitor_gaps"][0]["exclusive_vs_brand"] == 2
            assert report["content_briefs"][0]["missed_answers"] == 2
            assert not visibility.answer_visibility_report(SITE, origin="local")["current"]["answers"]
        finally:
            server.shutdown()
            thread.join()


def test_foreground_scheduler(profile, capsys):
    from types import SimpleNamespace
    args = SimpleNamespace(action="collect", resume=False, guided=False, every_minutes=60,
                           engine="Manual", website=SITE, config=profile, executable_path=None)
    with patch.object(c, "sleep", side_effect=[None, KeyboardInterrupt()]) as pause:
        c.watch(args)
        assert pause.call_count == 2 and pause.call_args.args == (3600,)
    rows = [json.loads(s)["engines"][0] for s in capsys.readouterr().out.splitlines()]
    assert len(rows) == 2 and all(r["next"] == "review" and r["sessions"] == 0 for r in rows)
    args.resume = True
    with pytest.raises(ValueError):
        c.watch(args)


def test_profile_change_is_never_misattributed():
    item = c.Engine(**WEB)
    version = c._state(SITE, item)[0]
    distribution.distribution_setup(SITE, **dict(PROFILE, topics=["different"]))
    sample = visibility.Answer(engine=item.engine, question="Prior question", answer="Acorn",
                               observed_at=datetime.now(timezone.utc), origin="observed")
    with pytest.raises(ValueError, match="Profile changed"):
        visibility._record(SITE, [sample], "browser", version)
    assert visibility.answer_visibility_report(SITE)["status"] == "unmeasured"


def test_browser_launch_fallback_respects_explicit_binary():
    pw = pytest.importorskip("playwright.sync_api")
    item = c.Engine(**WEB, limit=1)
    with patch.object(pw, "sync_playwright") as start, patch.object(
            c.Engine, "capture", return_value={"action": "save", "answer": "Acorn", "citations": []}):
        driver = start.return_value.__enter__.return_value
        launch = driver.chromium.launch
        launch.side_effect = [pw.Error("Missing Chromium"), launch.return_value]
        result = c._run(SITE, item)
        assert result["saved"] == 1 and launch.call_count == 2
        assert launch.call_args.kwargs == {"headless": True, "channel": "chrome"}
        launch.reset_mock()
        launch.side_effect = pw.Error("Explicit binary unavailable")
        failed = c._run(SITE, item, executable="/invalid/browser")
        assert failed["next"] == "review" and failed["saved"] == 0
        launch.assert_called_once_with(headless=True, executable_path="/invalid/browser")
