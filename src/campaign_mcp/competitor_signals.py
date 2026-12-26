"""Public observations are independent of creative revisions and owned-ad results."""

import hashlib
import json
import re
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import competitor_peers, creative_history
from .drafts import DraftError

PROVIDERS = {"instagram": "meta", "facebook": "meta", "youtube": "google", "chatgpt": "openai"}
SOURCES = {
    "meta": ("meta", "Meta Ad Library", "reach uk_reach demographics platforms variants"),
    "bing": ("bing", "Microsoft Ad Library", "impressions countries targeting"),
    "reddit": ("reddit", "RedditAPIs sample", "sightings communities"),
    "inspiration": ("reddit", "Reddit Ad Inspiration", "featured budget objective"),
    "top_ads": (
        "tiktok",
        "TikTok Top Ads",
        "ctr_top cvr_top two_second_pct six_second_pct likes comments shares highlights budget objective",
    ),
    "tiktok": ("tiktok", "TikTok Commercial Content Library", "reach countries"),
    "google": ("google", "Google Ads Transparency Center", "impressions search youtube"),
    "linkedin": ("linkedin", "LinkedIn Ad Library", "impressions countries targeting"),
    "x": ("x", "X Ads Repository", "impressions reach targeting"),
    "openai": ("openai", "Elada sample", "appearances prompts"),
    "apple": ("apple", "Apple Ad Repository", "variants placement targeting countries"),
}
LABELS = {
    "ctr_top": "CTR rank",
    "cvr_top": "Conversion rank",
    "two_second_pct": "2s view rate",
    "six_second_pct": "6s view rate",
    "uk_reach": "UK reach",
    "active_listing": "Complete active listing",
    "window_first": "Report start",
    "window_last": "Report end",
    "first": "First date",
    "last": "Last date",
    "search": "Search impressions",
    "youtube": "YouTube impressions",
    "sightings": "Sample sightings",
    "appearances": "Sample appearances",
    "featured": "Featured by Reddit",
    "prompts": "Sample prompts",
    "highlights": "Peak seconds",
}


ANALYSIS = (
    "Whenever you analyze competitor ads, make a call yourself for every verified ad. "
    "Read the matching competitor board first, including creative_changes and performance[item_id].creative. "
    "On every competition search, compare fresh verified IDs against saved ads and append new versions "
    "even when their hook repeats. Reuse the same creative_family label for the same specific concept "
    "across changes to copy, visuals or CTA. Give unrelated concepts different labels. Keep prior item IDs. "
    "Record active/ended/paused status only when explicitly confirmed, using consistent scopes across weeks. "
    "After saving, read creative_changes again. Cite kept, dropped and resumed ads, newly observed variations "
    "with dates and links, and coverage gaps in the Ads section. Separate exact reuse from new executions. "
    "Never call a missing search result dropped. Only for a complete, verified active advertiser listing "
    "may you record metrics.active_listing='absent' for a previously active ID missing in the same scope. "
    "Never use this for a keyword, limited sample, archive or blocked check. Compare the same advertiser's "
    "ads on the same platform with comparable markets, objectives and ages. Weigh platform rankings, "
    "reach changes, creative reuse, engagement and dates. Use judgment, without a fixed score. "
    "Read creative.peer_comparisons for every ad. Compare longevity, impressions in matched windows "
    "and appearance frequency against this advertiser’s other ads. Each median excludes the current ad. "
    "Cite the value, peer median and peer count, including conflicting evidence and gaps. Treat tiny "
    "groups cautiously. Check objectives, format, targeting, launch timing and budgets before drawing conclusions. "
    "Overlapping or touching bands are uncertain. Distinguish reach, impressions per person, active weeks "
    "and sample appearances. Repeated sightings in the same sample can support an idea even without variations. "
    "Consider unusual relative longevity or substantially higher comparable distribution even for single "
    "executions, with low confidence when warranted. No single rank proves success or failure. "
    "Use window_first/window_last for exact reporting periods. Do not infer missing observations or sales. "
    "Use creative.durations, versions, additions, reuse_counts and reuse together on every provider, "
    "including the first analysis. Record metrics.first and last from individual ads. Use an explicit "
    "active status when available. Never use a search or export window as the ad dates. Provider "
    "spans and active_as_of ages are inclusive calendar days, possibly interrupted. A sample or "
    "observations span covers sightings only. Compare like scopes separately and flag stale data or gaps. "
    "Sustained delivery plus distinct executions, verified reuse or comparable delivery growth can support "
    "low-confidence likely_performing even without click or sales data. Look for later versions of a "
    "sustained idea via family_first_dates in each scope. matching_ids counts IDs sharing the same saved "
    "copy and assets, including this one. Avoid double-counting versions, copies or locale variants. Do not transfer a group's "
    "success to every ad. A short initial cluster may indicate still_testing. Age, initial launches or "
    "reach alone are inconclusive. Cite the span and corroborating or missing signals in the reason. "
    "After saving new ads, review their computed spans and family counts before finalizing judgments. "
    "Include assessment on each item in save_creative_board, or use record_competitor_signals for an "
    "existing item. Set verdict to likely_performing, likely_underperforming, still_testing or "
    "insufficient_evidence. Set confidence to low, medium or high. Give one short reason citing the "
    "observed evidence and one takeaway about the hook to test. Use insufficient_evidence for gaps or "
    "inconclusive signals. Disappearance, a short run or low reach alone cannot establish poor performance. "
    "Keep judgments separate from provider facts. Never infer sales, profitability or ROAS. "
    "Summarize the judgments, confidence, reasons and hook lessons in the Ads section of COMPETITION.md "
    "with dates and sources. If board tools are unavailable, include the calls in the analysis itself. "
)


