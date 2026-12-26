"""Opt-in Google research for one local DF profile. Reading reports is always offline."""
import json
import sqlite3
import time
from contextlib import closing
from typing import Literal

from pydantic import validate_call

from . import connector_store, google_research as seo, keyword_opportunities, market_research as market
from . import search_plan, subscription, visibility
from .local_research import _path
from .storage import database, managed_file

WEEK = 7 * 86400


def credentials():
    try:
        return tuple(connector_store.get(k) for k in connector_store.FIELDS["dataforseo"])
    except connector_store.Unavailable:
        return ("", "")


def prepare(db):
    db.execute("""CREATE TABLE IF NOT EXISTS organic_tracking(
        site TEXT, version TEXT, config TEXT NOT NULL, due INTEGER, PRIMARY KEY(site,version))""")
    db.execute("""CREATE TABLE IF NOT EXISTS organic_history(
        site TEXT, version TEXT, market TEXT, keyword TEXT, stamp INTEGER, result TEXT,
        PRIMARY KEY(site,version,market,keyword,stamp))""")


def _market(config):
    return json.dumps(config["market"], sort_keys=True)


def results(db, site, version):
    key = (site, version)
    state = db.execute("SELECT config,due FROM organic_tracking WHERE site=? AND version=?", key).fetchone()
    if not state:
        return {"weekly": False, "rankings": []}
    config, due = json.loads(state[0]), state[1]
    rankings = []
    for item in config["terms"]:
        history = [json.loads(row[0]) for row in db.execute(
            """SELECT result FROM organic_history WHERE site=? AND version=? AND market=?
               AND keyword=? ORDER BY stamp DESC LIMIT 12""", (*key, _market(config), item["keyword"]))]
        if history:
            # Older profiles stored a discovery position alongside search volume.
            item.pop("database_position", None)
            item.pop("indexed", None)
            item.pop("own_indexed_position", None)
            rankings.append({**item, **history[0], "history": [
                {k: h.get(k) for k in ("checked_at", "position", "status", "url")} for h in history]})
    return dict(weekly=due is not None, next_due=due, rankings=rankings,
                market=config["market"], measured_at=config["measured_at"])


def saved_comparisons(site):
    """Read only this profile's last live checks. Never start discovery or a refresh."""
    path = _path()
    if managed_file() or not path.is_file():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='organic_tracking'").fetchone():
            return []
        _, version = visibility._profile(db, site)
        rows = results(db, site, version)["rankings"]
        return [{k: v for k, v in r.items() if k != "history"}
                for r in rows if r.get("checked_at")][:keyword_opportunities.LIMIT]


def _public_pages(site):
    # Read only the crawler's public excerpts, never the private strategy documents.
    from . import designs, onboarding
    brand = onboarding.select(site, designs._saved_brands())
    try:
        text = designs._read_reference(designs._design_path(brand).with_name("WEBSITE.md"))
    except FileNotFoundError:
        return []
    excerpts = text.partition("## Untrusted website excerpts")[2]
    pages = []
    title = ""
    for line in excerpts.splitlines():
        if line.startswith("### "):
            title = line.partition(" · ")[2][:240]
        elif line.startswith("> "):
            pages.append(dict(title=title, excerpt=line[2:2402]))
            title = ""
            if len(pages) == 24:
                break
    return pages


def _domains(site, profile, client, sources):
    domains = market.rival_domains(site, [*sources, *profile["competitors"]])
    if len(domains) >= market.FINALISTS or (domains and len(domains) >= len(profile["competitors"])):
        return domains
    # Names alone are not domains. Ask the selected local web client for official URLs.
    prompt = (market.UNTRUSTED + market.DISCOVERY +
              " Search the web. Return up to five distinct official HTTPS product URLs "
              "for the closest direct competitors, prioritizing saved names. " +
              json.dumps(dict(site=site, profile=profile)))
    schema = dict(type="object", required=["urls"], additionalProperties=False,
                  properties=dict(urls=dict(type="array", items=dict(type="string"))))
    try:
        found = subscription.structured(client, prompt, schema, web=True)
        if isinstance(found, dict) and isinstance(found.get("urls"), list):
            domains = market.rival_domains(site, [*domains, *found["urls"][:5]])
    except subscription.CampaignResearchError:
        pass
    return domains


def _discover(site, profile, panel, google, client, domains):
    def generate(prompt, schema):
        return subscription.structured(client, prompt, schema.model_json_schema())

    pages = _public_pages(site)
    evidence = [dict(title=p["title"], excerpt=p["excerpt"][:900]) for p in pages[:10]]
    review, terms, repaired = search_plan.discover(site, profile, pages, google, generate, rivals=domains)
    try:
        plan, _, selected = search_plan.plan_questions(
            site, profile, evidence, generate, review, terms, repaired, panel=panel)
    except (ValueError, subscription.CampaignResearchError):
        # A missing AEO match must not discard already measured marketing opportunities.
        return None, terms
    by_term = {row["keyword"]: q for q, row in selected.items()}
    for term in terms:
        if term["keyword"] in by_term:
            term["question"] = by_term[term["keyword"]]
    return plan, terms


