"""Publish a reviewed Instagram carousel from exact Meta drafts in PAUSED state."""

import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from . import ads_mcp, drafts

FORMAT = "instagram_carousel_publish_paused"
OBJECTS = (("campaign", "campaign"), ("ad_set", "adset"), ("ad", "ad"))


def number(value):
    return isinstance(value, str) and value.isascii() and value.isdecimal()


class MetaRejected(drafts.DraftError):
    pass


def unpack(data, operation="Meta request"):
    error = False
    while isinstance(data, dict):
        error = error or bool(data.get("isError"))
        if data.get("structuredContent"):
            data = data["structuredContent"]
        elif data.get("content"):
            body = data["content"][0].get("text", "")
            try:
                data = json.loads(body)
            except (TypeError, ValueError):
                data = {"error_message": body} if error else {}
        elif isinstance(data.get("result"), (str, dict)) and len(data) <= 3:
            result = data["result"]
            data = json.loads(result) if isinstance(result, str) else result
        else:
            break
    if not isinstance(data, dict):
        if error and isinstance(data, str):
            data = {"error_message": data}
        else:
            raise drafts.DraftError("Meta returned an unreadable result.")
    if error or any(data.get(key) for key in ("error", "error_code", "error_message")):
        info = data.get("error")
        info = info if isinstance(info, dict) else {}
        message = next((msg for msg in (
            data.get("error_message"), data.get("message"), data.get("detail"),
            info.get("error_user_msg"), info.get("message"), data.get("error"),
        ) if isinstance(msg, str) and msg.strip()), "")
        code = data.get("error_category") or data.get("error_code") or data.get("status") or info.get("code")
        if isinstance(code, (int, str)) and re.fullmatch(r"[a-zA-Z0-9_-]{1,31}", str(code)):
            message = f"{code}. {message}"
        # Never return links, media capabilities or credentials in provider errors.
        message = re.sub(r"https?://\S+|[A-Za-z0-9_=+/.-]{36,}", "[omitted]", message)
        message = " ".join(message.split())[:270]
        if not message:
            fields = ", ".join(sorted(k for k in data if re.fullmatch("[a-zA-Z_][a-zA-Z0-9_]{0,31}", k))[:12])
            message = f"Response fields: {fields}." if fields else ""
        raise MetaRejected(f"Meta rejected {operation}." + (f" {message}" if message else ""))
    return data


def rows(data, *keys):
    for key in keys:
        if key in data:
            result = data[key]
            result = json.loads(result) if isinstance(result, str) else result
            if isinstance(result, list) and all(isinstance(row, dict) for row in result):
                return result
    raise drafts.DraftError("Meta did not return the requested records.")


def fields(row):
    return {key: change.get("new") for key, change in row.get("values", {}).items() if isinstance(change, dict)}


def time(value):
    date = datetime.fromisoformat(value)
    if date.utcoffset() is None:
        raise ValueError("A timezone is required.")
    return date.astimezone(timezone.utc)


def settings(ad):
    extra = ad["extra_creative"]
    place = ad["placement"]
    target = ad["audience"]
    if (ad.get("format") != FORMAT or ad.get("delivery_state") != "paused"
            or extra.get("status") != "PAUSED" or extra.get("currency") != "CAD"
            or extra.get("objective") != "OUTCOME_TRAFFIC"
            or extra.get("optimization_goal") != "LANDING_PAGE_VIEWS"
            or extra.get("call_to_action") != "LEARN_MORE"
            or place.get("action") != "reuse"
            or not all(number(x) for x in (ad.get("account_id"), place.get("campaign_id"), place.get("group_id"),
                                           extra.get("instagram_user_id"), extra.get("page_id")))
            or type(extra.get("campaign_lifetime_budget")) is not int or extra["campaign_lifetime_budget"] <= 0
            or type(extra.get("flight_days")) is not int or extra["flight_days"] <= 0
            or len(ad["image_ids"]) != 5 or len(set(ad["image_ids"])) != 5
            or any(not re.fullmatch("[0-9a-f]{64}", key) for key in ad["image_ids"])
            or target.get("publisher_platforms") != ["instagram"] or target.get("instagram_positions") != ["stream"]
            or sorted(target.get("geo_locations", {}).get("countries", [])) != sorted(ad["countries"])
            or not ad["countries"] or type(target.get("age_min")) is not int or target["age_min"] < 18):
        raise drafts.DraftError("Review the five cards, Meta account, schedule and paused delivery again.")
    if time(extra["end"]) - time(extra["start"]) != timedelta(days=extra["flight_days"]):
        raise drafts.DraftError("The draft schedule differs from the approved duration.")
    return extra, place, target