class Assessment(BaseModel):
    """The reviewing assistant's judgment, separate from public measurements."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    verdict: Literal["likely_performing", "likely_underperforming", "still_testing", "insufficient_evidence"]
    confidence: Literal["low", "medium", "high"]
    reason: str = Field(min_length=1, max_length=400, description="One sentence citing evidence or its limits.")
    takeaway: str = Field(min_length=1, max_length=400, description="What to learn or test about this hook.")


class Evidence(BaseModel):
    """One dated, source-specific observation. Rankings are top percentages, never raw CTR."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    source: Literal[
        "meta", "bing", "reddit", "inspiration", "top_ads", "tiktok", "google", "linkedin", "x", "openai", "apple"
    ]
    scope: str = Field(min_length=1, max_length=120, description="Market and time window, or sample scope.")
    metrics: dict[str, int | float | str | bool] = Field(min_length=1, max_length=24)
    observed_on: date | None = None

    @model_validator(mode="after")
    def check(self):
        if self.observed_on and self.observed_on > today():
            raise ValueError("A signal cannot be dated in the future.")
        if not self.scope.strip():
            raise ValueError("Provide the market or sample scope.")
        allowed = set(SOURCES[self.source][2].split()) | {"first", "last", "status", "active_listing"}
        allowed |= {"impressions", "appearances", "sightings", "window_first", "window_last"}
        if {"window_first", "window_last"} & self.metrics.keys():
            first = creative_history._date(self.metrics.get("window_first"))
            last = creative_history._date(self.metrics.get("window_last"))
            if not first or not last or not first <= last <= (self.observed_on or today()):
                raise ValueError("Provide both report dates in order, ending by the observation date.")
        for key, value in self.metrics.items():
            if key not in allowed or len(str(value)) > 480 or not str(value).strip():
                raise ValueError(f"Unsupported {self.source} evidence field or value: {key}")
            if key == "active_listing":
                if value != "absent" or len(self.metrics) != 1 or self.source in {"openai", "reddit", "inspiration", "top_ads"}:
                    raise ValueError("Record absence alone, only after a complete active advertiser listing.")
            if key == "status" and str(value).lower() not in {
                "active",
                "inactive",
                "removed",
                "paused",
                "ended",
                "unknown",
            }:
                raise ValueError("Use the source's delivery status only.")
            if key == "featured":
                if value is not True:
                    raise ValueError("Record confirmed inclusion only.")
            elif key.endswith(("_top", "_pct")):
                if (
                    type(value) not in (int, float)
                    or not 0 <= value <= 100
                    or (key.endswith("_top") and not value)
                ):
                    raise ValueError("Use a percentage between 0 and 100.")
            elif key in {
                "variants",
                "sightings",
                "communities",
                "appearances",
                "prompts",
                "likes",
                "comments",
                "shares",
            }:
                if type(value) is not int or value < 0:
                    raise ValueError("Use a non-negative count.")
            elif isinstance(value, bool) or (isinstance(value, (int, float)) and value < 0):
                raise ValueError("Invalid observation.")
            elif key in {"impressions", "reach", "uk_reach", "search", "youtube"} and not re.fullmatch(
                r"(?i)[<>≤≥~\d ,.\-–+KMB]+(?:to [\d,.KMB]+)?", str(value)
            ):
                raise ValueError("Use a reported count or range.")
        return self


def today():
    return datetime.now(UTC).date()


