import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import pytest
from campaign_mcp import board_instagram as ig, drafts

@pytest.fixture
def anyio_backend():
    return 'asyncio'

@pytest.fixture
def plan():
    return dict(account_id="88", image_ids=["a","b"], audience={"geo_locations":{"countries":["US","CA"]},
        "instagram_positions":["stream"],"publisher_platforms":["instagram"],"age_min":18},
        placement={"campaign_name":"Carousel","group_name":"Feed"},
        extra_creative={"campaign_lifetime_budget":7000,"flight_days":7,"instagram_username":"example",
                        "instagram_user_id":"101","page_id":"102"},destination_url="https://example.org",
        headline="Demo",description="Copy")

def request(action, revision='', intent='', plan='draft:v1:board:telos'):
    return SimpleNamespace(path_params={"board_id":"one"}, body=AsyncMock(return_value=json.dumps(
        dict(action=action, revision=revision, intent=intent, plan=plan, item_id="two", expected_revision="board"))))

@pytest.mark.anyio
async def test_campaign_honors_both_approvals_and_prevents_replay(plan):
    item = {"id":"two","status":"proposed"}
    state = {"key":["draft","v1","board"]}
    approved = []
    calls = []
    _, tool, args = ig._proposal(plan,state)
    assert args["campaign_lifetime_budget"] == 7000 and "campaign_daily_budget" not in args
    async def gateway(grant, name, values):
        calls.append(name)
        if name == "meta_ads_call_tool":
            assert values["arguments"]["object_ids"] == ["100"]
            return {"ad_entities":[{"id":"100","status":"PAUSED"}]}
        if name == "list_ad_drafts":
            return {"drafts":[{"pending_action":tool,"platforms":["meta"],"draft_id":"a"*32}]}
        if name == "ad_preview_status":
            return {"draft_id":"a"*32,"revision":"rev","approved_platforms":approved,
                "review_url":"https://app.telosplatforms.com/distribution-factory/connect?ad_draft="+("a"*32), "preview":{"platforms":{"meta":{"tool":tool,"arguments":args}}}}
        assert name == "create_approved_ad" and values=={"draft_id":"a"*32,"revision":"rev","provider":"meta"}
        return {"content":[{"text":json.dumps({"campaign_id":"100","status":"PAUSED"})}]}
    with patch.object(ig, "_plan", return_value=(item,plan,state)), patch.object(ig,"_save"), \
         patch.object(ig.telos_sign_in,"grant",return_value=SimpleNamespace(scopes=["campaign:ads"])), \
         patch.object(ig,"_call",gateway):
        assert (await ig.handle(request("view")))["budget"]==7000
        with pytest.raises(drafts.DraftError): await ig.handle(request("advance"))
        assert not calls
        with patch.object(ig.boards, "decide", return_value={"revision":"board"}) as decision:
            intent=(await ig.handle(request("begin")))["intent"]
            decision.assert_called_once_with("one","board",["two"],"approved")
        item["status"]="approved"
        assert "waiting" in await ig.handle(request("advance",intent=intent))
        assert "waiting" in await ig.handle(request("advance","rev",intent))
        assert "create_approved_ad" not in calls
        approved.append("meta")
        with pytest.raises(drafts.DraftError): await ig.handle(request("advance","old",intent))
        assert (await ig.handle(request("advance","rev",intent)))["ids"] == {"campaign_id":"100"}
        with pytest.raises(drafts.DraftError): await ig.handle(request("advance","rev",intent))
        assert calls.count("create_approved_ad")==1

def test_adset_and_creative_preserve_plan(plan):
    state={"campaign_id":"100","start":"2027-01-01","end":"2027-01-08"}
    _,tool,args=ig._proposal(plan,state)
    assert tool=="ads_create_ad_set" and json.loads(args["targeting"])==plan["audience"]
    assert "lifetime_budget" not in args and "daily_budget" not in args
    state.update(adset_id="102",hashes=["second","first"])
    _,tool,args=ig._proposal(plan,state)
    assert tool=="ads_create_creative"
    assert [c["image_hash"] for c in args["cards"]]==state["hashes"]
    state.update(creative_id="103")
    _,tool,args=ig._proposal(plan,state)
    assert tool=="ads_create_ad" and args["ad_set_id"]=="102" and "status" not in args

