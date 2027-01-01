"""Owner-scoped HARO workflow. Keep original mail and answers out of DF storage."""
import base64
import logging
import os
import sqlite3
from datetime import datetime
from time import time

import httpx

from . import designs, haro_digest
from .storage import database, managed_file
from .subscription import humanizer_review

log = logging.getLogger(__name__)


def delivery_enabled():
    return os.getenv("DF_HARO_DELIVERY_ENABLED") == "1"


def setup(db, site, daily, *, retry=False):
    db.execute("""CREATE TABLE IF NOT EXISTS haro_settings(
        site TEXT PRIMARY KEY, signature TEXT, approved INTEGER DEFAULT 0, mailbox TEXT,
        pending REAL, status TEXT DEFAULT 'Queued')""")
    db.execute("""CREATE TABLE IF NOT EXISTS haro_threads(
        key TEXT PRIMARY KEY, site TEXT, thread TEXT UNIQUE, message TEXT, state TEXT, expires REAL)""")
    db.execute("INSERT OR IGNORE INTO haro_settings(site,pending) VALUES (?,0)", (site,))
    if retry:
        queue(db, site)
    if not delivery_enabled():
        return "HARO delivery is paused."
    if not daily:
        return "Enable daily discovery to run HARO."
    return db.execute("SELECT status FROM haro_settings WHERE site=?", (site,)).fetchone()[0]


def disable(db, site):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='haro_settings'").fetchone():
        db.execute("DELETE FROM haro_settings WHERE site=?", (site,))
        db.execute("DELETE FROM haro_threads WHERE site=? AND state IN ('signature','approved','posting','open','unknown_dm')", (site,))


def queue(db, site):
    db.execute("UPDATE haro_settings SET pending=0,status='Queued' WHERE site=? AND pending IS NULL", (site,))


def call(action, **payload):
    if not delivery_enabled():
        raise ValueError("HARO delivery is paused.")
    from .telos_visibility import connection
    target = connection("HARO")
    if not target:
        raise ValueError("HARO service unavailable")
    url, headers = target
    result = httpx.post(url, headers=headers, json=dict(action=action, **payload),
                        trust_env=False, timeout=100)
    result.raise_for_status()
    return result.json()


def _active(db, site):
    return db.execute("""SELECT h.* FROM haro_settings h JOIN distribution_sites d USING(site)
        WHERE site=? AND d.haro='galileo' AND d.due IS NOT NULL""", (site,)).fetchone()


def run_pending():
    if not delivery_enabled():
        return
    path = managed_file()
    if not path:
        return
    with database(path) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='haro_settings'").fetchone():
            return
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        job = db.execute("""SELECT h.* FROM haro_settings h JOIN distribution_sites d USING(site)
            WHERE h.pending<=? AND d.haro='galileo' AND d.due IS NOT NULL ORDER BY pending LIMIT 1""",
                         (time(),)).fetchone()
        if not job:
            return
        site = job["site"]
        lease = time() + 1800
        db.execute("UPDATE haro_settings SET pending=?,status='Checking HARO' WHERE site=?", (lease, site))
        db.execute("DELETE FROM haro_threads WHERE expires < ?", (time()-30*86400,))
    try:
        status = _run(job)
    except Exception as exc:
        log.warning("HARO check failed (%s)", type(exc).__name__)
        status = "Could not finish the HARO check. Verify Galileo connections and retry."
    with database(path) as db:
        db.execute("UPDATE haro_settings SET pending=NULL,status=? WHERE site=? AND pending=?",
                   (status, site, lease))


def _notify(site, key, text, message=None, expires=None):
    state = "open" if message else "signature"
    with database(managed_file()) as db:
        db.execute("BEGIN IMMEDIATE")
        if not _active(db, site) or not db.execute(
                "INSERT OR IGNORE INTO haro_threads VALUES(?,?,NULL,?,'posting',?)",
                (key, site, message, expires)).rowcount:
            return False
    try:
        result = call("dm", text=text, signature=message is None)
    except Exception:
        # The DM may already exist. Do not repeat an uncertain post.
        with database(managed_file()) as db:
            db.execute("UPDATE haro_threads SET state='unknown_dm' WHERE key=? AND state='posting'", (key,))
        raise
    with database(managed_file()) as db:
        if not result.get("thread"):
            db.execute("DELETE FROM haro_threads WHERE key=? AND state='posting'", (key,))
            raise ValueError("DM failed")
        db.execute("UPDATE haro_threads SET thread=?,state=? WHERE key=? AND state='posting'",
                   (result["thread"], state, key))
    return True


def _model(task, data):
    return call("model", task=task, data=data)


