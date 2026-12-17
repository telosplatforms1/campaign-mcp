"""Opt-in GPT-5 Search monitoring through the hosted worker or an authorized local wallet."""
import asyncio
from hashlib import sha256
import json
import os
from datetime import datetime, date
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

import httpx

from . import visibility, telos_sign_in, history_sources
from .local_research import _path
from . import local_research as jobs
from .storage import managed_file, database

ENGINE = "GPT-5 Search via Telos | en-CA"
UNIT_MICROS = 20000
LABEL = "OpenAI gpt-5-search-api costs $0.01 plus tokens. Telos Wallet charges up to US$0.02 per cited answer or $0.06 per batch of three. The provider invoice can be higher."


def local_grant():
    if managed_file() or os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") == "1":
        return None
    saved = telos_sign_in.wallet_grant()
    return saved if saved and telos_sign_in.VISIBILITY_SCOPE in saved.scopes else None


def binding(saved):
    # Never transfer a local schedule's spending approval to another sign-in.
    return sha256(saved.access_token.encode()).hexdigest()


def available():
    return bool(connection() if managed_file() else local_grant())


def connection():
    path = managed_file()
    origin = os.getenv("TELOS_VISIBILITY_ORIGIN", "").rstrip("/")
    token = os.getenv("TELOS_VISIBILITY_SERVICE_TOKEN", "").strip()
    if not path or len(token) < 32 or not origin:
        return None
    try:
        owner = UUID(hex=path.stem)
        url = urlsplit(origin)
        local = url.hostname in ("127.0.0.1", "localhost", "::1")
        if (not url.hostname or url.username or url.password or url.path or url.query or url.fragment
                or not (url.scheme == "https" or (local and url.scheme == "http"))):
            return None
    except ValueError:
        return None
    return origin + "/api/internal/campaign/visibility", {
        "X-Campaign-Owner": str(owner), "X-Visibility-Token": token,
    }


def _request_id(site, version, question):
    # Scope the repeat key to one observation cycle, even across worker restarts.
    with database(_path()) as db:
        last = db.execute("""SELECT max(observed) FROM answer_samples
            WHERE site=? AND version=? AND origin='observed' AND engine=? AND question=?""",
            (site, version, ENGINE.casefold(), question)).fetchone()[0]
    return str(uuid5(NAMESPACE_URL, json.dumps([site, version, ENGINE, question, last])))


def plan(site, limit, days):
    """Rotate all prompts, including profiles larger than one batch, on Toronto calendar days."""
    with database(_path()) as db:
        visibility._prepare(db)
        profile, version = visibility._profile(db, site)
        questions = visibility.prompts(profile, visibility._signals(db, site, version))
        seen = dict(db.execute("""SELECT question, max(observed) FROM answer_samples
            WHERE site=? AND version=? AND origin='observed' AND engine=? GROUP BY question""",
            (site, version, ENGINE.casefold())))
    zone = ZoneInfo(jobs.EASTERN)
    today = jobs._now().astimezone(zone).date()
    pending = [q for q in questions if q["question"] not in seen or
               (today - datetime.fromisoformat(seen[q["question"]]).astimezone(zone).date()).days >= days]
    pending.sort(key=lambda q: (seen.get(q["question"], ""), q["prompted"],
                                q["buyer_intent"]["score"] is None, q["intent"] == "explanation"))
    return dict(engine=ENGINE, origin="observed", days=days, total=len(questions), due=len(pending),
                questions=[{k: q[k] for k in ("question", "intent", "buyer_intent")} for q in pending[:limit]])


def budget_status(db, site, settings):
    today = jobs._now().astimezone(ZoneInfo(jobs.EASTERN)).date()
    db.execute("""CREATE TABLE IF NOT EXISTS aeo_charges(
        site TEXT, day TEXT, batch TEXT, request_id TEXT, micros INTEGER,
        PRIMARY KEY(site, batch, request_id))""")
    spent, last = db.execute("""SELECT coalesce(sum(CASE WHEN day>=? THEN micros ELSE 0 END),0),
        max(day) FROM aeo_charges WHERE site=?""", (today.replace(day=1).isoformat(), site)).fetchone()
    days = 7 if settings.get("aeo_frequency") == "weekly" else 1
    remaining = settings.get("aeo_budget_micros", 0) - spent
    return dict(used_micros=spent, day=today.isoformat(), exhausted=remaining < UNIT_MICROS,
                waiting=bool(last and (today - date.fromisoformat(last)).days < days))