@pytest.mark.anyio
async def test_active_response_is_not_success():
    with pytest.raises(drafts.DraftError):
        await ig._record({}, "ads_create_campaign",{}, {"id":"10","status":"ACTIVE"})

@pytest.mark.anyio
async def test_local_confirmation_is_bound_to_exact_paused_revision(plan):
    state={"key":["draft","v1","board"]}
    item={"id":"two","status":"approved"}
    _,tool,args=ig._proposal(plan,state)
    d={"draft_id":"a","revision":"b","preview":{"platforms":{"meta":{"tool":tool,"arguments":args}}},"approved_platforms":[]}
    meta=SimpleNamespace(write_scopes=("ads_management",),_grant=lambda:SimpleNamespace(scopes=["ads_management"]),
                         prepare_action=lambda **kw:d,call_tool=lambda **kw:{"ad_entities":[{"id":"555","status":"PAUSED"}]})
    with patch.object(ig,"_plan",return_value=(item,plan,state)),patch.object(ig,"_save"), \
         patch.object(ig.telos_sign_in,"grant",return_value=None),patch.dict(ig.ads_mcp.PLATFORMS,meta=meta), \
         patch.object(ig.drafts,"get_preview",return_value=d), patch.object(ig.drafts,"approve_ad") as approve, \
         patch.object(ig.ad_creation,"create_approved_ad",return_value={"campaign_id":"555","status":"PAUSED"}) as create:
        plan_id="draft:v1:board:local"
        with pytest.raises(drafts.DraftError): await ig.handle(request("begin",plan="stale"))
        intent=(await ig.handle(request("begin",plan=plan_id)))["intent"]
        with pytest.raises(drafts.DraftError): await ig.handle(request("advance","stale",intent,plan_id))
        approve.assert_not_called()
        create.assert_not_called()
        assert (await ig.handle(request("advance","",intent,plan_id)))["ids"]=={"campaign_id":"555"}
        approve.assert_called_once_with("a","b",["meta"],require_pending=True)
        create.assert_called_once_with(provider="meta",draft_id="a",revision="b")

@pytest.mark.anyio
async def test_full_board_run_and_duplicate_protection(plan):
    item = {"id":"two","status":"approved"}
    state={"key":["draft","v1","board"]}
    saved, executed = {}, []
    async def local(name,args):
        if name=="prepare_meta_ads_action":
            d={"draft_id":str(len(saved)), "revision":"r", "preview":{"platforms":{"meta":args}}, "approved_platforms":[]}
            saved[d["draft_id"]]=d
            return d
        if name=="ad_preview_status": return saved[args["draft_id"]]
        if name=="meta_ads_call_tool":
            return {"ad_entities":[{"id":args["arguments"]["object_ids"][0],"status":"PAUSED"}]}
        assert name=="create_approved_ad"
        act=saved[args["draft_id"]]["preview"]["platforms"]["meta"]
        executed.append(act["tool"])
        assert "status" not in act["arguments"]
        if act["tool"]=="ads_creative_upload_local_image":
            return {"upload_url":"https://upload.facebook.com/example","upload_headers":{}}
        if act["tool"]=="ads_finalize_local_ad_image_upload":
            return {"image_hash":str(len(executed))*32}
        return {"id":str(len(executed)), "status":"PAUSED"}
    meta=SimpleNamespace(write_scopes=("ads_management",),_grant=lambda:SimpleNamespace(scopes=["ads_management"]))
    with patch.object(ig,"_plan",return_value=(item,plan,state)),patch.object(ig,"_save"), \
         patch.object(ig.telos_sign_in,"grant",return_value=None),patch.dict(ig.ads_mcp.PLATFORMS,meta=meta), \
         patch.object(ig,"_local",local),patch.object(ig.drafts,"_database"),patch.object(ig.drafts,"_image",return_value=("png",b"\\x89PNG")), \
         patch.object(ig.httpx,"AsyncClient") as client:
        client.return_value.__aenter__.return_value.post=AsyncMock(return_value=SimpleNamespace(
            raise_for_status=lambda:None,json=lambda:{"completion_token":"fixture"}))
        view=await ig.handle(request("view"))
        start=await ig.handle(request("begin",plan=view["plan"]))
        command=request("advance",intent=start["intent"],plan=start["plan"])
        for _ in range(8):
            result=await ig.handle(command)
        assert result["step"]=="complete"
        assert executed==["ads_create_campaign","ads_create_ad_set"]+["ads_creative_upload_local_image",
            "ads_finalize_local_ad_image_upload"]*2+["ads_create_creative","ads_create_ad"]
        with pytest.raises(drafts.DraftError): await ig.handle(command)

