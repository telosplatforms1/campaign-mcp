"""Local Distribution Factory workspace. Uses the same reports and evidence as the CLI."""
import asyncio
import json
import logging
import os
import anyio
import sqlite3
import time
from uuid import uuid4

from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from .storage import managed_file
from . import x_competitor_ads, competitor_preview, website_audit, competitor_intelligence, strong_ads, automation, article_analysis, comparison, sweep_checks, autopilot, telos_sign_in, telos_visibility, history_sources
from . import ad_results, backlinks, board_inbox, boards, collectors, distribution, drafts, editorial, local_research, monitoring, visibility

PAGES = ("wallet", "aeo-geo", "backlinks", "content", "competitors", "articles", "signals", "monitoring",
         "ad-drafts", "performance", "websites")
LIMIT = 50


def _report(view, query):
    if view == "websites":
        return {"sites": board_inbox.site_profiles()}
    if view == "ad-drafts":
        if draft_id := query.get("draft"):
            return drafts._draft_rows(1, draft_id)
        return dict(drafts.list_ad_drafts(limit=50), proposals=[
            c for c in autopilot.campaign_rows() if c["status"] in ("review", "approved", "ready")])
    if view == "signals":
        data = local_research.get_opportunities(None, None, 100)
        for entry in data.get("monitoring", []):
            reports = monitoring.monitoring_report(entry["site"])["reports"]
            for section in reports[0]["sections"] if reports else []:
                if section["key"] in ("research", "sentiment"):
                    for item in section["links"]:
                        data["opportunities"].append(dict(title=item["title"], summary=item["detail"],
                            topic=entry["site"], detected_at=entry["created_at"], sources=[item]))
        return {key: data[key] for key in ("topics", "opportunities", "has_more", "monitoring") if key in data}

    site = query.get("site", "")
    profile = next((s for s in board_inbox.site_profiles() if s["site"] == site), None)
    if not profile or not profile["brand"]:
        raise ValueError("Save this website’s brand and topics first.")
    url = "https://" + site
    offset = int(query.get("offset", 0))
    if not 0 <= offset <= 10_000_000:
        raise ValueError("Choose a valid page.")
    if view == "autopilot":
        if managed_file():
            return {"site": site, "unavailable": True}
        return autopilot.autopilot_status(site)
    if view == "monitoring":
        return monitoring.monitoring_report(site, limit=8)
    if view == "comparison-reviews":
        pages = comparison.snapshot(site).get("pages", [])
        reviews = article_analysis.saved_reviews(site, pages)
        pending = []
        if article_analysis.automatic_client(site):
            with local_research._db() as db:
                row = db.execute("SELECT lease,failed FROM comparison_automation WHERE site=?", (site,)).fetchone()
                if row and row[0] > local_research._now().timestamp():
                    failed = json.loads(row[1])
                    pending = [p["url"] for p in pages if p["url"] not in reviews
                               and failed.get(p["url"]) != article_analysis._key(p)]
        return dict(reviews=reviews, pending=pending)
    if view == "performance":
        results = ad_results.compare_ad_results(profile["brand"], limit=100)
        reports = monitoring.monitoring_report(site)["reports"]
        account_report = next((r.get("metrics", {}) for r in reports[0]["sections"]
                               if r["key"] == "advertising"), {}) if reports else {}
        results["totals"] = account_report.get("totals", {})
        results["reporting_coverage"] = account_report.get("coverage", {})
        results["reporting_date"] = account_report.get("end_date")
        results["campaigns"] = [dict(id=c["id"], headline=c["headlines"][0], metrics=c["metrics"], status=c["status"])
                                for state, c in autopilot._campaigns() if state["site"] == site and c.get("metrics")]
        results["past"] = [b for b in boards.list_campaigns() if not b["competitor_of"]
                           and b["items"] and b["ran"] == b["items"]]
        return results
    if view == "backlinks":
        plan = backlinks.backlink_search_plan(url, profile["brand"], profile["competitors"], profile["topics"])
        return dict(backlinks.backlink_report(url, limit=LIMIT, offset=offset), queries=plan["queries"])
    if view == "articles":
        return dict(editorial.editorial_report(site, limit=LIMIT, offset=offset),
                    reviews=article_analysis.saved_reviews(site, comparison.snapshot(site).get("pages", [])),
                    queue=editorial.editorial_plan(site, limit=100))
    origin = query.get("origin", "observed")
    schedule = monitoring.monitoring_report(site) if origin == "observed" else None
    selected = schedule["engines"] if schedule and view != "aeo-geo" else None
    report = visibility.answer_visibility_report(site, origin=origin, engines=selected)
    if view == "competitors":
        scan = comparison.snapshot(site)
        reviews = article_analysis.saved_reviews(site, scan.get("pages", []))
        fit = site == "telosplatforms.com" or any("fit_score" in r for r in reviews.values())
        return {"automatic": bool(article_analysis.automatic_client(site)),
                "reviews": reviews, "fit_ranking": fit,
                "scan": scan, "can_search": not managed_file(),
                "can_read": schedule["public_reads"] if schedule else False,
                "scheduled": bool(schedule and schedule["enabled"] and "articles" in schedule["categories"]),
                "ranked": comparison.rank(profile["brand"], report, scan, reviews if fit else None),
                "gaps": report["competitor_gaps"], "answers": report["current"]["neutral_answers"],
                "insights": competitor_intelligence.saved(site, profile),
                "local_gaps": visibility.answer_visibility_report(site, origin="local")["competitor_gaps"]
                              if origin == "observed" else [],
                "hooks": strong_ads.analyze_strong_competitor_ads(competitor_of=site, limit=100)["ads"],
                "boards": [b for b in boards.list_campaigns() if b["competitor_of"].lower() == site]}
    if view == "content":
        return {"briefs": report["content_briefs"], "pages": report["pages"]}
    if view == "aeo-geo":
        evidence = visibility.answer_visibility_evidence(site, origin=report["origin"], offset=offset,
                                                         limit=LIMIT, series=query.get("series") or None, engines=selected)
        try:
            status = collectors.visibility_collection_status(site)["engines"]
        except ValueError:
            status = [dict(engine="Configuration", next="review", stopped="Check the host collector file.")]
        return dict(report, schedule={k: v for k, v in schedule.items() if k != "reports"} if schedule else None,
                    evidence=evidence["answers"], next_offset=evidence["next_offset"],
                    collectors=[e for e in status if e.get("origin", "observed") == report["origin"]])
    raise ValueError("Unknown report.")


