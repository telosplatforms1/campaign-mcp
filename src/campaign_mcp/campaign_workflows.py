"""Placement, preparation and delivery capabilities shared by campaigns and the scheduler."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN
from typing import Literal

from . import ad_creation, boards, campaign_tracking, drafts, google_search, linkedin_ads
from . import oauth, openai_ads, reddit
from .shared_auth import Provider


@dataclass(frozen=True)
class Workflow:
    name: str
    placements: tuple[str, ...]
    kind: Literal["search", "paused", "copy", "action"]

    @property
    def media(self):
        return boards._placements()[self.placements[0]]["media"]["type"]


WORKFLOWS: dict[Provider, Workflow] = {
    "google": Workflow("Google Search", ("google_search",), "search"),
    "linkedin": Workflow("LinkedIn", ("linkedin_post",), "paused"),
    "openai": Workflow("ChatGPT Ads", ("chatgpt_card",), "paused"),
    "reddit": Workflow("Reddit", ("reddit_post",), "copy"),
    "meta": Workflow("Meta", ("facebook_post", "instagram_post"), "action"),
    "x": Workflow("X", ("x_post",), "action"),
    "tiktok": Workflow("TikTok", ("tiktok_video",), "action"),
}


def describe(platform):
    flow = WORKFLOWS[platform]
    return {"name": flow.name, "kind": flow.kind, "placements": flow.placements}


def name(card):
    return card.get("name") or card["headlines"][0]


def media(card):
    kind = WORKFLOWS[card["platform"]].media
    media_id = card.get(kind + "_id") if kind != "none" else None
    return [{"id": media_id, "type": kind}] if media_id else []


def preview(card, brand):
    """Map the provider's reviewed fields to the existing board renderer."""
    flow = WORKFLOWS[card["platform"]]
    url = card.get("url", "")
    if flow.kind == "search":
        ad = google_search.search_ad(card)
        text = {k: [asset["text"] for asset in assets] for k, assets in ad["responsiveSearchAd"].items()}
        url = next(iter(ad["finalUrls"]), "")
    else:
        text = {"headline": card["headlines"][0], "primary_text": card["descriptions"][0],
                "description": card["descriptions"][0]}
    items = []
    for key in flow.placements:
        spec = boards._placements()[key]
        items.append(dict(id=key, placement=key, media_ids=[m["id"] for m in media(card)],
                          text={k: v for k, v in text.items() if k in spec["text"]}, status=card["status"]))
    return dict(name=name(card), brand=brand, destination_url=url, items=items)


def live_provider(platform):
    """Only providers with a verifiable fixed total, end date and readback can run unattended."""
    if WORKFLOWS[platform].kind != "search":
        raise ValueError("This placement requires an individually reviewed provider draft.")
    return google_search


def prepare(card, settings, *, account_id="", group_id="", source_ad_id="", draft_id="", revision=""):
    """Call the same draft builders as manual creation. Never create or approve a remote ad."""
    platform = card["platform"]
    flow = WORKFLOWS[platform]
    hook = card["keyword"]
    if flow.kind == "action":
        # The existing provider tool has already validated and saved this exact action.
        ref = {"draft_id": draft_id, "revision": revision}
        reviewed(dict(card, delivery=ref))
        return ref
    if flow.kind == "search":
        raise ValueError("Use the validated Search launch workflow.")
    if not account_id.strip():
        raise ValueError("Choose an ad account.")
    if flow.kind == "copy":
        if not source_ad_id.strip():
            raise ValueError("Choose the existing Reddit ad to copy.")
        try:
            return reference(reddit.prepare_copy(account_id, source_ad_id, name(card), hook))
        except (reddit.RedditAdsError, oauth.GrantUnavailable) as exc:
            raise ValueError(str(exc)) from exc

    if not card.get("image_id") or not card.get("url") or not settings["country"]:
        raise ValueError("Add a reviewed image, landing page URL and country first.")
    daily = (Decimal(card["amount"]) / 7).quantize(Decimal(".01"), rounding=ROUND_DOWN)
    if daily <= 0:
        raise ValueError("The proposed total must fund seven days at a positive daily budget.")
    linkedin = platform == "linkedin"
    placement = drafts.AdPlacement(
        action="new_campaign", campaign_name=name(card), group_name=name(card),
        group_id=group_id if linkedin else None, budget=f"{settings['currency']} {daily}/day",
    )
    brief = drafts.AdBrief(
        image_id=card["image_id"], headline=card["headlines"][0], description=card["descriptions"][0],
        destination_url=card["url"], countries=[settings["country"]], audience=card["audience"], hook=hook,
    )
    variant = drafts.AdVariant(
        account_id=account_id, account_name=account_id, placement=placement,
        format=linkedin_ads.FORMAT if linkedin else "chat_card",
        audience=linkedin_ads.AUDIENCE if linkedin else {"bidding_strategy": "maximize_clicks"},
        extra_creative={"submit_for_review": True} if linkedin else {},
    )
    provider = linkedin_ads if linkedin else openai_ads
    return reference(drafts.save_ad(brief, {platform: variant}, validate=provider.validate_variant))


def reference(draft):
    return {key: draft[key] for key in ("draft_id", "revision")}


def reviewed(card):
    ref = card["delivery"]
    if WORKFLOWS[card["platform"]].kind == "action" and card["status"] != "submitted":
        drafts.check_pending_action(**ref)
    draft = drafts.get_preview(ref["draft_id"])
    return drafts.variant_at(draft, ref["revision"], card["platform"])


def stage_search(card, operations):
    """Keep the exact validated operations alongside other drafts before committing any funds."""
    draft = drafts.save_proposal(card["platform"], {
        "format": "google_search", "headline": card["headlines"][0], "destination_url": card["url"],
        "account_id": card["account"], "operations": operations,
    }, card["keyword"])
    return reference(draft)


def execute(card):
    """One approval path after an exact board confirmation or a durable Search reservation."""
    ref = card["delivery"]
    platform = card["platform"]
    kind = WORKFLOWS[platform].kind
    if card["status"] != ("launching" if kind == "search" else "submitting"):
        raise ValueError("Confirm this submission before creating an ad.")
    campaign_tracking.require_current(card)
    drafts.approve_ad(**ref, platforms=[platform], require_pending=kind == "action")
    if kind == "search":
        variant = drafts.use_approval(**ref, platform=platform)
        return live_provider(platform).launch(card, variant["operations"])
    with ad_creation.verified_campaign(card):
        result = ad_creation.create_approved_ad(**ref, provider=platform)
    if result.get("isError"):
        raise ValueError("Check the account before taking another action.")
    return result
