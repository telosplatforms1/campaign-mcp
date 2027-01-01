"""Read delivery for a saved placement. Provider identifiers come only from DF."""
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
import json

from pydantic import BaseModel, ConfigDict
from typing import Literal
from starlette.concurrency import run_in_threadpool

from . import board_delivery, board_performance, boards, campaign_pages, linkedin_ads, manual_launch, telos_sign_in
from .drafts import DraftError


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str
    expected_revision: str
    days: Literal[1, 7, 30] = 7


def launched(data):
    """Return only public campaign references, never transfer tokens or credentials."""
    result = {}
    with boards._database() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='board_transfers'").fetchone():
            return result
        for item in data["board"]["items"]:
            if item["status"] != "approved":
                continue
            key = json.dumps([data["board_id"], item["id"], data["revision"]])
            row = db.execute("SELECT value FROM board_transfers WHERE id=?", (key,)).fetchone()
            if not row:
                continue
            record = json.loads(row[0])
            if record.get("active") and record.get("finished") and record.get("campaign_id"):
                channel = item["placement"].split("_")[0]
                platform = campaign_pages.CHANNELS.get(channel, channel)
                manager = manual_launch.MANAGERS.get(platform)
                result[item["id"]] = dict(campaign=str(record["campaign_id"]).split(":")[-1].split("/")[-1],
                                          manager=manager, platform=platform)
    return result


def context(board_id, query):
    item = board_delivery.snapshot(board_id, query)
    raw = board_delivery.store(json.dumps([board_id, query.item_id, query.expected_revision]), None)
    state = json.loads(raw or "{}")
    if not (state.get("active") and state.get("finished") and state.get("campaign_id")):
        raise DraftError("No confirmed launch for this placement.")
    return item, state


async def linkedin(session, state, start, end):
    account = state["inputs"]["account"]
    campaign = state["campaign_id"]
    ad_id = state["ad"]
    if not ad_id:
        raise DraftError("Missing LinkedIn creative.")
    args = dict(account_id=account, campaign_id=campaign.split(":")[-1])
    inventory = await board_performance._read(session, "linkedin_ads_list_inventory",
                                               linkedin_ads.list_inventory, level="ad", **args)
    ad, = [a for a in inventory["data"] if a["id"] == ad_id and a["campaign"] == campaign]
    review = (ad.get("review") or {}).get("status")
    holds = ad.get("servingHoldReasons") or []
    status = "Not delivering"
    if ad.get("intendedStatus") == "PAUSED" or "CAMPAIGN_STOPPED" in holds:
        status = "Paused"
    elif ad.get("isServing") is True:
        status = "Live"
    elif review in ("PENDING", "UNDER_REVIEW", "IN_REVIEW"):
        status = "In LinkedIn review"
    elif review == "REJECTED":
        status = "Rejected"
    elif ad.get("isServing") is None:
        status = "Status unavailable"
    result = dict(status=status, metrics=None)
    try:
        report = await board_performance._read(session, "linkedin_ads_get_performance",
            linkedin_ads.get_performance, start_date=start, end_date=end, pivot="CREATIVE",
            fields=["costInLocalCurrency", "impressions", "clicks"], **args)
        matches = [r for r in report["data"] if r["pivotValues"] == [ad_id]]
        if matches:
            row, = matches
            result["metrics"] = board_performance._metrics(report["currency"], row["costInLocalCurrency"],
                                                           row["impressions"], row["clicks"])
    except Exception:
        result["unavailable"] = True
    return result


async def handle(request):
    query = Query.model_validate_json(await request.body())
    item, state = await run_in_threadpool(context, request.path_params["board_id"], query)
    grant = telos_sign_in.grant()
    if telos_sign_in.isolated() or bool(grant) != state["hosted"]:
        raise DraftError("Reconnect the account used for this launch.")
    today = datetime.now(UTC).date()
    start, end = (today - timedelta(days=query.days - 1)).isoformat(), today.isoformat()
    channel = item["placement"].split("_")[0]
    platform = campaign_pages.CHANNELS.get(channel, channel)
    try:
        async with (telos_sign_in.mcp_session(telos_sign_in.mcp_url(), grant.access_token)
                    if grant else nullcontext()) as session:
            if platform == "linkedin":
                return await linkedin(session, state, start, end)
            report = {"accounts": [], "status": ""}
            inputs = state["inputs"]
            await board_performance._platform(platform, session, start, end, report,
                                              connection_id=inputs.get("ad_connection_id"))
            account, = [a for a in report["accounts"] if str(a["id"]) == inputs["account"]]
            campaign_id = str(state["campaign_id"]).split("/")[-1]
            rows = [r for r in account.get("campaigns", []) if str(r["id"]) == campaign_id]
            if not rows:
                return dict(status="Launched", metrics=None, unavailable=bool(account.get("campaign_warning")))
            row, = rows
            return dict(status=str(row.get("status") or "Launched").replace("_", " ").capitalize(),
                        metrics={key: row.get(key) for key in ("currency","spend","clicks","impressions","ctr_pct","cpc","ecpm")})
    except Exception as exc:
        raise DraftError("Delivery data unavailable. Refresh or check the connected account.") from exc
