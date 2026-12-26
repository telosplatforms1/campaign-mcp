"""Saved Ad Performance reports in the board's existing SQLite database."""
import hashlib
import json

from . import drafts, oauth, shared_auth, storage, telos_sign_in


def scope(site, profile):
    if storage.sandbox_file() or telos_sign_in.isolated():
        return None
    approach = profile.get("approach")
    grant = telos_sign_in.grant() if approach != "open_source" else None
    if grant:
        identity = [telos_sign_in.mcp_url(), hashlib.sha256(grant.access_token.encode()).hexdigest()]
    elif approach == "telos":
        return None
    else:
        identity = []
        for provider in shared_auth.PROVIDERS:
            for marker in (provider, "connector-" + provider):
                try:
                    path = oauth.credential_path(marker)
                    stat = path.stat()
                    identity.append((marker, stat.st_ino, stat.st_mtime_ns))
                except FileNotFoundError:
                    pass
    return json.dumps([site, profile.get("brand"), approach, identity])


def read(scope_key, start, end):
    path = drafts.store_path()
    if scope_key is None or not path.exists():
        return None
    with storage.database(path) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='board_performance_snapshots_v1'").fetchone():
            return None
        row = db.execute(
            "SELECT payload FROM board_performance_snapshots_v1 WHERE scope=? AND start=? AND end=?",
            (scope_key, start, end),
        ).fetchone()
        return json.loads(row[0]) if row else None


def save(scope_key, start, end, started_at, report):
    if scope_key is None or "providers" not in report:
        return
    with storage.database(drafts.store_path()) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS board_performance_snapshots_v1 (
                scope TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
                started_at REAL NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(scope, start, end)
            )
        """)
        db.execute("""
            INSERT INTO board_performance_snapshots_v1 VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(scope, start, end) DO UPDATE SET
                payload=excluded.payload, started_at=excluded.started_at
            WHERE excluded.started_at >= board_performance_snapshots_v1.started_at
        """, (scope_key, start, end, started_at, json.dumps(report)))
