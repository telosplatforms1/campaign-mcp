"""Private board controls for Instagram carousel publication and launch reviews."""
import asyncio
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from . import meta_paused
from . import ad_creation, ads_mcp, boards, drafts, history_sources, telos_sign_in
from .drafts import DraftError

_lock = asyncio.Lock()


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str
    item_id: str
    action: Literal["view", "begin", "advance", "prepare_publish", "publish", "prepare_launch", "launch"]
    plan: str = ""
    intent: str = ""
    revision: str = ""


def _plan(board_id, cmd):
    data = boards.get_creative_board(board_id)
    if issue := data.get("research_issue"):
        raise DraftError(issue)
    if data["revision"] != cmd.expected_revision:
        raise boards.BoardChanged("Campaign changed. Reload and review the current version.")
    item = next((i for i in data["board"]["items"] if i["id"] == cmd.item_id), None)
    if not item or item["placement"] != "instagram_carousel" or item["status"] in ("skipped", "ran"):
        raise DraftError("Select a proposed Instagram carousel.")
    with drafts._database() as db:
        db.execute("CREATE TABLE IF NOT EXISTS instagram_steps (board TEXT, item TEXT, state TEXT, PRIMARY KEY(board,item))")
        row = db.execute("SELECT state FROM instagram_steps WHERE board=? AND item=?", (board_id, cmd.item_id)).fetchone()
        state = json.loads(row[0]) if row else {}
        for ident, revision, raw in db.execute("SELECT id,revision,preview FROM drafts WHERE instr(preview,?) ORDER BY rowid DESC", (board_id,)):
            ad = json.loads(raw)["platforms"].get("meta", {})
            extra = ad.get("extra_creative") or {}
            if extra.get("board_id") == board_id and ad.get("format") == "instagram_carousel":
                break
        else:
            raise DraftError("Prepare an Instagram carousel draft linked to this board first.")
    if (ad.get("delivery_state") != "paused" or extra.get("status") != "PAUSED"
            or ad["placement"]["action"] != "new_campaign" or extra.get("objective") != "OUTCOME_TRAFFIC"
            or extra.get("optimization_goal") != "LANDING_PAGE_VIEWS"
            or extra.get("currency") != "CAD" or extra.get("call_to_action") != "LEARN_MORE"
            or not all(str(v).isdigit() for v in (ad["account_id"], extra.get("instagram_user_id"), extra.get("page_id")))
            or any(type(extra.get(k)) is not int or extra[k] <= 0 for k in ("flight_days", "campaign_lifetime_budget"))):
        raise DraftError("Review a paused CAD traffic campaign with a lifetime budget and Instagram identity first.")
    audience = ad["audience"]
    if (audience.get("publisher_platforms") != ["instagram"] or audience.get("instagram_positions") != ["stream"]
            or sorted(audience.get("geo_locations", {}).get("countries", [])) != sorted(ad["countries"])
            or not ad["countries"] or audience.get("age_min", 0) < 18):
        raise DraftError("Review countries, minimum age and Instagram Feed placement.")
    plan = item.get("targeting") or {}
    if ((plan.get("countries") and sorted(plan["countries"]) != sorted(ad["countries"]))
            or (plan.get("age_min") and plan["age_min"] != audience["age_min"])):
        raise DraftError("Match the paused Meta draft to the selected countries and minimum age before continuing.")
    if item.get("spend") and item["spend"]["amount_minor"] != extra["campaign_lifetime_budget"]:
        raise DraftError("The planned spend differs from the paused Meta budget. Review both before continuing.")
    if (item["media_ids"] != ad["image_ids"] or item["text"].get("primary_text") != ad["description"]
            or item["text"].get("call_to_action") != "Learn More"
            or data["board"]["destination_url"] != ad["destination_url"] or not 2 <= len(item["media_ids"]) <= 10):
        raise DraftError("The cards, copy or link changed. Update the matching paused draft before creating it.")
    key = [ident, revision, data["revision"]]
    if state and state["key"] != key:
        raise DraftError("The board or draft changed after setup. Reconcile the saved Meta steps before continuing.")
    if window := (item.get("spend") or {}).get("schedule"):
        dates = drafts.Schedule.model_validate(window)
        if dates.start == "now":
            raise DraftError("Linked carousels require a fixed start time. Choose a date before setup.")
        if not dates.end or dates.end - dates.start != timedelta(days=extra["flight_days"]):
            raise DraftError("Match the start and end times to the approved carousel duration.")
        if not state.get("campaign_id") and dates.start <= datetime.now(timezone.utc):
            raise DraftError("Choose a future start time before creating the carousel.")
        state.update(start=window["start"], end=window["end"])
    state["key"] = key
    return item, ad, state


