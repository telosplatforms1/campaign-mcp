"""Exercise the installed reader with a public profile, real MCP client and synthetic network responses."""
import argparse, asyncio, json, httpx, os, tempfile, time
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from threading import Thread
from urllib.parse import parse_qs, urlsplit, urlencode
from playwright.sync_api import sync_playwright, expect
from campaign_mcp import haro
from distribution_connectively import read_open, Feed

profile={"topics":["AI gateway","agent sandboxes","AI memory","MCP servers"], "competitors":["Zep"]}
rows=[]
for i,q in enumerate(['What data helps you select an AI gateway for model fallback? Use 100–200 words.',
                      'How do you budget for idle time in agent sandboxes?',
                      'How do you test AI memory when two people share a device?',
                      'Which payment installments should a florist choose?',
                      'What skills matter for AI founders?']):
    rows.append(dict(featuredQuestionId=i+1,source="Example Journal",question=q,
                isHaroQuery=i!=4, rejectsAi=i==0,due_date=(datetime.now(timezone.utc)+timedelta(days=i,hours=6)).isoformat(),
                publicLink=f"https://www.connectively.us/public-link/example/{i}",
                categories=["Practice"]))
calls=[]
def handle(request):
    msg=json.loads(request.content)
    assert request.headers["authorization"]=="Bearer fixture"
    if msg["method"]=="initialize":
        payload={"serverInfo":{"name":"fixture","version":"1"},"capabilities":{"tools":{}},
                     "protocolVersion":msg["params"]["protocolVersion"]}
    elif msg["method"]=="notifications/initialized":return httpx.Response(202)
    elif msg["method"]=="tools/list":
        payload={"tools":[{"name":"questions_listOpen","inputSchema":{"type":"object"}}]}
    else:
        assert msg["method"]=="tools/call" and msg["params"]["name"]=="questions_listOpen"
        assert msg["params"]["arguments"]=={}
        calls.append(msg["params"]["name"])
        payload={"content":[{"type":"text","text":json.dumps(rows)}]}
    return httpx.Response(200,json={"jsonrpc":"2.0","id":msg["id"],"result":payload})
class TestFeed(Feed):
    def __init__(self):
        super().__init__()
        self.client_id="fixture"
        self.authorize="https://example.invalid/auth"
        self.fail=False
    def _exchange(self,**data):
        assert data["code"]=="fixture"
        self.access='fixture'
    def fetch(self):
        if self.fail:
            self.disconnect()
            raise ValueError('fixture: do not render this')
        assert self.status=='connected'
        return asyncio.run(read_open(self.access,transport=httpx.MockTransport(handle)))
parser=argparse.ArgumentParser()
parser.add_argument("--board",action="store_true",help="Test the integrated Campaigns navigation and private routes")
parser.add_argument("--screenshots",type=Path,help="Existing directory for synthetic browser previews")
parser.add_argument("--answers",action="store_true",help="Exercise drafting, cancellation and submission with mocks")
args=parser.parse_args()