def _add_competitor(site, data):
    name, domain = data["name"], data["domain"]
    board = boards.Board(brand=name, name=name, competitor_of=site, competitor_domain=domain)
    with boards._database() as db:
        db.execute("BEGIN IMMEDIATE")
        for raw, in db.execute("SELECT board FROM boards WHERE lower(json_extract(board, '$.competitor_of'))=?", (site,)):
            other = json.loads(raw)
            if (name.casefold() in (other["brand"].casefold(), other["name"].casefold())
                    or other.get("competitor_domain", "").lower().removeprefix("www.") == domain):
                raise ValueError("That competitor already has an ad board for this website.")
        saved = boards._write(db, uuid4().hex, board.model_dump(mode="json"))

    # Commit the empty board before contacting public libraries.
    result = {"board_id": saved["board_id"]}
    try:
        automation._discover_ads(site, name, domain, saved)
    except Exception as exc:
        logging.warning("Public competitor ad lookup failed (%s)", type(exc).__name__)
        result["failed"] = True
    if data["x_configured"]:
        result["x_status"] = x_competitor_ads.discover(saved["board_id"], data["x_handle"])
    else:
        result["x_status"] = "X skipped. Set up X Ads Repository in Connectors."
    result["found"] = len(boards.get_creative_board(saved["board_id"])["board"]["items"])
    return result


