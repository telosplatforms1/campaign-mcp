"""One-time activation of a provider-confirmed paused placement.

Only the trusted creation path can issue a receipt. An ad preview, a board
approval or a caller-supplied provider ID alone cannot enable delivery.
"""

from datetime import UTC, datetime
from typing import Literal

from . import drafts, google, linkedin_ads, meta_launch, openai_ads

Platform = Literal["linkedin", "google", "openai", "meta"]
ACTION = "enable_reviewed_campaign"


def stage(provider, draft_id, revision, variant, result):
    if not variant.get("placement", {}).get("review_launch"):
        return result
    campaign = result.get("campaign") or result.get("campaign_id")
    if (
        not campaign
        or (result.get("campaign_status") or result.get("status", "")).lower()
        != "paused"
    ):
        raise drafts.DraftError("The platform did not confirm paused creation.")
    return issue(provider, draft_id, details(draft_id,revision,variant,result,campaign), result)


def details(draft_id, revision, variant, result, campaign):
    args = {
        "source": draft_id,
        "revision": revision,
        "account": variant["account_id"],
        "placement": variant["placement"],
        "audience": variant["audience"],
        "countries": variant["countries"],
        "destination": variant["destination_url"],
        "campaign": campaign,
        "ad": result.get("ad") or result.get("ad_id"),
        "group": result.get("ad_group_id"),
    }
    if not args["ad"]:
        raise drafts.DraftError("The platform did not return an ad ID.")
    return args


def issue(provider, draft_id, args, result):
    with drafts._database() as db:
        existing = db.execute(
            "SELECT draft,revision,claimed FROM launch_receipts WHERE source=? AND provider=?",
            (draft_id, provider),
        ).fetchone()
    if existing:
        ident, rev, claimed = existing
    else:
        proposed = drafts.save_proposal(
            provider,
            {
                "tool": ACTION,
                "arguments": args,
                "headline": "Launch " + args["placement"]["campaign_name"],
            },
        )
        ident, rev, claimed = proposed["draft_id"], proposed["revision"], False
        with drafts._database() as db:
            db.execute(
                "INSERT INTO launch_receipts(source,provider,draft,revision) VALUES (?,?,?,?)",
                (draft_id, provider, ident, rev),
            )
    if (
        claimed
        or drafts.variant_at(drafts.get_preview(ident), rev, provider)["arguments"]
        != args
    ):
        raise drafts.DraftError(
            "This campaign already has a different or consumed launch review."
        )
    return dict(result, launch_review={"draft_id": ident, "revision": rev})


def launch_approved_delivery(draft_id: str, revision: str, provider: Platform) -> dict:
    """Enable one paused campaign after separate, explicit paid launch approval.

    Use only the launch_review issued by paused creation. Never retry an uncertain write.
    """
    with drafts.change_hosted_draft():
        launch = drafts.variant_at(
            drafts.get_preview(draft_id), revision, provider, approved=True
        )
        if launch.get("tool") != ACTION:
            raise drafts.DraftError("Approve the dedicated launch review first.")
        args = launch["arguments"]
        with drafts._database() as db:
            if not db.execute(
                """SELECT 1 FROM launch_receipts WHERE
                    source=? AND provider=? AND draft=? AND revision=? AND claimed=0""",
                (args["source"], provider, draft_id, revision),
            ).fetchone():
                raise drafts.DraftError(
                    "No unused launch review matches this approval."
                )
        variant = drafts.variant_at(
            drafts.get_preview(args["source"]),
            args["revision"],
            provider,
            approved=provider != "meta",
        )
        schedule = args["placement"].get("schedule") or {}
        if schedule.get("end") and datetime.fromisoformat(
            schedule["end"]
        ) <= datetime.now(UTC):
            raise drafts.DraftError("The approved campaign has ended.")

        def claim():
            with drafts._database() as db:
                db.execute("BEGIN IMMEDIATE")
                drafts.variant_at(
                    drafts._read(db, args["source"]),
                    args["revision"],
                    provider,
                    approved=provider != "meta",
                )
                changed = db.execute(
                    """UPDATE launch_receipts SET claimed=1 WHERE
                    source=? AND provider=? AND draft=? AND revision=? AND claimed=0""",
                    (args["source"], provider, draft_id, revision),
                )
                if changed.rowcount != 1:
                    raise drafts.DraftError(
                        "Launch already attempted or unverified. Check delivery before retrying."
                    )
                drafts._use_approval(db, draft_id, revision, provider)

        adapter = {
            "linkedin": linkedin_ads,
            "google": google,
            "openai": openai_ads,
            "meta": meta_launch,
        }[provider]
        return adapter.enable_reviewed(variant, args, claim)


PaidPlatform = Literal["linkedin", "google", "openai"]


def prepare_paid_campaign(brief: drafts.AdBrief, platforms: dict[PaidPlatform, drafts.AdVariant]) -> dict:
    """Prepare one signed review of creation and paid delivery. This does not place an ad."""
    if len(platforms) != 1:
        raise drafts.DraftError("Review one paid placement at a time.")
    provider, variant = next(iter(platforms.items()))
    plan = variant.placement
    if (plan.action != "new_campaign" or not plan.budget or not plan.review_launch
            or provider == "linkedin" and variant.extra_creative.get("submit_for_review") is not True):
        raise drafts.DraftError("Review the campaign, budget and submission settings first.")
    return drafts.save_ad(brief, platforms, paid_launch=True)


def launch_paid_campaign(draft_id: str, revision: str, provider: PaidPlatform) -> dict:
    """Create paused, verify the approved settings and enable delivery once.
    
    Requires signed paid consent for this exact revision. Ordinary approvals cannot authorize spending.
    """
    adapter = {"linkedin":linkedin_ads, "google":google, "openai":openai_ads}[provider]
    with drafts.change_hosted_draft():
        with drafts._database() as db:
            db.execute("BEGIN IMMEDIATE")
            draft = drafts._read(db,draft_id)
            if draft["preview"].get("paid_launch") is not True:
                raise drafts.DraftError("A paused ad approval cannot launch a campaign.")
            variant = drafts.variant_at(draft,revision,provider,approved=True)
            end = (variant["placement"].get("schedule") or {}).get("end")
            if end and datetime.fromisoformat(end) <= datetime.now(UTC):
                raise drafts.DraftError("The approved campaign has ended.")
            # Reserve before even the first provider write. An interrupted request
            # must be reconciled, never replayed by another tab or worker.
            inserted = db.execute("""INSERT OR IGNORE INTO launch_receipts
                (source,provider,draft,revision,claimed) VALUES(?,?,?,?,1)""",
                (draft_id,provider,draft_id,revision))
            if inserted.rowcount != 1:
                raise drafts.DraftError("Launch already attempted. Check delivery before retrying.")
        kwargs = {"linkedin":{"submit_for_review":True},"google":{"validate_only":False},"openai":{}}[provider]
        result = adapter.create_paused_ad(draft_id,revision,**kwargs)
        campaign = result.get("campaign") or result.get("campaign_id")
        if not campaign or str(result.get("campaign_status") or result.get("status")).lower() != "paused":
            raise drafts.DraftError("The platform did not confirm paused creation.")
        args = details(draft_id,revision,variant,result,campaign)
        def claim():
            with drafts._database() as db:
                db.execute("BEGIN IMMEDIATE")
                if end and datetime.fromisoformat(end) <= datetime.now(UTC):
                    raise drafts.DraftError("The approved campaign has ended.")
                drafts._use_approval(db,draft_id,revision,provider)
        return adapter.enable_reviewed(variant,args,claim)
