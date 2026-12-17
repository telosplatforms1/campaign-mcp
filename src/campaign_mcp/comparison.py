"""Rank observed comparison gaps without changing publisher approvals or scheduling."""
import hashlib
import json
import re

from . import local_research as jobs, visibility

INTENT = re.compile(r"\b(alternatives?|comparisons?|compare[ds]?|vs|versus|reviews?|best|top \d+)\b", re.I)


def mentions(name, text):
    return bool(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I))


def inspect_page(profile, site, url, doc, linked):
    text = doc["text"]
    if linked or mentions(profile["brand"], text) or site.casefold() in text.casefold():
        return None
    names = sorted(c for c in profile["competitors"] if mentions(c, text))
    if not names or not INTENT.search(doc["title"] or text[:300]):
        return None
    criteria = [c for c in doc["criteria"] if re.search(
        r"pricing|fee|price|hosting|deployment|isolation|open source|GPU|free tier|sandbox tech|charges|latency", c, re.I)]
    return dict(text_hash=hashlib.sha256(text.encode()).hexdigest(), criteria=criteria[:3], url=url, title=doc["title"][:200] or url, names=names,
                headline=any(mentions(c, doc["title"]) for c in names))


def snapshot(site, new=None, profile=None):
    with jobs._db() as db:
        current, version = visibility._profile(db, site)
        db.execute("""CREATE TABLE IF NOT EXISTS comparison_scans(
            site TEXT PRIMARY KEY, version TEXT NOT NULL, payload TEXT NOT NULL)""")
        if new is not None:
            if current != profile:
                raise ValueError("Website settings changed. Run the comparison again.")
            db.execute("INSERT OR REPLACE INTO comparison_scans VALUES(?,?,?)",
                       (site, version, json.dumps(new)))
            return new
        row = db.execute("SELECT payload FROM comparison_scans WHERE site=? AND version=?",
                         (site, version)).fetchone()
        return json.loads(row[0]) if row else {}


def rank(brand, report, scan, reviews=None):
    citations = {s["url"]: s["answers"] for s in report["citation_sources"]}
    items = []
    for page in scan.get("pages", []):
        names = page["names"]
        hits = citations.get(page["url"], 0)
        score = 40 + 5 * min(2, len(page["criteria"])) + 10 * min(2, len(names)) + 10 * page["headline"] + 5 * min(4, hits)
        reasons = ["Comparison covers " + ", ".join(names), f"No {brand} text or link in static HTML"]
        if page["headline"]:
            reasons.append("Competitor in headline")
        if hits:
            reasons.append(f"Cited in {hits} saved answers")
        if page["criteria"]:
            reasons.append("Comparison table found")
            fields = ", ".join(page["criteria"])
            action = (f"Verify {brand} fits the table alongside {names[0]}. Draft a row for “{fields}” "
                      "and link each claim to public documentation.")
        else:
            action = (f"Check the publisher’s criteria. Draft a {brand} entry comparing pricing and one "
                      f"supported use case with {names[0]}. Include a public proof link for review.")
        if reviews is not None:
            score = reviews.get(page["url"], {}).get("fit_score")
        items.append(dict(kind="Article", title=page["title"], url=page["url"], score=score,
                          reasons=reasons, action=action))
    for gap in report["competitor_gaps"]:
        n = gap["exclusive_vs_brand"]
        if not n:
            continue
        name = gap["competitor"]
        score = 40 + 5 * min(8, n) + 4 * len(gap["questions"])
        reasons = [f"{n} unprompted answer{'s' if n != 1 else ''} mentioned {name} without {brand} in 30 days"]
        action = (f"Answer “{gap['questions'][0]}” on the most relevant {brand} page. "
                  f"Compare with {name} using verifiable examples, then retest the question.")
        items.append(dict(kind="AI answers", title=name, score=score, reasons=reasons, action=action))
    return sorted(items, key=lambda i: (reviews is not None and i["kind"] != "Article",
                                        i["score"] is None, -(i["score"] or 0), i["title"], i.get("url", "")))
