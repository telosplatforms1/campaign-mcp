"""No live search traffic. Test the installed presets against local DOM responses."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from df_query_fixtures import panel
from campaign_mcp import collectors, distribution, visibility
from campaign_mcp.engine_ui import _read, Stop
from campaign_mcp.storage import use_campaign_file
from campaign_mcp.visibility_dashboard import dashboard

SITE = "acorn.example"
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
CHROME = os.environ.get("DF_TEST_CHROMIUM")


@pytest.fixture(autouse=True)
def owner(tmp_path):
    with use_campaign_file(tmp_path / "one.sqlite3"):
        distribution.distribution_setup(SITE, brand="Acorn", topics=["invoicing"], competitors=["Birch"], buyer_plan=panel("invoicing"))
        yield


def test_permissioned_presets_never_launch_automatically():
    engines = collectors._load(SITE, EXAMPLES / "permissioned-engines.json")
    assert len(engines) == 3
    for e in engines:
        assert e.mode == "manual" and not e.authorized
        with pytest.raises(ValueError):
            collectors.Engine.model_validate(dict(e.model_dump(), mode="browser"))
        with patch.object(collectors.browser, "run_browser") as launch:
            assert collectors._run(SITE,e)["next"] == "review"
            launch.assert_not_called()


def test_host_assets_are_names_only():
    with pytest.raises(ValueError):
        collectors.Engine(engine="test", url="https://search.example", assets=["https://other.test/"])


def test_evidence_filters_ownership_and_html_escaping(tmp_path):
    now = datetime.now(timezone.utc)
    samples = [dict(engine=e, question="</summary><script>attack()</script>", answer="Birch extra words",
                    observed_at=now, origin=origin, citations=["https://source.example/"])
               for e,origin in [("A","observed"),("B","observed"),("A","local")]]
    visibility.record_answer_samples(SITE,samples)
    result = visibility.answer_visibility_evidence(SITE,limit=1)
    assert result["next_offset"] == 1
    next_page = visibility.answer_visibility_evidence(SITE,offset=1)
    assert next_page["next_offset"] is None and next_page["answers"][0]["engine"] == "b"
    assert len(visibility.answer_visibility_evidence(SITE,engine="A")["answers"]) == 1
    assert len(visibility.answer_visibility_evidence(SITE,origin="local")["answers"]) == 1
    with pytest.raises(ValueError):
        visibility.answer_visibility_evidence(SITE,offset=-1)
    html = dashboard(visibility.answer_visibility_report(SITE),"Acorn",result["answers"])
    assert "extra words" not in html and "<script>attack()" not in html and "&lt;script&gt;" in html
    with use_campaign_file(tmp_path / "two.sqlite3"):
        distribution.distribution_setup(SITE, brand="Acorn",topics=["invoicing"],competitors=["Birch"], buyer_plan=panel("invoicing"))
        assert not visibility.answer_visibility_evidence(SITE)["answers"]


@pytest.fixture
def page():
    if not CHROME:
        pytest.skip("Set DF_TEST_CHROMIUM for browser fixture tests")
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME)
        try:
            yield browser.new_page()
        finally:
            browser.close()


def test_search_card_chips_and_streaming(page):
    item = collectors._load(SITE, EXAMPLES / "live-engines.json")[0]
    page.set_content("""<textarea class="mantine-Textarea-input"></textarea>
    <button type="submit" onclick="document.querySelector('aside').hidden=false"><span>Search</span></button>
    <aside class="mantine-Alert-root" hidden>Enable AI Responses?
      <button onclick="document.querySelector('main').hidden=false;setTimeout(finish,350)">Yes, please</button></aside>
    <main hidden aria-busy="true" aria-live="polite"><div class="mantine-Typography-root"><p>partial</p>
    <span hidden>Invisible</span><a data-size="compact-xs" href="https://source.example/a">Acorn</a></div></main>
    <a href="https://unrelated.example">Acorn</a><script>function finish(){
      document.querySelector('p').textContent='Birch';
      document.querySelector('main').setAttribute('aria-busy','false')}</script>""")
    result = _read(page,item,"test",lambda: None)
    assert result == dict(action="save",answer="Birch",citations=["https://source.example/a"])
    with pytest.raises(Stop,match="already present"):
        _read(page,item,"test again",lambda: None)


def test_status_form_never_collects_search_listing(page):
    item = collectors._load(SITE, EXAMPLES / "live-engines.json")[1]
    page.set_content("""<textarea placeholder="Type your search here..."></textarea>
    <label>AI Overview<input type="checkbox"></label><button id="component-15">Search</button>
    <div id="component-19"><textarea disabled></textarea></div>
    <div id="component-20"><textarea disabled></textarea></div>
    <a href="https://list.example">Search listing</a>
    <script>document.querySelector('button').onclick=()=>{
       document.querySelector('#component-19 textarea').value="Search successful!";
       document.querySelector('#component-20 textarea').value='Birch see https://citation.example/.'}
    </script>""")
    result = _read(page,item,"test",lambda:None)
    assert result["citations"] == ["https://citation.example/"]
    assert "listing" not in result["answer"]


@pytest.mark.parametrize("index,form,result",[
 (0, '<textarea id="prompt-textarea"></textarea><button data-testid="send-button">Go</button>',
     '<article><div data-message-author-role="assistant"><div class="markdown">Birch</div></div>'
     '<button data-testid="copy-turn-action-button">Copy</button></article>'),
 (1, '<textarea id="ask-input"></textarea>',
     '<main><div class="prose">Birch</div><button aria-label="Copy">Copy</button></main>'),
 (2, '<textarea name="q"></textarea>',
     '<div data-attrid="AIOverview"><div data-attrid="wa:/description">Birch</div></div>'),
])
def test_private_template_shapes_only(page,index,form,result):
    item = collectors._load(SITE, EXAMPLES / "permissioned-engines.json")[index]
    page.set_content(form+"""<div id="result"></div><script>
    function show(){document.querySelector('#result').innerHTML="""+json.dumps(result)+"""}
    document.addEventListener('keydown',e=>{if(e.key==='Enter')show()});
    document.addEventListener('click',e=>{if(e.target.tagName==='BUTTON')show()})
    </script>""")
    assert _read(page,item,"question",lambda:None)["answer"]=="Birch"


def test_dashboard_mobile_layout_and_filtering(page):
    entry = dict(question="Which provider?",engine="site",observed="2026-05-01T00:00:00+00:00",
                 prompted=False,mentions=["Birch"],citations=["https://source.example/"+"a"*90],own_sources=[])
    page.set_viewport_size({"width":375,"height":800})
    page.set_content(dashboard(visibility.answer_visibility_report(SITE), "Acorn", [entry]))
    assert page.locator(".grid > *").count()==4
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.locator("summary").click()
    assert page.locator("article").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.locator("input").fill("Missing")
    assert not page.locator("article").is_visible()


@pytest.mark.parametrize("idx,prompt,body", [
    (0, '<rich-textarea><div contenteditable="true" role="textbox"></div></rich-textarea><button aria-label="Send message">Send</button>',
     '<model-response><div class="model-response-text"><div class="markdown">{text}<source-inline-chip>Acorn</source-inline-chip></div></div><message-actions>{copy}</message-actions></model-response>'),
    (1, '<button aria-label="Search"></button><textarea id="prompt-textarea"></textarea><button data-testid="send-button">Send</button>',
     '<article><div data-message-author-role="assistant"><div class="markdown">{text}</div></div><button data-testid="copy-turn-action-button">Copy</button></article>'),
    (2, '<textarea id="ask-input"></textarea>', '<main><div class="prose">{text}</div>{copy}</main>'),
    (3, '<textarea name="q"></textarea>', '<div data-attrid="AIOverview"><div data-attrid="wa:/description">{text}</div></div>'),
    (4, '<button aria-label="AI Mode"></button><textarea name="q"></textarea>', '<div data-attrid="AIAnswer"><div data-attrid="wa:/description">{text}</div>{copy}</div>'),
    (5, '<div contenteditable="true" class="ProseMirror"></div>', '<div data-is-streaming="false"><div class="font-claude-response">{text}</div>{copy}</div>'),
    (6, '<textarea id="userInput"></textarea>', '<div data-content="ai-message"><div data-testid="message-content">{text}</div>{copy}</div>'),
    (7, '<textarea aria-label="Ask Grok"></textarea>', '<div class="message-bubble"><div class="response-content-markdown">{text}</div>{copy}</div>'),
    (8, '<div role="textbox" contenteditable="true"></div>', '<div role="article"><div data-testid="message-text">{text}</div>{copy}</div>'),
    (9, '<textarea name="message"></textarea>', '<div data-message-author-role="assistant"><div class="prose">{text}</div>{copy}</div>'),
    (10, '<textarea id="chat-input"></textarea>', '<div class="ds-message"><div class="ds-markdown">{text}</div>{copy}</div>'),
    (11, '<textarea id="chat-input"></textarea>', '<div id="response-message-1"><div class="markdown-prose">{text}</div>{copy}</div>'),
])
def test_installed_engine_dom_contracts(page, idx, prompt, body, monkeypatch):
    """Fixtures exercise extraction, not live provider compatibility or authorization."""
    monkeypatch.delenv("CAMPAIGN_MCP_COLLECTORS_FILE", raising=False)
    item = collectors._available(SITE)[idx]
    assert (item.mode == "browser") == item.authorized == (idx == 0)
    if idx:
        with patch.object(collectors.browser, "run_browser") as launch:
            assert collectors._run(SITE, item)["next"] == "review"
            launch.assert_not_called()
    citation = '<a class="citation" data-state="done" data-ved="x" data-testid="webpage-citation-pill" href="https://source.example/">Source</a>'
    if idx == 0:
        citation = "<link-block>" + citation + "</link-block>"
    result = body.format(text="Birch" + citation, copy='<button aria-label="Copy"></button>')
    page.set_content(prompt + '<a href="https://other.example/">Other</a><section></section><script>'
        'const show=()=>document.querySelector("section").innerHTML=' + json.dumps(result) + ';'
        'document.addEventListener("keydown",e=>{if(e.key==="Enter")show()});'
        'document.addEventListener("click",e=>{if(e.target.innerText==="Send")show()});</script>')
    page.set_default_timeout(2500)
    data = _read(page, item, "Which vendor?", lambda: None)
    assert data["answer"] == "Birch"
    assert data["citations"] == ["https://source.example/"]
    if idx == 0:
        assert data["source_labels"] == ["Acorn"] and not data["citations_complete"]


def test_private_review_respects_workspace_and_engine(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_COLLECTORS_FILE", raising=False)
    with patch.object(collectors.browser, "run_browser") as launch:
        with pytest.raises(ValueError):
            collectors.private_review(SITE, "Claude | en-CA")
        with use_campaign_file(None):
            with pytest.raises(ValueError):
                collectors.private_review(SITE, "https://arbitrary.example/")
        launch.assert_not_called()



def test_gemini_search_urls_are_not_backlink_prospects():
    from campaign_mcp.engine_ui import _direct_sources
    links = ["https://www.google.com/search?q=https://example.com",
             "https://www.google.com/url?q=source", "https://cloud.google.com/pricing"]
    assert list(_direct_sources(links)) == links[-1:]
