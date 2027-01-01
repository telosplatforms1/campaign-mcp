"""SQLite state and an independent worker for local campaign research."""

import json
import sqlite3
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from .oauth import credential_path
from .storage import database, managed_file, sandbox_file
from .research_batch import collect_and_analyze
from .research_sources import CampaignResearchError

EASTERN = "America/Toronto"


def _now():
    return datetime.now(timezone.utc)


def _next_run(now):
    local = now.astimezone(ZoneInfo(EASTERN))
    for day in (local, local + timedelta(days=1)):
        for hour in (11, 16):
            candidate = day.replace(hour=hour, minute=0, second=0, microsecond=0)
            if candidate > local:
                return candidate.astimezone(timezone.utc).timestamp()
    raise AssertionError("No next campaign research time")


def _path():
    return sandbox_file() or credential_path("research").with_suffix(".sqlite3")


def _retire_setup_jobs(db):
    """Remove only defaults installed by the old local website provisioner."""
    if managed_file() or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sweep_settings'").fetchone():
        return
    legacy = """SELECT site,config FROM sweep_settings
                WHERE json_extract(config,'$.automatic')=1
                AND json_extract(config,'$.profile_version') IS NOT NULL
                AND json_extract(config,'$.monitoring_opt_in') IS NULL"""
    if not db.execute(legacy).fetchone():
        return
    from .monitoring import SECTIONS
    db.execute("BEGIN IMMEDIATE")
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for site, raw in db.execute(legacy).fetchall():
        config = json.loads(raw)
        previous_source = config["source"]
        # Board saves set connected_reports=False. Keep edited checks and paid approvals.
        implicit = (config.get("connected_reports") is True and not config.get("engines")
                    and not config.get("platforms") and not config.get("aeo_budget_micros")
                    and set(config["categories"]) == set(SECTIONS))
        if implicit:
            config.update(enabled=False, source="public", automatic=False, connected_reports=False)
            db.execute("UPDATE sweep_settings SET due=NULL,request=NULL,lease=NULL,expires=NULL WHERE site=?", (site,))
        config["monitoring_opt_in"] = config["enabled"]
        db.execute("UPDATE sweep_settings SET config=? WHERE site=?", (json.dumps(config), site))
        if "comparison_automation" in tables:
            db.execute("UPDATE comparison_automation SET client='',lease=0 WHERE site=? AND client=?",
                       (site, previous_source))
        if "autopilot" in tables:
            from . import autopilot
            state = autopilot._load(db, site)
            settings = state["settings"] or {}
            if (state["enabled"] and settings.get("mode") == "advisory"
                    and settings.get("objective", "").startswith("Test the strongest buyer question for ")
                    and settings.get("channels") == ["google"] and not float(settings["monthly"])
                    and sum(h["action"] == "configured" for h in state["history"]) <= 1):
                state.update(enabled=False, due=None, lease=None, expires=None)
                autopilot._save(db, state)
    db.commit()


