"""Public competitor advertising findings. No account access, board writes or keyword checks."""
import json
import logging
from urllib.parse import urlsplit

from . import google_library, market_research as market

PREVIEWS = 12


def collected_previews(domain, results):
    for card in results.get("google_ads", []):
        # Restrict outgoing links independently of the evidence sent to the model.
        url = card.get("source_url") or ""
        try:
            link = google_library.ORIGIN + urlsplit(url).path if google_library._creative_url(url) else ""
        except ValueError:
            link = ""
        yield dict(domain=domain, advertiser=card.get("advertiser") or "",
                   text=card.get("ocr_text") or "", source_url=link,
                   **{k: card[k] for k in ("first_shown", "last_shown", "checked_on", "impressions",
                                           "reach", "windows", "regional", "markets") if k in card})


async def lookup(domain):
    result, _ = await google_library.search(domain, limit=PREVIEWS, expanded=True)
    return list(collected_previews(domain, result))


WINDOW_GUIDE = """
Window labels are distinct worldwide sightings in non-overlapping days before checked_on:
7 = 0–6, 30 = 7–29, 90 = 30–89, 180 = 90–179 and 365 = 180–364.
Up to 12 ads are sampled per domain. Listings are partial. No match is unknown.
Regional figures are scoped to one country and disclosure period. Impressions count
displays, never unique people. Only reach describes recipients. Do not sum ranges.
A delay or missing metric is unknown. Never infer continuous delivery or sales.
"""


def summarize(host, pages, sample, assess):
    prompt = market.UNTRUSTED + WINDOW_GUIDE + """
Read the sampled Google ads in the context of the audited website. The domain is
the search term. Judge relevance and attribution yourself. Advertisers may be
agencies or unrelated businesses. OCR can be incomplete. Avoid unsupported claims.
Write a short plain-text paragraph answering "What are your competitors saying?"
Name brands and explain their specific promises where supported. Aim for two brief
sentences. If evidence is thin, say so. Avoid hooks, advice, rankings and links.
Optionally add a separate paragraph beginning with "History:" describing repeated
or less visible messages across periods and regions. Activity cannot establish
performance. Never claim to know conversions, profitability or spend.
""" + json.dumps(dict(website=host, pages=pages, searches=sample), ensure_ascii=False)
    try:
        summary, _, history = assess(prompt).partition("\nHistory:")
        return summary.strip(), history.strip()
    except market.SEARCH_ERRORS as exc:
        logging.getLogger(__name__).warning("Ad summary unavailable (%s)", type(exc).__name__)
        return "", ""


def generate(host, site, *, ask, search, assess, lookup_many):
    pages = [dict(title=p["title"], url=p.get("url", "https://" + host + "/"),
                  category=p.get("category", "Other"), excerpt=p["excerpt"][:850])
             for p in site["pages"][:24]]
    try:
        candidates, _ = market.discover_candidates(host, pages, search, ask=ask, questions=[])
    except market.SEARCH_ERRORS:
        candidates = []
    # A missing or blocked product page should never prevent an ad lookup.
    domains = [candidate["domain"] for candidate in candidates]
    sample = [dict(domain=domain, ads=cards) for domain, cards in zip(domains, lookup_many(domains))]
    summary, history = "", ""
    if any(row["ads"] for row in sample):
        summary, history = summarize(host, pages, sample, assess)
    return dict(host=host, pages=site["read"], variant="ads", summary=summary,
                history=history, breakdown=sample)
