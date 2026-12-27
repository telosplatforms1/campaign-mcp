"""Weekly refresh of saved local competitor ads. No advertiser grants or creative writes."""

import asyncio
import json
import os
import re
import sqlite3
import sys
import threading
import time
from contextlib import AsyncExitStack
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from playwright.async_api import Error as BrowserError

from . import ad_library_history, boards, competitor_ads, competitor_ratings, google_library, meta_advertisers
from . import competitor_signals as signals
from . import signal_sources as sources
from .drafts import DraftError, store_path


def record_competitor_signals(
    board_id: str,
    item_id: str,
    expected_revision: str,
    observations: list[signals.Evidence] | None = None,
    x_csv: str = "",
    x_scope: str = "",
    assessment: signals.Assessment | None = None,
) -> dict:
    """Attach new public evidence to one verified competitor ad without revising it.

    Read get_creative_board first. Provide source, scope (market and period), metrics
    and optionally observed_on (ISO date). Use exact library data only. Supported metrics
    include top_ads ctr_top (7 for Top 7%), cvr_top, highlights and budget, inspiration
    featured=true, linkedin impressions and countries, openai appearances and prompts.
    For X use one CSV data row from the official export and its x_scope country and dates.
    Use a consistent scope across weeks and record explicit active, inactive, paused
    or ended status when shown. Only a complete, verified active advertiser listing
    supports active_listing='absent' for a previously active ID in that scope.
    Partial results and failed lookups are gaps. Record first and last ad dates
    separately from report windows. Weigh creative.durations with versions and
    reuse_counts and creative.peer_comparisons. Report exact impressions or
    bands, sample appearances or sightings only where verified. Supply matching
    window_first/window_last for report periods, separate from first/last ad dates.
    Sample sightings can support hypotheses only.
    Include your assessment whenever analyzing the ad. To reassess existing observations,
    pass only the assessment with board_id, item_id and expected_revision.
    Do not supply private reports, credentials, revenue, estimates or account-level metrics.
    """
    with boards._database() as db:
        board = boards._current(db, board_id, expected_revision)
        item = next((i for i in board["items"] if i["id"] == item_id), None)
        if not board.get("competitor_of") or not item:
            raise DraftError("Select a saved competitor ad.")
        identity, provider, key = signals.identify(board, item)
        rows = list(observations or [])
        if x_csv:
            if provider != "x" or not key or not x_scope.strip():
                raise DraftError("Use a verified X post ID and report scope.")
            rows += sources.x_report(x_csv, key, x_scope)
        if (not rows and not assessment) or len(rows) > 12:
            raise DraftError("Provide an assessment or up to twelve readings.")
        for entry in rows:
            signals.record(db, board_id, identity, provider, entry)
        if assessment:
            signals.assess(db, board_id, board, [(item, assessment)])
        return signals.report(db, board_id, board)[item_id]


def _scheduled_hour(db, board_id):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='competitor_schedule'").fetchone():
        row = db.execute("""SELECT hour FROM competitor_schedule JOIN boards
                            ON site=json_extract(board,'$.competitor_of') WHERE id=?""", (board_id,)).fetchone()
        if row:
            return row[0]
    return None


def _window(day, hour):
    local = datetime.fromisoformat(str(day)).replace(hour=hour, tzinfo=ZoneInfo("America/Toronto"))
    return int(local.timestamp())


