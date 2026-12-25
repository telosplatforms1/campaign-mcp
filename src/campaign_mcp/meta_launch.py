"""Activate only the published objects from a separately approved carousel launch."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import uuid4

from . import ads_mcp, drafts, meta_paused

ACTION = "launch_instagram_carousel"


def _job(draft_id, revision):
    ad, state = meta_paused._claim(draft_id, revision, must_exist=True)
    if not state.get("verified") or not all(
        meta_paused.number(state.get(key)) for key in ("ad_id", "creative_id")
    ):
        raise drafts.DraftError("Verify paused publication before requesting a launch.")
    return ad, state


def _request(ad, state):
    meta = ads_mcp.PLATFORMS["meta"]
    grant = meta._grant()
    if not set(meta.write_scopes).issubset(grant.scopes):
        raise drafts.DraftError("Reconnect Meta with ad management to launch this campaign.")
    conversation = state.get("conversation") or uuid4().hex[:20]

    def call(name, read_only=True, **args):
        nonlocal conversation
        args.update(ad_account_id=ad["account_id"], client_conversation_id=conversation,
                    advertiser_job="update_existing_campaigns", scheduled_task_run=False)
        result = meta_paused.unpack(meta._run(meta._call(name, args, read_only=read_only, grant=grant)), name)
        candidate = result.get("client_conversation_id")
        if isinstance(candidate, str) and len(candidate) == 20 and candidate.isascii() and candidate.isalnum():
            conversation = candidate
        return result

    return call


def _money(value, currency):
    if not isinstance(value, dict) or value.get("unit") != currency:
        raise drafts.DraftError("Meta did not confirm the campaign currency and budget.")
    try:
        amount = Decimal(str(value.get("value")))
    except InvalidOperation:
        raise drafts.DraftError("Meta did not confirm the campaign budget.") from None
    if not amount.is_finite():
        raise drafts.DraftError("Meta did not confirm the campaign budget.")
    return amount * 100


def _snapshot(call, ad, state):
    extra, place, target = meta_paused.settings(ad)
    end = meta_paused.time(extra["end"])
    if end <= datetime.now(timezone.utc):
        raise drafts.DraftError("The approved end date has passed.")
    cid, gid, aid = place["campaign_id"], place["group_id"], state["ad_id"]
    draft = call("ads_get_ad_entities", object_state="draft", object_ids=[cid])
    if meta_paused.rows(draft, "ad_drafts") or draft.get("next_cursor"):
        raise drafts.DraftError("Resolve the unpublished Meta edits before launching.")
    result = []
    specs = (
        ("campaign", {"object_ids": [cid]}, ["lifetime_budget", "daily_budget", "objective"], cid),
        ("adset", {}, ["campaign_id", "start_time", "end_time", "daily_budget", "lifetime_budget", "optimization_goal", "targeting"], gid),
        ("ad", {}, ["campaign_id", "adset_id", "creative_id"], aid),
    )
    for level, selection, details, ident in specs:
        if not selection:
            selection = {"filtering": [{"field": "campaign_id", "operator": "IN", "value": [cid]}]}
        read = call("ads_get_ad_entities", level=level, reporting_purpose=["entity_lookup"],
                    fields=["id", "name", "status", "effective_status", "delivery", *details], **selection)
        records = meta_paused.rows(read, "ad_entities")
        if (len(records) != 1 or str(records[0].get("id")) != ident
                or (read.get("pagination") or {}).get("next_cursor") or read.get("next_cursor")):
            raise drafts.DraftError("Meta did not verify that this campaign contains only the approved ad and ad set.")
        result.append(records[0])
    campaign, adset, creative = result
    currency = extra["currency"]
    overrides = [campaign.get("daily_budget"), adset.get("daily_budget"), adset.get("lifetime_budget")]
    if (_money(campaign.get("lifetime_budget"), currency) != extra["campaign_lifetime_budget"]
            or any(value is not None and _money(value, currency) != 0 for value in overrides)):
        raise drafts.DraftError("The live Meta budget differs from the approved lifetime budget.")
    if (campaign.get("name") != place["campaign_name"]
            or campaign.get("objective") not in {"OUTCOME_TRAFFIC", "LINK_CLICKS"}
            or adset.get("name") != place["group_name"] or str(adset.get("campaign_id")) != cid
            or adset.get("optimization_goal") != extra["optimization_goal"]
            or creative.get("name") != ad["headline"] or str(creative.get("campaign_id")) != cid
            or str(creative.get("adset_id")) != gid or str(creative.get("creative_id")) != state["creative_id"]):
        raise drafts.DraftError("The live Meta campaign, ad set or creative differs from the approved carousel.")
    if changes := meta_paused.audience_changes(adset.get("targeting"), target):
        raise drafts.DraftError(f"The live Meta audience differs from the approved one: {', '.join(changes)}.")
    try:
        dates = [meta_paused.time(adset.get(field)) for field in ("start_time", "end_time")]
    except (TypeError, ValueError):
        raise drafts.DraftError("Meta did not confirm the current schedule.") from None
    if dates != [meta_paused.time(extra["start"]), end]:
        raise drafts.DraftError("The live Meta schedule differs from the approved dates.")
    return result


def prepare_instagram_carousel_launch(publish_draft_id: str, publish_revision: str, provider: Literal["meta"]) -> dict:
    """Verify the existing published carousel and prepare a separate, exact launch review in Telos."""
    with drafts.change_hosted_draft():
        ad, state = _job(publish_draft_id, publish_revision)
        launch = state.get("launch")
        if launch:
            return drafts.get_preview(launch["draft_id"])
        live = _snapshot(_request(ad, state), ad, state)
        statuses = [row.get("status") for row in live]
        if statuses == ["ACTIVE"] * 3:
            ad_row = live[-1]
            return {"status": "already_active", "effective_status": ad_row.get("effective_status"),
                    "delivery": (ad_row.get("delivery") or {}).get("status")}
        if any(status not in ("ACTIVE", "PAUSED") for status in statuses):
            raise drafts.DraftError("Review the current Meta delivery settings before launching.")
        extra = ad["extra_creative"]
        preview = drafts.save_proposal(provider, {
            "tool": ACTION, "headline": f"Launch {ad['headline']}", "arguments": {
                "ad": ad["headline"], "ad_account_id": ad["account_id"],
                "campaign_id": str(live[0]["id"]), "ad_set_id": str(live[1]["id"]), "ad_id": str(live[2]["id"]),
                "starting_statuses": dict(zip(("campaign", "ad_set", "ad"), statuses, strict=True)),
                "lifetime_budget": f"{extra['currency']} {Decimal(extra['campaign_lifetime_budget']) / 100:.2f}",
                "start": extra["start"], "end": extra["end"],
                "publish_draft_id": publish_draft_id, "publish_revision": publish_revision,
            },
        })
        state["launch"] = {key: preview[key] for key in ("draft_id", "revision")}
        meta_paused._save(publish_draft_id, publish_revision, state)
        return preview


def launch_approved_instagram_carousel(draft_id: str, revision: str, provider: Literal["meta"]) -> dict:
    """Advance the separately approved Meta carousel launch, verifying one change per call."""
    with drafts.change_hosted_draft():
        preview = drafts.get_preview(draft_id)
        variant = drafts.variant_at(preview, revision, provider)
        if variant.get("tool") != ACTION:
            raise drafts.DraftError("Approve this carousel's exact launch review first.")
        args = variant["arguments"]
        publish_id, publish_revision = args["publish_draft_id"], args["publish_revision"]
        ad, state = _job(publish_id, publish_revision)
        launch = state.get("launch", {})
        if launch.get("draft_id") != draft_id or launch.get("revision") != revision:
            raise drafts.DraftError("Open the latest launch review for this campaign.")
        if "confirmed" not in launch and provider not in preview["approved_platforms"]:
            return {"status": "awaiting_approval"}

        call = _request(ad, state)
        live = _snapshot(call, ad, state)
        configured = [row.get("status") for row in live]
        confirmed = launch.get("confirmed")
        if confirmed is None:
            confirmed = [args["starting_statuses"][level] for level, _ in meta_paused.OBJECTS]
        else:
            confirmed = confirmed.copy()
        sending = launch.get("sending")
        if sending is not None and configured[sending] == "ACTIVE":
            confirmed[sending] = "ACTIVE"
        if confirmed != configured:
            raise drafts.DraftError("Meta delivery settings changed after the review. Check the campaign before continuing.")
        if sending is not None and confirmed[sending] != "ACTIVE":
            return {"status": "activation_unconfirmed"}

        first_write = "confirmed" not in launch
        launch.update(confirmed=confirmed, sending=None)
        if "PAUSED" not in confirmed:
            meta_paused._save(publish_id, publish_revision, state)
            ad_row = live[-1]
            delivery = (ad_row.get("delivery") or {}).get("status")
            delivering = delivery == "active" and all(row.get("effective_status") == "ACTIVE" for row in live)
            return {"status": "delivering" if delivering else "enabled",
                    "ad_id": args["ad_id"], "delivery": delivery, "effective_status": ad_row.get("effective_status")}

        index = confirmed.index("PAUSED")
        launch["sending"] = index
        with drafts._database() as db:
            db.execute("BEGIN IMMEDIATE")
            if first_write:
                drafts._use_approval(db, draft_id, revision, provider)
            meta_paused._write_job(db, publish_id, publish_revision, state)
        call("ads_activate_entity", False, entity_id=str(live[index]["id"]),
             entity_type=meta_paused.OBJECTS[index][0])
        return {"status": "verifying_activation"}
