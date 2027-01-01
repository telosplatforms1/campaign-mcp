"""Build provider requests only from the current approved board revision.

Creation is separate from creative review. Every step is a new private proposal
and requires its own confirmation. Only a separately confirmed launch may activate delivery.
"""

import asyncio
import base64
import json
import os
import re
import secrets
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from . import (
    ad_creation,
    audience_rules,
    ads_mcp,
    boards,
    drafts,
    google,
    linkedin_ads,
    oauth,
    openai_ads,
    telos_sign_in,
)
from . import board_instagram as ig, board_launch, delivery_launch
from .drafts import DraftError

SUPPORTED = audience_rules.DIRECT
LOCK = asyncio.Lock()


def capabilities():
    hosted = bool(telos_sign_in.grant())
    return {"placements": sorted(SUPPORTED), "hosted": hosted, "launch_review": True, "inline_launch": True}


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    item_id: str
    expected_revision: str
    action: Literal[
        "prepare", "submit", "launch", "authorization", "send_code", "confirm_spend", "edit_review", "options", "inspect", "accounts", "select_account"
    ]
    ad_connection_id: str = ""
    account: str = Field(
        default="", min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$"
    )
    group: str = ""
    page: str = ""
    instagram: str = ""
    funding: str = ""
    author: str = ""
    start: str = ""
    end: str = ""
    daily_cap_minor: int | None = Field(default=None, strict=True, gt=0)
    code: str | None = Field(default=None, pattern=r"^[0-9]{8}$", exclude=True, repr=False)
    token: str = ""
    review_launch: bool = False
    paid_launch: bool = False


def snapshot(board_id, cmd):
    data = boards.get_creative_board(board_id)
    if issue := data.get("research_issue"):
        raise DraftError(issue)
    if data["revision"] != cmd.expected_revision:
        raise boards.BoardChanged("The campaign changed. Review the latest placement.")
    board = data["board"]
    item = boards._item(board, cmd.item_id)
    page = data.get("landing")
    if (
        board.get("competitor_of")
        or item["status"] != "approved"
        or item.get("result")
        or item["placement"] not in SUPPORTED
        or not page
        or page["mode"] != "reuse"
    ):
        raise DraftError(
            "Choose an approved, supported placement with a published destination."
        )
    return dict(
        item,
        name=board["name"],
        text={**board["text"], **item["text"]},
        signup_url=page.get("signup_url"),
        url=page["links"][item["id"]],
    )


def settings(row):
    spend = row.get("spend")
    target = row.get("targeting") or {}
    if not spend or not target.get("countries"):
        raise DraftError(
            "Set an exact budget and at least one country, then approve the placement."
        )
    if target.get("terms") and not terms(target["terms"]):
        raise DraftError("Enter audience terms or clear the field.")
    if not row["media_ids"]:
        raise DraftError("Add the required image before creating a draft.")
    if row["placement"] != "google_display" and len(row["media_ids"]) != 1:
        raise DraftError("This format requires one image.")
    if any(
        not boards.read_media(image)[0].startswith("image/")
        for image in row["media_ids"]
    ):
        raise DraftError("This connector requires image creatives.")
    return spend, target, row["text"]


terms = audience_rules.values