def _save(board_id, item_id, state):
    with drafts._database() as db:
        db.execute("INSERT OR REPLACE INTO instagram_steps VALUES(?,?,?)", (board_id, item_id, json.dumps(state)))


def _proposal(ad, s):
    e, placement = ad["extra_creative"], ad["placement"]
    a = {"ad_account_id": ad["account_id"]}
    if not s.get("campaign_id"):
        return "campaign", "ads_create_campaign", dict(a, campaign_name=placement["campaign_name"],
            objective="OUTCOME_TRAFFIC", buying_type="AUCTION", campaign_lifetime_budget=e["campaign_lifetime_budget"])
    if not s.get("adset_id"):
        if not s.get("start"):
            return "ad set", None, None
        return "ad set", "ads_create_ad_set", dict(a, campaign_id=s["campaign_id"], ad_set_name=placement["group_name"],
            billing_event="IMPRESSIONS", optimization_goal="LANDING_PAGE_VIEWS", destination_type="WEBSITE",
            start_time=s["start"], end_time=s["end"], targeting=json.dumps(ad["audience"], sort_keys=True))
    hashes = s.get("hashes", [])
    if len(hashes) < len(ad["image_ids"]):
        index = len(hashes)
        label = f"card {index+1} of {len(ad['image_ids'])}"
        if s.get("completion"):
            return "save " + label, "ads_finalize_local_ad_image_upload", dict(a, completion_token=s["completion"])
        image = ad["image_ids"][index]
        with drafts._database() as db:
            fmt, raw = drafts._image(db, image)
        ext = "png" if raw.startswith(b"\x89PNG") else "jpeg"
        return "upload " + label, "ads_creative_upload_local_image", dict(a, image_name=f"card-{index+1}.{ext}",
            mime_type="image/"+ext, file_size=len(raw), image_sha256=image)
    if not s.get("creative_id"):
        return "carousel", "ads_create_creative", dict(a, page_id=e["page_id"], instagram_user_id=e["instagram_user_id"],
            message=ad["description"], link_url=ad["destination_url"], call_to_action_type="LEARN_MORE",
            cards=[{"image_hash": h, "link_url": ad["destination_url"]} for h in hashes])
    if not s.get("ad_id"):
        return "ad", "ads_create_ad", dict(a, ad_set_id=s["adset_id"], ad_name=ad["headline"],
            creative=json.dumps({"creative_id": s["creative_id"]}))
    return "complete", None, None


async def _call(grant, name, args):
    response = await telos_sign_in.call_tool(grant, name, args)
    data = history_sources.payload(response)
    if response.isError or data.get("isError") or data.get("error_code"):
        if data.get("error_code") in ("campaign_draft_error","ad_creation_failed") and isinstance(data.get("error"), str):
            raise DraftError(data["error"])
        if name.startswith(("x_ads_", "prepare_x_")) or args.get("provider") == "x":
            if data.get("error_code") == "ad_write_connection_required":
                raise DraftError("Authorize X ad management in Connectors.")
            if name == "prepare_x_ads_action":
                raise DraftError("Telos could not prepare the X workflow. Check the hosted version and X connection. No ad was submitted.")
            raise DraftError("Telos could not confirm this X operation. Check X before retrying.")
        raise DraftError("DF could not confirm this step. Check the connection and approval before retrying.")
    return data


def _unpack(data):
    if data.get("structuredContent"):
        return data["structuredContent"]
    if data.get("content"):
        return json.loads(data["content"][0]["text"])
    return data


