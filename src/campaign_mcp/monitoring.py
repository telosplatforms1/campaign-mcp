"""Per-website reports, claimed by the existing 11:00 and 16:00 research workers."""
import json
import logging
import os
import threading
from datetime import datetime
from hashlib import sha256
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import StrictBool, StrictInt, validate_call

from . import telos_visibility, collectors, local_research as jobs, visibility
from .storage import managed_file

Section = Literal["research", "competitors", "competitor_ads", "visibility", "backlinks", "articles",
                  "content", "haro", "sentiment", "advertising", "website"]
Source = Literal["public", "codex", "claude", "managed"]
Platform = Literal["google", "reddit", "linkedin", "openai", "meta", "x", "microsoft", "tiktok"]
# Zero means each of the two daily reports. Other intervals count Toronto calendar days.
SECTIONS = {
    "research": ("Research topics", 0), "competitors": ("Competitor websites", 1),
    "competitor_ads": ("Competitor ads", 7), "visibility": ("AEO/GEO", 1),
    "backlinks": ("Backlinks", 1), "articles": ("Article inclusion", 1),
    "content": ("Content", 7), "haro": ("HARO inbox", 0),
    "sentiment": ("Brand sentiment", 0), "advertising": ("Ad performance", 1),
    "website": ("Website health", 7),
}
GUIDE = (
    "Include Monitoring in onboarding. Read monitoring_report for this site. Distinguish the latest saved report, "
    "the next scheduled time and worker availability. The one-time onboarding audit does not enable monitoring or paid research. For a requested single public report call run_public_report_once without configuring monitoring. Only after explicit opt-in, schedule checks at 11 AM and "
    "4 PM Toronto time, alongside the suggested next action. Summarize twice-daily topics, sentiment and HARO, "
    "daily competitor sites, AI visibility, links, articles and ad reports, weekly ads, content and site health. "
    "Recommend only ChatGPT (GPT-5 Search) and Gemini via Telos by default. Additional API engines are opt-in. Use the exact engine_choices label. Preserve earlier checks unless asked to change them. "
    "Explain API costs during onboarding. AI research is pay per use, up to US$0.02 per cited answer or $0.04 for one question on both defaults. Connect Wallet and offer run_ai_research_once after explicit cost approval. No monthly budget or subscription required. Only offer a monthly spending cap and frequency for optional recurring checks. "
    "Keep paid engines off by default. Read billing from engine_choices and ask before recurring Telos credit charges. "
    "Send only public questions to selected APIs through OpenAI or OpenRouter with Exa or Sonar. API results may differ from consumer apps. Never substitute a manual queue for automated monitoring. "
    "Use configure_monitoring only after explicit opt-in. Allow individual sections or pause. Explain public URL "
    "checks and that selecting codex or claude uses the local signed-in plan for public web research, subject to "
    "limits. Offer public mode without a subscription. For separate local Research signals, set the source on "
    "set_campaign_research_topic only when requested. Managed Telos never uses a personal client. Do not request keys in chat, assume mailbox, ad or AI "
    "engine consent, or activate schedules just because a setup mode was chosen. Report coverage gaps and sources. "
    "Explain each engine’s review.reason and review.instruction. Skip engines requiring permission or an account. Never count a question link as an answer. Leave engines empty for saved evidence only. On return preserve prior selections unless asked to change them."

)
LOG = logging.getLogger(__name__)
_worker = None


def worker_status():
    if managed_file():
        return "Telos worker, verify the last report time"
    if _worker is not None and _worker.is_alive():
        return "local app worker running"
    return "no local app worker in this process, separate scheduler status unknown"


