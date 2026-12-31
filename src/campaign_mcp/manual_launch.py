"""One-off, private board reviews. No scheduling or standing delivery permission."""

import os

from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from . import boards, campaign_pages, campaign_research, drafts

# The provider owns final budget confirmation and submission. Never take a
# management URL from creative copy or an agent-supplied destination.
MANAGERS = {
    "openai": ("ChatGPT Ads", "https://ads.openai.com/"),
    "x": ("X Ads Manager", "https://ads.x.com/"),
    "meta": ("Meta Ads Manager", "https://adsmanager.facebook.com/"),
    "linkedin": ("LinkedIn Campaign Manager", "https://www.linkedin.com/campaignmanager/"),
    "google": ("Google Ads", "https://ads.google.com/"),
    "tiktok": ("TikTok Ads Manager", "https://ads.tiktok.com/"),
    "reddit": ("Reddit Ads", "https://ads.reddit.com/"),
}


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str
    item_id: str


def review(board_id, command):
    if os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") == "1":
        raise drafts.DraftError("Manual launches are unavailable in reporting-only mode.")
    with boards._database() as db:
        board = boards._current(db, board_id, command.expected_revision)
        if issue := campaign_research.board_issue(db, board_id):
            raise drafts.DraftError(issue)
        item = boards._item(board, command.item_id)
        if board.get("competitor_of") or item["status"] != "approved" or item.get("result"):
            raise drafts.DraftError("Approve the current creative before reviewing delivery.")
        page = campaign_pages.describe(board_id, board)
        if not page or page["mode"] != "reuse":
            raise drafts.DraftError("Save the published destination on this campaign first.")
        channel = item["placement"].split("_")[0]
        provider = campaign_pages.CHANNELS.get(channel, channel)
        if provider not in MANAGERS:
            raise drafts.DraftError("Manual launch is unavailable for this placement.")
        manager, url = MANAGERS[provider]
        destination = page["links"][item["id"]]
        fields = boards._placements()[item["placement"]]["text"]
        copy = {**board["text"], **item["text"]}
        approved = {fields[k].get("label", k): v for k, v in copy.items() if k in fields and v}
        if not approved and not item["media_ids"]:
            raise drafts.DraftError("This placement has no approved copy or media.")
    try:
        check = campaign_pages.check_board_attribution(board_id, command.expected_revision, item["id"], "")
    except drafts.DraftError:
        raise
    except ValueError as error:
        raise drafts.DraftError(str(error)) from error
    # check_board_attribution checks the revision again after its external reads.
    return dict(provider=provider, manager=manager, manager_url=url, destination=destination,
                spend=item.get("spend"), copy=approved, media=item["media_ids"], tracking=check["status"],
                issues=check["issues"], delivery_authorized=False)


async def handle(request):
    command = Review.model_validate_json(await request.body())
    return await run_in_threadpool(review, request.path_params["board_id"], command)
