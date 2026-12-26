"""No public search requests. The optional Chromium test runs only on loopback."""
import asyncio
from datetime import datetime, timezone
import json
import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from mcp.server.fastmcp import FastMCP

from df_query_fixtures import panel
from campaign_mcp import backlinks, catalog, distribution, visibility
from campaign_mcp import visibility_browser as runner
from campaign_mcp.storage import use_campaign_file

SITE = "example.org"
PROFILE = dict(brand="Acorn", topics=["invoicing"], competitors=["Birch"])


@pytest.fixture(autouse=True)
def profile(tmp_path):
    with use_campaign_file(tmp_path / "profile.sqlite3"):
        distribution.distribution_setup(SITE, **PROFILE, buyer_plan=panel(*PROFILE["topics"]))
        yield


def test_due_is_private_scoped_and_does_not_reveal_answers(tmp_path):
    plan = runner.browser_visibility_plan(SITE, "A")
    assert plan["total"] == plan["due"] == 3
    question = plan["questions"][0]["question"]
    visibility.record_answer_samples(SITE, [dict(engine="A", question=question,
        origin="observed", observed_at=datetime.now(timezone.utc), answer="Acorn")])
    assert runner.browser_visibility_plan(SITE, "a")["due"] == 2
    assert runner.browser_visibility_plan(SITE, "B")["due"] == 3
    assert runner.browser_visibility_plan(SITE, "a", origin="local")["due"] == 3
    assert not any("brand_mentions" in q for q in plan["questions"])
    with use_campaign_file(tmp_path / "different.sqlite3"):
        distribution.distribution_setup(SITE, **PROFILE, buyer_plan=panel(*PROFILE["topics"]))
        assert runner.browser_visibility_plan(SITE, "A")["due"] == 3


def test_hosted_plan_only():
    for enabled in [True, False]:
        server = FastMCP("test")
        catalog.register_tools(server, hosted=True, state_enabled=enabled)
        tools = {item.name: item for item in asyncio.run(server.list_tools())}
        assert ("browser_visibility_plan" in tools) == enabled
        assert "run_browser" not in tools
        if enabled:
            assert tools["browser_visibility_plan"].meta["campaignManaged"]
    assert "browser_visibility_plan" in catalog.get_started("https://example.org")


@pytest.mark.parametrize("address,local", [
    ("https://search.example/",True), ("http://127.0.0.1.example:3123/",True),
    ("http://localhost:9000/",True), ("file:///dev/null",True),
    ("https://user:pass@example.org/",False), ("http://example.org/",False),
    ("https://example.org/?q=anything",False),
])
def test_address(address,local):
    with pytest.raises(ValueError):
        runner._address(address,local)


def options(**kwargs):
    defaults = dict(website=SITE,engine="Test engine",days=7,limit=4,local_page=None,
                    url="https://search.example/",locale="en-CA",timezone="America/Toronto",
                    executable_path=os.getenv("DF_TEST_CHROMIUM"))
    return SimpleNamespace(**{**defaults,**kwargs})


def test_stop_does_not_create_missing_observations():
    pytest.importorskip("playwright.sync_api")
    with patch("playwright.sync_api.sync_playwright") as start, patch.object(
            runner, "_guided", side_effect=[{"action":"skip"}, {"action":"stopped by user"}]):
        browser = start.return_value.__enter__.return_value.chromium.launch.return_value
        result = runner.run_browser(options())
        assert result["remaining"] == 3 and result["skipped"] == 1 and result["saved"] == 0
        assert browser.new_context.call_count == browser.new_context.return_value.close.call_count == 2
        browser.close.assert_called_once()


