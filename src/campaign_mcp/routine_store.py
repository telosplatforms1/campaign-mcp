"""Local-only, profile-scoped storage for opt-in recurring work."""

import os
from contextlib import contextmanager

from . import credential_context, storage, visibility
from . import local_research as jobs


def local():
    if (
        storage.managed_file()
        or credential_context.uses_reporting_grants()
        or os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") == "1"
    ):
        raise ValueError("Use a local Distribution Factory installation.")


@contextmanager
def store(website):
    local()
    site = visibility._site(website)
    with jobs._db() as db:
        profile, version = visibility._profile(db, site)
        db.execute("""CREATE TABLE IF NOT EXISTS routines(
            site TEXT, task TEXT, config TEXT, due REAL, lease TEXT, expires REAL,
            PRIMARY KEY(site,task))""")
        db.execute("""CREATE TABLE IF NOT EXISTS routine_runs(
            site TEXT, task TEXT, stamp REAL, result TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS article_queue(
            site TEXT, id TEXT, version TEXT, title TEXT COLLATE NOCASE, article TEXT,
            status TEXT, due REAL, category INTEGER, link TEXT, PRIMARY KEY(site,id), UNIQUE(site,title))""")
        db.execute("""CREATE TABLE IF NOT EXISTS routine_records(
            site TEXT, kind TEXT, ref TEXT, value TEXT, PRIMARY KEY(site,kind,ref))""")
        db.execute("""CREATE TABLE IF NOT EXISTS agent_runs(
            site TEXT, id TEXT, task TEXT, stamp REAL, calls TEXT, PRIMARY KEY(site,id))""")
        db.commit()
        yield db, site, profile, version