async def _record(s, tool, args, result):
    delivery_tool = tool in ("ads_create_campaign", "ads_create_ad_set", "ads_create_ad")
    if (result.get("error") or result.get("error_code")
            or delivery_tool and result.get("status", "PAUSED") not in ("PAUSED", "DRAFT")):
        raise DraftError("Meta did not confirm a paused result. Check Ads Manager before continuing.")
    if tool == "ads_creative_upload_local_image":
        url = urlsplit(result["upload_url"])
        if url.scheme != "https" or not (url.hostname or "").endswith((".facebook.com", ".fbcdn.net", ".meta.com")):
            raise DraftError("Meta did not return a supported upload address.")
        with drafts._database() as db:
            _, raw = drafts._image(db, args["image_sha256"])
        async with httpx.AsyncClient(timeout=90, follow_redirects=False, trust_env=False) as client:
            response = await client.post(url.geturl(), headers=result["upload_headers"], content=raw)
            response.raise_for_status()
            s["completion"] = response.json()["completion_token"]
    elif tool == "ads_finalize_local_ad_image_upload":
        image_hash = result.get("image_hash") or result["hash"]
        if not re.fullmatch("[a-fA-F0-9]{32,64}", image_hash):
            raise DraftError("Meta did not confirm the card image.")
        s.setdefault("hashes", []).append(image_hash)
        s.pop("completion")
    else:
        key = {"ads_create_campaign":"campaign_id", "ads_create_ad_set":"adset_id",
               "ads_create_creative":"creative_id", "ads_create_ad":"ad_id"}[tool]
        ident = result.get(key) or result.get(key.replace("adset", "ad_set")) or result.get("id")
        if not str(ident).isdigit():
            raise DraftError("Meta did not return an ID. Check Ads Manager before continuing.")
        s[key] = str(ident)
        if delivery_tool and result.get("status") == "DRAFT":
            s.setdefault("staged", {})[key] = str(ident)


async def _local(name, args):
    """Only the private board may confirm local proposals, never the agent tool catalog."""
    ad_creation.require_local_account()
    meta = ads_mcp.PLATFORMS["meta"]
    saved = await run_in_threadpool(meta._grant)
    if not set(meta.write_scopes).issubset(saved.scopes):
        raise DraftError("Reconnect Meta with ad management in Connectors.")
    if name == "meta_ads_call_tool":
        return await run_in_threadpool(meta.call_tool, **args)
    if name == "prepare_meta_ads_action":
        return await run_in_threadpool(meta.prepare_action, **args)
    if name == "ad_preview_status":
        return await run_in_threadpool(drafts.get_preview, **args)
    if name == "create_approved_ad":
        await run_in_threadpool(drafts.approve_ad, args["draft_id"], args["revision"], ["meta"], require_pending=True)
        return await run_in_threadpool(ad_creation.create_approved_ad, **args)
    raise DraftError("Unsupported board action.")


async def _draft_rows(call, account, **fields):
    data = _unpack(await call("meta_ads_call_tool", {
        "name": "ads_get_ad_entities",
        "arguments": {"ad_account_id": account, "object_state": "draft", **fields},
    }))
    rows = data.get("ad_drafts", [])
    return json.loads(rows) if isinstance(rows, str) else rows


async def _recover_campaign(call, ad, state):
    # Reconcile the previous submission only when Meta confirms one matching
    # draft created during the original approval window.
    if (not state.get("sending") or not state.get("pending") or state.get("campaign_id")
            or not state.get("expires")):
        return False
    rows = await _draft_rows(call, ad["account_id"], level="campaign")
    def matches(row):
        values = row.get("values", {})
        return (
            row.get("action") == "add" and row.get("ad_object_type") == "campaign"
            and row.get("source") == "mcp_campaign_creation"
            and row.get("validation_status") == "VALIDATED"
            and str(row.get("ad_object_id", "")).isdigit()
            and state["expires"] - 1805 <= (row.get("time_updated") or 0) <= state["expires"]
            and values.get("name", {}).get("new") == ad["placement"]["campaign_name"]
            and values.get("buying_type", {}).get("new") == "AUCTION"
            and values.get("objective", {}).get("new") in ("OUTCOME_TRAFFIC", "LINK_CLICKS")
            and values.get("lifetime_budget", {}).get("new") == ad["extra_creative"]["campaign_lifetime_budget"]
            and not row.get("active_errors") and not row.get("publish_error")
        )
    match = [row for row in rows if matches(row)]
    if len(match) != 1:
        return False
    state["campaign_id"] = str(match[0]["ad_object_id"])
    state.setdefault("staged", {})["campaign_id"] = state["campaign_id"]
    state.pop("pending")
    state.pop("sending")
    return True