def _claim(board_id, force):
    """One lease at a time. No SQLite write lock during provider work."""
    now = int(time.time())
    day = str(signals.today())
    with boards._database() as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT board FROM boards WHERE id=?", (board_id,)).fetchone()
        if not current:
            raise DraftError("Campaign not found.")
        board = json.loads(current[0])
        if not board.get("competitor_of"):
            raise DraftError("Choose a competitor board.")
        hour = _scheduled_hour(db, board_id)
        if hour is not None:
            day = str(datetime.fromtimestamp(now, ZoneInfo("America/Toronto")).date())
        for item in board["items"]:
            identity, provider, key = signals.identify(board, item)
            if identity in force["done"] or item.get("status") == "skipped":
                continue
            db.execute(
                "INSERT OR IGNORE INTO competitor_checks(board,identity,due) VALUES (?,?,?)",
                (board_id, identity, day),
            )
            expires = now + 180
            if hour is not None:
                scheduled, lease = db.execute(
                    "SELECT due,lease FROM competitor_checks WHERE board=? AND identity=?",
                    (board_id, identity)).fetchone()
                start = _window(scheduled, hour)
                if expires == start:
                    expires += 1
                if not force["manual"] and now < start:
                    continue
                # Explicit refresh can bypass the scheduled hold, never a running claim.
                if force["manual"] and lease == start and lease > now:
                    db.execute("UPDATE competitor_checks SET lease=0 WHERE board=? AND identity=?",
                               (board_id, identity))
            if db.execute(
                """UPDATE competitor_checks SET lease=?
                    WHERE board=? AND identity=? AND lease<=? AND (due<=? OR ?)""",
                (expires, board_id, identity, now, day, force["manual"]),
            ).rowcount:
                return board, item, identity, provider, key, expires


def _finish(board_id, identity, provider, lease, entries, note):
    day = signals.today()
    with boards._database() as db:
        db.execute("BEGIN IMMEDIATE")
        hour = _scheduled_hour(db, board_id)
        local_day = datetime.now(ZoneInfo("America/Toronto")).date() if hour is not None else day
        next_day = local_day + timedelta(days=7)
        # Older embedded workers only understand the lease timestamp. Hold until the weekly slot.
        hold = _window(next_day, hour) if hour is not None else 0
        if not db.execute(
            """UPDATE competitor_checks SET lease=?, checked=?, due=?, note=?
                WHERE board=? AND identity=? AND lease=?""",
            (hold, str(day), str(next_day), note, board_id, identity, lease),
        ).rowcount:
            return
        db.execute(
            "INSERT OR REPLACE INTO competitor_runs VALUES (?,?,?,?,?)",
            (board_id, identity, signals.week(day), str(day), note),
        )
        for entry in entries:
            signals.record(db, board_id, identity, provider, entry)
    return True


def _update_weekly_assessments(board_id, checked):
    # Review the whole board after collection. A single new reading can change
    # the peer comparisons for ads that were already checked.
    with boards._database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT board FROM boards WHERE id=?", (board_id,)).fetchone()
        if not row:
            raise DraftError("Campaign not found.")
        board = json.loads(row[0])
        current = signals.report(db, board_id, board)
        day = signals.today()
        judgments = []
        for item in board["items"]:
            signal = current[item["id"]]
            assessment = signal.get("assessment", {})
            if (item.get("status") != "skipped" and signal["checked"]
                    and (item["id"] in checked or assessment.get("needs_review")
                         or signal["checked"] > assessment.get("date", ""))):
                judgments.append((item, competitor_ratings.weekly_assessment(signal, day)))
        if judgments:
            signals.assess(db, board_id, board, judgments)
        return len(judgments)