def audience_changes(actual, target):
    """Name the settings that differ from the approved audience, ignoring values Meta derives from it."""
    actual = json.loads(actual) if isinstance(actual, str) else actual
    if not isinstance(actual, dict) or not actual:
        return ["targeting"]
    target = {"age_max": 65, **target}
    actual = {"age_max": 65, **{key: value for key, value in actual.items()
              if not key.startswith("effective_") and key not in ("page_types", "dt_consolidation_state")}}
    changes = []
    if actual.pop("age_range", None) not in (None, [target["age_min"], target["age_max"]]):
        changes.append("age_range")
    if actual.pop("targeting_optimization", None) not in (None, "none", "expansion_all"):
        changes.append("targeting_optimization")
    geo = dict(actual.get("geo_locations") or {})
    if ("location_types" not in target["geo_locations"]
            and {"home", "recent"} <= set(geo.get("location_types", ())) <= {"home", "recent", "frequently_in"}):
        # Meta's default when the advertiser does not choose.
        del geo["location_types"]
        actual["geo_locations"] = geo

    def plain(value):
        if isinstance(value, dict):
            return {key: plain(item) for key, item in value.items()}
        return sorted(map(plain, value), key=json.dumps) if isinstance(value, list) else value

    return changes + sorted(key for key in actual.keys() | target.keys()
                            if plain(actual.get(key)) != plain(target.get(key)))


def verify_meta_draft(source, ad, ad_id=None, creative_id=None, paused=False, pending_validation=False):
    extra, place, target = settings(ad)
    ids = [place["campaign_id"], place["group_id"]] + ([ad_id] if ad_id else [])
    by_id = {row.get("ad_object_id"): row for row in source}
    if set(by_id) != set(ids) or len(by_id) != len(source):
        raise drafts.DraftError("The Meta draft has missing or additional objects. Review it before publishing.")
    for i, ident in enumerate(ids):
        row = by_id[ident]
        actual = fields(row)
        expected_type = OBJECTS[i][1]
        if (row.get("action") != "add" or row.get("ad_object_type") != expected_type
                or row.get("parent_ad_object_id") != (ids[i-1] if i else None)
                or (row.get("validation_status") != "VALIDATED" and not (
                    pending_validation and not paused and row.get("validation_status") == "NEEDS_VALIDATION"
                ))
                or row.get("active_errors") or row.get("publish_error")
                or paused and actual.get("status") != "PAUSED"):
            raise drafts.DraftError("Meta has not validated the exact paused draft. Publication stopped.")
    campaign, adset = [fields(by_id[ident]) for ident in ids[:2]]
    if (campaign.get("name") != place["campaign_name"]
            or campaign.get("objective") not in {"OUTCOME_TRAFFIC", "LINK_CLICKS"}
            or campaign.get("lifetime_budget") != extra["campaign_lifetime_budget"]
            or campaign.get("daily_budget") not in (None, 0)
            or campaign.get("special_ad_categories") not in (None, [])):
        raise drafts.DraftError("The Meta campaign budget, name or objective differs from the approved plan.")
    if (adset.get("name") != place["group_name"] or audience_changes(adset.get("targeting"), target)
            or adset.get("optimization_goal") != extra["optimization_goal"]
            or adset.get("destination_type") != "WEBSITE"
            or adset.get("daily_budget") not in (None, 0) or adset.get("lifetime_budget") not in (None, 0)
            or time(adset["start_time"]) != time(extra["start"]) or time(adset["end_time"]) != time(extra["end"])):
        raise drafts.DraftError("The Meta ad-set targeting or schedule differs from the approved plan.")
    if ad_id:
        actual = fields(by_id[ad_id])
        creative = actual.get("creative") or {}
        creative = json.loads(creative) if isinstance(creative, str) else creative
        if actual.get("name") != ad["headline"] or str(creative.get("creative_id") or actual.get("creative_id")) != creative_id:
            raise drafts.DraftError("Meta did not verify that the staged ad uses the approved carousel.")


def _read_job(db, draft_id):
    db.execute("""CREATE TABLE IF NOT EXISTS meta_paused_jobs
        (draft_id TEXT NOT NULL PRIMARY KEY, revision TEXT NOT NULL, state TEXT NOT NULL)""")
    return db.execute("SELECT revision,state FROM meta_paused_jobs WHERE draft_id=?", (draft_id,)).fetchone()