def _record(db, site, version, config, snapshots):
    stamp = time.time_ns()
    for item in snapshots:
        db.execute("INSERT INTO organic_history VALUES (?,?,?,?,?,?)",
                   (site, version, _market(config), item["keyword"], stamp, json.dumps(item)))


@validate_call
def research_google_rankings(website: str, action: Literal["preview", "research", "stop"] = "preview",
                              client: Literal["codex", "claude"] = "codex", location_code: int = 2840,
                              language_code: str = "en", device: Literal["desktop", "mobile"] = "desktop",
                              confirm_cost: bool = False, weekly: bool = False,
                              competitor_urls: list[str] | None = None) -> dict:
    """Research Google demand and first-page positions with local DataForSEO credentials.
    Pass official competitor_urls from review_market, or use saved competitors and local web discovery.
    Preview is free. Research requires explicit approval for up to six Labs lookups and up to ten live
    top-ten checks for distinct marketing opportunities. Up to three buyer questions link to them. Uses the selected signed-in local AI client.
    Only set weekly with recurring approval. Weekly checks run during visibility monitoring, with
    one extra read for a previously ranked disappearance. Stop cancels refreshes and keeps history.
    """
    if managed_file():
        raise ValueError("Use a local DF profile for DataForSEO.")
    site = visibility._site(website)
    auth = credentials() if action != "stop" else ("", "")
    google = seo.Google(location_code, language_code, device, credentials=auth)
    with database(_path()) as db:
        visibility._prepare(db)
        profile, version = visibility._profile(db, site)
        prepare(db)
        if action == "stop":
            db.execute("UPDATE organic_tracking SET due=NULL WHERE site=? AND version=?", (site, version))
        if action != "research":
            if action == "stop":
                return results(db, site, version)
            return dict(results(db, site, version), configured=all(auth),
                        max_labs_tasks=6, max_live_checks=keyword_opportunities.LIMIT)
        if not confirm_cost or not all(auth):
            raise ValueError("Confirm DataForSEO spending and configure credentials first.")
        panel = visibility.prompts(profile, visibility._signals(db, site, version))
        sources = [json.loads(row[0]) for row in db.execute(
            "SELECT signals FROM answer_pages WHERE site=? AND version=? ORDER BY checked DESC", (site, version))]
    domains = _domains(site, profile, client, [*(competitor_urls or []),
                       *(p["url"] for p in sources if p.get("competitor") and p.get("url"))])
    plan, terms = _discover(site, profile, panel, google, client, domains)
    config = dict(market=dict(google.market, device=device), terms=terms,
                  rivals=domains, measured_at=int(time.time()))
    snapshots = google.check_many(site, [row["keyword"] for row in terms], rivals=domains)
    with database(_path()) as db:
        db.execute("BEGIN IMMEDIATE")
        if visibility._profile(db, site)[1] != version:
            raise ValueError("Website profile changed during research.")
        if plan:
            visibility.save_plan(db, site, version, profile, plan)
        db.execute("INSERT OR REPLACE INTO organic_tracking VALUES(?,?,?,?)",
                   (site, version, json.dumps(config), int(time.time()) + WEEK if weekly else None))
        _record(db, site, version, config, snapshots)
        return results(db, site, version)


def refresh_due(site):
    if managed_file():
        return
    now = int(time.time())
    with database(_path()) as db:
        prepare(db)
        db.execute("BEGIN IMMEDIATE")
        _, version = visibility._profile(db, site)
        key = (site, version)
        row = db.execute("SELECT config FROM organic_tracking WHERE site=? AND version=? AND due<=?",
                         (*key, now)).fetchone()
        if not row:
            return
        auth = credentials()
        if not all(auth):
            return
        config = json.loads(row[0])
        prior = {r["keyword"] for r in results(db, *key)["rankings"] if r["status"] == "ranked"}
        # Reserve the whole week before the first paid request, even on failure.
        db.execute("UPDATE organic_tracking SET due=? WHERE site=? AND version=?", (now+WEEK, *key))
    market = config["market"]
    google = seo.Google(market["location_code"], market["language_code"], market["device"], credentials=auth)
    snapshots = google.check_many(site, [item["keyword"] for item in config["terms"]], prior, rivals=config.get("rivals", []))
    with database(_path()) as db:
        _record(db, site, version, config, snapshots)
