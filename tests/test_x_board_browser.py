"""Exercise the real board controls with a fake transport and no ad account."""

import os
from pathlib import Path
import pytest


@pytest.mark.skipif(
    not os.getenv("DF_TEST_CHROMIUM"),
    reason="Set DF_TEST_CHROMIUM for the local board test",
)
def test_x_launch_confirmation():
    from playwright.sync_api import sync_playwright

    root = Path(__file__).parents[1] / "src" / "campaign_mcp" / "board"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
        page = browser.new_page(viewport={"width": 380, "height": 740})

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
          const {xAccountField}=await import('/delivery.js');
          const accounts=[{account:'456',ad_connection_id:'default',label:'Default',name:'Org',status:'UNDER_REVIEW'},
            {account:'123',ad_connection_id:'personal',label:'Personal',name:'Saad',status:'ACCEPTED'}];
          const item={id:'post',placement:'x_post',targeting:{countries:['US']},
             spend:{currency:'USD',period:'daily',amount_minor:1000}};
          window.calls=[];
          const board={data:{board:{},revision:'v1'},pending:new Set(),
            providerDrafts:{hosted:true,placements:['x_post']},
            save:async()=>true, say:()=>{},
            adopt(result){item.x_account=result.account; this.data.revision='v2';},
            render(){document.body.replaceChildren(xAccountField(this,item),manualReview(this,item));},
            async send(path,method,input){
              if (input.action==='accounts') return {accounts};
              if (input.ad_connection_id!=='personal' || input.account!=='123') throw Error('Wrong X account');
              if (input.action==='select_account') return {account:accounts[1]};
              calls.push(input.action);
              if(input.action==='inspect') return {values:{account:'123'},issues:['Check currency']};
              if(input.action==='submit') return {done:false};
              if(input.action==='launch') return {done:true,active:true,campaign:'C'};
              return {inputs:input,tracking:'verified',step:calls.includes('submit')?'launch_x_website_campaign':'build_x_website_draft',
                review:'https://fixture.invalid/approval',preview:{arguments:{
                  plan:{account:'123',funding:'F',spend:item.spend,start:'2099-01-01',post:'Post',
                    headline:'Headline',destination_url:'https://example.org'},
                  line:{daily_budget_amount_local_micro:10000000},resources:{campaign_id:'C'}}}};
            }};
          board.render();
        }""")
        page.set_default_timeout(3000)
        assert "null" not in page.locator("body").inner_text()

        def click(name):
            page.get_by_role("button", name=name).click()

        selector=page.get_by_label("X ad account",exact=True)
        selector.select_option("personal/123")
        page.get_by_text("Ad account approved by X",exact=True).wait_for()
        assert selector.input_value()=="personal/123"
        click("Continue to launch")
        click("Check X account")
        assert page.get_by_label("Ad account ID").input_value() == "123"
        click("Prepare platform draft")
        click("Create approved X draft")
        click("Review X launch")
        assert page.evaluate("calls") == ["inspect", "prepare", "submit", "prepare"]
        assert "no total cap" in page.locator("body").inner_text()
        click("Confirm launch on X")
        assert page.evaluate("calls.at(-1)") == "launch"
        assert "confirmed activation" in page.locator("body").inner_text()
        page.evaluate("""async () => {
          const {manualReview}=await import('/manual.js');
          const item={id:'post',placement:'linkedin_post',targeting:{countries:['CA']},
            spend:{currency:'CAD',period:'total',amount_minor:7000,schedule:{start:'now',end:'2099-01-04T00:00:00Z'}}};
          window.calls=[];
          const board={data:{board:{},revision:'v1'},pending:new Set(),spec:()=>({platform:'LinkedIn'}),
            providerDrafts:{hosted:false,placements:['linkedin_post'],launch_review:true},
            async send(path,method,input){
              if(input.action==='options') return input.account?{groups:[{id:'9',name:'Active'}]}:
                {accounts:[{id:'1',name:'Company',currency:'CAD'}],launch_available:true};
              if(input.account!=='1'||input.group!=='9') throw Error('Wrong account or group');
              calls.push(input.action);
              if(input.action==='submit') return {staged:true};
              if(input.action==='launch') return {done:true,active:true,campaign:'123',status:'PENDING',serving:false};
              return {step:calls.length===1?'prepare_ad':'enable_reviewed_campaign',
                inputs:input,tracking:'verified',preview:{},token:'test'};
            }};
          document.body.replaceChildren(manualReview(board,item));
        }""")
        click("Continue to launch")
        click("Prepare platform draft")
        click("Approve and submit step")
        click("Review paid launch")
        assert page.evaluate("calls") == ["prepare", "submit", "prepare"]
        click("Launch on LinkedIn")
        assert page.evaluate("calls.at(-1)") == "launch"
        assert "In LinkedIn review" in page.locator("body").inner_text()
        page.evaluate("""async () => {
          const {manualReview}=await import('/manual.js');
          const item={id:'post',placement:'linkedin_post',targeting:{countries:['CA']},
            spend:{currency:'CAD',period:'total',amount_minor:7000,schedule:{start:'now',end:'2099-01-04T00:00:00Z'}}};
          window.calls=[];
          const board={data:{board:{},revision:'v2'},pending:new Set(),spec:()=>({platform:'LinkedIn'}),
            providerDrafts:{hosted:true,placements:['linkedin_post'],inline_launch:true},
            async send(path,method,input){
              if(input.action==='options') return input.account?{groups:[{id:'9',name:'Active'}]}:
                {accounts:[{id:'1',name:'Company',currency:'CAD'}],launch_available:true,paid_launch:true};
              if(!input.paid_launch || input.account!=='1'||input.group!=='9') throw Error('Wrong account or intent');
              calls.push(input.action);
              if(input.action==='send_code') return {sent:true};
              if(input.action==='confirm_spend'){
                if(input.code!=='12345678') throw Error('Incorrect code');
                window.authorized=true;
                return {authorized:true};
              }
              if(input.action==='launch') return {done:true,active:true,campaign:'123',serving:true};
              return {step:'prepare_paid_campaign',inputs:input,tracking:'verified',token:'test',
                review:'https://fixture.invalid/approval',authorized:!!window.authorized && input.action==='authorization'};
            }};
          window.resumeReview=()=>{
            window.calls=[];
            const send=board.send.bind(board);
            board.send=(path,method,input)=>input.action==='options'?
              {pending_paid:true,inputs:{account:'1',group:'9',paid_launch:true}}:send(path,method,input);
            document.body.replaceChildren(manualReview(board,item));
          };
          document.body.replaceChildren(manualReview(board,item));
        }""")
        pages=len(page.context.pages)
        click("Launch ad")
        page.get_by_role("button",name="Send code").wait_for()
        assert page.evaluate("calls")==["prepare"]
        page.evaluate("resumeReview()")
        click("Launch ad")
        click("Send code")
        page.get_by_label("Email code").fill("00000000")
        click("Authorize spending")
        page.get_by_text("Incorrect code").wait_for()
        click("Send another code")
        page.get_by_label("Email code").fill("12345678")
        click("Authorize spending")
        page.get_by_text("Spending authorized.",exact=False).wait_for()
        assert page.evaluate("calls")==["prepare","authorization","send_code","confirm_spend","send_code","confirm_spend"]
        assert page.url=="https://fixture.invalid/" and len(page.context.pages)==pages
        click("Launch ad")
        page.get_by_text("Live",exact=True).wait_for(timeout=9000)
        assert page.evaluate("calls.slice(-2)")==["authorization","launch"]
        assert len(page.context.pages)==pages
        browser.close()