def week(day):
    return str(day - timedelta(days=day.weekday()))


def setup(db):
    # Avoid executescript: this also runs inside the board save transaction.
    db.execute("""CREATE TABLE IF NOT EXISTS competitor_inventory (
        board TEXT, identity TEXT, discovered TEXT, PRIMARY KEY(board,identity))""")
    db.execute("""CREATE TABLE IF NOT EXISTS competitor_assessments (
        board TEXT, identity TEXT, item TEXT, day TEXT, basis TEXT, assessment TEXT,
        PRIMARY KEY(board, identity, item))""")
    db.execute("""CREATE TABLE IF NOT EXISTS competitor_auctions (
        board TEXT, domain TEXT, scope TEXT, week TEXT, observed TEXT, metrics TEXT,
        PRIMARY KEY(board, domain, scope, week))""")
    db.execute("""CREATE TABLE IF NOT EXISTS competitor_history (
        board TEXT, identity TEXT, source TEXT, scope TEXT, week TEXT, observed TEXT, metrics TEXT,
        PRIMARY KEY(board, identity, source, scope, week))""")
    db.execute("""CREATE TABLE IF NOT EXISTS competitor_runs (
        board TEXT, identity TEXT, week TEXT, day TEXT, note TEXT,
        PRIMARY KEY(board, identity, week))""")
    db.execute("""CREATE TABLE IF NOT EXISTS competitor_checks (
        board TEXT, identity TEXT, due TEXT, lease INTEGER DEFAULT 0, checked TEXT, note TEXT,
        PRIMARY KEY(board, identity))""")


def auction_history(db, board_id, board):
    domain = board.get("competitor_domain", "")
    if not domain:
        return []
    return [
        {"domain": domain, "scope": scope, "date": day, "fields": json.loads(data)}
        for day, scope, data in db.execute(
            """SELECT observed,scope,metrics FROM competitor_auctions
                WHERE board=? AND domain=? ORDER BY observed DESC,scope LIMIT 12""",
            (board_id, domain),
        )
    ]


def identify(board, item):
    """Only accept IDs on known paths. Saved links are never arbitrary fetch targets."""
    kind = item["placement"].split("_")[0]
    provider = PROVIDERS.get(kind, kind)
    try:
        u = urlsplit(item.get("source_url", ""))
        host = (u.hostname or "").removeprefix("www.") if u.scheme == "https" else ""
    except ValueError:
        host, u = "", urlsplit("")
    key = item.get("library_id", "")
    extracted = ""
    patterns = {
        "linkedin": ("linkedin.com", r"/ad-library/detail/(\d+)"),
        "google": ("adstransparency.google.com", r"/advertiser/(AR\d+/creative/CR\d+)"),
        "tiktok": ("library.tiktok.com", r"/ads/detail/(\d+)"),
        "reddit": ("reddit.com", r"/(?:[^/]+/[^/]+/)?comments/([a-z0-9]+)"),
        "x": ("x.com", r"/\w+/status/(\d+)"),
        "openai": ("elada.ai", r"/library/((?:ad|advertiser)/[a-zA-Z0-9_-]+)"),
    }
    if provider in patterns:
        domain, pattern = patterns[provider]
        if host == domain and (matched := re.match(pattern + r"(?:/|$)", u.path)):
            extracted = matched[1]
    if provider == "meta" and host == "facebook.com" and u.path.rstrip("/") == "/ads/library":
        extracted = parse_qs(u.query).get("id", [""])[0]
    if provider == "reddit":
        key = key.removeprefix("t3_")
    if provider == "google" and key and extracted.endswith("/" + key):
        key = extracted
    if (
        provider == "tiktok"
        and host == "ads.tiktok.com"
        and (m := re.match(r"/business/creativecenter/topads/(\d+)(?:/|$)", u.path))
    ):
        extracted = "top-" + m[1]
        if key == m[1]:
            key = extracted
    if key and extracted and key != extracted:
        raise DraftError("Library ID does not match the ad link.")
    key = key or extracted
    if key and not re.fullmatch(
        r"[A-Za-z0-9_-]{1,120}|AR\d+/creative/CR\d+|(?:ad|advertiser)/[A-Za-z0-9_-]+", key
    ):
        raise DraftError("Invalid library ID.")
    # Without a stable ID never join separate ads on hook or title.
    fallback = [item["id"], item.get("source_url"), item["text"], item["media_ids"]]
    parts = [
        board["competitor_of"],
        board["brand"],
        provider,
        key or fallback,
        item.get("market", ""),
        item.get("x_user_id", ""),
        item["text"] if key.startswith("advertiser/") else None,
    ]
    identity = hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()
    return identity, provider, key


