"""Local backlink research. The caller inspects public pages, never the server."""

import json
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, HttpUrl, validate_call

from .local_research import _path
from .storage import database

Channel = Literal["journalist", "competitor", "roundup", "mention", "directory", "guest", "citation"]


def _website(value):
    if isinstance(value, str) and "://" not in value:
        value = value.strip()
        if "." not in value.split("/", 1)[0] or "@" in value.split("/", 1)[0]:
            raise ValueError("Supply a public domain or URL without credentials.")
        return "https://" + value
    return value


Website = Annotated[HttpUrl, BeforeValidator(_website)]


def _url(value):
    parts = urlsplit(str(HttpUrl(value)))
    if parts.username is not None or parts.password is not None:
        raise ValueError("Use public URLs without credentials.")
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in {"gclid", "fbclid"}]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def _host(value):
    return urlsplit(_url(value)).hostname.rstrip(".").removeprefix("www.")


def _belongs(host, site):
    return host == site or host.endswith("." + site)


def own_citations(site, citations):
    return [url for url in citations if _belongs(_host(url), site)]


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: HttpUrl
    channel: Channel
    evidence: str = Field(min_length=1, max_length=1200)
    check: Literal["prospect", "found", "absent", "unavailable"] = "prospect"
    target: HttpUrl | None = None
    rel: str | None = Field(default=None, max_length=120)
    deadline: AwareDatetime | None = None
    visits: int | None = Field(default=None, ge=0, description="Attributed visits in the last 30 days")
    review: Literal["open", "shortlisted", "dismissed"] | None = None