def _claim(draft_id, revision, *, must_exist=False):
    with drafts._database() as db:
        db.execute("BEGIN IMMEDIATE")
        view = drafts._read(db, draft_id)
        if view["revision"] != revision:
            raise drafts.DraftError("The campaign review changed.")
        ad = drafts.variant_at(view, revision, "meta")
        settings(ad)
        row = _read_job(db, draft_id)
        if row:
            if row[0] != revision:
                raise drafts.DraftError("An older revision already started. Reconcile it before submitting edits.")
            return ad, json.loads(row[1])
        if must_exist:
            raise drafts.DraftError("No approved staged job exists for these objects.")
        drafts.variant_at(view, revision, "meta", approved=True)
        state = {"hashes": [], "paused": []}
        db.execute("INSERT INTO meta_paused_jobs VALUES (?,?,?)", (draft_id, revision, json.dumps(state)))
        db.execute("UPDATE drafts SET approvals=? WHERE id=?",
                   (json.dumps([p for p in view["approved_platforms"] if p != "meta"]), draft_id))
        return ad, state


def _save(draft_id, revision, state):
    with drafts._database() as db:
        _write_job(db, draft_id, revision, state)


def _write_job(db, draft_id, revision, state):
    db.execute("UPDATE meta_paused_jobs SET state=? WHERE draft_id=? AND revision=?",
               (json.dumps(state), draft_id, revision))


def upload_destination(result, file_headers=None):
    """Normalize upload metadata while keeping bearer values out of errors."""
    pending = [result]
    observed = set()
    while pending:
        current = pending.pop()
        observed.update(key for key in current if re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,31}", key))
        destination = current.get("upload_url") or current.get("uploadUrl")
        headers = current.get("upload_headers", current.get("uploadHeaders"))
        if headers is None:
            headers = current.get("headers")
        if isinstance(destination, str) and isinstance(headers, dict):
            return destination, headers
        authorization = current.get("upload_authorization")
        if (isinstance(destination, str) and isinstance(authorization, str)
                and authorization and "\r" not in authorization and "\n" not in authorization and file_headers):
            return destination, {"Authorization": authorization, **file_headers}
        for key, nested in current.items():
            if key in {"result", "data", "upload", "upload_request", "uploadRequest", "capability", "upload_session",
                       "uploadSession", "output", "_meta", "payload"}:
                if isinstance(nested, str):
                    try:
                        nested = json.loads(nested)
                    except ValueError:
                        continue
                if isinstance(nested, dict):
                    pending.append(nested)
    keys = ", ".join(sorted(observed)[:16]) or "none"
    raise drafts.DraftError(f"Meta did not return a usable upload URL and headers. Response fields: {keys}.")


def _upload(call, image_id):
    with drafts._database() as db:
        fmt, data = drafts._image(db, image_id)
    mime = "image/png" if fmt in {"png", "image/png"} else "image/jpeg"
    filename = f"{image_id}.{mime.split('/')[1]}"
    finalizer = "ads_finalize_upload"
    try:
        capability = call("ads_create_upload_url", False, file_name=filename, mime_type=mime, file_size=len(data))
    except MetaRejected as first:
        # No bytes were sent. Try Meta's other documented capability request,
        # using the same account and immutable file. Do not retry consent errors.
        if re.search("scope|permission|unauthoriz|access.denied|forbidden", str(first), re.IGNORECASE):
            raise
        try:
            capability = call("ads_creative_upload_local_image", False, image_name=filename,
                              mime_type=mime, file_size=len(data), image_sha256=image_id)
        except MetaRejected as second:
            raise drafts.DraftError(f"{first} {second}") from None
        finalizer = "ads_finalize_local_ad_image_upload"
    destination, headers = upload_destination(capability, {
        "Content-Type": "application/octet-stream",
        "X-Entity-Name": filename,
        "X-Entity-Type": mime,
        "X-Entity-Length": str(len(data)),
        "Offset": "0",
    })
    url = urlsplit(destination)
    if (url.scheme != "https" or url.username or url.password or url.port not in (443, None)
            or not (url.hostname or "").endswith((".facebook.com", ".fbcdn.net", ".meta.com"))):
        raise drafts.DraftError("Meta returned an unexpected media upload host.")
    with httpx.Client(timeout=50, follow_redirects=False, trust_env=False) as client:
        sent = client.post(url.geturl(), headers=headers, content=data)
        if sent.status_code != 200:
            raise drafts.DraftError(f"Meta’s media upload returned HTTP {sent.status_code}.")
        token = sent.json()["completion_token"]
    result = call(finalizer, False, completion_token=token)
    hash_id = result.get("hash") or result.get("image_hash")
    if not isinstance(hash_id, str) or not re.fullmatch("[a-fA-F0-9]{32,64}", hash_id):
        raise drafts.DraftError("Meta did not confirm the uploaded image hash.")
    stored = rows(call("ads_get_ad_images", True, hashes=[hash_id]), "ad_images", "images")
    if not any(x.get("hash") == hash_id for x in stored):
        raise drafts.DraftError("Meta did not find the uploaded card in the ad account’s media library.")
    return hash_id