def _reserve(db, site, settings, batch, key):
    # Reserve before I/O. Keep the upper bound if delivery or billing is uncertain.
    status = budget_status(db, site, settings)
    if status["exhausted"]:
        return "Monthly AEO budget reached"
    if status["waiting"] and not db.execute(
            "SELECT 1 FROM aeo_charges WHERE site=? AND day=? AND batch=?",
            (site, status["day"], batch)).fetchone():
        return "Waiting for the next scheduled AEO check"
    db.execute("INSERT INTO aeo_charges VALUES (?,?,?,?,?)", (site, status["day"], batch, key, UNIT_MICROS))


def _settle(site, batch, key, amount):
    with database(_path()) as db:
        if amount is None:
            db.execute("DELETE FROM aeo_charges WHERE site=? AND batch=? AND request_id=?", (site, batch, key))
        else:
            db.execute("UPDATE aeo_charges SET micros=? WHERE site=? AND batch=? AND request_id=?",
                       (amount, site, batch, key))


def run(site, version, questions):
    result = dict(saved=0, new_prospects=0, skipped=0, sessions=0, stopped=None, charged_micros=0, receipts=[])
    batch = uuid4().hex
    for item in questions[:3]:
        # Recheck consent between prompts in case a scheduled batch was paused.
        with database(_path()) as db:
            row = db.execute("SELECT config FROM sweep_settings WHERE site=?", (site,)).fetchone()
            settings = json.loads(row[0]) if row else {}
            _, current = visibility._profile(db, site)
        conn = connection()
        grant = local_grant()
        if grant and settings.get("wallet_binding") != binding(grant):
            result["stopped"] = "Wallet sign-in changed. Reapprove GPT-5 Search in Monitoring."
            break
        if (not (conn or grant) or current != version or not settings.get("enabled") or ENGINE not in settings.get("engines", [])
                or "visibility" not in settings.get("categories", []) or settings.get("visibility_max_cost_micros") != UNIT_MICROS):
            result["stopped"] = "Paid visibility is off or the website changed. Check Monitoring."
            break
        question = item["question"]
        key = _request_id(site, version, question)
        if not settings.get("aeo_budget_micros") or settings.get("aeo_frequency") not in ("daily", "weekly"):
            result["deferred"] = "Approve an AEO budget and frequency before the next search."
            break
        with database(_path()) as db:
            db.execute("BEGIN IMMEDIATE")
            current_settings = db.execute("SELECT config FROM sweep_settings WHERE site=?", (site,)).fetchone()
            _, current = visibility._profile(db, site)
            if current != version or not current_settings or json.loads(current_settings[0]) != settings:
                result["stopped"] = "Monitoring settings changed."
                break
            wait = _reserve(db, site, settings, batch, key)
            if wait:
                result["deferred"] = wait
                break
        result["sessions"] += 1
        try:
            args = {"request_id": key, "prompt": question, "max_cost_micros": UNIT_MICROS}
            if grant:
                reply = asyncio.run(telos_sign_in.call_tool(grant, "collect_chatgpt_visibility", args))
                data = history_sources.payload(reply)
                status = data.get("status", 503) if reply.isError else 200
            else:
                url, headers = conn
                response = httpx.post(url, headers=headers, timeout=125, follow_redirects=False, trust_env=False, json=args)
                status = response.status_code
                data = response.json() if status == 200 else {}
            if status != 200:
                if status in (402, 412, 429, 502):
                    _settle(site, batch, key, None)
                result["stopped"] = {
                    402: "Insufficient Telos credits. Check your balance.",
                    409: "Check the existing Telos receipt before resuming.",
                    412: "Price exceeds the approved maximum.",
                    429: "Telos spending limit reached.",
                    502: "The provider returned no usable answer. No charge.",
                }.get(status, "GPT-5 Search monitoring unavailable. Check Wallet.")
                break
            charge = data["charged_micros"]
            if data["request_id"] != key or type(charge) is not int or not 0 <= charge <= UNIT_MICROS:
                raise ValueError("Unexpected receipt")
            receipt = str(UUID(data["receipt_id"]))
            _settle(site, batch, key, charge)
            result["receipts"].append(receipt)
            result["charged_micros"] += charge
            sample = visibility.Answer(question=question, engine=ENGINE, origin="observed",
                observed_at=datetime.fromisoformat(data["observed_at"]), answer=data["answer"],
                citations=data["citations"], citations_complete=False)
            saved = visibility._record(site, [sample], "telos", version)
            result["saved"] += saved["saved"]
            result["new_prospects"] += saved["new_prospects"]
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            result["stopped"] = "Answer delivery unconfirmed. Check Telos Usage before resuming."
            break
    return result
