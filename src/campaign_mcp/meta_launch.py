"""Activate only the published objects from a separately approved Meta launch."""

import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Literal
from urllib.parse import urlsplit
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
        if "dataset_id" not in args:  # Meta rejects an account on dataset reads.
            args["ad_account_id"] = ad["account_id"]
        args.update(client_conversation_id=conversation, advertiser_job="update_existing_campaigns",
                    scheduled_task_run=False)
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


def _entities(call, cid, gid, aid):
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
    return result


def _snapshot(call, ad, state):
    extra, place, target = meta_paused.settings(ad)
    end = meta_paused.time(extra["end"])
    if end <= datetime.now(timezone.utc):
        raise drafts.DraftError("The approved end date has passed.")
    cid, gid, aid = place["campaign_id"], place["group_id"], state["ad_id"]
    result = _entities(call, cid, gid, aid)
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


def _require_tracking(call, ad):
    """One pixel must have received visits to this landing site and a purchase in the last seven days."""
    def site(host):
        return str(host).lower().removeprefix("www.")

    def seen(dataset, event, aggregation):
        read = call("ads_get_dataset_stats", dataset_id=str(dataset["dataset_id"]), event_name=event,
                    aggregation=aggregation, granularity="day")
        return {site(item.get("value")) for day in meta_paused.rows(read, "stats")
                for item in meta_paused.rows(day, "data") if item.get("count")}

    page = site(urlsplit(ad["destination_url"]).hostname)
    datasets = meta_paused.rows(call("ads_get_datasets", limit=100), "datasets")
    visited = [row for row in datasets if row.get("is_active") and page in seen(row, "PageView", "host")]
    if not visited:
        raise drafts.DraftError(f"Verify tracking before launching. No Meta pixel on this ad account "
                                f"received a visit to {page} in the last seven days.")
    if not any(seen(row, "Purchase", "event") for row in visited):
        raise drafts.DraftError(f"Verify tracking before launching. The Meta pixel on {page} "
                                f"received no purchase in the last seven days.")


def prepare_instagram_carousel_launch(publish_draft_id: str, publish_revision: str, provider: Literal["meta"]) -> dict:
    """Verify the existing published carousel and prepare a separate, exact launch review in Telos.

    The ad account's Meta pixel must have received visits to the landing site and a purchase in the last
    seven days. This shows the pixel works, not that a sale came from this ad.
    """
    with drafts.change_hosted_draft():
        ad, state = _job(publish_draft_id, publish_revision)
        launch = state.get("launch")
        if launch:
            return drafts.get_preview(launch["draft_id"])
        call = _request(ad, state)
        live = _snapshot(call, ad, state)
        statuses = [row.get("status") for row in live]
        if statuses == ["ACTIVE"] * 3:
            ad_row = live[-1]
            return {"status": "already_active", "effective_status": ad_row.get("effective_status"),
                    "delivery": (ad_row.get("delivery") or {}).get("status")}
        if any(status not in ("ACTIVE", "PAUSED") for status in statuses):
            raise drafts.DraftError("Review the current Meta delivery settings before launching.")
        _require_tracking(call, ad)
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
    """Advance the separately approved Meta carousel launch, verifying tracking and one change per call."""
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

        _require_tracking(call, ad)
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


_FEED_IDS = {"ads_create_campaign": "campaign_id", "ads_create_ad_set": "adset_id",
             "ads_create_creative": "creative_id", "ads_create_ad": "ad_id"}


def remember(draft_id, revision, variant, result):
    """Bind IDs returned by approved Meta creation to the original requests."""
    tool = variant.get("tool")
    key = _FEED_IDS.get(tool)
    if not key:
        return
    data = meta_paused.unpack(result, tool)
    ident = str(data.get(key) or data.get(key.replace("adset","ad_set")) or data.get("id"))
    if not meta_paused.number(ident) or data.get("status") == "DRAFT":
        return
    with drafts._database() as db:
        db.execute("INSERT OR IGNORE INTO meta_feed_objects VALUES(?,?,?,?,?)",
                   (variant["arguments"]["ad_account_id"],key,ident,draft_id,revision))