@pytest.mark.anyio
async def test_recovers_exact_unpublished_campaign_without_replaying_creation(plan):
    candidate = {
        "ad_object_id": "100", "ad_object_type": "campaign",
        "source": "mcp_campaign_creation", "action": "add",
        "time_updated": 900, "validation_status": "VALIDATED",
        "values": {"name": {"new": "Carousel"}, "objective": {"new": "LINK_CLICKS"},
                   "buying_type": {"new": "AUCTION"}, "lifetime_budget": {"new": 7000}},
    }
    state = {"sending": True, "expires": 1800, "pending": {"revision": "rev"}}
    call = AsyncMock(return_value={"ad_drafts": json.dumps([candidate, {**candidate, "time_updated": 3000}])})
    assert await ig._recover_campaign(call, plan, state)
    assert state["campaign_id"] == "100"
    assert state["staged"] == {"campaign_id": "100"}
    assert "sending" not in state and "pending" not in state
    assert call.call_args.args[0] == "meta_ads_call_tool"
    assert call.call_args.args[1]["arguments"]["object_state"] == "draft"
    state["verify"] = "campaign"
    await ig._verify(call, plan["account_id"], state)
    assert "verify" not in state


@pytest.mark.anyio
async def test_published_board_requires_its_own_launch_review(plan):
    item = {"id": "two", "status": "approved"}
    state = {"key": ["draft", "v1", "board"], "publish_bundle": {"draft_id": "published", "revision": "paused"},
             "publish_verified": {"ad_id": "103"}}
    launch = {"draft_id": "a" * 32, "revision": "live",
              "preview": {"platforms": {"meta": {"arguments": {
                  "lifetime_budget": "CAD 70.00", "end": "2026-12-29T09:37:58-05:00",
              }}}}}
    gateway = AsyncMock(side_effect=[launch, {"status": "awaiting_approval"},
                                     {"status": "enabled", "ad_id": "103"}])
    with (
        patch.object(ig, "_plan", return_value=(item, plan, state)),
        patch.object(ig, "_save"),
        patch.object(ig.telos_sign_in, "grant", return_value=SimpleNamespace(scopes=["campaign:ads"])),
        patch.object(ig, "_call", gateway),
    ):
        with pytest.raises(drafts.DraftError, match="latest launch review"):
            await ig.handle(request("launch", revision="paused"))
        prepared = await ig.handle(request("prepare_launch"))
        assert prepared["budget"] == "CAD 70.00"
        assert prepared["end"] == "2026-12-29T09:37:58-05:00"
        assert (await ig.handle(request("launch", revision="live")))["status"] == "awaiting_approval"
        assert (await ig.handle(request("launch", revision="live")))["status"] == "enabled"
        assert state["launch_verified"]["ad_id"] == "103"
    assert [call.args[1] for call in gateway.await_args_list] == [
        "prepare_instagram_carousel_launch", "launch_approved_instagram_carousel", "launch_approved_instagram_carousel",
    ]