def _save(action, data):
    site = data["site"]
    if not isinstance(site, str):
        raise ValueError("Supply the website domain.")
    if action == "websites":
        record = automation.distribution_setup(site, brand=data["brand"], topics=data["topics"],
                                                  competitors=data["competitors"], approach=data.get("approach") or None)
        result = {"site": record["site"]}
        if data.get("audit") is True:
            try:
                report = website_audit.audit_website(site)
                result["audit"] = {key: report[key] for key in ("coverage", "discovered", "read", "gaps")}
            except (ValueError, OSError, sqlite3.Error):
                result["audit"] = dict(coverage="incomplete", discovered=0, read=0,
                                       gaps=["Could not save website evidence."])
        return result
    if not any(s["site"] == site and s["brand"] for s in board_inbox.site_profiles()):
        raise ValueError("Select a configured website first.")
    if action == "preview-competitor":
        return competitor_preview.preview(site, data["domain"])
    if action == "add-competitor":
        return _add_competitor(site, data)
    if action == "comparison-reviews":
        status = article_analysis.resume_reviews(site)
        pages = comparison.snapshot(site).get("pages", [])
        return dict(status, reviews=article_analysis.saved_reviews(site, pages))
    if action == "article-analysis":
        return article_analysis.analyze_comparison_article(site, data["url"], data["client"], data.get("proof_urls"))
    if action == "comparison-scan":
        source = data.get("source", "public")
        if source not in ("public", "codex", "claude") or (managed_file() and source != "public"):
            raise ValueError("Select an available search source.")
        with local_research._db() as db:
            profile, _ = visibility._profile(db, site)
        config = dict(source=source, engines=monitoring.monitoring_report(site)["engines"])
        checks = sweep_checks.Checks(site, profile, config, local_research._now().timestamp(), {"articles"})
        if not checks.can_read:
            raise ValueError("Public page checks are disabled on this host.")
        return checks.comparison_scan()
    if action == "autopilot":
        return autopilot.board_action(**data)
    if action == "private-review":
        return collectors.private_review(site, data["engine"])
    if action == "resume-engine":
        return collectors.resume_visibility_engine(site, data["engine"])
    if action == "report-once":
        return monitoring.run_public_report_once(site)
    if action == "research-once":
        return telos_visibility.purchase_once(site, data["question"], data["engines"],
                                              data["request_id"], data["visibility_max_cost_micros"])
    if action == "monitoring":
        return monitoring.configure_monitoring(site, enabled=data["enabled"], source=data.get("source"),
                                               categories=data.get("categories"), platforms=data.get("platforms"),
                                               connected_reports=data.get("connected_reports"),
                                               engines=data.get("engines"),
                                               aeo_only=data.get("aeo_only", False),
                                               aeo_budget_micros=data.get("aeo_budget_micros"),
                                               aeo_frequency=data.get("aeo_frequency"),
                                               visibility_max_cost_micros=data.get("visibility_max_cost_micros"),
                                               run_now=data.get("run_now", False))
    item = data["item"]
    if action == "buyer-intent":
        return visibility.save_aeo_buyer_signals(site, [item])
    if action == "answer":
        return visibility.record_answer_samples(site, [item])
    if action == "audit":
        return visibility.audit_answer_pages(site, [item])
    if action == "link":
        return backlinks.record_backlink_observations("https://" + site, [backlinks.Observation.model_validate(item)])
    if action == "article":
        return editorial.record_editorial_research(site, [item])
    raise ValueError("Unknown action.")