@contextmanager
def serve(feed):
    if args.board:
        from campaign_mcp import board_server, boards, distribution
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{
                "XDG_CONFIG_HOME": directory, "CAMPAIGN_MCP_SANDBOX_FILE": str(Path(directory)/"sample.db")
            }), patch.object(haro,"installed_feed",return_value=feed), patch.object(haro,"apple_mail",return_value=[]):
            distribution.distribution_setup("telosplatforms.com",brand="Telos",**profile)
            boards.save_creative_board(boards.Board(
                name="Example launch", brand="Telos", destination_url="https://telosplatforms.com",
                items=[{"placement":"linkedin_post","hook":"ease"},{"placement":"instagram_reel","hook":"ease"}]))
            app=board_server.BoardServer()
            thread=Thread(target=app.run,daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if app.server.started:break
                    time.sleep(.05)
                assert app.server.started
                yield app.link()
            finally:
                app.server.should_exit=True
                thread.join(timeout=5)
        return
    http,link=haro.server({"source":"Apple Mail","site":"example.org","topics":profile["topics"]+profile["competitors"]+["LLM"]}, lambda:[],feed=feed)
    Thread(target=http.serve_forever,daemon=True).start()
    try:
        yield link
    finally:
        http.shutdown()
        http.server_close()

with sync_playwright() as pw:
 b=pw.chromium.launch(channel="chrome",headless=True)
 for w in [1330,820,390]:
  f=TestFeed()
  with serve(f) as link:
   context=b.new_context(viewport={"width":w,"height":940},color_scheme="dark" if w==820 else "light")
   def route(r):
     url=r.request.url
     if url.startswith("https://example.invalid/auth"):
         params=parse_qs(urlsplit(url).query)
         dest=params['redirect_uri'][0]+'?'+urlencode(dict(state=params['state'][0],code='fixture'))
         return r.fulfill(status=302,headers={"location":dest})
     if urlsplit(url).netloc==urlsplit(link).netloc:return r.continue_()
     return r.abort()
   context.route("**/*",route)
   p=context.new_page()
   p.set_default_timeout(8000)
   errors=[]
   p.on('pageerror',lambda e:errors.append(str(e)))
   def navigation():
    if w<=1080:
     p.get_by_role("button",name="Open navigation").click()
     p.locator(".df-drawer[open]").wait_for()
   if args.answers:
    from unittest.mock import Mock
    f.profiles=Mock(return_value=[dict(id=8,name="Jane Smith")])
    f.submit=Mock(return_value="sent")
    p.goto(link)
    if args.board:
     p.goto("http://"+urlsplit(link).netloc+"/haro/")
    p.click("#feed")
    p.click("#confirm")
    p.wait_for_selector("#list button")
    print(w,p.inner_text("#prepare"),flush=True)
    assert "2" in p.inner_text("#prepare")
    draft="We check each running sandbox once per minute. We stop it after five minutes without a job, then restart it on demand."
    with patch("campaign_mcp.subscription.structured",return_value={"answer":draft,"missing":""}) as model:
     p.once("dialog",lambda d:d.accept())
     p.click("#prepare")
     expect(p.locator("#progress")).to_contain_text("2 of 2 ready")
     assert model.call_count==2
    p.click("#tabDrafts")
    p.locator("#list button").first.click()
    assert p.input_value("#draft")==draft
    p.fill("#draft",draft+" Edited.")
    p.click("#profiles")
    p.select_option("#expert","8")
    p.once("dialog",lambda d:d.dismiss())
    p.click("#send")
    f.submit.assert_not_called()
    p.once("dialog",lambda d:d.accept())
    p.click("#send")
    expect(p.locator("#result")).to_have_text("Submitted to Connectively.")
    f.submit.assert_called_once_with(2,8,draft+" Edited.")
    assert not errors,errors
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    print(w,"passed",flush=True)
    context.close()
    continue
   p.goto(link)
   if args.board:
    p.get_by_role("link",name="Example launch").click()
    p.wait_for_url("**/campaigns/*")
    navigation()
    platforms=p.get_by_role("group",name="Platforms")
    platforms.get_by_role("button",name="LinkedIn",exact=True).click()
    if w<=1080:navigation()
    expect(platforms.get_by_role("button",name="LinkedIn",exact=True)).to_have_attribute("aria-pressed","true")
    p.get_by_role("link",name="Campaigns",exact=True).click()
    p.wait_for_url("**/")
    navigation()
    for label, expected in [
        ("Advertising", ["Campaigns", "Ad drafts", "Ad performance"]),
        ("Research", ["AEO/GEO", "Competitor research", "Research signals"]),
        ("Content & PR", ["Content", "Backlinks", "Article inclusion", "HARO inbox"]),
    ]:
     group=p.get_by_role("group",name=label,exact=True)
     toggle=group.get_by_role("button",name=label,exact=True)
     expect(group.get_by_role("link")).to_have_text(expected)
     toggle.click()
     expect(group.get_by_role("link")).to_have_count(0)
     expect(toggle).to_have_attribute("aria-expanded","false")
     toggle.press("Enter")
     expect(group.get_by_role("link")).to_have_text(expected)
    entry=p.get_by_role("link",name="HARO inbox")
    entry.wait_for()
    expect(entry).to_have_css("color","rgb(255, 255, 255)")
    if args.screenshots:p.screenshot(path=args.screenshots/f"campaigns-{w}.png",animations="disabled")
    p.get_by_role("button",name="Research",exact=True).click()
    if w>1080:
     p.get_by_role("button",name="Collapse sidebar").click()
     expect(p.get_by_role("link",name="AEO/GEO")).to_be_visible()
    entry.click()
    p.wait_for_url("**/haro/")
    p.wait_for_selector("#app")
    if w>1080:p.get_by_role("button",name="Expand sidebar").click()
    navigation()
    assert p.inner_text("#site")=="telosplatforms.com"
    assert p.is_visible("#campaigns")
    research=p.get_by_role("button",name="Research",exact=True)
    expect(research).to_have_attribute("aria-expanded","false")
    expect(p.get_by_role("button",name="Content & PR")).to_have_attribute("aria-expanded","true")
    research.click()
    if w<=1080:p.keyboard.press("Escape")
   else:
    assert p.is_hidden("#campaigns")
   p.wait_for_selector('#feed')
   p.click('#feed')
   p.click('#confirm')
   p.wait_for_selector('#list button')
   assert p.locator('#list button').count()==4
   assert '3 topic matches' in p.inner_text('#feedInfo')
   navigation()
   if w>1080:expect(p.locator(".df-sidebar")).to_have_css("width","240px")
   if args.screenshots:p.screenshot(path=args.screenshots/f"inbox-{w}.png",animations="disabled")
   folder=p.get_by_role("button",name="HARO inbox",exact=True)
   folder.click()
   assert p.is_hidden("#tabs")
   folder.click()
   assert p.is_visible("#tabs")
   if w<=1080:p.get_by_role("button",name="Close navigation").click()
   else:
    p.get_by_role("button",name="Collapse sidebar").click()
    expect(p.locator(".df-sidebar")).to_have_css("width","64px")
    if args.screenshots:p.screenshot(path=args.screenshots/f"compact-{w}.png")
    p.get_by_role("button",name="Expand sidebar").click()
   p.check('#match')
   assert p.locator('#list button').count()==3
   p.locator('#list button').first.click()
   assert p.is_visible('#reader') and p.is_visible('#list')==(w>760)
   if w<=760:
     p.click('#back')
     assert p.is_hidden('#reader') and p.is_visible('#list')
     p.keyboard.press("Enter")
     assert p.is_visible('#reader')
   assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
   assert 'No AI' in p.inner_text('#tags')
   assert '100–200' in p.inner_text('#count')
   assert p.locator('#original').get_attribute('href')==rows[0]["publicLink"]
   assert p.locator('#copyAddress').is_hidden()
   p.fill('#draft','My own example.')
   assert p.is_visible('#draftNote')==(w<=1080)
   if w<=760:
     assert p.inner_text('#back')=='Back to Drafts'
   p.click('#feed')
   p.get_by_text('Refresh questions',exact=True).wait_for()
   p.locator("#feedInfo").filter(has_text="0 new").wait_for()
   assert p.input_value('#draft')=='My own example.'
   f.fail=True
   p.click('#feed')
   p.locator("#feedInfo").filter(has_text="unavailable").wait_for()
   assert p.input_value('#draft')=='My own example.'
   navigation()
   p.click('#import')
   p.fill('#paste','Summary: A second channel\nEmail: private@helpareporter.net\nQuery: What is AI memory?')
   p.click('#confirm')
   p.wait_for_selector('#dialog',state='hidden')
   navigation()
   assert p.get_by_role("button",name="Inbox 4",exact=True).count()==1
   assert p.get_by_role("button",name="Drafts 1",exact=True).count()==1
   p.click("#tabDrafts")
   p.locator('#list button').first.click()
   assert p.input_value('#draft')=='My own example.'
   assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
   if args.board:
    p.on("dialog",lambda dialog:dialog.accept())
    navigation()
    p.click("#campaigns")
    p.wait_for_url("**/")
    navigation()
    p.get_by_role("link",name="HARO inbox").wait_for()
   assert not errors,errors
   print(w,'5 synthetic rows, 4 HARO, 3 topic matches. Authorization callback, deadline, no-AI, draft retention, refresh, outage and fallback passed.', flush=True)
   context.close()
 b.close()
print('Tool calls',calls)