async def _verify(call, account, state):
    level = state["verify"]
    ident = state[level+"_id"]
    if state.get("staged", {}).get(level+"_id") == ident:
        rows = await _draft_rows(call, account, object_ids=[ident])
        if not any(str(row.get("ad_object_id")) == ident and row.get("action") == "add"
                   and not row.get("active_errors") and not row.get("publish_error") for row in rows):
            raise DraftError("Meta has not validated the unpublished draft.")
        state.pop("verify")
        return
    query = dict(ad_account_id=account, level=level, fields=["id","status","effective_status"], object_ids=[ident])
    data = _unpack(await call("meta_ads_call_tool", dict(name="ads_get_ad_entities",arguments=query)))
    rows = data.get("ad_entities", [])
    if isinstance(rows,str):
        rows = json.loads(rows)
    if not any(str(row.get("id")) == ident and row.get("status") == "PAUSED"
               and row.get("effective_status") != "ACTIVE" for row in rows):
        raise DraftError("Meta has not confirmed paused status. Recheck before continuing.")
    state.pop("verify")


async def _bundle(ad, state, grant):
    campaign_id, adset_id = state["campaign_id"], state["adset_id"]
    if state.get("staged", {}).get("campaign_id") != campaign_id or not adset_id:
        raise DraftError("Check the existing Meta campaign and ad set before publishing.")
    source = await _draft_rows(lambda name, args: _call(grant, name, args), ad["account_id"],
                               object_ids=[campaign_id])
    adset = next((meta_paused.fields(row) for row in source if row.get("ad_object_id") == adset_id), None)
    if not adset:
        raise DraftError("The saved Meta ad set was not found.")
    variant = {key: ad[key] for key in ("account_id", "account_name", "audience", "headline", "description", "image_ids")}
    variant.update(format=meta_paused.FORMAT, placement={
        **ad["placement"], "action": "reuse", "campaign_id": campaign_id, "group_id": adset_id
    }, extra_creative={
        **ad["extra_creative"], "start": adset["start_time"], "end": adset["end_time"]
    })
    expected = {**variant, "countries": ad["countries"], "delivery_state": "paused"}
    meta_paused.verify_meta_draft(source, expected)
    destination = urlsplit(ad["destination_url"])
    brief = {
        "image_id": ad["image_ids"][0],
        "headline": ad["headline"],
        "description": ad["description"],
        "countries": ad["countries"],
        "destination_url": destination._replace(query="", fragment="").geturl(),
        "audience": "Instagram Feed, US and Canada, ages 18+, broad Advantage+",
        "hook": "AI campaigns",
    }
    proposal = await _call(grant, "prepare_ad", {"brief": brief, "platforms": {"meta": variant}})
    actual = proposal["preview"]["platforms"]["meta"]
    if any(actual.get(key) != value for key, value in expected.items()):
        raise DraftError("The hosted approval differs from the board. Nothing was published.")
    if urlsplit(actual["destination_url"])._replace(query="", fragment="") != destination._replace(query="", fragment=""):
        raise DraftError("The hosted destination differs from the board.")
    return {key: proposal[key] for key in ("draft_id", "revision", "review_url")}


async def _publish_action(cmd, grant, ad, item, state, board_id):
    if not grant or telos_sign_in.WRITE_SCOPE not in grant.scopes or telos_sign_in.isolated() or os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") == "1":
        raise DraftError("Use your Telos session with ad management to publish this campaign.")
    if cmd.plan != ":".join([*state["key"], "telos"]) or item["status"] != "approved":
        raise DraftError("Review the current creative, budget and targeting first.")
    saved = state.get("publish_bundle")
    if cmd.action == "prepare_publish":
        if not saved:
            saved = await _bundle(ad, state, grant)
            state["publish_bundle"] = saved
            _save(board_id, item["id"], state)
        return {"review": saved, "started": state.get("publish_started", False)}
    if not saved or saved["revision"] != cmd.revision:
        raise DraftError("Open the latest campaign approval.")
    if not state.get("publish_started"):
        preview = await _call(grant, "ad_preview_status", {"draft_id": saved["draft_id"]})
        if preview["revision"] != saved["revision"]:
            raise DraftError("The campaign review changed.")
        if "meta" not in preview["approved_platforms"]:
            return {"waiting": saved["review_url"]}
        state["publish_started"] = True
        _save(board_id, item["id"], state)
    identifiers = {"draft_id": saved["draft_id"], "revision": saved["revision"], "provider": "meta"}
    staged = state.get("publish_staged_ids")
    if staged:
        result = await _call(grant, "publish_staged_carousel_paused", {**identifiers, **staged})
    else:
        result = await _call(grant, "create_approved_ad", identifiers)
        if result.get("status") == "ad_staged":
            state["publish_staged_ids"] = {key: result[key] for key in ("campaign_id", "ad_set_id", "ad_id")}
            _save(board_id, item["id"], state)
    if result.get("status") == "published_paused":
        state["publish_verified"] = result
        _save(board_id, item["id"], state)
    return result