class Collector:
    """Share each sample and browser process only within this board's refresh."""

    def __init__(self, stack):
        self.stack = stack
        self.samples = {}
        self.browser = None
        self.blocked = set()
        self.client = stack.enter_context(httpx.Client(timeout=6, follow_redirects=False))

    async def _connected_meta(self, name, key):
        if "connected_meta" not in self.samples:
            try:
                rows = await ad_library_history.connected_meta_ads({"search_terms": name}, "ACTIVE")
            except Exception:
                self.samples["connected_meta"] = None
            else:
                expected = meta_advertisers.normalized(name)
                self.samples["connected_meta"] = {
                    str(row["id"]): row for row in rows if isinstance(row, dict) and "id" in row
                    and meta_advertisers.normalized(str(row.get("page_name", ""))) == expected
                }
        sample = self.samples["connected_meta"]
        if sample is None:
            return [], "No authorized Meta Ad Library research connection responded."
        if row := sample.get(key):
            return sources.connected_meta_observations(row), ""
        return [], "Outside the connected Meta active sample. Delivery unknown."

    async def read(self, board, item, provider, key):
        if provider in self.blocked:
            return [], "Provider unavailable this week."
        if not key:
            return [], "Add a verified individual ad link or library ID."
        if (provider == "bing" and key.isdigit()) or (
            provider == "apple" and re.fullmatch(r"[A-Za-z0-9_-]+", key)
        ):
            read = sources.bing_detail if provider == "bing" else sources.apple_detail
            return await asyncio.to_thread(read, self.client, key), ""
        if provider in ("meta", "reddit"):
            site = board.get("competitor_domain", "")
            if not re.fullmatch(r"(?i)[a-z0-9.-]+\.[a-z]{2,}", site):
                return [], "Save the verified competitor domain to enable repeat searches."
            if provider == "reddit" and os.getenv("CAMPAIGN_MCP_WEEKLY_REDDIT") != "1":
                return [], "RedditAPIs recurring paid searches are off. Ad Inspiration can be recorded separately."
            if provider not in self.samples:
                found = {}
                await competitor_ads._library(found, provider, board["brand"], site)
                self.samples[provider] = found
            found = self.samples[provider]
            if provider == "meta" and found.get("meta_missing_access"):
                # The separate Archive API token is optional when the profile
                # has a Meta connector that already exposes the public library.
                return await self._connected_meta(board["brand"], key)
            if error := found.get(provider + "_error"):
                return [], error
            match = "t3_" + key if provider == "reddit" else key
            for row in found.get(provider + "_ads", []):
                if row["id"] == match:
                    return sources.api_observations(provider, row), ""
            return [], "Outside the latest sample. Delivery unknown."
        if provider == "x":
            account, country = item.get("x_user_id"), item.get("market")
            if not (account and country and sources.x_token()):
                return [], "Import the X EU report or configure a repository token, advertiser ID and market."
            params = (account, country)
            if params not in self.samples:
                self.samples[params] = await asyncio.to_thread(sources.x_export, self.client, *params)
            contents, scope = self.samples[params]
            try:
                return sources.x_report(contents, key, scope), ""
            except ValueError:
                return [], "No unique post match in this X report. Check the export manually."
        if provider == "tiktok" and key.isdigit() and os.getenv("CAMPAIGN_MCP_TIKTOK_LIBRARY_TOKEN"):
            return await asyncio.to_thread(sources.tiktok_detail, self.client, key), ""
        if provider == "linkedin" and os.getenv("CAMPAIGN_MCP_LINKEDIN_LIBRARY_BROWSER") != "1":
            return [], "Review LinkedIn ad details manually unless automated access is authorized."
        if not sources.detail_url(provider, key, item):
            return [], "Save an individual library URL or record a verified observation."
        if not self.browser:
            driver = await self.stack.enter_async_context(google_library.async_playwright())
            self.browser = await google_library._launch(driver)
            self.stack.push_async_callback(self.browser.close)
        return await sources.read_detail(self.browser, provider, key, item), ""


