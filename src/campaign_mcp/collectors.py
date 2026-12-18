"""Optional, operator-configured private browser collectors. No remote URL input from MCP."""
import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from types import SimpleNamespace
from time import monotonic, sleep
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from . import telos_visibility, visibility, visibility_browser as browser
from .local_research import _path
from .storage import database, managed_file


class Selectors(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_min_length=1)
    enable: str | None = None
    busy: str | None = None
    prompt: str = "[data-df-question]"
    submit: str = "[data-df-submit]"
    complete: str = "[data-df-status=complete]"
    answer: str = "[data-df-answer]"
    citations: str = "a[data-df-citation]"
    blocked: str = "[data-df-status=blocked], [data-df-status=error]"


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_min_length=1)
    method: Literal["guided", "question_link", "permission", "account"]
    reason: str
    instruction: str
    policy: str = Field(pattern=r"^https://")


class Engine(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    engine: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")
    url: str
    mode: Literal["manual", "browser", "local", "telos"] = "manual"
    authorized: StrictBool = False
    request_sources: StrictBool = False
    review: Review | None = None
    adapter: Literal["gemini", "contract", "search-card", "overview-form", "assistant-turn", "search-panel"] = "contract"
    assets: list[str] = Field(default_factory=list, max_length=12)
    days: int = Field(default=7, ge=1, le=365)
    limit: int = Field(default=5, ge=1, le=60)
    locale: str | None = None
    timezone: str | None = None
    selectors: Selectors = Field(default_factory=Selectors)
    timeout_seconds: int = Field(default=120, ge=1, le=180)

    @model_validator(mode="after")
    def validate_target(self):
        self.url = browser._address(self.url, self.mode == "local")
        if self.mode == "browser" and not self.authorized:
            raise ValueError("Browser collection requires explicit authorization.")
        if self.adapter != "contract" and self.mode == "local":
            raise ValueError("Use the loopback page contract for local trials.")
        if any(not re.fullmatch(r"[a-z0-9][a-z0-9.-]*[a-z0-9]", host) for host in self.assets):
            raise ValueError("Use exact HTTPS asset hostnames.")
        return self

    @property
    def origin(self):
        return "local" if self.mode == "local" else "observed"

    def capture(self, context, question):
        if self.adapter != "contract":
            from .engine_ui import capture
            return capture(self, context, question)
        return _capture(self, context, question)


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site: str
    engines: list[Engine] = Field(min_length=1, max_length=20)


def _definitions(website, filename, engine=None):
    try:
        config = Config.model_validate_json(Path(filename).expanduser().read_text())
    except (ValueError, OSError):
        raise ValueError("Check collector JSON, addresses and authorization. See examples/collectors.json.") from None
    if any(e.mode == "telos" or e.engine.casefold() in {name.casefold() for name in telos_visibility.ENGINES} for e in config.engines):
        raise ValueError("Telos metering is reserved for the managed worker.")
    if config.site != "*" and visibility._site(config.site) != visibility._site(website):
        if engine:
            raise ValueError("No collector configured for this site and engine.")
        return []
    if len({e.engine.casefold() for e in config.engines}) != len(config.engines):
        raise ValueError("Use distinct engine labels including the locale and market.")
    return [e for e in config.engines if engine is None or engine.casefold() == e.engine.casefold()]


def _available(site):
    # An operator file replaces the packaged catalog, even when it excludes this site.
    filename = os.getenv("CAMPAIGN_MCP_COLLECTORS_FILE") or Path(__file__).with_name("live-engines.json")
    items = _definitions(site, filename)
    if not os.getenv("CAMPAIGN_MCP_COLLECTORS_FILE"):
        for label in telos_visibility.available_engines():
            items.append(Engine(engine=label, mode="telos", url="https://app.telosplatforms.com/",
                                limit=3, locale="en-CA", timeout_seconds=130))
    return items


def _review_info(item):
    # Keep operator-specific instructions and URLs private, including on managed workers.
    if (item and item.mode == "manual" and item.review
            and not os.getenv("CAMPAIGN_MCP_COLLECTORS_FILE")):
        return item.review.model_dump()
    return {}


def options(site):
    """Safe public choices. An administrator controls destinations and browser permissions."""
    try:
        choices = []
        for item in _available(site):
            if item.mode == "local":
                continue
            review = _review_info(item)
            guided = item.mode == "manual"
            available = _enabled(item) and not guided
            reason = review.get("reason", "Guided review only") if guided else (
                "" if available else "Browser collection disabled by host")
            choices.append(dict(engine=item.engine, days=item.days, limit=item.limit,
                                guided=guided, available=available, review=review, reason=reason))
            if item.mode == "telos":
                choices[-1].update(unit_micros=telos_visibility.UNIT_MICROS, billing=telos_visibility.LABEL,
                                   recommended=item.engine in telos_visibility.DEFAULTS)
        return choices
    except ValueError:
        return []


def _load(website, filename=None, engine=None):
    if filename:
        return _definitions(website, filename, engine)
    site = visibility._site(website)
    config = {}
    if _path().exists():
        with database(_path()) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='sweep_settings'").fetchone():
                row = db.execute("SELECT config FROM sweep_settings WHERE site=?", (site,)).fetchone()
                if row:
                    config = json.loads(row[0])
    selected = config.get("engines")
    if not selected and not os.getenv("CAMPAIGN_MCP_COLLECTORS_FILE"):
        return []
    items = _available(site)
    if selected is not None:
        items = [item for item in items if item.engine in selected or item.mode == "local"]
    for item in items:
        if item.mode == "telos" and config.get("aeo_frequency") == "daily":
            item.days = 1
        if item.engine in config.get("guided_engines", []) and item.mode == "browser":
            item.mode, item.authorized = "manual", False
    return [item for item in items if engine is None or engine.casefold() == item.engine.casefold()]


def _state(site, item, *, claim=None, finish=None, reason=None, resume=False):
    """Keep browser launches outside SQLite transactions. A crashed job's lease expires."""
    key = (site, item.origin, item.engine.casefold())
    now = datetime.now(timezone.utc)
    with database(_path()) as db:
        db.execute("BEGIN IMMEDIATE")
        _, version = visibility._profile(db, site)
        db.execute("""CREATE TABLE IF NOT EXISTS visibility_runs(
            site TEXT, origin TEXT, engine TEXT, token TEXT, expires TEXT, stopped TEXT, last_run TEXT,
            PRIMARY KEY(site,origin,engine))""")
        row = db.execute("SELECT * FROM visibility_runs WHERE site=? AND origin=? AND engine=?", key).fetchone()
        stopped = row["stopped"] if row else None
        busy = bool(row and row["token"] and row["expires"] > now.isoformat())
        if finish:
            db.execute("""UPDATE visibility_runs SET token=NULL,expires=NULL,stopped=?,last_run=?
                          WHERE site=? AND origin=? AND engine=? AND token=?""",
                       (reason, now.isoformat(), *key, finish))
        elif claim and not busy and (not stopped or resume):
            expires = now + timedelta(seconds=(item.timeout_seconds + 120) * item.limit + 120)
            db.execute("INSERT OR REPLACE INTO visibility_runs VALUES (?,?,?,?,?,?,?)",
                       (*key, claim, expires.isoformat(), stopped, row["last_run"] if row else None))
        return version, busy, stopped, row["last_run"] if row else None


def _status(site, item):
    _, busy, stopped, last = _state(site, item)
    plan = (telos_visibility.plan(site, item.limit, item.days, item.engine) if item.mode == "telos" else
            browser.browser_visibility_plan(site, item.engine, item.days, item.limit, item.origin))
    manual = bool(stopped or item.mode == "manual")
    return {**{k: plan[k] for k in ("engine", "origin", "total", "due", "days", "questions")},
            "mode": item.mode, "adapter": item.adapter, "last_run": last, "stopped": stopped,
            "review": _review_info(item),
            "next": ("running" if busy else "current" if not plan["due"] else
                     "review" if manual else "collect")}


def _run(site, item, *, review=False, resume=False, executable=None):
    before = _status(site, item)
    if review and before["review"].get("method") in {"permission", "account"}:
        raise ValueError(before["review"]["instruction"])
    result = dict(saved=0, sessions=0, new_prospects=0)
    if not before["due"] or (not review and item.mode == "manual"):
        return {**before, **result}
    token = uuid4().hex
    version, busy, stopped, _ = _state(site, item, claim=token, resume=resume or review)
    if busy or (stopped and not (resume or review)):
        return {**_status(site, item), **result}
    reason = stopped if review else "Collection interrupted"
    try:
        args = SimpleNamespace(website=site, engine=item.engine, days=item.days, limit=item.limit,
                               local_page=item.url if item.mode == "local" else None,
                               url=None if item.mode == "local" else item.url,
                               locale=item.locale, timezone=item.timezone, executable_path=executable)
        try:
            if item.mode == "telos":
                run = telos_visibility.run(site, version, before["questions"], item.engine)
            else:
                run = browser.run_browser(args, adapter=item, review=review, version=version)
            result = {key: run[key] for key in result}
            result["skipped"] = run["skipped"]
            if item.mode == "telos":
                result.update(deferred=run.get("deferred"), charged_micros=run["charged_micros"], receipts=run["receipts"])
            if review:
                result["review_stopped"] = run["stopped"]
            else:
                reason = run["stopped"]
        except ValueError:
            result["error"] = "Browser unavailable. Check installation or use the offline worksheet."
            if not review:
                reason = "Browser unavailable"
    finally:
        _state(site, item, finish=token, reason=reason)
    return {**_status(site, item), **result}


def visibility_collection_status(website: str) -> dict:
    """List active engines, available choices, due prompts and any pause reason. No external calls.
    Offer available choices via configure_monitoring with explicit consent or use guided review."""
    site = visibility._site(website)
    items = _load(site)
    statuses = []
    for item in items:
        if managed_file() and item.mode == "local":
            continue
        status = _status(site, item)
        if not _enabled(item) and status["next"] == "collect":
            status.update(next="review", stopped="Automatic collection disabled on this host")
        status["can_resume"] = bool(status["stopped"] and _enabled(item)
                                    and item.mode in ("browser", "telos") and status["next"] == "review")
        status["private_review"] = (not managed_file() and item.mode not in ("local", "telos")
                                    and status["review"].get("method") not in {"permission", "account"})
        if item.mode != "telos" and not os.getenv("CAMPAIGN_MCP_COLLECTORS_FILE"):
            # Only expose packaged public homepages, never operator URLs.
            status["home"] = item.url
            if status["questions"]:
                link = browser._question_link(item.url, status["questions"][0]["question"], status["review"])
                if link:
                    status["question_link"] = link
        statuses.append(status)
    choices = options(site)
    for choice in choices:
        if choice["available"] and any(e["mode"] == "manual" and e["engine"] == choice["engine"] for e in statuses):
            choice.update(available=False, guided=True, reason="Guided until reselected")
    return {"site": site, "engines": statuses, "choices": choices,
            "fallback": "browser_visibility_plan", "setup": "VISIBILITY.md#scheduled-browser-collection"}


def _enabled(item):
    if item.mode == "telos":
        return item.engine in telos_visibility.available_engines()
    return not managed_file() or (item.mode != "local" and
                                  os.getenv("CAMPAIGN_MCP_MANAGED_COLLECTORS") == "1")


def resume_visibility_engine(website: str, engine: str) -> dict:
    """After user confirmation that the stop is resolved and access is allowed, clear one pause.
    Never bypass a challenge or rate limit. Performs no browser calls. Next due batch runs as scheduled."""
    site = visibility._site(website)
    items = _load(site, engine=engine)
    if len(items) != 1 or not _enabled(items[0]) or items[0].mode not in ("browser", "telos"):
        raise ValueError("Choose an enabled, authorized browser engine.")
    item = items[0]
    _, busy, reason, _ = _state(site, item)
    if reason and not busy:
        with database(_path()) as db:
            cleared = db.execute("""UPDATE visibility_runs SET stopped=NULL
                WHERE site=? AND engine=? AND origin=? AND stopped=? AND token IS NULL""",
                (site, item.engine.casefold(), item.origin, reason)).rowcount
            if cleared:
                return {"engine": item.engine, "status": "resumed"}
    raise ValueError("Only a paused browser engine can be resumed.")


async def collect_visibility_answers(website: str, engine: str) -> dict:
    """With consent, submit due public prompts to one operator-configured engine using clean sessions.
    Automated API search requires a paid Telos integration for API costs. Check Wallet on failure. No automatic fallback."""
    site = visibility._site(website)
    items = _load(site, engine=engine)
    if not items or items[0].mode == "manual" or not _enabled(items[0]):
        raise ValueError("No enabled collector for this engine. Offer browser_visibility_plan.")
    return await asyncio.to_thread(_run, site, items[0])


def private_review(website, engine):
    """User-launched local worksheet. No arbitrary destinations, profiles or executables."""
    if managed_file() or not isinstance(engine, str) or not engine.strip():
        raise ValueError("Use the local app for private review.")
    site = visibility._site(website)
    items = _load(site, engine=engine)
    if len(items) != 1 or items[0].mode == "local":
        raise ValueError("Choose a selected public engine in Monitoring.")
    run = _run(site, items[0], review=True)
    if run.get("error"):
        raise ValueError("Private browser unavailable. Use Copy question and Record manually.")
    return {"saved": run["saved"], "due": run["due"], "next": run["next"]}


def command(args):
    site = visibility._site(args.website)
    items = _load(site, args.config, args.engine)
    if not items:
        raise ValueError("Choose an engine configured for this site with --config FILE.")
    if args.resume and (args.action != "collect" or not args.engine):
        raise ValueError("Resume with collect --engine LABEL --resume after resolving the stop.")
    results = []
    for item in items:
        if args.action == "queue":
            result = _status(site, item)
        else:
            if args.action == "review" and not args.engine and _status(site, item)["next"] != "review":
                continue
            if args.action == "review" and _review_info(item).get("method") in {"permission", "account"}:
                results.append(_status(site, item))
                continue
            result = _run(site, item, review=args.action == "review", resume=args.resume,
                          executable=args.executable_path)
            if (args.action == "collect" and args.guided and result["next"] == "review"
                    and _review_info(item).get("method") not in {"permission", "account"}):
                result["review"] = _run(site, item, review=True, executable=args.executable_path)
        results.append(result)
    return {"site": site, "engines": results}


def watch(args):
    """Foreground scheduler. Re-read the operator file between bounded batches."""
    if (args.action != "collect" or args.resume or args.guided or
            not 1 <= args.every_minutes <= 10080):
        raise ValueError("Use --every-minutes 1–10080 with unattended collect only.")
    try:
        while True:
            batch = command(args)
            print(json.dumps(batch, ensure_ascii=False), flush=True)
            sleep(args.every_minutes * 60)
    except KeyboardInterrupt:
        return


def _capture(item, context, question):
    """One private, signed-out page. Never follow redirects or load third-party resources."""
    from playwright.sync_api import Error

    origin = urlsplit(item.url)[:2]
    failure = None

    def route_request(route):
        nonlocal failure
        req = route.request
        if failure or urlsplit(req.url)[:2] != origin:
            return route.abort()
        try:
            response = route.fetch(max_redirects=0, timeout=item.timeout_seconds * 1000)
            if response.status in (401, 403, 407, 429):
                failure = f"Access or rate limit (HTTP {response.status})"
            elif 300 <= response.status < 400:
                failure = "Unexpected redirect"
            elif response.status >= 400 and req.resource_type in ("document", "xhr", "fetch"):
                failure = f"Provider error (HTTP {response.status})"
            if failure:
                return route.abort()
            route.fulfill(response=response)
        except Error:
            failure = "Provider request failed"
            route.abort()

    context.route("**/*", route_request)
    context.route_web_socket("**/*", lambda socket: socket.close())
    page = context.new_page()
    page.set_default_timeout(min(15000, item.timeout_seconds * 1000))
    selectors = item.selectors
    blocked = page.locator(selectors.blocked + ', input[type=password], iframe[src*="captcha" i], '
                           '[id*="captcha" i], [class*="captcha" i], [autocomplete="one-time-code"]')
    complete = page.locator(selectors.complete)

    def stop():
        if failure or urlsplit(page.url)[:2] != origin:
            return failure or "Unexpected navigation"
        if blocked.filter(visible=True).count():
            return "Challenge, login or error"
        return None

    try:
        page.goto(item.url, wait_until="domcontentloaded")
        if reason := stop():
            return {"action": reason}
        prompt = page.locator(selectors.prompt)
        prompt.fill(question)
        if reason := stop():
            return {"action": reason}
        if complete.filter(visible=True).count():
            return {"action": "Answer already present before submission"}
        page.locator(selectors.submit).click()
        deadline = monotonic() + item.timeout_seconds
        while not complete.filter(visible=True).count():
            if reason := stop():
                return {"action": reason}
            if monotonic() >= deadline:
                return {"action": "No completed answer"}
            page.wait_for_timeout(200)
        if reason := stop():
            return {"action": reason}
        panel = complete.filter(visible=True)
        if panel.count() != 1:
            return {"action": "Ambiguous completed answer"}
        answer = panel.locator(selectors.answer).filter(visible=True).inner_text().strip()
        links = panel.locator(selectors.citations).filter(visible=True).evaluate_all(
            "nodes => [...new Set(nodes.map(n => n.href))]")
        if reason := stop():
            return {"action": reason}
        if re.match(r"(?i)^(?:verify (?:that )?you|sign in to |log in to |too many requests|"
                    r"rate limit|access denied|captcha\b|something went wrong|try again later)", answer):
            return {"action": "Challenge, login or error"}
        if not answer:
            return {"action": "Empty answer"}
        return {"action": "save", "answer": answer, "citations": links}
    except Error:
        return {"action": failure or "Page unavailable or selectors changed"}


async def run_ai_research_once(website: str, question: str, engines: list[str],
                               request_id: str, visibility_max_cost_micros: int) -> dict:
    """Pay per use for one public question from answer_visibility_report. No schedule or monthly budget.
    Show the exact question, chosen Telos engine labels from monitoring_report and maximum total first.
    Only after approval, pass the total (20000 USD micros per engine) and a new UUID per approval.
    Reuse the same UUID for retries. Return the actual charge and any interruption."""
    return await asyncio.to_thread(telos_visibility.purchase_once, visibility._site(website),
                                   question, engines, request_id, visibility_max_cost_micros)
