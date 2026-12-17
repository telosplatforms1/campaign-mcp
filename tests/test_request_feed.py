"""Read-only request sources never require real credentials in tests."""
import hashlib
import json
import base64
import asyncio
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import pytest
import httpx
from mcp.types import CallToolResult, TextContent
from campaign_mcp import haro

provider = pytest.importorskip("distribution_connectively")
ROW = dict(featuredQuestionId=1, isHaroQuery=True, source="Example Weekly",
           question="How do you evaluate an AI gateway?", rejectsAi=True, categories=["Technology"],
           due_date="2030-10-05T10:00:00Z", publicLink="https://www.connectively.us/public-link/demo/gateway")


def text_result(value):
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(value))])


def test_normalize():
    polluted = dict(ROW, email="discard@example.org", junk="discard", sourceUrl="https://other.invalid")
    result = provider.normalize(text_result([polluted, ROW, dict(ROW, isHaroQuery=False),
            dict(ROW, publicLink="https://connectively.us@spoof.invalid/x"),
            dict(ROW, publicLink="javascript:alert(1)"),dict(ROW,isHaroQuery="false")]))
    assert result['skipped']==3 and result['other']==1
    [item] = result["items"]
    assert item["url"]==ROW["publicLink"] and item["human"] and item["category"]=="Technology"
    assert item["due"].endswith("+00:00") and item["address"]=="" and 'discard' not in str(item)
    wrapped=CallToolResult(content=[], structuredContent={"data":{"questions":[ROW]}})
    assert provider.normalize(wrapped)["items"]==[item]
    assert provider.normalize(text_result([]))["items"]==[]
    for result in [text_result({"unknown":[]}),text_result([{"other":4}]),CallToolResult(content=[], isError=True)]:
        with pytest.raises(ValueError):
            provider.normalize(result)


def test_real_mcp_transport_with_synthetic_provider():
    methods=[]
    def handle(request):
        assert str(request.url)==provider.RESOURCE
        assert request.headers["authorization"]=="Bearer fixture"
        if request.method != "POST":
            return httpx.Response(405)
        m=json.loads(request.content)
        methods.append(m["method"])
        if m["method"]=="notifications/initialized":
            return httpx.Response(202)
        if m["method"]=="initialize":
            payload={"serverInfo":{"name":"fixture","version":"1"},"capabilities":{"tools":{}},
                     "protocolVersion":m["params"]["protocolVersion"]}
        elif m["method"]=="tools/list":
            payload={"tools":[{"name":"questions_listOpen","inputSchema":{"type":"object"}}]}
        else:
            assert m["method"]=="tools/call"
            assert m["params"]["name"]=="questions_listOpen" and m["params"]["arguments"]=={}
            payload={"content":[{"type":"text","text":json.dumps([ROW,dict(ROW,isHaroQuery=False)])}]}
        return httpx.Response(200,json={"jsonrpc":"2.0","id":m["id"],"result":payload})
    result=asyncio.run(provider.read_open("fixture",transport=httpx.MockTransport(handle)))
    assert len(result["items"])==1 and result["other"]==1
    assert [m for m in methods if m!="tools/list"]==["initialize","notifications/initialized","tools/call"]


def test_authorization():
    f=provider.Feed()
    callback="http://127.0.0.1:3142/oauth/callback"
    f.authorize=provider.ORIGIN+"/authorize"
    f.token_url=provider.ORIGIN+"/token"
    f.client_id='fixture'
    args=parse_qs(urlsplit(f.begin(callback)).query)
    assert args['code_challenge_method']==['S256']
    assert not f.finish({"code":["wrong"],"state":["bad"]}) and f.status=="pending"
    with patch.object(provider.httpx,"post") as exchange:
        exchange.return_value.raise_for_status.return_value.json.return_value=dict(
            access_token="sample",refresh_token="r",expires_in=5)
        assert f.finish({"code":["right"],"state":args["state"]})
        assert not f.finish({"code":["right"],"state":args["state"]})
        verifier=exchange.call_args.kwargs["data"]["code_verifier"]
        assert args['code_challenge'][0]==base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        with patch.object(provider,"read_open",return_value={"items":[]}) as read:
            f.fetch()
            read.assert_called_once_with("sample")
        assert exchange.call_args.kwargs["data"]["grant_type"]=="refresh_token"
    f.disconnect()
    assert f.status=='off' and not f.refresh and not f.access
    with pytest.raises(ValueError):
        f.fetch()


def test_local_routes_and_fallback():
    f=provider.Feed()
    f.authorize=provider.ORIGIN+"/authorize"
    f.client_id="demo"
    other=provider.Feed()
    http,url=haro.server({"site":"example.org"},feed=f)
    root,key=url.split("#")
    session={"Origin":root[:-1],"X-Session":key}
    runner=Thread(target=http.serve_forever,daemon=True)
    runner.start()
    try:
        with httpx.Client(base_url=root,headers=session) as c:
            assert c.post("config").json()["feed"]=="Connectively"
            assert c.post("feed/connect",headers={"Origin":"https://evil.invalid"}).status_code==403
            start=c.post("feed/connect").json()
            args=parse_qs(urlsplit(start["url"]).query)
            assert args["redirect_uri"]==[root+"oauth/callback"]
            assert c.get("oauth/callback?state=bad&code=x").status_code==400
            assert other.status=="off" and c.post("feed/status").json()["state"]=="pending"
            assert c.get("oauth/callback",params={"state":args["state"][0],"error":"access_denied"}).status_code==400
            assert c.post("feed/refresh").status_code==502
            assert c.post("feed/disconnect").json()["state"]=="off"
            assert c.post("paste",content="Summary: A\nQuery: Hello?").json()["items"][0]["body"]=="Hello?"
            assert c.post("feed/submit").status_code==404
    finally:
        http.shutdown()
        runner.join()
        http.server_close()


def test_word_limits():
    from campaign_mcp.haro_digest import word_limits
    assert word_limits("Please write 100–200 words.") == (100, 200)
    assert word_limits("50 to 90 words") == (50, 90)
    assert word_limits("under 100 words") == (None, 99)
    assert word_limits("Give a short example") == (None, None)