async def _launch_action(cmd, grant, item, state, board_id):
    if (not grant or telos_sign_in.WRITE_SCOPE not in grant.scopes or telos_sign_in.isolated()
            or os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") == "1"):
        raise DraftError("Use your Telos session with ad management to launch this campaign.")
    if cmd.plan != ":".join([*state["key"], "telos"]) or item["status"] != "approved":
        raise DraftError("Review the current campaign before launching.")
    publication = state.get("publish_bundle")
    if not publication or not state.get("publish_verified"):
        raise DraftError("Verify paused publication before launching.")
    if cmd.action == "prepare_launch":
        result = await _call(grant, "prepare_instagram_carousel_launch", {
            "publish_draft_id": publication["draft_id"], "publish_revision": publication["revision"], "provider": "meta",
        })
        if result.get("status") == "already_active":
            return result
        draft_id = result.get("draft_id", "")
        if not re.fullmatch("[a-f0-9]{32}", draft_id):
            raise DraftError("Telos did not return a valid launch review.")
        settings = result["preview"]["platforms"]["meta"]["arguments"]
        review = {"draft_id": draft_id, "revision": result["revision"]}
        state["launch_review"] = review
        _save(board_id, item["id"], state)
        return {"review": {**review, "review_url":
                "https://app.telosplatforms.com/distribution-factory/connect?ad_draft=" + draft_id},
                "budget": settings["lifetime_budget"], "end": settings["end"]}
    review = state.get("launch_review")
    if not review or review["revision"] != cmd.revision:
        raise DraftError("Open the latest launch review.")
    result = await _call(grant, "launch_approved_instagram_carousel", {**review, "provider": "meta"})
    if result.get("status") in ("enabled", "delivering"):
        state["launch_verified"] = result
        _save(board_id, item["id"], state)
    return result


async def handle(request):
    cmd = Command.model_validate_json(await request.body())
    board_id = request.path_params["board_id"]
    async with _lock:
        item, ad, state = await run_in_threadpool(_plan, board_id, cmd)
        extra = ad["extra_creative"]
        pending = state.get("pending")
        approved = False
        grant = telos_sign_in.grant()
        mode = "telos" if grant else "local"
        if state.get("mode", mode) != mode:
            raise DraftError("Restore the original connection before resuming this draft.")
        plan = ":".join([*state["key"], mode])
        if (cmd.action == "view" and grant and state.get("sending") and not state.get("verify")
                and await _recover_campaign(lambda name, args: _call(grant, name, args), ad, state)):
            pending = None
            _save(board_id, item["id"], state)
        if cmd.action in ("prepare_publish", "publish"):
            return await _publish_action(cmd, grant, ad, item, state, board_id)
        if cmd.action in ("prepare_launch", "launch"):
            return await _launch_action(cmd, grant, item, state, board_id)
        if cmd.action != "view":
            if cmd.plan != plan:
                raise DraftError("The account, budget or creative changed. Review the latest draft.")
            if state.get("ad_id") and not state.get("verify"):
                raise DraftError("This ad has already been created.")
            if state.get("sending") and not state.get("verify"):
                raise DraftError("Check the last submission in Meta. DF has blocked a duplicate request.")
            if (os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") == "1" or getattr(telos_sign_in, "isolated", lambda: False)()
                    or grant and telos_sign_in.WRITE_SCOPE not in grant.scopes):
                raise DraftError("Enable ad management in Connectors → Telos.")
            if cmd.action == "begin":
                if not grant:
                    ad_creation.require_local_account()
                    meta = ads_mcp.PLATFORMS["meta"]
                    try:
                        local = await run_in_threadpool(meta._grant)
                    except Exception:
                        raise DraftError("Connect Meta in DF before creating a campaign.") from None
                    if not set(meta.write_scopes).issubset(local.scopes):
                        raise DraftError("Enable ad management for the local Meta account.")
                if item["status"] != "approved":
                    current = await run_in_threadpool(boards.decide, board_id, cmd.expected_revision,
                                                      [cmd.item_id], "approved")
                    state["key"][-1] = current["revision"]
                state.update(mode=mode, intent=secrets.token_hex(24),
                             expires=datetime.now(timezone.utc).timestamp()+1800)
                _save(board_id, item["id"], state)
                return {"intent":state["intent"], "board_revision":state["key"][-1],
                        "plan":":".join([*state["key"], mode])}
            if (item["status"] != "approved" or not cmd.intent or state.get("intent") != cmd.intent
                    or state.get("expires",0) < datetime.now(timezone.utc).timestamp()):
                raise DraftError("Review this campaign again before creating it.")
            if cmd.revision != (pending or {}).get("revision", ""):
                raise DraftError("The campaign step changed. Reload before continuing.")
            async def call(name, args):
                if grant:
                    return await _call(grant, name, args)
                return await _local(name, args)

            if state.get("verify"):
                try:
                    await _verify(call, ad["account_id"], state)
                except Exception:
                    raise DraftError("Meta has not confirmed paused status. Recheck before continuing.") from None
                state.pop("sending")
                _save(board_id, item["id"], state)
                return {"verified": True}
            if state.get("campaign_id") and not state.get("start"):
                start = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)
                state.update(start=start.isoformat(), end=(start+timedelta(days=extra["flight_days"])).isoformat())
            label, tool, args = _proposal(ad, state)
            if not tool:
                raise DraftError("No remaining proposal.")
            exact = {"tool":tool, "arguments":args}
            try:
                if not pending:
                    match = None
                    if grant and tool == "ads_create_campaign":
                        for row in (await call("list_ad_drafts", {"limit":50}))["drafts"]:
                            if row.get("pending_action") != tool or "meta" not in row["platforms"]:
                                continue
                            candidate = await call("ad_preview_status", {"draft_id":row["draft_id"]})
                            if candidate["preview"]["platforms"]["meta"] == exact:
                                match = candidate
                                break
                    result = match or await call("prepare_meta_ads_action", exact)
                    if result["preview"]["platforms"]["meta"] != exact:
                        raise DraftError("The saved proposal differs from the review.")
                    state["pending"] = pending = {k:result[k] for k in ("draft_id","revision","review_url") if k in result}
                    _save(board_id, item["id"], state)
                check = await call("ad_preview_status", {"draft_id":pending["draft_id"]})
                if check["revision"] != pending["revision"] or check["preview"]["platforms"]["meta"] != exact:
                    raise DraftError("Proposal changed. Review the new version before continuing.")
                approved = "meta" in check["approved_platforms"]
                if grant and not approved:
                    expected = "https://app.telosplatforms.com/distribution-factory/connect?ad_draft=" + pending["draft_id"]
                    if pending.get("review_url") != expected or not re.fullmatch("[a-f0-9]{32}", pending["draft_id"]):
                        raise DraftError("Unable to verify the Telos approval address.")
                    return {"waiting": expected, "revision":pending["revision"], "step":label}
                else:
                    _, _, latest = await run_in_threadpool(_plan, board_id, cmd)
                    if latest.get("intent") != cmd.intent or latest.get("sending"):
                        raise DraftError("Another review took over. Check the campaign before retrying.")
                    state["sending"] = True
                    _save(board_id, item["id"], state)
                    result = await call("create_approved_ad", dict(provider="meta", draft_id=pending["draft_id"],
                                                                            revision=pending["revision"]))
                    await _record(state, tool, args, _unpack(result))
                    state.pop("pending")
                    level = {"ads_create_campaign":"campaign", "ads_create_ad_set":"adset","ads_create_ad":"ad"}.get(tool)
                    if level:
                        state["verify"] = level
                        _save(board_id, item["id"], state)
                        await _verify(call, ad["account_id"], state)
                    state.pop("sending")
                    pending, approved = None, False
                    _save(board_id, item["id"], state)
            except DraftError:
                raise
            except Exception:
                raise DraftError("Unable to verify the Meta response. Refresh this panel and check account activity.") from None
        return dict(publish_allowed=bool(state.get("staged") and state.get("adset_id") and mode == "telos"),
                    published=state.get("publish_verified"),
                    launched=state.get("launch_verified"),
                    staged=bool(state.get("staged")), plan=plan, campaign=ad["placement"]["campaign_name"], mode=mode, verify=state.get("verify"), account=ad["account_id"], username=extra["instagram_username"], targeting=ad["audience"],
                    budget=extra["campaign_lifetime_budget"], days=extra["flight_days"], url=ad["destination_url"],
                    step=_proposal(ad,state)[0], revision=(pending or {}).get("revision",""), uncertain=bool(state.get("sending")),
                    ids={k:v for k,v in state.items() if k.endswith("_id")}, start=state.get("start"), end=state.get("end"))
