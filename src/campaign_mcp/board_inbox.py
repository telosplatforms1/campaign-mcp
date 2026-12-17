"""Private HARO routes mounted under the campaign app's existing local access checks."""

import json
import sqlite3
import sys
import threading
import weakref
from datetime import datetime, timedelta
from contextlib import closing

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.routing import Mount, Route

from . import haro
from .local_research import _path


def site_profiles():
    """Read website setup from existing profiles, including pre-preference databases."""
    path = _path()
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='distribution_sites'").fetchone():
            return []
        result = []
        preferences = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='distribution_preferences'").fetchone():
            preferences = dict(db.execute("SELECT site, approach FROM distribution_preferences"))
        for site, raw, daily, haro in db.execute(
                "SELECT site, profile, due IS NOT NULL, haro FROM distribution_sites ORDER BY site"):
            profile = json.loads(raw) if raw else {}
            result.append({"site": site, "brand": profile.get("brand", ""), "approach": preferences.get(site),
                           "daily": bool(daily), "haro": haro,
                           "topics": profile.get("topics", []), "competitors": profile.get("competitors", [])})
        return result


def profiles():
    return [{"site": row["site"], "topics": list(dict.fromkeys(row["topics"] + row["competitors"]))}
            for row in site_profiles()]


_inboxes = weakref.WeakValueDictionary()


def feed_counts(topics, now):
    """Only the running local board can use its connected feed. No email or private text is saved."""
    inbox = _inboxes.get(str(_path()))
    if not inbox or not inbox.feed or inbox.feed.status != "connected":
        return None
    code, response = inbox.post("/feed/refresh", b"", "")
    if code != 200:
        return None
    matches = urgent = 0
    for item in response["items"]:
        text = (item.get("title", "") + " " + item.get("body", "")).casefold()
        if not any(topic.casefold() in text for topic in topics):
            continue
        due = datetime.fromisoformat(item["due"]) if item.get("due") else None
        if not due or due > now:
            matches += 1
            urgent += int(bool(due and due <= now + timedelta(days=1)))
    return matches, urgent


def routes(default_topics=()):
    # No plugin initialization, consent, or mailbox access when opening Campaigns.
    inbox = None
    lock = threading.Lock()

    def session():
        nonlocal inbox
        with lock:
            if inbox is None:
                mac = sys.platform == "darwin"
                inbox = haro.Inbox({"source": "Apple Mail" if mac else ""},
                                   haro.apple_mail if mac else None, haro.installed_feed())
            _inboxes[str(_path())] = inbox
            return inbox

    async def asset(request: Request):
        name = "/" + request.path_params.get("name", "")
        if name not in haro.ASSETS:
            return PlainTextResponse("Not found", status_code=404)
        path, mime = haro.ASSETS[name]
        return FileResponse(haro.ROOT / path, media_type=mime)

    async def callback(request: Request):
        if inbox is None:
            return PlainTextResponse("Start sign-in from the inbox.", status_code=400)
        status, note = await run_in_threadpool(inbox.finish, request.url.query)
        return PlainTextResponse(note, status_code=status)

    def post(path, raw, redirect):
        status, result = session().post(path, raw, redirect)
        if path == "/config":
            try:
                sites = profiles()
            except (OSError, sqlite3.Error, ValueError):
                sites = []  # An unavailable research database must not block digest import.
            from .automation import comments
            suggestions = {s["site"]: comments(s["site"]) for s in sites if s["topics"]}
            if any(suggestions.values()):
                result["comments"] = suggestions
            current = sites[0] if len(sites) == 1 else {}
            result.update(sites=sites, site=current.get("site", ""),
                          topics=current.get("topics") or list(default_topics))
        return JSONResponse(result, status_code=status)

    async def action(request: Request):
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > haro.LIMIT:
                return JSONResponse({"error": "Use a digest under 3 MB."}, status_code=413)
            raw.extend(chunk)
        redirect = str(request.url_for("haro_callback"))
        return await run_in_threadpool(post, "/" + request.path_params["name"], bytes(raw), redirect)

    return Mount("/haro", routes=[
        Route("/reader.html", asset),
        Route("/oauth/callback", callback, name="haro_callback"),
        Route("/{name:path}", action, methods=["POST"]),
        Route("/{name:path}", asset, methods=["GET"]),
    ])