def _tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS sweep_settings(
        site TEXT PRIMARY KEY, config TEXT NOT NULL, due REAL, request REAL, lease TEXT,
        expires REAL, failure TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS sweep_reports(
        site TEXT, stamp REAL, report TEXT NOT NULL, PRIMARY KEY(site,stamp))""")


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sweep_settings'").fetchone()


def latest(db, start, end, limit):
    """Include the latest report per site in the existing research feed, within its date filters."""
    if not _exists(db):
        return []
    rows = db.execute("""SELECT report FROM sweep_reports JOIN (
        SELECT site, max(stamp) AS stamp FROM sweep_reports WHERE stamp>=? AND stamp<? GROUP BY site
        ) USING(site, stamp) ORDER BY stamp DESC LIMIT ?""", (start, end, limit))
    output = []
    for row in rows:
        report = json.loads(row[0])
        output.append({key: report[key] for key in ("site", "created_at", "changes", "actions")})
    return output


def _config():
    return dict(enabled=False, categories=list(SECTIONS), source="managed" if managed_file() else "public",
                platforms=[], connected_reports=not managed_file())


def _read(db, site, limit):
    if not _exists(db):
        return None, []
    row = db.execute("SELECT * FROM sweep_settings WHERE site=?", (site,)).fetchone()
    reports = db.execute("SELECT report FROM sweep_reports WHERE site=? ORDER BY stamp DESC LIMIT ?",
                         (site, limit)).fetchall()
    return row, [json.loads(item[0]) for item in reports]


def monitoring_report(website: str, limit: int = 1) -> dict:
    """Read monitoring settings, next Toronto slot and latest private digests. No searches or consent."""
    if not 1 <= limit <= 30:
        raise ValueError("Choose one to thirty reports.")
    site = visibility._site(website)
    with jobs._db() as db:
        row, reports = _read(db, site, limit)
        budget = telos_visibility.budget_status(db, site, json.loads(row["config"])) if row else None
    active = row and (row["expires"] or 0) > jobs._now().timestamp()
    config = json.loads(row["config"]) if row else _config()
    choices = collectors.options(site)
    for choice in choices:
        if choice["available"] and choice["engine"] in config.get("guided_engines", []):
            choice.update(available=False, guided=True, reason="Guided until reselected")
    if "engines" not in config:
        config["engines"] = ([e["engine"] for e in choices if e["available"]]
                             if os.getenv("CAMPAIGN_MCP_COLLECTORS_FILE") else [])
    config.pop("wallet_binding", None)
    return dict(site=site, **config, engine_choices=choices, aeo_usage=budget,
                schedule=["11:00", "16:00"], timezone=jobs.EASTERN, worker=worker_status(),
                public_reads=not managed_file() or os.getenv("CAMPAIGN_MCP_MANAGED_PUBLIC_READS") == "1",
                sections={k: {"name": title, "days": days} for k, (title, days) in SECTIONS.items()},
                next_run_at=jobs._iso(row["due"]) if row and row["due"] else None,
                status="running" if active else "queued" if row and row["request"] else
                       "scheduled" if row and row["due"] else "off",
                last_error=row["failure"] if row else None, reports=reports)


@validate_call
def configure_monitoring(website: str, enabled: StrictBool, categories: list[Section] | None = None,
                         source: Source | None = None, platforms: list[Platform] | None = None,
                         run_now: StrictBool = False, engines: list[str] | None = None,
                         visibility_max_cost_micros: int | None = None,
                         aeo_budget_micros: StrictInt | None = None,
                         aeo_frequency: Literal["daily", "weekly"] | None = None,
                         aeo_only: StrictBool = False, connected_reports: StrictBool | None = None) -> dict:
    """Opt in, edit, or pause both scheduled reports after explicit user confirmation. Requires Website setup.
    Public uses public pages and saved evidence. Local codex/claude also share public site, topics and competitors
    with the signed-in client. Telos uses managed research. The advertising check defaults to connected
    reporting platforms. Set connected_reports=false to use only an explicit platform selection.
    Choose exact engine names from monitoring_report. Guided queues send nothing. Automatic engines require consent.
    For a priced Telos engine disclose billing and obtain explicit recurring approval first.
    Pass its exact unit_micros as visibility_max_cost_micros. Include the approved monthly USD cap in
    aeo_budget_micros (1 USD = 1000000) and aeo_frequency. For aeo_only pass the exact approved paid engine labels. Suggest only recommended choices for new sites.
    Never default to paid collection.
    Omit engines to preserve the selection, except with aeo_only, where that selects GPT-5 as the only paid engine.
    Pass [] to schedule no automatic runs or guided queues.
    run_now queues a report for the worker. This never grants account access, publishes or sends anything."""
    site = visibility._site(website)
    now = jobs._now()
    with jobs._db() as db:
        db.execute("BEGIN IMMEDIATE")
        visibility._profile(db, site)
        _tables(db)
        row, _ = _read(db, site, 0)
        config = json.loads(row["config"]) if row else _config()
        if aeo_only:
            if not enabled or source or platforms is not None or categories is not None or connected_reports is not None:
                raise ValueError("Supply only paid engines, budget and frequency for this change.")
            if not config["enabled"]:
                config = _config()
                config["categories"] = []
            categories = [*config["categories"], "visibility"]
            # No engines means GPT-5 only. A new budget never extends to paid engines saved earlier.
            if engines is None:
                engines = [telos_visibility.ENGINE]
            if not engines or set(engines) - telos_visibility.ENGINES.keys():
                raise ValueError("Select at least one Telos API engine.")
            engines = [e for e in config.get("engines", []) if e not in telos_visibility.ENGINES] + engines
        for key, value in (("categories", categories), ("platforms", platforms)):
            if value is not None:
                config[key] = list(dict.fromkeys(value))
        if connected_reports is not None:
            config["connected_reports"] = connected_reports
            if connected_reports:
                config["platforms"] = []
        elif platforms is not None:
            config["connected_reports"] = False
        if engines is not None:
            choices = collectors.options(site)
            allowed = {item["engine"] for item in choices if item["available"] or item["guided"]}
            if aeo_only:
                allowed.update(e for e in config.get("engines", []) if e not in telos_visibility.ENGINES)
            if set(engines) - allowed:
                raise ValueError("Select available browser engines for this site or use guided answers.")
            if telos_visibility.ENGINES.keys() & set(engines):
                if visibility_max_cost_micros != telos_visibility.UNIT_MICROS:
                    raise ValueError("Confirm the per-answer Telos credit charge before enabling paid visibility.")
                if aeo_budget_micros is None or not telos_visibility.UNIT_MICROS <= aeo_budget_micros <= 10**12 or not aeo_frequency:
                    raise ValueError("Approve a monthly AEO budget of at least US$0.02 and a frequency.")
                config.update(aeo_budget_micros=aeo_budget_micros, aeo_frequency=aeo_frequency)
                if not managed_file():
                    grant = telos_visibility.local_grant()
                    if not grant:
                        raise ValueError("Authorize AI checks in Wallet first.")
                    config["wallet_binding"] = telos_visibility.binding(grant)
                config["visibility_max_cost_micros"] = visibility_max_cost_micros
            else:
                config.pop("visibility_max_cost_micros", None)
                config.pop("wallet_binding", None)
                config.pop("aeo_budget_micros", None)
                config.pop("aeo_frequency", None)
            config["engines"] = list(dict.fromkeys(engines))
            # A permission change on the host must never promote a user's guided queue.
            guided = set(config.get("guided_engines", []))
            if not aeo_only:
                config["guided_engines"] = [e["engine"] for e in choices if e["engine"] in engines
                                            and (e["guided"] or e["engine"] in guided)]
        if source:
            config["source"] = source
            if not managed_file():
                config["automatic"] = source in ("codex", "claude")
        config["monitoring_opt_in"] = enabled
        if enabled and managed_file() and (config["source"] in ("codex", "claude") or config["platforms"]):
            raise ValueError("Personal clients and local ad grants are unavailable on hosted workers.")
        if enabled and not managed_file() and config["source"] == "managed":
            raise ValueError("Use managed search from a Telos workspace.")
        if enabled and not config["categories"]:
            raise ValueError("Choose at least one check.")
        if run_now and not enabled:
            raise ValueError("Enable monitoring before requesting a run.")
        config["enabled"] = enabled
        if row and enabled and (row["expires"] or 0) > now.timestamp():
            raise ValueError("A report is running. Pause it or wait for it to finish.")
        due = (row["due"] if row and row["due"] else jobs._next_run(now)) if enabled else None
        request = now.timestamp() if run_now else row["request"] if enabled and row else None
        db.execute("INSERT OR REPLACE INTO sweep_settings(site,config,due,request) VALUES (?,?,?,?)",
                   (site, json.dumps(config), due, request))
    return monitoring_report(site)


def _claim(site, now):
    token = uuid4().hex
    with jobs._db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""UPDATE sweep_settings SET lease=?,expires=?
            WHERE site=? AND due IS NOT NULL AND (request IS NOT NULL OR due<=?) AND coalesce(expires,0)<=?
            RETURNING config,due,request""", (token, now + 1800, site, now, now)).fetchone()
        if not row:
            return
        _, prior = _read(db, site, 1)
        return token, json.loads(row["config"]), row["due"], row["request"], prior[0] if prior else {}


