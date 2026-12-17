"""Opt-in ChatGPT monitoring through the hosted worker or an authorized local wallet."""
import asyncio
from hashlib import sha256
import json
import os
from datetime import datetime
from urllib.parse import urlsplit
from uuid import UUID, uuid5, NAMESPACE_URL

import httpx

from . import visibility, telos_sign_in, history_sources
from .local_research import _path
from .storage import managed_file, database

ENGINE = "ChatGPT Search via Telos | en-CA"
UNIT_MICROS = 1500
LABEL = "ChatGPT AEO requires a paid Telos integration because Bright Data charges for API calls. Public questions cost up to US$0.0015 per completed answer, at cost. Up to $0.0045 per batch from Wallet."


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


def run(site, version, questions):
    result = dict(saved=0, new_prospects=0, skipped=0, sessions=0, stopped=None, charged_micros=0, receipts=[])
    for item in questions:
        # Recheck consent between prompts in case a scheduled batch was paused.
        with database(_path()) as db:
            row = db.execute("SELECT config FROM sweep_settings WHERE site=?", (site,)).fetchone()
            settings = json.loads(row[0]) if row else {}
            _, current = visibility._profile(db, site)
        conn = connection()
        grant = local_grant()
        if grant and settings.get("wallet_binding") != binding(grant):
            result["stopped"] = "Wallet sign-in changed. Reapprove ChatGPT in Monitoring."
            break
        if (not (conn or grant) or current != version or not settings.get("enabled") or ENGINE not in settings.get("engines", [])
                or "visibility" not in settings.get("categories", []) or settings.get("visibility_max_cost_micros") != UNIT_MICROS):
            result["stopped"] = "Paid visibility is off or the website changed. Check Monitoring."
            break
        question = item["question"]
        key = _request_id(site, version, question)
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
                result["stopped"] = {
                    402: "Insufficient Telos credits. Check your balance.",
                    409: "Check the existing Telos receipt before resuming.",
                    412: "Price exceeds the approved maximum.",
                    429: "Telos spending limit reached.",
                    502: "The provider returned no usable answer. No charge.",
                }.get(status, "ChatGPT monitoring unavailable. Check Wallet.")
                break
            charge = data["charged_micros"]
            if data["request_id"] != key or type(charge) is not int or not 0 <= charge <= UNIT_MICROS:
                raise ValueError("Unexpected receipt")
            receipt = str(UUID(data["receipt_id"]))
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
