"""Reconcile local creative boards with read-only campaign reports."""
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo
import json
import logging

import anyio

from . import board_performance as performance, boards, campaign_pages, drafts, storage, telos_sign_in

logger = logging.getLogger(__name__)
TERMINAL = {"ENDED", "COMPLETED", "FINISHED", "EXPIRED", "REMOVED", "DELETED"}


@dataclass(frozen=True)
class Link:
    platform: str
    account: str
    campaign: str
    hosted: bool
    connection: str = ""


def _link(db, tables, board_id, revision, item):
    key = json.dumps([board_id, item["id"], revision])
    if "board_transfers" in tables:
        receipt = db.execute("SELECT value FROM board_transfers WHERE id=?", (key,)).fetchone()
        if receipt:
            state = json.loads(receipt[0])
            if state.get("sending") or not (state.get("finished") or state.get("launch_review")):
                return
            inputs = state["inputs"]
            channel = item["placement"].split("_")[0]
            platform = campaign_pages.CHANNELS.get(channel, channel)
            account = str(inputs["account"])
            campaign = str(state.get("campaign_id") or "")
            if platform == "google":
                campaign = campaign.removeprefix(f"customers/{account}/campaigns/")
            if platform == "linkedin":
                campaign = campaign.removeprefix("urn:li:sponsoredCampaign:")
            if campaign and account:
                return Link(platform, account, campaign, state["hosted"], inputs.get("ad_connection_id") or "")
    if item["placement"] != "instagram_carousel" or "instagram_steps" not in tables:
        return
    receipt = db.execute("""
        SELECT s.state, json_extract(d.preview,'$.platforms.meta.account_id')
        FROM instagram_steps s JOIN drafts d ON d.id=json_extract(s.state,'$.key[0]')
          AND d.revision=json_extract(s.state,'$.key[1]')
        WHERE s.board=? AND s.item=? AND json_extract(s.state,'$.key[2]')=?
          AND json_extract(d.preview,'$.platforms.meta.extra_creative.board_id')=s.board
          AND json_extract(d.preview,'$.platforms.meta.format')='instagram_carousel'
    """, (board_id, item["id"], revision)).fetchone()
    if receipt and receipt[1]:
        state = json.loads(receipt[0])
        campaign = (state.get("publish_verified") or {}).get("campaign_id") or state.get("campaign_id")
        if campaign and not state.get("sending"):
            return Link("meta", str(receipt[1]), str(campaign), state.get("mode") == "telos")


def _links(db, board_id, revision, board):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    links = {}
    if board.get("competitor_of"):
        return links
    for item in board["items"]:
        if item["status"] in ("skipped", "ran"):
            continue
        if item["status"] != "approved":
            return {}
        link = _link(db, tables, board_id, revision, item)
        if not link:
            return {}
        links[item["id"]] = link
    return links


def pending():
    if not drafts.store_path().is_file():
        return {}
    with boards._database() as db:
        result = {}
        for board_id, revision, raw in db.execute("SELECT id, revision, board FROM boards"):
            if links := _links(db, board_id, revision, json.loads(raw)):
                result[board_id, revision] = links
        return result


def outcome(link, campaign, start, end):
    if str(campaign.get("id")) != link.campaign:
        return
    status = str(campaign.get("status")).upper()
    if status not in TERMINAL:
        return
    if any(campaign.get(field) is None for field in ("currency", "spend", "impressions")):
        return
    clicks = campaign.get("clicks")
    parts = [campaign.get("name") or link.campaign, status.title(), f"{start} – {end}",
             f"{campaign['currency']} {campaign['spend']:,.2f} spent",
             f"{campaign['impressions']:,} impressions"]
    if clicks is not None:
        parts.append(f"{clicks:,} {'link clicks' if link.platform == 'meta' else 'clicks'}")
    if campaign.get("ctr_pct") is not None:
        parts.append(f"{campaign['ctr_pct']:.2f}% CTR")
    if campaign.get("roas") is not None:
        parts.append(f"{campaign['roas']:.2f}× ROAS")
    return dict(platform=link.platform, account=link.account, campaign=campaign,
                start=start, end=end, summary=" · ".join(parts))