def _day(stamp):
    return datetime.fromtimestamp(stamp, ZoneInfo(jobs.EASTERN)).date()


def _build(site, config, prior, now, requested):
    from .sweep_checks import Checks
    with jobs._db() as db:
        profile, version = visibility._profile(db, site)
    signature = sha256(json.dumps([version, config], sort_keys=True).encode()).hexdigest()
    prior = prior if prior.get("signature") == signature else {}
    before = {s["key"]: s for s in prior.get("sections", [])}
    due = {key for key in config["categories"] if key not in before or not SECTIONS[key][1]
           or before[key]["state"] == "failed" or (requested and key == "visibility")
           or (_day(now) - _day(before[key]["checked"])).days >= SECTIONS[key][1]}
    if not requested and "visibility" in due:
        from .google_tracking import refresh_due
        refresh_due(site)
    check = Checks(site, profile, config, now, due)
    rows = []
    for key, (label, _) in SECTIONS.items():
        old = before.get(key)
        if key not in config["categories"]:
            rows.append(dict(key=key, name=label, state="off", summary="Disabled", links=[]))
            continue
        if key not in due:
            carried = dict(old, carried=True, change="carried", previous=None, comparison=None, new_sources=[])
            if key == "visibility" and not old.get("carried"):
                carried["summary"] = "Last check · " + old["summary"]
                metrics = old.get("metrics", {})
                carried["metrics"] = dict(metrics, captured=0,
                    engines=[dict(e, sessions=0, saved=0, prospects=0, skipped=0, charged_micros=0, receipts=[])
                             for e in metrics.get("engines", [])])
            rows.append(carried)
            continue
        try:
            row = getattr(check, key)()
        except Exception as error:
            LOG.warning("Monitoring section %s unavailable (%s)", key, type(error).__name__)
            row = dict(state="failed", summary="Check failed. Review access and retry.", links=[])
        compare = ("metrics", "state", "links") if key == "visibility" else ("metrics", "summary", "state", "links")
        changed = "baseline" if not old else ("changed" if any(old.get(k) != row.get(k)
                   for k in compare) else "unchanged")
        previous = old.get("summary") if changed == "changed" else None
        if old:
            old_urls = {entry["url"] for entry in old["links"]}
            row["new_sources"] = [entry["url"] for entry in row["links"]
                                  if entry["url"] and entry["url"] not in old_urls]
            metrics = row.get("metrics", {})
            previous_metrics = old.get("metrics", {})
            if key == "advertising" and metrics.get("totals") and previous_metrics.get("totals"):
                changes = []
                for currency, item in metrics["totals"].items():
                    prev = previous_metrics["totals"].get(currency, {}).get("spend")
                    if prev is not None and item.get("spend") is not None:
                        changes.append(f"{currency} {item['spend'] - prev:+.2f}")
                if changes:
                    row["comparison"] = "Spend change since the last check · " + ", ".join(changes)
            snapshots = old.get("metrics", {}).get("snapshots", {})
            edits = [url for url, digest in row.get("metrics", {}).get("snapshots", {}).items()
                     if url in snapshots and digest != snapshots[url]]
            if edits:
                row["action"] = "Review page changes on " + ", ".join(edits[:3])
        rows.append(dict(row, key=key, name=label, checked=now, carried=False, change=changed, previous=previous))

    def priority(row):
        urgent = row.get("metrics", {}).get("urgent")
        return (not urgent, row.get("carried", False), row.get("change") != "changed",
                row["key"] not in ("website", "content", "sentiment"))
    actions = [r["action"] for r in sorted(rows, key=priority) if r.get("action")]
    return dict(site=site, signature=signature, created_at=jobs._iso(now), source=config["source"],
                trigger="requested" if requested else "scheduled", previous=prior.get("created_at"),
                changes=[r["name"] for r in rows if r.get("change") == "changed"],
                actions=list(dict.fromkeys(actions)), sections=rows)