def typed_request(provider, row, cmd):
    spend, target, text = settings(row)
    window = spend.get("schedule")
    if window and window == {"start":"now", "end":None} and provider != "linkedin":
        window = None
    if window and provider != "linkedin":
        raise DraftError("Use manual setup to keep the approved schedule.")
    if spend["period"] == "total" and provider == "linkedin" and not (window and window.get("end")):
        raise DraftError("Choose start and end times for the total budget.")
    if spend["period"] != "daily" and provider != "linkedin":
        raise DraftError(
            "This connector requires a daily amount. A total cannot be used as a daily budget."
        )
    if (
        target.get("age_min")
        or (target.get("language") and not (provider == "linkedin" and target["language"].lower() in ("en", "english", "en_us")))
        or (target.get("terms") and provider not in ("openai", "linkedin"))
    ):
        raise DraftError(
            "This connector cannot send these age, language or audience filters. Review targeting before approving a new version."
        )
    images = row["media_ids"]
    cadence = "/day" if spend["period"] == "daily" else " total"
    budget = f"{spend['currency']} {Decimal(spend['amount_minor']) / 100:.2f}{cadence}"
    placement = drafts.AdPlacement(
        action="new_campaign",
        campaign_name=row["name"],
        group_name=row["name"],
        budget=budget,
        schedule=window,
        review_launch=True,
        group_id=cmd.group if provider == "linkedin" else None,
    )
    extra = {}
    cta = text.get("call_to_action", "")
    if provider == "openai":
        audience = {
            "bidding_strategy": "maximize_clicks",
            "context_hints": terms(target.get("terms")),
        }
        fmt = "chat_card"
    elif provider == "linkedin":
        audience = linkedin_ads.AUDIENCE.copy()
        if target.get("terms"):
            audience["filters"] = target["terms"]
        fmt = linkedin_ads.FORMAT
        labels = {
            "Learn More": "LEARN_MORE",
            "Sign Up": "SIGN_UP",
            "Download": "DOWNLOAD",
            "Register": "REGISTER",
            "Request Demo": "REQUEST_DEMO",
            "Get Quote": "VIEW_QUOTE",
        }
        if cta not in labels:
            raise DraftError("Select a supported LinkedIn button before submitting.")
        extra = {"submit_for_review": True, "call_to_action": labels[cta]}
    elif provider == "google":
        if (
            len(images) != 2
            or not text.get("business_name")
            or not text.get("long_headline")
        ):
            raise DraftError(
                "Add a landscape image followed by a square image, business name and long headline."
            )
        audience = google.AUDIENCE
        fmt = google.DISPLAY
        extra = {
            "landscape_image_id": images[0],
            "square_image_id": images[1],
            "business_name": text["business_name"],
            "long_headline": text["long_headline"],
        }
        if cta:
            if len(cta) > 30:
                raise DraftError("Shorten the Display CTA to 30 characters.")
            extra["call_to_action"] = cta
    else:
        raise DraftError("Unsupported draft type.")
    brief = drafts.AdBrief(
        image_id=images[0],
        headline=text.get("headline", ""),
        description=text.get(
            "primary_text" if provider == "linkedin" else "description", ""
        ),
        destination_url=row["url"],
        countries=target["countries"],
        audience=json.dumps(target),
        hook=row["hook"],
    )
    if not brief.headline or not brief.description:
        raise DraftError("Add the headline and ad copy first.")
    variant = drafts.AdVariant(
        account_id=cmd.account,
        account_name=cmd.account,
        format=fmt,
        placement=placement,
        image_ids=images,
        audience=audience,
        extra_creative=extra,
    )
    check = dict(
        variant.model_dump(),
        countries=brief.countries,
        delivery_state="paused",
        headline=brief.headline,
        description=brief.description,
        destination_url=row["url"],
    )
    if provider == "linkedin":
        linkedin_ads.validate_variant(check)
    elif provider == "openai":
        openai_ads.validate_variant(check)
    return {
        "brief": brief.model_dump(mode="json"),
        "platforms": {provider: variant.model_dump(mode="json")},
    }


def schedule(cmd, total):
    try:
        now = datetime.now(UTC)
        immediate = cmd.start == "now"
        start = now if immediate else datetime.fromisoformat(cmd.start)
        end = datetime.fromisoformat(cmd.end) if cmd.end else None
        if (
            not start.tzinfo
            or (not immediate and start <= now)
            or (total and not end)
            or (end and end <= start)
        ):
            raise ValueError
    except (ValueError, TypeError):
        raise DraftError(
            "Choose a future start and a later end for total budgets."
        ) from None
    return dict(
        start_time=start.isoformat(timespec="seconds") if immediate else cmd.start,
        **({"end_time": cmd.end} if end else {}),
    )


async def x_setup(row, cmd, read):
    spend, target, text = settings(row)
    if (
        not text.get("headline")
        or len(text["headline"]) > 70
        or not text.get("primary_text")
    ):
        raise DraftError(
            "Add the post and a website card headline of up to 70 characters, including the CTA."
        )
    mime, data = boards.read_media(row["media_ids"][0])
    if not mime.startswith("image/") or len(data) > 5 * 1024 * 1024:
        raise DraftError("Choose an X website card image up to 5 MB.")
    if not cmd.funding or not cmd.author:
        raise DraftError("Enter the funding instrument ID and promoted user ID from X.")
    total = spend["period"] == "total"
    daily = cmd.daily_cap_minor if total else spend["amount_minor"]
    if not daily or daily > spend["amount_minor"]:
        raise DraftError("X requires a separate daily cap no larger than the total.")
    line = dict(
        name=row["name"],
        objective="WEBSITE_CLICKS",
        placements="ALL_ON_TWITTER",
        audience_expansion="NO_EXPANSION",
        daily_budget_amount_local_micro=daily * 10000,
        **schedule(cmd, total),
    )
    if total:
        line["total_budget_amount_local_micro"] = spend["amount_minor"] * 10000
    sources = await read("list_funding_instruments", account_id=cmd.account)
    if not any(
        str(f["id"]) == cmd.funding
        and f.get("able_to_fund")
        and not f.get("deleted")
        and f.get("currency") == spend["currency"]
        for f in sources
    ):
        raise DraftError(
            "Verify the funding source and currency against the X account."
        )
    users = await read("list_promotable_users", account_id=cmd.account)
    if not any(
        str(u.get("user_id")) == cmd.author
        and not u.get("deleted")
        and u.get("promotable_user_type") == "FULL"
        for u in users
    ):
        raise DraftError("Select a promotable X user for this account.")
    filters = []
    for code in target["countries"]:
        places = await read(
            "search_targeting_locations", country_code=code, location_type="COUNTRIES"
        )
        ids = [
            p["targeting_value"]
            for p in places
            if p.get("country_code") == code and p.get("location_type") == "COUNTRIES"
        ]
        if len(ids) != 1:
            raise DraftError(f"X could not match {code} to one country.")
        filters.append(("LOCATION", ids[0]))
    age = target.get("age_min")
    if age:
        if age not in audience_rules.X_AGES:
            raise DraftError(
                "X minimum ages are 18, 21, 25, 35 and 50. Choose an exact match."
            )
        filters.append(("AGE", f"AGE_OVER_{age}"))
    if target.get("language"):
        languages = await read("search_targeting_options", targeting_type="LANGUAGES")
        language = target["language"].casefold()
        matches = [
            v["targeting_value"]
            for v in languages
            if language in (v["name"].casefold(), v["targeting_value"].casefold())
        ]
        if len(matches) != 1:
            raise DraftError(
                "X could not resolve the language. Enter one language or code."
            )
        filters.append(("LANGUAGE", matches[0]))
    filters.extend(("PHRASE_KEYWORD", term) for term in terms(target.get("terms")))
    if len(filters) > 500:
        raise DraftError("Choose up to 500 X targeting criteria.")
    return {"line": line, "filters": filters}