def record(db, board_id, identity, provider, evidence):
    if SOURCES[evidence.source][0] != provider:
        raise DraftError("Evidence must belong to this ad's platform.")
    day = evidence.observed_on or today()
    db.execute(
        """INSERT INTO competitor_history VALUES (?,?,?,?,?,?,?)
        ON CONFLICT(board,identity,source,scope,week) DO UPDATE SET
        observed=excluded.observed, metrics=excluded.metrics WHERE excluded.observed>=competitor_history.observed""",
        (board_id, identity, evidence.source, evidence.scope, week(day), str(day), json.dumps(evidence.metrics)),
    )


def _basis(item, rows, creative):
    # Incoming measurements can change independently of the creative revision.
    inputs = [
        item["hook"],
        item["text"],
        item["media_ids"],
        item.get("result", ""),
        [(r["source"], r["scope"], r["date"], r["metrics"]) for r in rows],
    ]
    # Revisit earlier judgments once under the peer comparison rubric, then only
    # when the evidence, creative context or normal review window changes.
    inputs.extend(["peers-v1", creative["peer_comparisons"], creative.get("peer_gap")])
    inputs.extend([creative["durations"], creative["reuse_counts"], creative["matching_ids"], creative["state"]])
    if creative["versions"] > 1 or item.get("creative_family"):
        inputs.extend([creative["family"], creative["versions"], creative["additions"], creative["related"]])
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def assess(db, board_id, board, judgments):
    current = report(db, board_id, board)
    for item, value in judgments:
        identity, _, _ = identify(board, item)
        rows = current[item["id"]]["history"]
        if value.verdict != "insufficient_evidence" and not rows and not item.get("result", "").strip():
            raise DraftError("Save the observed evidence or use insufficient_evidence.")
        db.execute(
            "INSERT OR REPLACE INTO competitor_assessments VALUES (?,?,?,?,?,?)",
            (board_id, identity, item["id"], str(today()), _basis(item, rows, current[item["id"]]["creative"]), value.model_dump_json()),
        )


def save(db, board_id, board):
    judgments = []
    for item in board["items"]:
        observations = item.pop("signals", [])
        judgment = item.pop("assessment", None)
        if not board.get("competitor_of"):
            if observations or judgment or item.get("creative_family") or item["placement"] == "apple_search":
                raise DraftError("Competitor evidence and Apple previews require a competitor board.")
            continue
        identity, provider, _ = identify(board, item)
        db.execute("INSERT OR IGNORE INTO competitor_inventory VALUES (?,?,?)", (board_id, identity, str(today())))
        for value in observations:
            record(db, board_id, identity, provider, Evidence.model_validate(value))
        if judgment:
            judgments.append((item, Assessment.model_validate(judgment)))
    if judgments:
        assess(db, board_id, board, judgments)


def fields(source, metrics):
    values = []
    for key, value in metrics.items():
        label = LABELS.get(key, key.capitalize())
        if key in {"first", "last"} and source in creative_history.SAMPLES:
            label = key.capitalize() + " observed"
        if key == "variants":
            label = "Locale variants" if source == "apple" else "Ads using this creative"
        if key == "reach" and source == "meta":
            label = "EU reach"
        if key.endswith("_top"):
            value = f"Top {value}%"
        elif key.endswith("_pct"):
            value = f"{value}%"
        elif key == "featured":
            value = "Yes"
        elif type(value) is int:
            value = f"{value:,}"
        values.append([label, str(value)])
    if source == "x" and all(type(metrics.get(k)) is int for k in ("reach", "impressions")) and metrics["reach"]:
        values.append(["Frequency", f"{metrics['impressions'] / metrics['reach']:.2f}×"])
    return values