def _save_report(db, site, stamp, report):
    db.execute("INSERT OR REPLACE INTO sweep_reports VALUES (?,?,?)", (site, stamp, json.dumps(report)))
    db.execute("""DELETE FROM sweep_reports WHERE site=? AND stamp NOT IN
        (SELECT stamp FROM sweep_reports WHERE site=? ORDER BY stamp DESC LIMIT 60)""", (site, site))


def run_public_report_once(website: str) -> dict:
    """Run one requested public website report without enabling or changing any schedule.
    Uses public pages and saved evidence only. No AI searches, ad accounts or subscriptions."""
    site = visibility._site(website)
    with jobs._db() as db:
        visibility._profile(db, site)
        _tables(db)
    stamp = jobs._now().timestamp()
    config = dict(_config(), source="public", engines=[],
                  categories=["website", "content", "competitors", "backlinks"])
    report = _build(site, config, {}, stamp, True)
    with jobs._db() as db:
        _save_report(db, site, stamp, report)
    return report


def run_due():
    """Claim due websites independently of topic availability. Never return private findings in worker logs."""
    if not jobs._path().exists():
        return []
    now = jobs._now().timestamp()
    with jobs._db() as db:
        if not _exists(db):
            return []
        sites = [r[0] for r in db.execute("""SELECT site FROM sweep_settings WHERE due IS NOT NULL
            AND (request IS NOT NULL OR due<=?) AND coalesce(expires,0)<=? ORDER BY due""", (now, now))]
    finished = []
    for site in sites:
        stamp = jobs._now().timestamp()
        claim = _claim(site, stamp)
        if not claim:
            continue
        token, config, due, request, prior = claim
        try:
            from . import routine_usage
            with routine_usage.run(site, "monitoring"):
                report = _build(site, config, prior, stamp, request is not None)
            failure = None
        except Exception as error:
            LOG.warning("Monitoring report failed (%s)", type(error).__name__)
            report, failure = None, "Report failed. Check the website profile and retry."
        with jobs._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("""UPDATE sweep_settings SET due=?,request=NULL,lease=NULL,expires=NULL,failure=?
                    WHERE site=? AND lease=?""",
                    (jobs._next_run(jobs._now()) if due <= stamp else due, failure, site, token)).rowcount:
                continue
            if report:
                _save_report(db, site, stamp, report)
            finished.append({"status": "failed" if failure else "completed", "sections": len(report["sections"]) if report else 0})
    return finished


def start():
    """Keep the existing due pass available while the local app is open, without starting paid topic jobs."""
    import time

    from . import reddit_watch
    reddit_watch.start()

    def poll():
        while True:
            from .worker_lifecycle import job
            with job():
                try:
                    jobs.run_search(due_only=True, monitoring_only=True)
                    from . import article_analysis
                    if jobs._path().exists():
                        with jobs._db() as db:
                            sites = [r[0] for r in db.execute("SELECT site FROM sweep_settings WHERE due IS NOT NULL")] if _exists(db) else []
                        for site in sites:
                            article_analysis.resume_reviews(site)
                except Exception as error:
                    LOG.warning("Monitoring poll unavailable (%s)", type(error).__name__)
                try:
                    jobs.run_local_clients()
                except Exception as error:
                    LOG.warning("Local search poll unavailable (%s)", type(error).__name__)
            time.sleep(30)

    global _worker
    if _worker is None or not _worker.is_alive():
        _worker = threading.Thread(target=poll, name="distribution-reports", daemon=True)
        _worker.start()