def x_step(row, cmd, state):
    a = {"account_id": cmd.account}
    if not state.get("campaign_id"):
        return "create_campaign", dict(
            a, name=row["name"], funding_instrument_id=cmd.funding
        )
    if not state.get("line_id"):
        return "create_line_item", dict(
            a, campaign_id=state["campaign_id"], **state["line"]
        )
    if not state.get("targeted"):
        return "batch_targeting_criteria", dict(
            a,
            operations=[
                {
                    "operation_type": "Create",
                    "params": {
                        "line_item_id": state["line_id"],
                        "targeting_type": k,
                        "targeting_value": v,
                        "operator_type": "EQ",
                    },
                }
                for k, v in state["filters"]
            ],
        )
    if not state.get("media_key"):
        mime, data = boards.read_media(row["media_ids"][0])
        if not mime.startswith("image/") or len(data) > 5 * 1024 * 1024:
            raise DraftError("Choose an X website card image up to 5 MB.")
        return "upload_ad_image", dict(
            a, media=base64.b64encode(data).decode(), media_category="tweet_image"
        )
    if not state.get("card_uri"):
        return "create_card", dict(
            a,
            name=row["name"],
            components=[
                {"type": "MEDIA", "media_key": state["media_key"]},
                {
                    "type": "DETAILS",
                    "title": row["text"]["headline"],
                    "destination": {"type": "WEBSITE", "url": row["url"]},
                },
            ],
        )
    if not state.get("post_id"):
        return "create_ad_post", dict(
            a,
            as_user_id=cmd.author,
            card_uri=state["card_uri"],
            text=row["text"]["primary_text"],
        )
    return "promote_post", dict(
        a, line_item_id=state["line_id"], tweet_ids=state["post_id"]
    )


def meta_setup(row, cmd):
    spend, target, text = settings(row)
    if not cmd.page.isdigit() or (
        row["placement"] == "instagram_post" and not cmd.instagram.isdigit()
    ):
        raise DraftError(
            "Enter the numeric Page ID and, for Instagram, the Instagram user ID."
        )
    if not text.get("primary_text"):
        raise DraftError("Add the ad text first.")
    labels = {
        "Learn More": "LEARN_MORE",
        "Get a Quote": "GET_QUOTE",
        "Sign Up": "SIGN_UP",
        "Contact Us": "CONTACT_US",
        "Shop Now": "SHOP_NOW",
        "Download": "DOWNLOAD",
        "Book Now": "BOOK_NOW",
    }
    if text.get("call_to_action") not in labels:
        raise DraftError("Choose a supported Meta button.")
    platform = row["placement"].split("_")[0]
    audience = {
        "geo_locations": {"countries": target["countries"]},
        "publisher_platforms": [platform],
        "targeting_automation": {"advantage_audience": 0},
    }
    audience[platform + "_positions"] = [
        "stream" if platform == "instagram" else "feed"
    ]
    if target.get("age_min"):
        audience["age_min"] = target["age_min"]
    for key, field in (("terms", "interests"), ("language", "locales")):
        if not target.get(key):
            continue
        ids = terms(target[key])
        if not ids or not all(re.fullmatch("[1-9][0-9]{0,19}", v) for v in ids):
            raise DraftError(
                "Enter Meta interest and locale IDs separated by commas. Names cannot be sent as IDs."
            )
        audience[field] = (
            [{"id": v} for v in ids] if key == "terms" else list(map(int, ids))
        )
    total = spend["period"] == "total"
    return {
        "audience": audience,
        "cta": labels[text["call_to_action"]],
        "dates": schedule(cmd, total),
        "budget": {
            "campaign_lifetime_budget" if total else "campaign_daily_budget": spend[
                "amount_minor"
            ]
        },
    }