async def refresh_competitor_signals(board_id: str, force: bool = False) -> dict:
    """Check saved competitor ads due for their weekly update. Use force only for an explicit refresh.

    Returns verified readings, gaps, updated assessments and creative_changes for saved ads. For new versions
    run find_competitor_ads during competition analysis and save verified new items. Use record_competitor_signals for a permitted
    manual check or X export. Never retry a verification challenge. Missing observations
    must remain unknown. RedditAPIs runs only when recurring sample access is enabled.
    """
    result = []
    checked = set()
    state = {"manual": force, "done": set()}
    async with AsyncExitStack() as stack:
        collector = Collector(stack)
        while job := _claim(board_id, state):
            board, item, identity, provider, key, lease = job
            state["done"].add(identity)
            try:
                async with asyncio.timeout(30):
                    rows, note = await collector.read(board, item, provider, key)
            except (
                httpx.HTTPError,
                TimeoutError,
                BrowserError,
                google_library.Unavailable,
                KeyError,
                IndexError,
                TypeError,
                ValueError,
                RuntimeError,
                OSError,
            ):
                # Provider errors can contain credentials and arbitrary untrusted text.
                collector.blocked.add(provider)
                rows, note = [], "Could not verify the provider response. Check the library manually."
            if not rows and not note:
                note = "No verifiable metrics on this page."
            if _finish(board_id, identity, provider, lease, rows, note):
                checked.add(item["id"])
            result.append({"item_id": item["id"], "provider": provider, "observations": len(rows), "gap": note})
    assessed = _update_weekly_assessments(board_id, checked)
    current = boards.get_creative_board(board_id)
    return {"board_id": board_id, "checks": result, "assessments_updated": assessed,
            "creative_changes": current.get("creative_changes", {})}


async def due(*, force: bool = False):
    if not store_path().exists():
        return []
    with boards._database() as db:
        ids = [
            key for key, data in db.execute("SELECT id,board FROM boards") if json.loads(data).get("competitor_of")
        ]
    results = []
    for key in ids:
        try:
            results.append(await refresh_competitor_signals(key, force=force))
        except (DraftError, ValueError, KeyError):
            results.append({"board_id": key, "gap": "Check the saved ad IDs on this board."})
    return results


def worker():
    while True:
        from .worker_lifecycle import job
        with job():
            try:
                asyncio.run(due())
            except (OSError, sqlite3.Error, ValueError, RuntimeError, BrowserError):
                print("Could not run competitor tracking. Will check again in one hour.", file=sys.stderr)
        # Wake on the hour even when the process started mid-hour.
        time.sleep(3600 - time.time() % 3600)


_worker_thread: threading.Thread | None = None


def running():
    return _worker_thread is not None and _worker_thread.is_alive()


def start():
    global _worker_thread
    if not running() and os.getenv("CAMPAIGN_MCP_COMPETITOR_TRACKING") == "1":
        _worker_thread = threading.Thread(target=worker, name="competitor-tracking", daemon=True)
        _worker_thread.start()


def record_auction_insights(
    board_id: str, expected_revision: str, domain: str, scope: str, metrics: dict[str, str]
) -> dict:
    """Save one verified Google Auction Insights row for the competitor domain.

    Use only an authorized account's report or export. Scope includes campaign and dates.
    Pass percentage strings under impression_share, outranking_share, overlap_rate,
    position_above_rate, top_of_page_rate or absolute_top_of_page_rate. Never attach these
    domain-level comparisons to a specific creative or infer its clicks or revenue.
    """
    allowed = {
        "impression_share",
        "outranking_share",
        "overlap_rate",
        "position_above_rate",
        "top_of_page_rate",
        "absolute_top_of_page_rate",
    }
    if not metrics or not scope.strip() or len(scope) > 120 or not set(metrics) <= allowed:
        raise DraftError("Provide the report scope and supported Auction Insights fields.")
    for value in metrics.values():
        match = re.fullmatch(r"[<>]?\s*(\d+(?:\.\d+)?)%", value)
        if not match or float(match[1]) > 100:
            raise DraftError("Keep the original reported percentage, including any inequality.")
    with boards._database() as db:
        board = boards._current(db, board_id, expected_revision)
        if not board.get("competitor_of") or not domain or domain != board.get("competitor_domain"):
            raise DraftError("The report domain must match the saved competitor domain.")
        day = signals.today()
        fields = [(k.replace("_", " ").capitalize(), v) for k, v in metrics.items()]
        db.execute(
            "INSERT OR REPLACE INTO competitor_auctions VALUES (?,?,?,?,?,?)",
            (board_id, domain, scope, signals.week(day), str(day), json.dumps(fields)),
        )
        return {"auction_context": signals.auction_history(db, board_id, board)}