@pytest.mark.skipif(not os.environ.get("DF_TEST_CHROMIUM"),reason="Set DF_TEST_CHROMIUM to run browser tests")
def test_guided_form():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=options().executable_path)
        try:
            for action in ("skip","stop","save"):
                context = browser.new_context()
                try:
                    # Exercise the actual local form with a synthetic user. No provider is contacted.
                    context.add_init_script("window.test=true")
                    page = context.new_page()
                    original = page.set_content
                    def load(content):
                        original(content)
                        page.evaluate("""action => setTimeout(() => {
                          if(action==='save'){
                            document.querySelector('#answer').value='Birch';
                            document.querySelector('#sources').value='https://example.net/a\\nhttps://example.net/b';
                            document.querySelector('button[type=submit]').click()
                          } else document.getElementById(action).click()
                        },100)""",action)
                    with patch.object(context,"new_page",return_value=page), patch.object(page,"set_content",load):
                        result = runner._guided(context,options().url,"What is invoicing?","<b>engine</b>",1,3)
                    assert page.locator("#engine").inner_text() == "<b>engine</b>"
                    assert page.locator("#open").get_attribute("href") == options().url
                    assert page.locator("#prompt").input_value() == "What is invoicing?"
                    assert result["action"] == ("stopped by user" if action=="stop" else action)
                    if action=="save":
                        assert result["answer"] == "Birch" and len(result["citations"]) == 2
                finally:
                    context.close()
        finally:
            browser.close()


@pytest.mark.skipif(not os.environ.get("DF_TEST_CHROMIUM"),reason="Set DF_TEST_CHROMIUM to run browser tests")
def test_browser_loopback_and_isolation():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread
    pytest.importorskip("playwright.sync_api")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type","text/html")
            self.end_headers()
            self.wfile.write(b"""<input data-df-question><button data-df-submit>Run</button>
            <div><span data-df-answer></span><a data-df-citation href="https://example.net/"></a></div>
            <script>
            const clean = !localStorage.last && !document.cookie;
            document.cookie='a=b';localStorage.last='written';
            document.querySelector('button').onclick=()=>{
              document.querySelector('span').textContent='Birch';
              document.querySelector('div').dataset.dfStatus=
                clean && document.querySelector('input').value?'complete':'blocked';
            }
            </script>""")

    with HTTPServer(("127.0.0.1",0),Handler) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            config=options(url=None,local_page=f"http://127.0.0.1:{server.server_port}/")
            result=runner.run_browser(config)
            assert result["saved"] == result["sessions"] == 3
            assert runner.run_browser(config)["sessions"] == 0
            assert visibility.answer_visibility_report(SITE)["status"] == "unmeasured"
            assert backlinks.backlink_report("https://example.org")["pages"] == 0
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.skipif(not os.environ.get("DF_TEST_CHROMIUM"), reason="Set DF_TEST_CHROMIUM for a local browser")
def test_question_link_waits_for_user_and_is_not_evidence(monkeypatch):
    from urllib.parse import parse_qs, urlsplit
    monkeypatch.delenv("CAMPAIGN_MCP_COLLECTORS_FILE", raising=False)
    playwright = pytest.importorskip("playwright.sync_api")
    engine = "ChatGPT Search | en-CA"
    question = 'What about É2B & 10% #test?'
    plan = runner.browser_visibility_plan(SITE, engine)
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=options().executable_path)
        try:
            context = browser.new_context()
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            def choose(*args, **kwargs):
                assert len(context.pages) == 1
                page.evaluate("() => { window.open = (...args) => {window.lastOpen = args} }")
                assert page.evaluate("window.lastOpen") is None
                page.get_by_role("button", name="Open with question").click()
                link, target, features = page.evaluate("window.lastOpen")
                assert target == "_blank" and features == "noopener,noreferrer"
                assert urlsplit(link).netloc == "chatgpt.com"
                assert parse_qs(urlsplit(link).query) == dict(q=[question], hints=["search"])
                page.locator("#skip").click()
            with patch.object(context, "new_page", return_value=page), patch.object(page, "wait_for_function", choose):
                assert runner._guided(context, "https://chatgpt.com/", question, engine, 1, 3,
                                      plan["review"])["action"] == "skip"
            assert not visibility.answer_visibility_evidence(SITE)["answers"]
        finally:
            browser.close()