def meta_step(row, cmd, state):
    a = {"ad_account_id": cmd.account}
    if not state.get("campaign_id"):
        return "ads_create_campaign", dict(
            a,
            campaign_name=row["name"],
            objective="OUTCOME_TRAFFIC",
            buying_type="AUCTION",
            **state["budget"],
        )
    if not state.get("adset_id"):
        return "ads_create_ad_set", dict(
            a,
            campaign_id=state["campaign_id"],
            ad_set_name=row["name"],
            billing_event="IMPRESSIONS",
            optimization_goal="LANDING_PAGE_VIEWS",
            destination_type="WEBSITE",
            targeting=json.dumps(state["audience"], sort_keys=True),
            **state["dates"],
        )
    if state.get("hashes") and not state.get("creative_id"):
        if row["placement"] == "instagram_post":
            a["instagram_user_id"] = cmd.instagram
        if row["text"].get("headline"):
            a["headline"] = row["text"]["headline"]
        return "ads_create_creative", dict(
            a,
            page_id=cmd.page,
            image_hash=state["hashes"][0],
            message=row["text"]["primary_text"],
            link_url=row["url"],
            call_to_action_type=state["cta"],
        )
    _, tool, args = ig._proposal(
        {
            "account_id": cmd.account,
            "image_ids": row["media_ids"],
            "headline": row["name"],
            "placement": {},
            "extra_creative": {},
        },
        state,
    )
    return tool, args


async def check_x(cmd, state, read, *, check_filters, active_line=False):
    campaigns = await read(
        "list_campaigns",
        account_id=cmd.account,
        campaign_ids=state["campaign_id"],
        with_draft=True,
    )
    if (
        len(campaigns) != 1
        or campaigns[0].get("id") != state["campaign_id"]
        or campaigns[0].get("entity_status") != "DRAFT"
        or campaigns[0].get("deleted")
        or campaigns[0].get("funding_instrument_id") != cmd.funding
    ):
        raise DraftError("X did not confirm the campaign draft and funding source.")
    line_id = state["line_id"]
    rows = await read(
        "list_line_items",
        account_id=cmd.account,
        line_item_ids=line_id,
        with_draft=True,
    )
    if (
        len(rows) != 1
        or rows[0].get("id") != line_id
        or rows[0].get("entity_status") != ("ACTIVE" if active_line else "DRAFT")
        or (
            rows[0].get("campaign_id") != state["campaign_id"] or rows[0].get("deleted")
        )
    ):
        raise DraftError("X did not confirm the original draft ad group.")
    for key in (
        "daily_budget_amount_local_micro",
        "total_budget_amount_local_micro",
        "audience_expansion",
    ):
        # X omits this field when optimized targeting is off.
        actual = rows[0].get(key, "NO_EXPANSION" if key == "audience_expansion" else None)
        if actual != state["line"].get(key):
            raise DraftError("X returned different spending or audience settings.")
    if check_filters:
        criteria = await read(
            "list_targeting_criteria",
            account_id=cmd.account,
            line_item_ids=line_id,
            count=500,
        )
        actual = sorted(
            (
                v["targeting_type"],
                str(v["targeting_value"]),
                v.get("operator_type", "EQ"),
            )
            for v in criteria
            if not v.get("deleted")
        )
        if actual != sorted((k, str(v), "EQ") for k, v in state["filters"]):
            raise DraftError(
                "X did not confirm the full audience. Check the draft ad group."
            )


def record_x(state, tool, result):
    data = result.get("data", result)
    if not data or result.get("errors") or result.get("error"):
        raise DraftError("X did not confirm the action.")
    if tool == "batch_targeting_criteria":
        state["targeted"] = True
    elif tool == "promote_post":
        if not isinstance(data, list) or not any(
            str(v.get("tweet_id")) == state["post_id"]
            and v.get("line_item_id") == state["line_id"]
            for v in data
        ):
            raise DraftError("X did not confirm the promoted post.")
        state["finished"] = True
    else:
        key, field = {
            "create_campaign": ("campaign_id", "id"),
            "create_line_item": ("line_id", "id"),
            "upload_ad_image": ("media_key", "media_key"),
            "create_card": ("card_uri", "card_uri"),
            "create_ad_post": ("post_id", "id_str"),
        }[tool]
        if (
            tool in ("create_campaign", "create_line_item")
            and data.get("entity_status") != "DRAFT"
        ):
            raise DraftError("X did not confirm draft status.")
        value = data.get(field) or (data.get("id") if field == "id_str" else None)
        if not value:
            raise DraftError("X did not confirm the resource ID.")
        state[key] = str(value)