def _prepare(db):
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS backlink_pages (
        site TEXT, source TEXT, host TEXT, channel TEXT, evidence TEXT, review TEXT,
        state TEXT, target TEXT, rel TEXT, deadline TEXT, visits INTEGER, visits_as_of TEXT,
        first_seen TEXT, updated TEXT, checked TEXT, last_check TEXT,
        PRIMARY KEY(site, source))""")
    db.execute("""CREATE TABLE IF NOT EXISTS backlink_changes (
        site TEXT, source TEXT, event TEXT, recorded TEXT, target TEXT)""")


def _record(db, site, item, now):
    source = _url(item.source)
    host = _host(source)
    if _belongs(host, site):
        raise ValueError("A referring page must be outside the tracked site.")
    target = _url(item.target) if item.target else None
    if item.check == "found":
        if not target or not _belongs(_host(target), site):
            raise ValueError("Supply the observed destination on the tracked site.")
    elif target or item.rel is not None:
        raise ValueError("Only found links have destinations and rel attributes.")
    old = db.execute("SELECT * FROM backlink_pages WHERE site=? AND source=?", (site, source)).fetchone()
    row = dict(old) if old else dict(site=site, source=source, host=host, first_seen=now,
                                    state="prospect", review="open", last_check=None, checked=None,
                                    target=None, rel=None, visits=None, visits_as_of=None, deadline=None)
    before = row["state"]
    previous_target = row["target"]
    row.update(channel=item.channel, evidence=item.evidence, updated=now, review=item.review or row["review"])
    if item.deadline:
        row["deadline"] = item.deadline.astimezone(timezone.utc).isoformat()
    if item.visits is not None:
        row.update(visits=item.visits, visits_as_of=now)
    if item.check != "prospect":
        row.update(last_check=item.check, checked=now)
    if item.check == "found":
        row.update(state="live", target=target, rel=item.rel)
    elif item.check == "absent" and before == "live":
        row.update(state="lost", target=None, rel=None)
    if before != row["state"]:
        event = "recovered" if before == "lost" else "gained" if target else "lost"
        db.execute("INSERT INTO backlink_changes VALUES (?,?,?,?,?)",
                   (site, source, event, now, target or previous_target))
    db.execute("""INSERT OR REPLACE INTO backlink_pages VALUES (
        :site,:source,:host,:channel,:evidence,:review,:state,:target,:rel,:deadline,
        :visits,:visits_as_of,:first_seen,:updated,:checked,:last_check)""", row)
    return row


@validate_call
def record_backlink_observations(website: Website, observations: list[Observation]) -> dict:
    """Save 1–100 public prospects or page checks atomically. Use found only for an inspected direct
    link and absent only after inspecting a complete page. Blocked pages are unavailable. Never
    include private reporter details. Supply review to shortlist or dismiss a source."""
    if not 1 <= len(observations) <= 100:
        raise ValueError("Supply 1–100 observations.")
    site = _host(website)
    now = datetime.now(timezone.utc).isoformat()
    with database(_path()) as db:
        _prepare(db)
        db.execute("BEGIN IMMEDIATE")
        if len({_url(item.source) for item in observations}) != len(observations):
            raise ValueError("Combine observations for the same source page.")
        rows = [_record(db, site, item, now) for item in observations]
    return {"site": site, "saved": len(rows), "states": dict(Counter(row["state"] for row in rows))}


@validate_call
def backlink_report(website: Website, limit: int = 50, offset: int = 0) -> dict:
    """List review items by deadline, then tracked pages. Counts cover all pages, including dismissed
    and expired ones. Live means last confirmed. Recheck unavailable pages. Visits are per-page snapshots."""
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("Use limit 1–100 and a nonnegative offset.")
    site = _host(website)
    now = datetime.now(timezone.utc).isoformat()
    with database(_path()) as db:
        _prepare(db)
        db.execute("BEGIN")
        totals = db.execute("""SELECT count(*) AS pages, count(*) FILTER(WHERE state='live') AS live,
            count(DISTINCT host) FILTER(WHERE state='live') AS referring_hosts,
            count(*) FILTER(WHERE state='lost') AS lost,
            count(*) FILTER(WHERE last_check='unavailable') AS unavailable,
            count(*) FILTER(WHERE state='prospect' AND review!='dismissed'
                AND (deadline IS NULL OR deadline>?)) AS actionable
            FROM backlink_pages WHERE site=?""", (now, site)).fetchone()
        from .visibility import citation_priority
        sources = citation_priority(db, site)
        priority = {item["url"]: item for item in sources}
        db.create_function("engine_count", 1, lambda url: len(priority[url]["engines"]) if url in priority else 0)
        db.create_function("answer_count", 1, lambda url: priority[url]["answers"] if url in priority else 0)
        pages = db.execute("""SELECT *, engine_count(source) AS citing_engines_30d,
            answer_count(source) AS cited_answers_30d, CASE WHEN review='dismissed' THEN 'dismissed'
            WHEN state!='prospect' THEN 'monitor'
            WHEN deadline<=? THEN 'expired' ELSE 'review' END AS queue
            FROM backlink_pages WHERE site=? ORDER BY queue='review' DESC, deadline IS NULL,
            deadline, review='shortlisted' DESC, citing_engines_30d DESC, cited_answers_30d DESC,
            updated DESC, source LIMIT ? OFFSET ?""",
                           (now, site, limit, offset)).fetchall()
        changes = db.execute("""SELECT * FROM backlink_changes WHERE site=?
            ORDER BY rowid DESC LIMIT 50""", (site,)).fetchall()
        return {"site": site, **dict(totals), "items": [dict(p) for p in pages],
                "has_more": offset + len(pages) < totals["pages"], "recent_changes": [dict(c) for c in changes]}


@validate_call
def backlink_search_plan(website: Website, brand: str, competitors: list[str], topics: list[str]) -> dict:
    """Build public search queries and a recheck queue for a research agent. Search with the
    client's web tool, inspect pages and save evidence with record_backlink_observations."""
    if not brand.strip() or not topics or any(
        not term.strip() or len(term) > 120 for term in [brand, *competitors, *topics]
    ):
        raise ValueError("Provide a brand and topics of 1–120 characters each.")
    site = _host(website)
    exclude = f" -site:{site}"
    queries = {
        "mention": [f'"{brand}" "{topic}"' + exclude for topic in topics],
        "competitor": [f'"{name}" (comparison OR alternatives OR review)' + exclude for name in competitors],
        "roundup": [f'best "{topic}" tools compared' + exclude for topic in topics],
        "journalist": [f'"{topic}" ("seeking sources" OR "looking for experts")' for topic in topics],
        "guest": [f'"{topic}" "contributor guidelines"' for topic in topics],
        "directory": [f'"{topic}" directory "submit"' for topic in topics],
    }
    with database(_path()) as db:
        _prepare(db)
        rows = db.execute("""SELECT source, channel, state, checked FROM backlink_pages
            WHERE site=? AND review!='dismissed' AND (state!='prospect' OR last_check='unavailable')
            ORDER BY checked, source LIMIT 30""", (site,)).fetchall()
        from .visibility import citation_priority
        candidates = {r["source"] for r in db.execute("""SELECT source FROM backlink_pages
            WHERE site=? AND review!='dismissed' AND state='prospect' AND (deadline IS NULL OR deadline>?)""",
            (site, datetime.now(timezone.utc).isoformat()))}
        return {"site": site, "queries": queries, "recheck": [dict(row) for row in rows],
                "cited_prospects": [p for p in citation_priority(db, site) if p["url"] in candidates][:20]}