def _run(job):
    site = job["site"]
    profile = designs._profile_documents(site, include_visibility=False)["documents"]
    facts = {k: profile[k]["content"][:10000] for k in
             ("WEBSITE.md", "PRODUCT.md", "BRAND.md", "CLIENTS.md") if k in profile}
    if not facts:
        return "Complete the website audit first."
    inbox = call("inbox")
    if inbox.get("issue"):
        return inbox["issue"]
    mailbox = inbox["mailbox"]
    if job["mailbox"] and mailbox != job["mailbox"]:
        return "Gmail account changed. Turn HARO off and enable it again to approve a new signature."
    if not job["approved"]:
        if job["signature"]:
            with database(managed_file()) as db:
                if db.execute("SELECT 1 FROM haro_threads WHERE key=?", ("signature:"+site,)).fetchone():
                    return "Check your Galileo Slack DM for signature approval."
        draft = _model("Write a short public expert bio and email signature using the company, "
                       "role, name, site and contact email. Omit unknown facts. Return JSON with "
                       "a signature string. " + humanizer_review("the signature"),
                       dict(site=site, files=facts, email=mailbox))["signature"].strip()
        if not draft or len(draft) > 800:
            raise ValueError("Invalid signature")
        with database(managed_file()) as db:
            db.execute("UPDATE haro_settings SET signature=?,mailbox=? WHERE site=?",
                       (draft, mailbox, site))
        _notify(site, "signature:"+site, f"HARO signature for {site}\n\n{draft}\n\n"
                "Reply Approve to use this signature, or reply with Signature followed by your corrected signature to approve that version. "
                "Each reply in a separate HARO question thread will email that reporter through Gmail.")
        return "Approve the signature in your Galileo Slack DM."
    if not inbox["messages"]:
        return "No recent HARO digests found. Check the subscription for your linked Gmail account."
    with database(managed_file()) as db:
        seen = {r[0] for r in db.execute("SELECT key FROM haro_threads")}
    candidates = {}
    for message in inbox["messages"]:
        for q in _questions(message):
            if q["id"] not in seen:
                candidates[q["id"]] = (message["id"], q)
    items = list(candidates.values())
    sent = 0
    for start in range(0, len(items), 12):
        batch = items[start:start+12]
        questions = [{k: q[k] for k in ("title", "body", "rules", "outlet")} for _, q in batch]
        matches = _model("Compare each request to the documented expertise and qualifications. "
                         "Topic overlap alone is insufficient. Return JSON {matches:[{index:0,human:true}]} "
                         "using zero-based indices for relevant requests only. Set human true for any "
                         "restriction on AI writing or uncertainty about restrictions. Do not draft answers.",
                         dict(files=facts, questions=questions))["matches"]
        for i, (message_id, q) in enumerate(batch):
            match = next((m for m in matches if type(m.get("index")) is int and m["index"] == i), None)
            if not match:
                continue
            expires = datetime.fromisoformat(q["due"]).timestamp()
            if expires <= time():
                continue
            text = (f"HARO · {site} · {q['outlet'] or 'Anonymous outlet'}\n"
                    f"{q['title']}\nDue {q['when']}\n\n{q['body']}\n{q['rules']}\n\n")
            if q["human"] or match.get("human") is not False:
                text += "Human answer required. Write your own response."
            else:
                answer = _model("Draft a concise answer using only verified public facts. No invented "
                                "personal experience, private details or signature. Follow the reporter’s "
                                "limits. Return JSON with an answer string. " + humanizer_review("the answer"),
                                dict(files=facts, question=questions[i]))["answer"]
                text += "Suggested reply\n" + answer
            text += f"\n\nReply in this thread to email your exact words with your approved {site} signature."
            sent += _notify(site, q["id"], text, message_id, expires)
    return f"Sent {sent} new HARO questions to Slack."


def _questions(message):
    raw = base64.urlsafe_b64decode(message["raw"])
    for q in haro_digest.decode(raw, automatic=True):
        if q["address"] and q["due"] and datetime.fromisoformat(q["due"]).timestamp() > time():
            yield q


def handle_thread(thread: str, action: str, replacement: str = "") -> dict:
    """Private Galileo callback. Only the signed Slack event handler supplies these values."""
    path = managed_file()
    denied = {"notice": "Nothing sent. This HARO thread is inactive or has expired."}
    if not path or not delivery_enabled():
        return denied
    with database(path) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='haro_threads'").fetchone():
            return denied
        row = db.execute("SELECT * FROM haro_threads WHERE thread=?", (thread,)).fetchone()
        if not row or not (job := _active(db, row["site"])):
            return denied
        if action in ("sent", "unknown", "failed"):
            db.execute("UPDATE haro_threads SET state=? WHERE thread=? AND state='sending'", (action, thread))
            return {"recorded": True}
        if action != "claim":
            return denied
        if row["state"] == "signature":
            if replacement.lower() == "approve":
                signature = job["signature"]
            elif replacement.lower().startswith("signature ") and 0 < len(replacement[10:].strip()) <= 800:
                signature = replacement[10:].strip()
            else:
                return {"notice": "Reply Approve or type Signature followed by the exact text to use."}
            db.execute("UPDATE haro_settings SET signature=?,approved=1,pending=0,status='Queued' WHERE site=?",
                       (signature, row["site"]))
            db.execute("UPDATE haro_threads SET state='approved' WHERE thread=?", (thread,))
            return {"notice": "Signature approved. I’ll check for HARO questions now."}
        if row["state"] != "open" or not job["approved"] or row["expires"] <= time():
            return {"notice": "Nothing sent. This question is closed, expired or already processed."}
    # Re-read Gmail after the reply. Never use a recipient or subject supplied by Slack or AI.
    source = call("original", message_id=row["message"])
    if source.get("mailbox") != job["mailbox"]:
        return denied
    q = next((item for item in _questions(source) if item["id"] == row["key"]), None)
    if not q:
        return denied
    with database(path) as db:
        db.execute("BEGIN IMMEDIATE")
        if not _active(db, row["site"]) or not db.execute(
                "UPDATE haro_threads SET state='sending' WHERE thread=? AND state='open' AND expires>?",
                (thread, time())).rowcount:
            return denied
    return dict(address=q["address"], subject=q["title"], signature=job["signature"],
                expires=row["expires"], mailbox=job["mailbox"])