def verify_creative(call, ad, creative_id, image_hashes):
    result = call("ads_get_creatives", True, creative_ids=[creative_id], fields=["id", "account_id", "page_id", "instagram_user_id", "effective_object_story_id",
                          "child_attachments", "object_story_spec"])
    for creative in rows(result, "ad_creatives", "creatives"):
        if str(creative.get("id")) != creative_id or str(creative.get("account_id", "")).removeprefix("act_") != ad["account_id"]:
            continue
        story = creative.get("object_story_spec") or {}
        story = json.loads(story) if isinstance(story, str) else story
        link = story.get("link_data") or {}
        extra = ad["extra_creative"]
        story_id = str(creative.get("effective_object_story_id") or "")
        page = creative.get("page_id") or story.get("page_id")
        if not page and re.fullmatch(r"[0-9]+_[0-9]+", story_id):
            page = story_id.split("_", 1)[0]
        instagram = creative.get("instagram_user_id") or story.get("instagram_user_id") or story.get("instagram_actor_id")
        children = creative.get("child_attachments") or link.get("child_attachments") or []
        if (str(page) == extra["page_id"] and str(instagram) == extra["instagram_user_id"]
                and [card.get("image_hash") for card in children] == image_hashes
                and all(card.get("link") == ad["destination_url"] for card in children)):
            return
    raise drafts.DraftError("Meta could not verify the carousel’s identity, links and card order.")


def reconcile_creative(call, ad, image_hashes, names):
    result = call("ads_get_creatives", True, fields=["id","account_id","name","object_story_spec"], limit=100)
    if result.get("next_cursor"):
        raise drafts.DraftError("The Meta creative listing is incomplete. DF cannot safely retry the earlier submission.")
    matches = [row for row in rows(result, "ad_creatives", "creatives") if row.get("name") in names]
    if not matches:
        return None
    if len(matches) != 1:
        raise drafts.DraftError("Meta has multiple creatives with the same name. Reconcile them before retrying.")
    ident = str(matches[0].get("id", ""))
    if not number(ident):
        raise drafts.DraftError("Meta did not return a valid creative ID.")
    verify_creative(call, ad, ident, image_hashes)
    return ident