@contextmanager
def _db():
    with database(_path()) as connection:
        connection.row_factory = sqlite3.Row
        _retire_setup_jobs(connection)
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'research_topics'").fetchone():
            yield connection
            return
        connection.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS research_topics (
                topic TEXT PRIMARY KEY NOT NULL,
                checkpoints TEXT NOT NULL DEFAULT '{}',
                next_run REAL NOT NULL,
                lease_until REAL,
                lease_id TEXT,
                manual_status TEXT,
                manual_requested_at REAL,
                manual_result TEXT
            );
            CREATE TABLE IF NOT EXISTS opportunities (
                id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                summary TEXT NOT NULL,
                detected_at REAL NOT NULL,
                sources TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS opportunities_recent ON opportunities (topic, detected_at DESC);
        """)
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'monitor'").fetchone():
            if connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'manual_research'").fetchone():
                connection.execute("""
                    INSERT INTO research_topics
                        (topic, checkpoints, next_run, manual_status, manual_requested_at, manual_result)
                    SELECT topic, checkpoints, next_run,
                           CASE status WHEN 'running' THEN 'queued' ELSE status END, requested_at, result
                    FROM monitor LEFT JOIN manual_research USING (singleton)
                """)
                connection.execute("DROP TABLE manual_research")
            else:
                # Early single-topic profiles predate the manual request queue.
                connection.execute("""
                    INSERT INTO research_topics (topic, checkpoints, next_run)
                    SELECT topic, checkpoints, next_run FROM monitor
                """)
            connection.execute("DROP TABLE monitor")
        connection.commit()
        yield connection


def _topics(db, topic=None):
    if topic is not None:
        return db.execute("SELECT * FROM research_topics WHERE topic = ?", (topic,)).fetchall()
    return db.execute("SELECT * FROM research_topics ORDER BY topic").fetchall()


def _iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def _topic_info(row):
    info = {
        "topic": row["topic"], "next_run_at": _iso(row["next_run"]),
        "last_success_by_source": json.loads(row["checkpoints"]),
    }
    if "client" in row.keys() and row["client"]:
        info["source"] = row["client"]
    if managed_file() and row["manual_status"]:
        info["manual_run"] = {
            "status": row["manual_status"], "requested_at": _iso(row["manual_requested_at"]),
            **json.loads(row["manual_result"] or "{}"),
        }
    return info


def _info(rows, topic=None):
    storage = {"storage": "telos"} if managed_file() else {"storage": "local", "database_path": str(_path())}
    topics = [_topic_info(row) for row in rows]
    selected = next((item for item in topics if item["topic"] == topic), None)
    if selected is None and len(topics) == 1:
        selected = topics[0]
    return {
        **storage, "topic": None, "timezone": EASTERN, "local_times": ["11:00", "16:00"],
        "next_run_at": min((item["next_run_at"] for item in topics), default=None),
        "last_success_by_source": {}, **(selected or {}), "topics": topics,
    }


def save_topic(topic, source=None):
    with _db() as db:
        db.execute("""
            INSERT INTO research_topics (topic, next_run) VALUES (?, ?)
            ON CONFLICT (topic) DO NOTHING
        """, (topic, _next_run(_now())))
        if source is not None:
            if "client" not in {r[1] for r in db.execute("PRAGMA table_info(research_topics)")}:
                db.execute("ALTER TABLE research_topics ADD COLUMN client TEXT")
            db.execute("UPDATE research_topics SET client=? WHERE topic=?", (source, topic))
        return _info(_topics(db), topic)


def request_research_now(topic=None):
    now = _now().timestamp()
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        rows = _topics(db, topic)
        if not rows:
            raise CampaignResearchError("Save the campaign research topic before requesting a run.")
        requests = []
        for row in rows:
            running = (row["lease_until"] or 0) > now
            requests.append({
                "status": "running" if running else "queued",
                "topic": row["topic"], "next_run_at": _iso(row["next_run"]),
            })
            db.execute("""
                UPDATE research_topics SET manual_status = 'queued', manual_requested_at = ?, manual_result = NULL
                WHERE topic = ? AND manual_status IS NOT 'queued' AND COALESCE(lease_until, 0) <= ?
            """, (now, row["topic"], now))
        if len(requests) == 1:
            return requests[0]
        status = "queued" if any(item["status"] == "queued" for item in requests) else "running"
        return {"status": status, "topics": requests}


def get_topic():
    with _db() as db:
        return _info(_topics(db))


def get_opportunities(since, until, limit, topic=None):
    with _db() as db:
        result = _info(_topics(db, topic))
        topic_filter = " AND o.topic = ?" if topic is not None else ""
        params = [since.timestamp() if since else float("-inf"), until.timestamp() if until else float("inf")]
        if topic is not None:
            params.append(topic)
        findings = db.execute("""
            SELECT o.* FROM opportunities AS o JOIN research_topics AS t ON t.topic = o.topic
            WHERE detected_at >= ? AND detected_at < ?
        """ + topic_filter + " ORDER BY detected_at DESC, id LIMIT ?", (*params, limit + 1)).fetchall()
        result["opportunities"] = [
            {**dict(item), "detected_at": _iso(item["detected_at"]), "sources": json.loads(item["sources"])}
            for item in findings[:limit]
        ]
        result["has_more"] = len(findings) > limit
        if topic is None:
            from . import monitoring
            reports = monitoring.latest(db, *params[:2], limit)
            if reports:
                result["monitoring"] = reports
        return result


def _client_batch(client, topic, now):
    from . import subscription
    findings = subscription.search(client, {"topics": [topic], "categories": ["research"], "date": str(now.date())})
    return dict(successful_sources=[client], source_errors=[],
                candidates=[dict(kind="web_lead", title=f["title"], summary=f["detail"], evidence_ids=[i])
                            for i, f in enumerate(findings)],
                evidence=[dict(source=client, title=f["title"], url=f["url"], date=f["date"]) for f in findings])


def _store(db, topic, candidates, existing, evidence, now, *, client=False):
    by_id = {row["id"]: dict(row) for row in existing}
    by_title = {(row["kind"], row["title"].casefold()): row for row in by_id.values()}
    saved = 0
    for item in candidates:
        kind, title, summary = item.get("kind"), item.get("title"), item.get("summary")
        allowed = ("web_lead",) if client else ("recurring_question", "confirmed_event")
        if kind not in allowed or not isinstance(title, str) or not isinstance(summary, str):
            continue
        title = title.strip()[:250]
        indices = item.get("evidence_ids")
        if not title or not summary.strip() or not isinstance(indices, list):
            continue
        sources = {}
        for index in indices:
            if type(index) is int and 0 <= index < len(evidence):
                source = {key: value for key, value in evidence[index].items() if key != "excerpt"}
                sources[source["url"]] = source
        if len(sources) < (2 if kind == "recurring_question" else 1):
            continue
        existing_id = item.get("existing_id")
        match = by_id.get(existing_id) if isinstance(existing_id, str) else None
        if match is None or match["kind"] != kind:
            match = by_title.get((kind, title.casefold()))
        if match:
            merged = {source["url"]: source for source in json.loads(match["sources"])}
            merged.update(sources)
            match["sources"] = json.dumps(list(merged.values())[-30:])
            db.execute("UPDATE opportunities SET sources = ? WHERE id = ?",
                       (match["sources"], match["id"]))
            continue
        finding_id = uuid4().hex
        links = json.dumps(list(sources.values())[:30])
        db.execute("INSERT INTO opportunities VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (finding_id, topic, kind, title, summary.strip()[:3000], now.timestamp(), links))
        by_title[(kind, title.casefold())] = {"id": finding_id, "kind": kind, "sources": links}
        saved += 1
    return saved


def _finish_run(db, topic, lease, now, manual, result):
    released = db.execute("""
        UPDATE research_topics SET lease_until = NULL, lease_id = NULL,
            next_run = CASE WHEN next_run <= ? THEN ? ELSE next_run END
        WHERE topic = ? AND lease_id = ?
    """, (now.timestamp(), _next_run(_now()), topic, lease)).rowcount
    if released and manual:
        status = "completed" if result and result["successful_sources"] else "failed"
        db.execute("UPDATE research_topics SET manual_status = ?, manual_result = ? WHERE topic = ?",
                   (status, json.dumps(result) if result is not None else None, topic))


def run_local_clients():
    """Only opted-in subscription jobs. Never initiate provider billing from the board."""
    if managed_file() or not _path().exists():
        return
    from . import distribution
    distribution.run_due(clients_only=True)
    with _db() as db:
        topics = [r["topic"] for r in _topics(db) if "client" in r.keys() and r["client"] in ("codex", "claude")
                  and (r["next_run"] <= _now().timestamp() or r["manual_status"] in ("queued", "running"))]
    for topic in topics:
        _run_topic(topic, True, collect_and_analyze, clients_only=True)


def run_search(*, due_only=False, fetch=collect_and_analyze, topic=None, monitoring_only=False):
    from . import monitoring, autopilot
    if monitoring_only:
        reports = monitoring.run_due()
        if not managed_file():
            autopilot.run_due()
        return reports
    if not due_only or topic is not None:
        return _search_topics(due_only, fetch, topic)
    try:
        result = _search_topics(due_only, fetch, topic)
    finally:
        sweeps = monitoring.run_due()
        if not managed_file():
            autopilot.run_due()
    if sweeps:
        return {**(result or {"saved": 0, "source_errors": [], "successful_sources": []}), "reports": sweeps}
    return result


def _search_topics(due_only, fetch, topic):
    with _db() as db:
        topics = [row["topic"] for row in _topics(db, topic)]
    if due_only and topic is None:
        from . import distribution
        distribution.run_due()
    if not topics and not due_only:
        raise CampaignResearchError("Save the campaign research topic before requesting a run.")
    results = []
    for saved_topic in topics:
        result = _run_topic(saved_topic, due_only, fetch)
        if result is not None:
            results.append({"topic": saved_topic, **result})
    if not results:
        return None
    if len(topics) == 1:
        return results[0]
    return {
        "topics": results,
        "saved": sum(item["saved"] for item in results),
        "successful_sources": sorted({source for item in results for source in item["successful_sources"]}),
        "source_errors": [f"{item['topic']}: {error}" for item in results for error in item["source_errors"]],
    }


def _run_topic(topic, due_only, fetch, *, clients_only=False):
    now = _now()
    lease = uuid4().hex
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM research_topics WHERE topic = ?", (topic,)).fetchone()
        if clients_only and (not row or row["client"] not in ("codex", "claude")):
            return None
        manual = row["manual_status"] in {"queued", "running"}
        if (due_only and not manual and row["next_run"] > now.timestamp()) or (row["lease_until"] or 0) > now.timestamp():
            return None
        checkpoints = json.loads(row["checkpoints"])
        existing = db.execute(
            "SELECT id, kind, title, sources FROM opportunities WHERE topic = ? ORDER BY detected_at DESC LIMIT 100",
            (topic,),
        ).fetchall()
        db.execute("UPDATE research_topics SET lease_until = ?, lease_id = ? WHERE topic = ?",
                   ((now + timedelta(minutes=8)).timestamp(), lease, topic))
        if manual:
            db.execute("UPDATE research_topics SET manual_status = 'running' WHERE topic = ?", (topic,))

    try:
        client = row["client"] if "client" in row.keys() and row["client"] in ("codex", "claude") else None
        batch = _client_batch(client, topic, now) if client else fetch(topic, checkpoints, now, [
            {key: record[key] for key in ("id", "kind", "title")} for record in existing
        ])
        successful = batch["successful_sources"]
        checkpoints.update({source: now.isoformat() for source in successful})
        with _db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM research_topics WHERE topic = ? AND lease_id = ?", (topic, lease)).fetchone():
                return None
            saved = _store(db, topic, batch["candidates"], existing, batch["evidence"], now, client=bool(client))
            result = {"saved": saved, "successful_sources": successful, "source_errors": batch["source_errors"]}
            db.execute("UPDATE research_topics SET checkpoints = ? WHERE topic = ?", (json.dumps(checkpoints), topic))
            _finish_run(db, topic, lease, now, manual, result)
    except CampaignResearchError as error:
        result = {"saved": 0, "successful_sources": [], "source_errors": [str(error)]}
        with _db() as db:
            _finish_run(db, topic, lease, now, manual, result)
    except Exception:
        with _db() as db:
            _finish_run(db, topic, lease, now, manual, None)
        raise
    return result


def run_worker():
    from . import reddit_watch, routines
    reddit_watch.start()
    routines.start()
    print(f"Watching local campaign research schedule in {_path()}", file=sys.stderr, flush=True)
    while True:
        try:
            if (result := run_search(due_only=True)) is not None:
                print(json.dumps(result), flush=True)
        except CampaignResearchError as error:
            print(str(error), file=sys.stderr, flush=True)
        except Exception as error:
            print(f"Research pass failed ({type(error).__name__}). Will retry.", file=sys.stderr, flush=True)
        time.sleep(30)
