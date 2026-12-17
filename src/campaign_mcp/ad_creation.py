"""Execute shared local and hosted ad workflows from an exact approved draft."""

from . import ads_mcp, credential_context, drafts, google, linkedin_ads, openai_ads, reddit, telos_sign_in
from .storage import managed_file
from .shared_auth import Provider as AdProvider


def require_local_account():
    """A local campaign must never silently use a different account from the selected connection."""
    if managed_file() or credential_context.uses_reporting_grants() or telos_sign_in.grant():
        raise ValueError("Use a local ad connection for campaign submissions.")


def create_approved_ad(draft_id: str, revision: str, provider: AdProvider) -> dict:
    """Create the exact approved ad on the selected provider.

    Google, LinkedIn, Reddit and ChatGPT Ads ads are created with delivery
    paused. An X, Meta or TikTok proposal is an account change the advertiser approved
    as shown, and it runs exactly as saved.

    Call only when the advertiser separately requests creation after approving
    the draft in Telos. For LinkedIn, the preview must explicitly include
    extra_creative.submit_for_review=true to submit a creative for review under
    the paused campaign. For Reddit, use the saved preview of an existing ad copy.
    For X, Meta and TikTok, run only the exact approved MCP proposal once.
    """
    with drafts.change_hosted_draft():
        if provider in ads_mcp.PLATFORMS:
            return ads_mcp.PLATFORMS[provider].run_approved_action(draft_id, revision)
        draft = drafts.get_preview(draft_id)
        variant = drafts.variant_at(draft, revision, provider, approved=True)
        if provider == "openai":
            return openai_ads.create_paused_ad(draft_id, revision)
        if provider == "google":
            if variant.get("format") == "google_search":
                raise drafts.DraftError("Use the campaign's budget and launch controls for live Search.")
            return google.create_paused_ad(draft_id, revision, validate_only=False)
        if provider == "linkedin":
            submit = variant["extra_creative"].get("submit_for_review") is True
            if not submit:
                raise drafts.DraftError("Review and approve a LinkedIn draft that explicitly authorizes submitting the creative for review.")
            return linkedin_ads.create_paused_ad(draft_id, revision, submit_for_review=submit)
        if provider != "reddit" or "create" not in variant:
            raise drafts.DraftError("Use the approved preview of a paused Reddit ad copy.")
        return reddit.create_paused_copy(
            variant["ad_account_id"], variant["source_ad_id"], variant["create"]["name"], variant["revision"],
        )