def advance(draft_id, revision, meta=None, *, staged_ids=None):
    """One checkpoint per request. Called inside the hosted owner’s ad lock."""
    ad, state = _claim(draft_id, revision, must_exist=staged_ids is not None)
    meta = meta or ads_mcp.PLATFORMS["meta"]
    extra, place, target = settings(ad)
    account = ad["account_id"]
    campaign = place["campaign_id"]
    adset = place["group_id"]
    ad_id = state.get("ad_id")

    def call(tool_name, read_only, **args):
        # Only these internal, typed operations can run under this approval.
        if "conversation" not in state:
            save(conversation=uuid4().hex[:20])
        request = {"ad_account_id": account, "client_conversation_id": state["conversation"],
                   "advertiser_job": "update_existing_campaigns", **args}
        result = unpack(meta._run(meta._call(tool_name, request, read_only=read_only)), tool_name)
        conversation = result.get("client_conversation_id")
        if isinstance(conversation, str) and re.fullmatch("[a-zA-Z0-9]{20}", conversation):
            save(conversation=conversation)
        return result

    def snapshot():
        return rows(call("ads_get_ad_entities", True, object_state="draft", object_ids=[campaign]), "ad_drafts")

    def save(**changes):
        state.update(changes)
        _save(draft_id, revision, state)

    def progress(step, **extra_data):
        return {"status": step, "campaign_id": campaign, "ad_set_id": adset,
                "ad_id": state.get("ad_id"), "cards_verified": len(state["hashes"]), **extra_data}

    def get_id(result, key):
        ident = str(result.get(key) or result.get("id") or "")
        if not number(ident):
            raise drafts.DraftError("Meta did not confirm the object ID. Check Ads Manager before retrying.")
        return ident

    if staged_ids is not None and (not ad_id or staged_ids != [campaign, adset, ad_id]):
        raise drafts.DraftError("These are not the exact IDs saved in the approved campaign job.")
    if ad_id and staged_ids is None:
        # A create request can read its saved result but never publish.
        return progress("ad_staged")

    if state.get("publishing"):
        live = []
        for (_, level), ident in zip(OBJECTS, [campaign, adset, ad_id], strict=True):
            result = call("ads_get_ad_entities", True, level=level, object_ids=[ident],
                          fields=["id", "status", "effective_status"])
            current = next((row for row in rows(result, "ad_entities") if str(row.get("id")) == ident), None)
            if not current:
                return progress("verifying_publication")
            if current.get("status") != "PAUSED" or current.get("effective_status") == "ACTIVE":
                raise drafts.DraftError("Meta returned a live object whose paused state could not be verified.")
            live.append(ident)
        save(verified=True)
        return progress("published_paused", verified=live)

    creative_name = f"{ad['headline']} · DF {draft_id[:8]}"
    if failure := state.get("creative_error"):
        if "app that is in development mode" not in failure.lower():
            raise drafts.DraftError(failure)
        # A later, explicitly requested resume can follow a corrected app mode.
        # Reuse any confirmed creative and leave other ambiguous errors blocked.
        verify_meta_draft(snapshot(), ad)
        existing = reconcile_creative(call, ad, state["hashes"], {ad["headline"], creative_name})
        save(creative_id=existing, sending=None, creative_error=None)
    if state.get("sending") == "creative" and not state.get("creative_link_schema"):
        verify_meta_draft(snapshot(), ad)
        existing = reconcile_creative(call, ad, state["hashes"], {ad["headline"], creative_name})
        save(creative_id=existing, sending=None, creative_link_schema=True)
    if state.get("sending"):
        raise drafts.DraftError("An earlier Meta write is unconfirmed. Check the same draft before retrying.")
    if time(extra["start"]) <= datetime.now(timezone.utc):
        raise drafts.DraftError("The approved start date has passed. Update and review the schedule.")
    # Meta invalidates descendants after an ancestor's status is edited.
    # Only the pause-only steps may proceed while those descendants are rechecked.
    verify_meta_draft(snapshot(), ad, ad_id, state.get("creative_id"),
                      pending_validation=bool(staged_ids and state["paused"]))

    if len(state["hashes"]) < len(ad["image_ids"]):
        # Media files are immutable and Meta identifies them by content hash.
        next_hash = _upload(call, ad["image_ids"][len(state["hashes"])])
        save(hashes=[*state["hashes"], next_hash])
        return progress("uploading")
    if not state.get("creative_id"):
        save(sending="creative", creative_link_schema=True)
        try:
            result = call("ads_create_creative", False, page_id=extra["page_id"], instagram_user_id=extra["instagram_user_id"],
                          message=ad["description"], name=creative_name, link_url=ad["destination_url"],
                          call_to_action_type="LEARN_MORE",
                          cards=[{"image_hash": key, "link": ad["destination_url"]} for key in state["hashes"]])
        except MetaRejected as failure:
            save(creative_error=str(failure))
            raise
        save(creative_id=get_id(result, "creative_id"), sending=None)
        return progress("creative_saved")
    verify_creative(call, ad, state["creative_id"], state["hashes"])
    if not ad_id:
        save(sending="ad")
        result = call("ads_create_ad", False, ad_set_id=adset, ad_name=ad["headline"],
                      creative=json.dumps({"creative_id": state["creative_id"]}))
        if result.get("status") != "DRAFT":
            raise drafts.DraftError("Meta did not stage the ad in the existing draft. Publication stopped.")
        save(ad_id=get_id(result, "ad_id"), sending=None)
        return progress("ad_staged")
    ids = [campaign, adset, ad_id]
    for (entity_type, _), ident in zip(OBJECTS, ids, strict=True):
        if ident in state["paused"]:
            continue
        call("ads_update_entity", False, entity_id=ident, entity_type=entity_type, fields='{"status":"PAUSED"}')
        save(paused=[*state["paused"], ident])
        return progress("staging_paused")
    verify_meta_draft(snapshot(), ad, ad_id, state["creative_id"], paused=True)
    # Passing object_ids and false forces a draft-only publish. Never call it with
    # a live ID or omit the exact selection, even on a retry.
    save(publishing=True)
    call("ads_activate_entity", False, entity_id=campaign, entity_type="campaign", object_ids=ids,
         publish_as_active=False)
    return progress("verifying_publication")