# Compare-and-swap also covers two independent local board servers.
def store(key, previous, state=None):
    with boards._database() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS board_transfers (id TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        if state is None:
            row = db.execute(
                "SELECT value FROM board_transfers WHERE id=?", (key,)
            ).fetchone()
            return row[0] if row else None
        value = json.dumps(state, sort_keys=True)
        if previous is None:
            changed = db.execute(
                "INSERT OR IGNORE INTO board_transfers VALUES(?,?)", (key, value)
            )
        else:
            changed = db.execute(
                "UPDATE board_transfers SET value=? WHERE id=? AND value=?",
                (value, key, previous),
            )
        if changed.rowcount != 1:
            raise DraftError(
                "Another tab changed the transfer. Refresh before continuing."
            )
        return value


def exact_variant(provider, payload, result):
    if "tool" in payload:
        expected = payload
    else:
        brief = payload["brief"]
        expected = dict(
            payload["platforms"][provider],
            countries=sorted(brief["countries"]),
            delivery_state="paused",
            headline=brief["headline"],
            description=brief["description"],
            destination_url=drafts._tagged(
                brief["destination_url"],
                provider,
                payload["platforms"][provider]["placement"]["campaign_name"],
                brief["hook"],
                result["draft_id"],
            ),
        )
    if result["preview"]["platforms"] != {provider: expected}:
        raise DraftError("The proposed settings differ from the approved placement.")


def local_call(provider, name, args, card):
    ad_creation.require_local_account()
    if name == "linkedin_ads_check_launch_settings":
        return linkedin_ads.check_launch_settings(**args)
    if name == "prepare_paid_campaign":
        return delivery_launch.prepare_paid_campaign(
            drafts.AdBrief(**args["brief"]),
            {provider:drafts.AdVariant(**args["platforms"][provider])},
        )
    if name == "launch_paid_campaign":
        drafts.approve_ad(args["draft_id"],args["revision"],[provider],approve_paid_launch=True)
        return delivery_launch.launch_paid_campaign(**args)
    if name == "prepare_feed_launch":
        from . import meta_launch
        return meta_launch.prepare_feed_launch(**args)
    if name == "launch_approved_delivery":
        drafts.approve_ad(args["draft_id"],args["revision"],[provider],require_pending=True)
        return delivery_launch.launch_approved_delivery(**args)
    if name == "prepare_ad":
        return drafts.prepare_ad(
            drafts.AdBrief(**args["brief"]),
            {provider: drafts.AdVariant(**args["platforms"][provider])},
        )
    if name == "ad_preview_status":
        return drafts.get_preview(**args)
    if name == "create_approved_ad":
        if provider == "x":
            from . import campaign_workflows

            return campaign_workflows.execute(dict(card, status="submitting"))
        drafts.approve_ad(
            args["draft_id"],
            args["revision"],
            [provider],
            require_pending=provider in ("x", "meta"),
        )
        return ad_creation.create_approved_ad(**args)
    adapter = ads_mcp.PLATFORMS[provider]
    if name == provider + "_ads_call_tool":
        return adapter.call_tool(**args)
    if name == "prepare_" + provider + "_ads_action":
        return adapter.prepare_action(**args)
    raise DraftError("Unknown provider operation.")


def verify_plan(board_id, cmd, row, provider, ref):
    from . import campaign_tracking

    config = {
        "account": cmd.account,
        "currency": row["spend"]["currency"],
        "purchase_action": "",
    }
    card = {
        "id": board_id,
        "profile": cmd.expected_revision,
        "platform": provider,
        "settings": config,
        "url": row["url"],
        "delivery": ref,
        "keyword": row["hook"],
        "signup_url": row.get("signup_url"),
    }
    # The destination belongs to the full placement. Individual X requests (e.g.
    # image upload) have no URL. The exact card request is checked separately.
    card["tracking_check"] = campaign_tracking.run(
        card, config, {"account_id": cmd.account, "destination_url": row["url"]}
    )
    campaign_tracking.require_current(card)
    return card


async def transfer(board_id, cmd):
    from . import campaign_pages

    grant = telos_sign_in.grant()
    if (
        os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") == "1"
        or telos_sign_in.isolated()
        or (grant and telos_sign_in.WRITE_SCOPE not in grant.scopes)
    ):
        raise DraftError("Enable ad management in Connectors before creating ads.")
    from . import x_board

    if cmd.action in ("accounts", "select_account"):
        if not grant:
            raise DraftError("Connect Telos before selecting an X account.")
        return await x_board.select_account(grant, board_id, cmd)
    row = snapshot(board_id, cmd)
    channel = row["placement"].split("_")[0]
    provider = campaign_pages.CHANNELS.get(channel, channel)
    key = json.dumps([board_id, cmd.item_id, cmd.expected_revision])
    previous = store(key, None)
    state = json.loads(previous) if previous else {}
    if cmd.action == "edit_review":
        # Only detach an unsubmitted paid review. A concurrent launch must
        # win the same compare-and-swap before it can call the provider.
        if state.get("sending") or state.get("finished") or state.get("active"):
            raise DraftError("Submission already started. Check ad performance before editing.")
        if not (
            grant and state.get("hosted") and state.get("pending") and state.get("review")
            and state.get("inputs", {}).get("paid_launch")
            and cmd.token and cmd.token == state.get("token")
        ):
            raise DraftError("This review has changed. Reload the campaign to continue.")
        with boards._database() as db:
            removed = db.execute(
                "DELETE FROM board_transfers WHERE id=? AND value=?", (key, previous)
            )
            if removed.rowcount != 1:
                raise DraftError("Another tab updated this review. Reload before editing.")
        return {"detached": True}
    if cmd.action == "options":
        try:
            return await board_launch.options(grant,provider,cmd,state)
        except DraftError:
            raise
        except Exception as exc:
            raise DraftError("Could not load connected accounts. Check the connection and retry.") from exc
    if cmd.action in ("authorization", "send_code", "confirm_spend") and not (grant and state.get("pending") and state["inputs"].get("paid_launch")):
        raise DraftError("Open a signed paid review first.")
    if cmd.paid_launch and (provider not in ("linkedin","google","openai") or not cmd.review_launch or cmd.action == "submit"):
        raise DraftError("Use the paid launch confirmation for a supported campaign.")
    if cmd.review_launch and cmd.action == "prepare" and not previous and not await board_launch.available(grant,provider):
        raise DraftError("This hosted service needs the launch update. Your placement remains approved.")
    spend, _, _ = settings(row)
    if window := spend.get("schedule"):
        # Never allow a form submission to override the reviewed window.
        cmd = cmd.model_copy(update={"start": window["start"], "end": window.get("end") or ""})
        if cmd.action == "prepare" or window["start"] == "now":
            schedule(cmd, spend["period"] == "total")
    hosted_x = provider == "x" and bool(grant)
    if hosted_x:
        selected = row.get("x_account")
        if (
            not selected
            or selected["ad_connection_id"] != cmd.ad_connection_id
            or selected["account"] != cmd.account
        ):
            raise DraftError("Select and review the current X account first.")
        await x_board.check_connection(grant, cmd.ad_connection_id)
        if cmd.action == "inspect":
            return await x_board.inspect(grant, row)
    elif cmd.ad_connection_id:
        raise DraftError("This X sign-in is unavailable. Check Connectors.")
    if (
        not cmd.account
        or cmd.action == "inspect"
        or (cmd.action == "launch" and not (provider == "x" or state.get("activation") or state.get("inputs",{}).get("paid_launch")))
    ):
        raise DraftError("Choose a valid account and operation.")
    if state.get("sending"):
        raise DraftError(
            "Submission already started. Check the provider before retrying."
        )
    if state.get("finished"):
        return {
            "done": True,
            "campaign": state["campaign_id"],
            "active": state.get("active", False),
        }
    if cmd.action == "launch" and not (state.get("launch_review") or state.get("activation") or state.get("inputs",{}).get("paid_launch")):
        raise DraftError("Build and review the draft before launch.")
    if cmd.action == "submit" and state.get("launch_review"):
        raise DraftError("Confirm launch separately after reviewing the draft.")
    if cmd.action != "prepare" and (not cmd.token or cmd.token != state.get("token")):
        raise DraftError("Review this step first.")
    if previous:
        if cmd.ad_connection_id != state["inputs"].get("ad_connection_id", ""):
            raise DraftError("X sign-in changed. Review the account again.")
        if cmd.account != state["inputs"]["account"]:
            raise DraftError(
                "This placement already has a transfer for another account. Check your account ID."
            )
        if bool(grant) != state["hosted"] or row["url"] != state["destination"]:
            raise DraftError(
                "The connection or destination changed. Review the placement again."
            )
        if cmd.action != "prepare" and cmd.model_dump(exclude={"action", "token"}) != {
            "ad_connection_id": "",
            "review_launch": False,
            "paid_launch": False,
            **state["inputs"],
        }:
            raise DraftError("The reviewed settings changed.")
        if cmd.paid_launch and cmd.action=="prepare" and board_launch.can_upgrade(provider,state):
            state["inputs"].update(paid_launch=True,review_launch=True)
            state["replaced_preview"]=state.pop("pending")
            state.pop("review",None)
        cmd = Command(**state["inputs"], action=cmd.action, token=cmd.token, code=cmd.code)
    else:
        state.update(
            inputs=cmd.model_dump(exclude={"action", "token"}),
            hosted=bool(grant),
            destination=row["url"],
        )

    card = None

    async def call(name, args):
        if grant:
            if hosted_x and name in (
                "x_ads_call_tool",
                "prepare_x_ads_action",
                "create_approved_ad",
            ):
                args = dict(args, ad_connection_id=cmd.ad_connection_id)
            return await ig._call(grant, name, args)
        return await run_in_threadpool(local_call, provider, name, args, card)

    async def read(name, **args):
        result = ig._unpack(
            await call(provider + "_ads_call_tool", {"name": name, "arguments": args})
        )
        rows = result.get("data" if provider == "x" else "ad_accounts")
        if isinstance(rows, str):
            rows = json.loads(rows)
        if not isinstance(rows, list) or result.get("errors"):
            raise DraftError("Unable to verify provider settings.")
        return rows

    if state.get("needs_launch"):
        review = await call("prepare_feed_launch", dict(provider=provider, currency=spend["currency"], **state["source"]))
        state.update(activation=review["launch_review"])
        state.pop("needs_launch")
        previous = store(key,previous,state)
    if state.get("activation"):
        return await board_launch.confirm(board_id,cmd,row,provider,key,previous,state,grant,call)
    native = provider in ("x", "meta")
    website_draft = hosted_x or (provider == "x" and cmd.review_launch)
    if website_draft:
        await x_board.eligible(read, cmd.account)
        await x_setup(row, cmd, read)
        plan = x_board.plan(board_id, cmd, row)
        if state.get("launch_review"):
            tool, args = x_board.LAUNCH, state["launch_review"]
            if args["plan"] != plan:
                raise DraftError("Review the changed X plan.")
        else:
            tool, args = x_board.BUILD, {"plan": plan}
    elif provider == "x":
        if not previous:
            state.update(await x_setup(row, cmd, read))
        tool, args = x_step(row, cmd, state)
        if tool in ("create_line_item", "create_campaign"):
            schedule(cmd, row["spend"]["period"] == "total")
        if tool in ("batch_targeting_criteria", "promote_post"):
            await check_x(cmd, state, read, check_filters=tool == "promote_post")
    elif provider == "meta":
        if not previous:
            state.update(meta_setup(row, cmd))
        elif not state.get("adset_id"):
            schedule(cmd, row["spend"]["period"] == "total")
        accounts = await read("ads_get_ad_accounts")
        if not any(
            str(a["ad_account_id"]) == cmd.account
            and (a.get("currency") or a.get("currency_code"))
            == row["spend"]["currency"]
            for a in accounts
        ):
            raise DraftError("Check the Meta account ID and currency.")
        tool, args = meta_step(row, cmd, state)
    else:
        tool = "prepare_paid_campaign" if cmd.paid_launch else "prepare_ad"
    payload = (
        {"tool": tool, "arguments": args}
        if native
        else typed_request(provider, row, cmd)
    )
    if not state.get("pending"):
        if old := state.get("replaced_preview"):
            prior = await call("ad_preview_status",{"draft_id":old["draft_id"]})
            if prior["revision"] != old["revision"] or prior.get("approved_platforms"):
                raise DraftError("Existing review changed. Check the previous approval before continuing.")
            exact_variant(provider,payload,prior)
        if grant and cmd.paid_launch and provider=="linkedin":
            variant=payload["platforms"][provider]
            plan=variant["placement"]
            verified=await call("linkedin_ads_check_launch_settings",dict(
                account_id=cmd.account,group_id=cmd.group,budget=plan["budget"],
                terms=variant["audience"].get("filters",""),schedule=plan.get("schedule")))
            if verified.get("verified") is not True:
                raise DraftError(verified.get("reason") or "Check LinkedIn targeting before launch.")
        result = await call(
            f"prepare_{provider}_ads_action" if native else tool, payload
        )
        exact_variant(provider, payload, result)
        state["pending"] = {k: result[k] for k in ("draft_id", "revision")}
        state["token"] = secrets.token_hex(24)
        if grant:
            ident = result["draft_id"]
            url = (
                "https://app.telosplatforms.com/distribution-factory/connect?ad_draft="
                + ident
            )
            if (
                not re.fullmatch("[a-f0-9]{32}", ident)
                or result.get("review_url") != url
            ):
                raise DraftError("Unable to confirm the review URL.")
            state["review"] = url
        snapshot(board_id, cmd)
        previous = store(key, previous, state)
    ref = state["pending"]
    review = await call("ad_preview_status", {"draft_id": ref["draft_id"]})
    if review["revision"] != ref["revision"]:
        raise DraftError("The provider proposal changed.")
    exact_variant(provider, payload, review)
    if bool(review["preview"].get("paid_launch")) != cmd.paid_launch:
        raise DraftError("The approval type changed. Review the current campaign.")
    if cmd.action in ("send_code", "confirm_spend"):
        if not cmd.paid_launch or not state.get("hosted") or not state.get("review"):
            raise DraftError("Review the paid campaign first.")
        if (cmd.action == "confirm_spend") != (cmd.code is not None):
            raise DraftError("Enter the eight-digit code.")
        if provider in review["approved_platforms"]:
            return {"authorized": True}
        if snapshot(board_id, cmd) != row or grant != telos_sign_in.grant() or store(key, None) != previous:
            raise DraftError("Campaign or connection changed.")
        args = dict(ref, provider=provider)
        if cmd.code is not None:
            args["code"] = cmd.code
        result = await call("df_board_confirm_spend", args)
        if cmd.action == "send_code" and result.get("sent") is True:
            return {"sent": True}
        if cmd.action == "confirm_spend" and result.get("authorized") is True:
            fresh = await call("ad_preview_status", {"draft_id": ref["draft_id"]})
            if fresh["revision"] == ref["revision"] and provider in fresh["approved_platforms"]:
                exact_variant(provider, payload, fresh)
                return {"authorized": True}
        raise DraftError("Could not verify spending approval. Reload the campaign.")
    if cmd.action == "authorization":
        return {"authorized":provider in review["approved_platforms"],"review":state["review"],"step":tool}
    if cmd.action == "prepare":
        preview = json.loads(json.dumps(payload))
        if tool == "upload_ad_image":
            preview["arguments"]["media"] = row["media_ids"][0]
        if tool == "ads_finalize_local_ad_image_upload":
            preview["arguments"]["completion_token"] = "Reviewed upload"
        card = await run_in_threadpool(verify_plan, board_id, cmd, row, provider, ref)
        return {
            "tracking": card["tracking_check"].get("status"),
            "step": tool,
            "authorized": provider in review.get("approved_platforms", []),
            "preview": preview,
            "token": state["token"],
            "review": state.get("review"),
            "inputs": state["inputs"],
        }
    if grant and provider not in review["approved_platforms"]:
        raise DraftError("Approve the exact proposal in Telos first.")
    card = await run_in_threadpool(verify_plan, board_id, cmd, row, provider, ref)
    if snapshot(board_id, cmd) != row or grant != telos_sign_in.grant():
        raise DraftError("Campaign or connection changed.")
    state["sending"] = True
    previous = store(key, previous, state)
    result = ig._unpack(
        await call("launch_paid_campaign" if cmd.paid_launch else "create_approved_ad", dict(provider=provider, **ref))
    )
    if cmd.paid_launch:
        if result.get("active") is not True or not result.get("campaign") or not result.get("ad"):
            raise DraftError("Launch unconfirmed. Check ad performance before trying again.")
        state.update(active=True, finished=True, campaign_id=result["campaign"], ad=result["ad"],
                     serving=result.get("serving"), status=result.get("review_status") or "Enabled")
    elif website_draft:
        if tool == x_board.BUILD:
            review = result["launch_review"]
            if review["build_id"] != ref["draft_id"] or review["plan"] != plan:
                raise DraftError("X draft differs from the approved placement.")
            state.update(
                launch_review=review, campaign_id=review["resources"]["campaign_id"]
            )
        elif (
            result.get("active") is True
            and result.get("campaign") == state["campaign_id"]
        ):
            state.update(active=True, finished=True)
        else:
            raise DraftError("X activation unconfirmed. Check X before retrying.")
    elif provider == "x":
        record_x(state, tool, result)
    elif provider == "meta":
        await ig._record(state, tool, args, result)
        level = {
            "ads_create_campaign": "campaign",
            "ads_create_ad_set": "adset",
            "ads_create_ad": "ad",
        }.get(tool)
        if level:
            state["verify"] = level
            await ig._verify(call, cmd.account, state)
        if state.get("ad_id") and not state.get("staged"):
            state.update(source=ref, ad=state["ad_id"], needs_launch=True)
        else:
            state["finished"] = bool(state.get("ad_id"))
    else:
        campaign = result.get("campaign") or result.get("campaign_id")
        if (
            not campaign
            or str(result.get("campaign_status") or result.get("status")).lower()
            != "paused"
        ):
            raise DraftError("Provider did not confirm paused status.")
        state.update(campaign_id=campaign, finished=True)
        if result.get("launch_review"):
            state.update(activation=result["launch_review"],source=ref,finished=False,
                         ad=result.get("ad") or result.get("ad_id"))
    for k in ("token", "pending", "review", "sending"):
        state.pop(k, None)
    store(key, previous, state)
    return {
        "status": state.get("status"),
        "serving": state.get("serving"),
        "staged": bool(state.get("activation") or state.get("needs_launch")),
        "done": bool(state.get("finished")),
        "campaign": state["campaign_id"],
        "active": state.get("active", False),
    }


async def handle(request):
    cmd = Command.model_validate_json(await request.body())
    async with LOCK:
        try:
            return await transfer(request.path_params["board_id"], cmd)
        except DraftError:
            raise
        except (linkedin_ads.LinkedInAdsError, google.GoogleAdsError) as exc:
            raise DraftError(str(exc)) from exc
        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            OSError,
            httpx.HTTPError,
            oauth.SignInError,
        ):
            raise DraftError(
                "Could not verify this step. Check the provider account and draft before continuing."
            ) from None
