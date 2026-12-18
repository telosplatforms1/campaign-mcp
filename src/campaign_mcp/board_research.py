"""Local Distribution Factory workspace. Uses the same reports and evidence as the CLI."""
import json
import os
import anyio
import sqlite3

from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from .storage import managed_file
from . import website_audit, competitor_intelligence, strong_ads, automation, article_analysis, comparison, sweep_checks, autopilot, telos_sign_in, telos_visibility, history_sources
from . import ad_results, backlinks, board_inbox, boards, collectors, distribution, drafts, editorial, local_research, monitoring, visibility

PAGES = ("wallet", "aeo-geo", "backlinks", "content", "competitors", "articles", "signals", "monitoring",
         "ad-drafts", "performance", "websites")
LIMIT = 50


def _report(view, query):
    if view == "websites":
        return {"sites": board_inbox.site_profiles()}
    if view == "ad-drafts":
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
        results["totals"] = next((r.get("metrics", {}).get("totals", {}) for r in
                                  reports[0]["sections"] if r["key"] == "advertising"), {}) if reports else {}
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


async def endpoint(request):
    """LocalOnly guards both the page and API, including the Origin on every write."""
    key = request.path_params["key"]
    try:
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
            if key not in {"report-once", "research-once", "comparison-reviews", "article-analysis", "comparison-scan", "autopilot", "websites", "monitoring", "resume-engine", "private-review", "buyer-intent", "answer", "audit", "link", "article"}:
                return JSONResponse({"error": "Unknown action."}, 404)
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > 4_500_000:
                    return JSONResponse({"error": "Use a smaller document."}, 413)
                raw.extend(chunk)
            result = await run_in_threadpool(_save, key, json.loads(raw))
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