def commit(key, links, results):
    """Stage each completed placement until the whole board can change revision together."""
    board_id, revision = key
    with boards._database() as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT board FROM boards WHERE id=? AND revision=?", key).fetchone()
        if not current or not links:
            return
        board = json.loads(current[0])
        if _links(db, board_id, revision, board) != links:
            return
        db.execute("""CREATE TABLE IF NOT EXISTS board_end_reports(
            board TEXT, revision TEXT, item TEXT, report TEXT, PRIMARY KEY(board,revision,item))""")
        for item, link in links.items():
            if link in results:
                db.execute("INSERT OR REPLACE INTO board_end_reports VALUES(?,?,?,?)",
                           (*key, item, json.dumps(results[link])))
        reports = {item: json.loads(raw) for item, raw in db.execute(
            "SELECT item,report FROM board_end_reports WHERE board=? AND revision=?", key)}
        if not links.keys() <= reports.keys():
            return
        for item in board["items"]:
            if item["id"] in links:
                report = reports[item["id"]]
                for field in ("spend", "targeting"):
                    if field in item:
                        report[field] = item.pop(field)
                item.update(status="ran", result=report["summary"], performance_report=report)
        boards._write(db, board_id, board)
        db.execute("DELETE FROM board_end_reports WHERE board=?", (board_id,))


async def x_report(call, account, row, start, end, targets):
    """Read just the ended campaigns, without depending on unrelated account totals."""
    provider = performance.provider
    ids = {t.campaign for t in targets if t.account == row["id"]}
    inventory = await provider.pages(call, "list_campaigns",
                                     dict(account_id=row["id"], with_deleted=True), "data")
    ended = {}
    for campaign in inventory:
        if campaign["id"] not in ids:
            continue
        status = campaign.get("effective_status") or campaign.get("entity_status")
        if str(status).upper() in TERMINAL:
            ended[campaign["id"]] = campaign, status
    if not ended:
        return
    instruments = await provider.pages(call, "list_funding_instruments",
                                        dict(account_id=row["id"], with_deleted=True), "data")
    currencies = {i["id"]: i["currency"] for i in instruments}
    zone = ZoneInfo(account["timezone"])
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    totals = defaultdict(list)
    while first <= last:
        stop = min(first + timedelta(days=7), last + timedelta(days=1))
        for placement in ("ALL_ON_TWITTER", "PUBLISHER_NETWORK"):
            query = dict(account_id=row["id"], granularity="DAY", placement=placement,
                         metric_groups="ENGAGEMENT,BILLING",
                         start_time=datetime.combine(first, time.min, zone).astimezone(UTC).isoformat(),
                         end_time=datetime.combine(stop, time.min, zone).astimezone(UTC).isoformat())
            async for key, days in provider.x_entity_days(call, query, "CAMPAIGN", sorted(ended), (stop-first).days):
                totals[key].extend(days)
        first = stop
    rows = []
    for key, days in totals.items():
        campaign, status = ended[key]
        micros, views, clicks = performance.summary._sum(days)
        metrics = performance._metrics(currencies[campaign["funding_instrument_id"]], micros / 1_000_000, views, clicks)
        rows.append(dict(id=key, name=campaign.get("name"), status=status, **metrics))
    row["campaigns"] = rows


async def collect(session, links, start, end):
    groups = defaultdict(set)
    for link in links:
        groups[link.platform, link.connection].add(link)
    results = {}
    for (platform, connection), targets in groups.items():
        source = dict(accounts=[], status="")
        await performance._platform(platform, session, start, end, source, connection_id=connection,
                                    archive_targets=targets)
        for account in source["accounts"]:
            if account.get("campaign_warning"):
                continue
            for link in targets:
                if link.account != account["id"]:
                    continue
                rows = [row for row in account.get("campaigns", []) if str(row["id"]) == link.campaign]
                if len(rows) == 1 and (report := outcome(link, rows[0], start, end)):
                    results[link] = report
    return results


async def sync():
    if storage.sandbox_file() or telos_sign_in.isolated():
        return
    boards_to_check = await anyio.to_thread.run_sync(pending)
    targets = {link for links in boards_to_check.values() for link in links.values()}
    if not targets:
        return
    today = date.today()
    start, end = str(today - timedelta(days=29)), str(today)
    results = await collect(None, {t for t in targets if not t.hosted}, start, end)
    hosted = {t for t in targets if t.hosted}
    if hosted and (grant := telos_sign_in.grant()):
        try:
            async with telos_sign_in.mcp_session(telos_sign_in.mcp_url(), grant.access_token) as session:
                results.update(await collect(session, hosted, start, end))
        except Exception:
            logger.warning("Could not check hosted campaign endings. Will retry.")
    for key, links in boards_to_check.items():
        if any(link in results for link in links.values()):
            await anyio.to_thread.run_sync(commit, key, links, results)


async def watch():
    while True:
        try:
            await sync()
        except Exception:
            logger.exception("Campaign archive check failed. Will retry.")
        await anyio.sleep(3600)


@asynccontextmanager
async def lifespan(app):
    async with anyio.create_task_group() as group:
        group.start_soon(watch)
        try:
            yield
        finally:
            group.cancel_scope.cancel()