async def _wallet():
    saved = telos_sign_in.wallet_grant()
    state = dict(connected=bool(saved), can_collect=bool(telos_visibility.local_grant()),
                 billing_url=telos_sign_in.platform_page("billing"),
                 max_cost_micros=telos_visibility.UNIT_MICROS,
                 reporting_only=os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") == "1")
    if not saved:
        return state
    try:
        with anyio.fail_after(15):
            result = await telos_sign_in.call_tool(saved, "get_campaign_wallet", {})
        info = history_sources.payload(result)
        if result.isError or not isinstance(info, dict):
            raise ValueError
        state["multi"] = "visibility_engines" in info
        state["search_authorized"] = telos_sign_in.SEARCH_SCOPE in saved.scopes
        state["visibility_engines"] = info.get("visibility_engines", [])
        state["deposit_url"] = telos_sign_in.deposit_page(info.get("wallet_ref"))
        state.update({key: info[key] for key in ("balance_micros", "status", "auto_reload", "low_balance", "chatgpt_cost_micros")})
        state["entries"] = [{key: row.get(key) for key in ("amount_usd", "entry_type", "feature", "created_at", "usage_event_id")}
                            for row in info["entries"][:10]]
    except (AttributeError, TypeError, KeyError, ValueError, TimeoutError):
        state["unavailable"] = True
    return state


async def _live_performance(profile, site, scope_key, start, end, *, on_overview=None):
    from . import board_performance, board_performance_cache, board_returns

    started_at = time.time()
    report = await board_performance.live(profile.get("approach"), start, end, on_overview=on_overview)
    try:
        await run_in_threadpool(board_performance.attach_returns, report, profile.get("brand"))
    except (sqlite3.Error, OSError, ValueError):
        report["returns_unavailable"] = True
    await board_returns.apply_stripe(report, site)
    try:
        await run_in_threadpool(board_performance_cache.save, scope_key, start, end, started_at, report)
    except (sqlite3.Error, OSError):
        logging.getLogger(__name__).warning("Could not save the Ad Performance report.")
    return report


class _OverviewProgress:
    def __init__(self):
        self.version = 0
        self.report = None
        self.finished = False
        self.changed = asyncio.Event()

    def publish(self, report):
        self.version += 1
        self.report = report
        self.changed.set()
        self.changed = asyncio.Event()

    def finish(self):
        self.finished = True
        self.changed.set()

    async def after(self, version):
        while self.version <= version and not self.finished:
            await self.changed.wait()
        report = self.report if self.version > version else None
        return {"report": report, "version": self.version, "finished": self.finished}


async def _performance(request):
    from . import board_performance, board_performance_cache

    query = request.query_params
    site = query.get("site", "")
    sites = await run_in_threadpool(board_inbox.site_profiles)
    profile = next((s for s in sites if s["site"] == site), {})
    if site and not profile:
        raise ValueError("Choose a saved website.")
    start, end = board_performance.report_range(query.get("start"), query.get("end"))
    try:
        scope_key = await run_in_threadpool(board_performance_cache.scope, site, profile)
    except OSError:
        scope_key = None
    if query.get("cached") == "1":
        try:
            report = await run_in_threadpool(board_performance_cache.read, scope_key, start, end)
        except (sqlite3.Error, OSError, ValueError):
            report = None
        return JSONResponse({"report": report})
    overview_only = query.get("overview") == "1"
    if scope_key is None:
        if overview_only:
            return JSONResponse({"report": None})
        return JSONResponse(await _live_performance(profile, site, scope_key, start, end))
    # Share a refresh across windows, including when a viewer closes its tab.
    state = request.app.state
    if not hasattr(state, "performance_refreshes"):
        state.performance_refreshes = {}
    pending = state.performance_refreshes
    key = scope_key, start, end
    if overview_only:
        refresh = pending.get(key)
        if not refresh:
            return JSONResponse({"report": None, "finished": True})
        version = int(query.get("after", "0"))
        return JSONResponse(await refresh[1].after(version))
    if key not in pending:
        overview = _OverviewProgress()
        task = asyncio.create_task(_live_performance(
            profile, site, scope_key, start, end, on_overview=overview.publish))
        pending[key] = task, overview

        def finish(_):
            pending.pop(key, None)
            overview.finish()

        task.add_done_callback(finish)
    task, _ = pending[key]
    return JSONResponse(await asyncio.shield(task))


async def endpoint(request):
    """LocalOnly guards both the page and API, including the Origin on every write."""
    key = request.path_params["key"]
    try:
        if key == "live-accounts" and request.method == "GET":
            return await _performance(request)
        if key == "autopilot-page" and request.method == "GET":
            page = await run_in_threadpool(autopilot.autopilot_landing_page, request.query_params["site"],
                                           request.query_params["campaign"])
            return JSONResponse(page, headers={"Cache-Control": "no-store"})
        if key == "wallet":
            if request.method == "GET":
                return JSONResponse(await _wallet(), headers={"Cache-Control": "no-store"})
            action = request.query_params.get("action")
            if action == "deposit":
                if telos_sign_in.wallet_grant():
                    wallet = await _wallet()
                    if wallet.get("unavailable") or not wallet.get("deposit_url"):
                        return JSONResponse({"error": "Reconnect Wallet before adding credits."}, 409)
                    return JSONResponse({"url": wallet["deposit_url"]})
                return JSONResponse({"url": telos_sign_in.link(wallet=True, read_only=True, deposit=True)})
            if action == "disconnect":
                telos_sign_in.disconnect_wallet()
                return JSONResponse({"connected": False})
            if action == "read" or (action == "connect" and os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") != "1"):
                return JSONResponse({"url": telos_sign_in.link(wallet=True, read_only=action == "read")})
            return JSONResponse({"error": "Invalid wallet action."}, 400)
        if request.method == "POST":
            if key not in {"preview-competitor", "add-competitor", "report-once", "research-once", "comparison-reviews", "article-analysis", "comparison-scan", "autopilot", "websites", "monitoring", "resume-engine", "private-review", "buyer-intent", "answer", "audit", "link", "article"}:
                return JSONResponse({"error": "Unknown action."}, 404)
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > 4_500_000:
                    return JSONResponse({"error": "Use a smaller document."}, 413)
                raw.extend(chunk)
            data = json.loads(raw)
            if key in ("preview-competitor", "add-competitor"):
                # Only a short-lived, server-issued preview can create a board.
                state = request.app.state
                if not hasattr(state, "competitor_previews"):
                    state.competitor_previews = {}
                pending = state.competitor_previews
                if key == "add-competitor":
                    entry = pending.pop(data["token"], None)
                    if not entry or entry[0] < time.monotonic() or entry[1]["site"] != data["site"]:
                        raise ValueError("Check the website again before confirming.")
                    data = entry[1]
            result = await run_in_threadpool(_save, key, data)
            if key == "preview-competitor":
                while len(pending) >= 64:
                    pending.pop(next(iter(pending)))
                result["token"] = uuid4().hex
                pending[result["token"]] = (time.monotonic() + 600, dict(
                    site=data["site"], name=result["name"], domain=result["domain"], x_handle=result["x_handle"], x_configured=result["x_configured"]))
        else:
            if key not in PAGES and key not in ("autopilot", "comparison-reviews"):
                return JSONResponse({"error": "Unknown report."}, 404)
            result = await run_in_threadpool(_report, key, request.query_params)
        return JSONResponse(result)
    except (KeyError, TypeError, ValidationError, json.JSONDecodeError, UnicodeError, RecursionError):
        return JSONResponse({"error": "Check the required fields, dates and public URLs."}, 400)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, 400)
    except (sqlite3.Error, OSError):
        return JSONResponse({"error": "The local research database is unavailable. Try again."}, 503)


def routes(page):
    return [*(Route("/" + key, page) for key in PAGES),
            Route("/api/workspace/{key}", endpoint, methods=["GET", "POST"])]
