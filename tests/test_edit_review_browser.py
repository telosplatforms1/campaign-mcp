"""Signed launch review with a simulated provider, including a late response."""
import os
from pathlib import Path

import pytest


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Requires local Chrome")
def test_edit_pending_review():
    from playwright.sync_api import sync_playwright

    root = Path(__file__).parents[1] / "src" / "campaign_mcp" / "board"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
        page = browser.new_page(viewport={"width":380,"height":740})
        page.set_default_timeout(5000)

        def serve(route):
            name = route.request.url.split("/")[-1]
            if name.endswith(".js"):
                route.fulfill(path=root / name, content_type="application/javascript")
            else:
                route.fulfill(body="<body></body>", content_type="text/html")

        page.route("**/*", serve)
        page.goto("https://fixture.invalid/")
        page.evaluate("""async () => {
          const {manualReview}=await import('/manual.js');
          const item={id:'post',placement:'linkedin_post',targeting:{countries:['CA']},
            spend:{currency:'CAD',amount_minor:6000,period:'daily'}};
          let pending=true;
          window.calls=[];
          const board={panel:document.body,data:{revision:'v1',board:{}},pending:new Set(),
            providerDrafts:{inline_launch:true,hosted:true,placements:['linkedin_post']},
            renderPanel(){document.body.replaceChildren(manualReview(this,item))},say(){},
            async send(path,method,input){
              calls.push(input.action);
              if(input.action==='options') return pending ?
                {inputs:{paid_launch:true},pending_paid:true} :
                {accounts:[{id:'123',name:'Telos'}],groups:[{id:'456',name:'Team'}],paid_launch:true};
              if(input.action==='prepare') return {step:'prepare_paid_campaign',inputs:{},
                token:'abc',review:'https://fixture.invalid/review'};
              if(input.action==='authorization') return new Promise(resolve=>{
                window.finish=()=>resolve({authorized:true,step:'prepare_paid_campaign',
                  review:'https://fixture.invalid/review'});
              });
              if(input.action==='edit_review' && input.token==='abc'){
                pending=false;
                window.finish();
                return {detached:true};
              }
              throw Error('Unexpected request');
            }};
          board.renderPanel();
        }""")
        page.get_by_role("button",name="Launch ad",exact=True).click()
        page.wait_for_function("!!window.finish", timeout=9000)
        page.get_by_role("button", name="Edit campaign").click()
        page.get_by_role("option", name="Team",include_hidden=True).wait_for(state="attached")
        assert page.get_by_role("button", name="Launch ad").is_enabled()
        assert page.evaluate("calls") == ["options","prepare","authorization","edit_review","options","options"]
        browser.close()
