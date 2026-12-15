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

from . import visibility, visibility_browser as browser
from .local_research import _path
from .storage import database, managed_file


class Selectors(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_min_length=1)
    prompt: str = "[data-df-question]"
    submit: str = "[data-df-submit]"
    complete: str = "[data-df-status=complete]"
    answer: str = "[data-df-answer]"
    citations: str = "a[data-df-citation]"
    blocked: str = "[data-df-status=blocked], [data-df-status=error]"


class Engine(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    engine: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")
    url: str
    mode: Literal["manual", "browser", "local"] = "manual"
    authorized: StrictBool = False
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
        return self

    @property
    def origin(self):
        return "local" if self.mode == "local" else "observed"

    def capture(self, context, question):
        return _capture(self, context, question)


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site: str
    engines: list[Engine] = Field(min_length=1, max_length=20)


def _load(website, filename=None, engine=None):
    filename = filename or os.getenv("CAMPAIGN_MCP_COLLECTORS_FILE")
    if not filename:
        return []
    try:
        config = Config.model_validate_json(Path(filename).expanduser().read_text())
    except (ValueError, OSError):
        raise ValueError("Check collector JSON, addresses and authorization. See examples/collectors.json.") from None
    if config.site != "*" and visibility._site(config.site) != visibility._site(website):
        if engine:
            raise ValueError("No collector configured for this site and engine.")
        return []
    if len({e.engine.casefold() for e in config.engines}) != len(config.engines):
        raise ValueError("Use distinct engine labels including the locale and market.")
    return [e for e in config.engines if engine is None or engine.casefold() == e.engine.casefold()]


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
    plan = browser.browser_visibility_plan(site, item.engine, item.days, item.limit, item.origin)
    manual = bool(stopped or item.mode == "manual")
    return {**{k: plan[k] for k in ("engine", "origin", "total", "due", "days", "questions")},
            "mode": item.mode, "last_run": last, "stopped": stopped,
            "next": ("running" if busy else "current" if not plan["due"] else
                     "review" if manual else "collect")}


def _run(site, item, *, review=False, resume=False, executable=None):
    before = _status(site, item)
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
            run = browser.run_browser(args, adapter=item, review=review, version=version)
            result = {key: run[key] for key in result}
            result["skipped"] = run["skipped"]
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
    """List allowed engines and due prompts for this owner. No external calls.
    With no configured collectors, offer browser_visibility_plan or the offline worksheet."""
    site = visibility._site(website)
    items = _load(site)
    statuses = []
    for item in items:
        if managed_file() and item.mode == "local":
            continue
        status = _status(site, item)
        if not _enabled(item) and status["next"] == "collect":
            status.update(next="review", stopped="Automatic collection disabled on this host")
        statuses.append(status)
    return {"site": site, "engines": statuses,
            "fallback": "browser_visibility_plan", "setup": "VISIBILITY.md#scheduled-browser-collection"}


def _enabled(item):
    return not managed_file() or (item.mode != "local" and
                                  os.getenv("CAMPAIGN_MCP_MANAGED_COLLECTORS") == "1")


async def collect_visibility_answers(website: str, engine: str) -> dict:
    """With consent, submit due public prompts to one operator-configured engine using clean sessions.
    No credentials, URLs or selectors from chat. Use guided review after any stop."""
    site = visibility._site(website)
    items = _load(site, engine=engine)
    if not items or not _enabled(items[0]):
        raise ValueError("No enabled collector for this engine. Offer browser_visibility_plan.")
    return await asyncio.to_thread(_run, site, items[0])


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
            result = _run(site, item, review=args.action == "review", resume=args.resume,
                          executable=args.executable_path)
            if args.action == "collect" and args.guided and result["next"] == "review":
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