def describe(rows, day):
    if not rows:
        return "Insufficient evidence", "unknown"
    newest = rows[0]
    fresh = [r for r in rows if (day - date.fromisoformat(r["date"])).days <= 13]
    if not fresh:
        return "Last known evidence", "stale"
    if str(newest["metrics"].get("status", "")).lower() in {"ended", "inactive", "removed", "paused"}:
        return "Reported " + newest["metrics"]["status"].lower(), "observed"
    for r in (row for row in fresh if row["week"] == newest["week"]):
        if r["source"] == "top_ads":
            for key, label in (("ctr_top", "CTR"), ("cvr_top", "Conversion rate")):
                if key in r["metrics"]:
                    return f"{label} · Top {r['metrics'][key]}%", "rank"
        if r["source"] == "inspiration" and r["metrics"].get("featured"):
            return "Reddit selection", "rank"
    for r in fresh:
        # Only adjacent, same-scope cumulative measurements have a useful delta.
        if r["source"] not in {"reddit", "meta"}:
            continue
        key, label, kind = (
            ("reach", "EU reach", "delivery")
            if r["source"] == "meta"
            else ("sightings", "Sample sightings", "sample")
        )
        prior = str(date.fromisoformat(r["week"]) - timedelta(days=7))
        previous = next(
            (p for p in rows if p["source"] == r["source"] and p["scope"] == r["scope"] and p["week"] == prior),
            None,
        )
        if previous and all(type(p["metrics"].get(key)) is int for p in (r, previous)):
            delta = r["metrics"][key] - previous["metrics"][key]
            if delta > 0:
                return f"{label} +{delta:,} vs prior week", kind
    for r in fresh:
        for k in ("impressions", "reach", "uk_reach", "sightings", "appearances", "variants"):
            if k in r["metrics"]:
                label, value = fields(r["source"], {k: r["metrics"][k]})[0]
                return f"{label} · {value}", "sample" if k in {"sightings", "appearances"} else "delivery"
    return " · ".join(newest["fields"][0]), "observed"


def report(db, board_id, board):
    result, hooks = {}, {}
    judgments = {
        (identity, item): (day, basis, data)
        for identity, item, day, basis, data in db.execute(
            "SELECT identity,item,day,basis,assessment FROM competitor_assessments WHERE board=?", (board_id,)
        )
    }
    # Earliest local capture, never a provider launch date. Legacy boards already
    # have weekly readings. Keep the baseline beyond the 52-row display window.
    dates = dict(db.execute(
        """SELECT identity,MIN(day) FROM (
            SELECT identity,discovered AS day FROM competitor_inventory WHERE board=?
            UNION ALL SELECT identity,observed FROM competitor_history WHERE board=?
        ) GROUP BY identity""", (board_id, board_id)
    ))
    day_now = today()
    identified = [(item, *identify(board, item)) for item in board["items"]]
    for item, identity, provider, key in identified:
        hooks.setdefault((provider, item["hook"]), set()).add(identity)
    for item, identity, provider, key in identified:
        rows = []
        for source, scope, start, day, data in db.execute(
            """SELECT source,scope,week,observed,metrics
                FROM competitor_history WHERE board=? AND identity=? ORDER BY observed DESC,source,scope LIMIT 52""",
            (board_id, identity),
        ):
            metrics = json.loads(data)
            rows.append(
                {
                    "source": source,
                    "label": SOURCES[source][1],
                    "scope": scope,
                    "week": start,
                    "date": day,
                    "metrics": metrics,
                    "fields": fields(source, metrics),
                }
            )
        check = db.execute(
            "SELECT checked,due,note FROM competitor_checks WHERE board=? AND identity=?", (board_id, identity)
        ).fetchone()
        runs = [
            {"date": ran, "gap": gap}
            for ran, gap in db.execute(
                """SELECT day,note FROM competitor_runs WHERE board=? AND identity=? ORDER BY day DESC LIMIT 12""",
                (board_id, identity),
            )
        ]
        title, kind = describe(rows, today())
        siblings = hooks.get((provider, item["hook"]), set()) if item["hook"] else set()
        result[item["id"]] = {
            "title": title,
            "kind": kind,
            "history": rows,
            "provider": provider,
            "library_id": key,
            "same_hook": len(siblings),
            "runs": runs,
            "checked": check[0] if check else None,
            "due": check[1] if check else None,
            "note": check[2] if check else "",
        }
    discovered = {item["id"]: dates.get(identity, board.get("updated_at", str(day_now))[:10])
                  for item, identity, _, _ in identified}
    creative_history.annotate(board, result, discovered, day_now)
    competitor_peers.annotate(identified, result, day_now)
    for item, identity, _, _ in identified:
        signal = result[item["id"]]
        if saved := judgments.get((identity, item["id"])):
            day, basis, data = saved
            result[item["id"]]["assessment"] = {
                **json.loads(data),
                "date": day,
                "needs_review": basis != _basis(item, signal["history"], signal["creative"])
                or (day_now - date.fromisoformat(day)).days >= 14,
            }
        # Clear a superseded gap on the card. Keep the failed attempt in run
        # history and out of peer comparisons for any older reporting scopes.
        if signal["note"] and signal["history"] and signal["checked"] < signal["history"][0]["date"]:
            signal["note"] = ""
    return result
