"""Execute shared local and hosted ad workflows from an exact approved draft."""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal

from . import meta_paused
from . import ads_mcp, credential_context, drafts, google, linkedin_ads, openai_ads, reddit, telos_sign_in
from .storage import managed_file
from .shared_auth import Provider as AdProvider


_verified = ContextVar("verified_campaign", default=None)


@contextmanager
def verified_campaign(card):
    """Only the internal campaign executor can scope one exact, verified provider revision."""
    from . import campaign_tracking

    campaign_tracking.require_current(card)
    ref = card["delivery"]
    token = _verified.set((card["platform"], ref["draft_id"], ref["revision"]))
    try:
        yield
    finally:
        _verified.reset(token)


# Meta Ads MCP creates these three entities paused and accepts no status input.
# Keep a narrow field set so future activation options cannot be forwarded.
_META_NONDELIVERY_FIELDS = {
    # Asset creation never activates delivery. Still require a one-time approved proposal.
    "ads_create_creative": {
        "ad_account_id", "page_id", "instagram_user_id", "image_hash", "cards", "link_url", "message",
        "call_to_action_type", "name", "url_tags", "headline", "description", "objective",
        "advantage_plus_creative_defaults", "advantage_plus_creative_opt_out_features",
    },
    "ads_creative_upload_media": {"ad_account_id", "upload_source", "media_type", "media_url", "name", "media_creation_source"},
    "ads_creative_upload_local_image": {"ad_account_id", "media_kind", "image_name", "mime_type", "file_size", "image_sha256"},
    "ads_finalize_local_ad_image_upload": {"ad_account_id", "completion_token"},
    "ads_create_campaign": {
        "ad_account_id", "campaign_name", "objective", "buying_type", "special_ad_categories",
        "campaign_bid_strategy", "campaign_daily_budget", "campaign_lifetime_budget",
        "campaign_start_time", "campaign_stop_time", "campaign_spend_cap",
    },
    "ads_create_ad_set": {
        "ad_account_id", "campaign_id", "ad_set_name", "billing_event", "optimization_goal",
        "targeting", "start_time", "end_time", "promoted_object", "destination_type",
        "daily_budget", "lifetime_budget", "bid_strategy", "advantage_audience_off_reason",
    },
    "ads_create_ad": {
        "ad_account_id", "ad_set_id", "ad_name", "creative", "tracking_specs", "conversion_domain",
    },
}


def _delivery_guard(provider, draft_id, revision):
    if _verified.get() == (provider, draft_id, revision):
        return
    action = drafts.variant_at(drafts.get_preview(draft_id), revision, provider, approved=True)
    args = action.get("arguments", {})
    # Keep standalone, explicitly paused drafts and emergency stops available.
    if not isinstance(action.get("tool"), str):
        raise drafts.DraftError("Prepare an exact provider action before requesting creation.")
    if provider == "meta" and action["tool"] in _META_NONDELIVERY_FIELDS:
        if args.get("ad_account_id") and args.keys() <= _META_NONDELIVERY_FIELDS[action["tool"]]:
            return
    name = action["tool"].lower()
    if name.startswith(("pause_", "stop_", "disable_")):
        return
    if provider == "x" and name == "update_campaign" and args.keys() == {"account_id", "campaign_id", "name"}:
        return
    if name in ("create_campaign", "create_ad", "create_ad_group", "create_ad_set") and args.get("status") == "PAUSED":
        return
    raise drafts.DraftError("Attach this action to a reviewed campaign before delivery.")


def require_local_account():
    """A local campaign must never silently use a different account from the selected connection."""
    if managed_file() or credential_context.uses_reporting_grants() or telos_sign_in.grant():
        raise ValueError("Use a local ad connection for campaign submissions.")


def publish_staged_carousel_paused(draft_id: str, revision: str, provider: Literal["meta"],
                                   campaign_id: str, ad_set_id: str, ad_id: str) -> dict:
    """Pause and publish only the three existing Meta draft IDs in a previously approved carousel job.

    This operation cannot create a campaign, ad set, creative or ad. Steps only
    advance after read-back validation. The published result is verified separately.
    """
    with drafts.change_hosted_draft():
        return meta_paused.advance(draft_id, revision, staged_ids=[campaign_id, ad_set_id, ad_id])


def create_approved_ad(draft_id: str, revision: str, provider: AdProvider) -> dict:
    """Create the exact approved ad on the selected provider.

    Google, LinkedIn, Reddit and ChatGPT Ads start paused. For Meta, TikTok and X,
    route delivery through a tracking-verified campaign. Standalone actions
    include explicitly paused drafts, stop actions, and X campaign name edits.

    Call only when the advertiser separately requests creation after approving
    the draft in Telos. For LinkedIn, the preview must explicitly include
    extra_creative.submit_for_review=true to submit a creative for review under
    the paused campaign. For Reddit, use the saved preview of an existing ad copy.
    For X, Meta and TikTok, run only the exact approved MCP proposal once.
    """
    with drafts.change_hosted_draft():
        if provider == "meta":
            draft = drafts.get_preview(draft_id)
            variant = drafts.variant_at(draft, revision, provider)
            if variant.get("format") == meta_paused.FORMAT:
                return meta_paused.advance(draft_id, revision)
        if provider == "x":
            from . import x_board
            action = drafts.variant_at(drafts.get_preview(draft_id), revision, "x", approved=True)
            if action.get("tool") in (x_board.BUILD, x_board.LAUNCH):
                adapter = ads_mcp.PLATFORMS["x"]
                ref = dict(draft_id=draft_id, revision=revision)
                return adapter._run(x_board.execute(adapter, ref, action))
        if provider in ads_mcp.PLATFORMS:
            _delivery_guard(provider, draft_id, revision)
            result = ads_mcp.PLATFORMS[provider].run_approved_action(draft_id, revision)
            if provider == "meta":
                from . import meta_launch
                meta_launch.remember(draft_id,revision,variant,result)
            return result
        draft = drafts.get_preview(draft_id)
        variant = drafts.variant_at(draft, revision, provider, approved=True)
        if draft["preview"].get("paid_launch"):
            raise drafts.DraftError("Use this approval only for its reviewed campaign launch.")
        def staged(result):
            from .delivery_launch import stage
            return stage(provider, draft_id, revision, variant, result)
        if provider == "openai":
            return staged(openai_ads.create_paused_ad(draft_id, revision))
        if provider == "google":
            if variant.get("format") == "google_search":
                raise drafts.DraftError("Use the campaign's budget and launch controls for live Search.")
            return staged(google.create_paused_ad(draft_id, revision, validate_only=False))
        if provider == "linkedin":
            submit = variant["extra_creative"].get("submit_for_review") is True
            if not submit:
                raise drafts.DraftError("Review and approve a LinkedIn draft that explicitly authorizes submitting the creative for review.")
            return staged(linkedin_ads.create_paused_ad(draft_id, revision, submit_for_review=submit))
        if provider != "reddit" or "create" not in variant:
            raise drafts.DraftError("Use the approved preview of a paused Reddit ad copy.")
        return reddit.create_paused_copy(
            variant["ad_account_id"], variant["source_ad_id"], variant["create"]["name"], variant["revision"],
        )
