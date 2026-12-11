"""Execute a hosted ad provider action from the approved draft."""

from typing import Literal

from . import ads_mcp, drafts, google, linkedin_ads, openai_ads, reddit

AdProvider = Literal["google", "linkedin", "reddit", "x", "meta", "openai"]


def create_approved_ad(draft_id: str, revision: str, provider: AdProvider) -> dict:
    """Create the exact approved ad on the selected provider.

    Google, LinkedIn, Reddit and ChatGPT Ads ads are created with delivery
    paused. An X or Meta proposal is an account change the advertiser approved
    as shown, and it runs exactly as saved.

    Call only when the advertiser separately requests creation after approving
    the draft in Telos. For LinkedIn, the preview must explicitly include
    extra_creative.submit_for_review=true to submit a creative for review under
    the paused campaign. For Reddit, use the saved preview of an existing ad copy.
    For X and Meta, run the approved proposal from prepare_x_ads_action or
    prepare_meta_ads_action once.
    """
    with drafts.change_hosted_draft():
        if provider in ads_mcp.PLATFORMS:
            return ads_mcp.PLATFORMS[provider].run_approved_action(drafts.use_approval(draft_id, revision, provider))
        draft = drafts.get_preview(draft_id)
        if revision != draft["revision"] or provider not in draft["approved_platforms"]:
            raise drafts.DraftError("Approve this exact ad preview in Telos before creating it.")
        variant = draft["preview"]["platforms"][provider]
        if provider == "openai":
            return openai_ads.create_paused_ad(draft_id, revision)
        if provider == "google":
            return google.create_paused_ad(draft_id, revision, validate_only=False)
        if provider == "linkedin":
            submit = variant["extra_creative"].get("submit_for_review") is True
            if not submit:
                raise drafts.DraftError("Review and approve a LinkedIn draft that explicitly authorizes submitting the creative for review.")
            return linkedin_ads.create_paused_ad(draft_id, revision, submit_for_review=submit)
        if "create" not in variant:
            raise drafts.DraftError("Use the approved preview of a paused Reddit ad copy.")
        return reddit.create_paused_copy(
            variant["ad_account_id"], variant["source_ad_id"], variant["create"]["name"], variant["revision"],
        )