def prepare_feed_launch(draft_id: str, revision: str, currency: str, provider: Literal["meta"]) -> dict:
    """Prepare a paid launch review for a verified paused Meta feed ad."""
    from . import delivery_launch
    with drafts.change_hosted_draft():
        final = drafts.variant_at(drafts.get_preview(draft_id),revision,"meta")
        if provider != "meta" or final.get("tool") != "ads_create_ad":
            raise drafts.DraftError("Choose the approved Meta feed ad.")
        account = final["arguments"]["ad_account_id"]
        with drafts._database() as db:
            def lookup(kind, ident):
                receipt = db.execute("""SELECT source, revision FROM meta_feed_objects
                    WHERE account=? AND kind=? AND ident=?""",(account,kind,ident)).fetchone()
                if not receipt:
                    raise drafts.DraftError("Missing a verified Meta creation receipt.")
                return drafts.variant_at(drafts._read(db,receipt[0]), receipt[1],"meta")["arguments"]

            row = db.execute("""SELECT ident FROM meta_feed_objects
                WHERE account=? AND kind='ad_id' AND source=? AND revision=?""",
                (account,draft_id,revision)).fetchone()
            if not row:
                raise drafts.DraftError("Meta has not confirmed paused ad creation.")
            ad = final["arguments"]
            gid = str(ad["ad_set_id"])
            creative = str(json.loads(ad["creative"])["creative_id"])
            group = lookup("adset_id",gid)
            cid = str(group["campaign_id"])
            campaign = lookup("campaign_id",cid)
            content = lookup("creative_id",creative)
        dates = {k:group[k] for k in ("start_time","end_time") if group.get(k)}
        args = dict(source=draft_id,revision=revision,account=account,campaign=cid,group=gid,
                    ad=row[0],creative=creative,currency=currency,destination=content["link_url"],
                    dates=dates,audience=json.loads(group["targeting"]),
                    budget={k:campaign[k] for k in ("campaign_lifetime_budget","campaign_daily_budget") if campaign.get(k)},
                    placement=dict(campaign_name=campaign["campaign_name"],
                                   schedule=dict(start=dates["start_time"],end=dates.get("end_time"))))
        return delivery_launch.issue("meta",draft_id,args,{})


def enable_reviewed(variant, args, claim):
    call = _request({"account_id":args["account"]},{})
    cid,gid,aid = args["campaign"],args["group"],args["ad"]
    expected = ["PAUSED"] * 3
    for index in (2,1,0,None):
        live = _entities(call,cid,gid,aid)
        campaign,group,ad = live
        if ([obj.get("status") for obj in live] != expected or
                campaign.get("objective") != "OUTCOME_TRAFFIC" or
                group.get("optimization_goal") != "LANDING_PAGE_VIEWS" or
                str(group.get("campaign_id")) != cid or str(ad.get("campaign_id")) != cid or
                str(ad.get("adset_id")) != gid or str(ad.get("creative_id")) != args["creative"]):
            raise drafts.DraftError("Meta could not confirm the approved ad and delivery settings.")
        if len(args["budget"]) != 1:
            raise drafts.DraftError("Review the Meta campaign budget.")
        for field in ("lifetime_budget","daily_budget"):
            for obj,amount in ((campaign,args["budget"].get("campaign_"+field,0)),(group,0)):
                if (_money(obj[field],args["currency"]) if obj.get(field) is not None else 0) != amount:
                    raise drafts.DraftError("Meta budget changed.")
        for field in ("start_time","end_time"):
            actual,planned = group.get(field),args["dates"].get(field)
            if bool(actual)!=bool(planned) or planned and meta_paused.time(actual)!=meta_paused.time(planned):
                raise drafts.DraftError("Meta schedule changed.")
        if meta_paused.audience_changes(group.get("targeting"),{"age_min":18,**args["audience"]}):
            raise drafts.DraftError("Meta audience changed.")
        if index is None:
            return dict(active=True,campaign=cid,ad=aid,review_status=ad.get("effective_status"))
        if index == 2:
            claim()
        call("ads_activate_entity",False,entity_id=str(live[index]["id"]),
             entity_type=meta_paused.OBJECTS[index][0])
        expected[index] = "ACTIVE"
