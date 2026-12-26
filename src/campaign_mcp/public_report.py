"""Public DF report orchestration. Providers and spending policy belong to the caller."""
import concurrent.futures
import logging

import httpx

from . import buyer_queries, google_research as seo, market_research as market, search_plan
from .backlinks import own_citations


DISCOVERY_INSTRUCTIONS = market.SEARCH_INSTRUCTIONS
BUYER_INSTRUCTIONS = (
    "Search the web as an independent buyer researcher. Compare providers of the exact "
    "product requested. Cite relevant sources. Use plain text under 100 words."
)


def three(data, key, limit):
    values = data[key]
    if (not isinstance(values, list) or len(values) != 3 or
            not all(isinstance(v, str) and 0 < len(v.strip()) <= limit for v in values)
            or len({v.strip().casefold() for v in values}) != 3):
        raise ValueError()
    return [v.strip() for v in values]


def plan_checks(host, evidence, ask, google, domains=(), pages=None):
    terms = []
    if google:
        def generate(prompt, schema):
            return ask(prompt)
        try:
            review, terms, repaired = search_plan.discover(
                host, {}, pages or evidence, google, generate, rivals=domains)
            _, selected, matches = search_plan.plan_questions(
                host, {}, evidence, generate, review, terms, repaired)
            return selected, matches, terms
        except (ValueError, KeyError, seo.Unavailable) as error:
            logging.getLogger(__name__).warning("Google planning unavailable (%s)", type(error).__name__)
    plan = buyer_queries.Plan.model_validate(ask(buyer_queries.prompt({}, evidence)))
    return buyer_queries.shortlist(buyer_queries.ranked(plan, host, {}, evidence)), {}, terms


def generate(host, site, *, ask, search_competitors, google=None, assess=None):
    priority = ("Home", "Product", "Audience", "Comparisons", "Pricing", "Company")
    rank = {name: i for i, name in enumerate(priority)}
    pages = sorted(site["pages"], key=lambda p: rank.get(p.get("category"), len(rank)))
    evidence = [dict(category=p.get("category", "Other"), title=p["title"],
                     url=p.get("url", f"https://{host}/"), excerpt=p["excerpt"][:900]) for p in pages[:10]]
    # Discover once from the public product pages before choosing search terms.
    # With no Google provider the original buyer-led discovery stays available.
    def discover(questions):
        try:
            return market.discover(host, pages, search_competitors, ask=ask, questions=questions)
        except market.SEARCH_ERRORS:
            logging.getLogger(__name__).warning("Competitor discovery unavailable")
            return []

    rivals = discover([]) if google else []
    domains = market.rival_domains(host, [p["url"] for p in rivals])
    selected, matches, terms = plan_checks(host, evidence, ask, google, domains, pages)
    questions = [item.question for item in selected]
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
        discovery = None if google else pool.submit(discover, questions)
        pending = (pool.submit(google.check_many, host, [r["keyword"] for r in terms],
                               rivals=domains) if terms else None)
        checks = list(pool.map(lambda q: ask(q, search=True), questions))
        if pending:
            for term, result in zip(terms, pending.result(), strict=True):
                term.update(result)
        if discovery:
            rivals = discovery.result()
    rankings = {row["keyword"]: row for row in terms}
    for check, item in zip(checks, selected):
        if item.question in matches:
            check["google"] = rankings[matches[item.question]["keyword"]]
        check["buyer_intent"] = {"score": item.score, "reason": item.reason}
        check["cited"] = bool(own_citations(host, check["sources"]))
    inputs = [dict(market.question_context(c["question"], getattr(item, "evidence", ""), evidence),
                   buyer_intent=c["buyer_intent"], google=c.get("google"))
              for c, item in zip(checks, selected)]
    try:
        if terms:
            evidence.extend(dict(title=p["title"], url=p.get("url", f"https://{host}/"),
                                 excerpt=p["excerpt"][:450]) for p in pages[10:24])
        return finish_report(host, site["read"], evidence, rivals, inputs, checks, assess or ask,
                             opportunities=terms)
    except httpx.TimeoutException:
        logging.getLogger(__name__).warning("Comparison timed out. Preserving completed buyer checks.")
        return dict(host=host, pages=site["read"], cited=sum(c["cited"] for c in checks),
                    total=len(checks), checks=checks, campaign=None, opportunities=terms)


def finish_report(host, read, evidence, rivals, inputs, checks, assess, *, opportunities=()):
    """Synthesize from the completed checks, without any new search or ranking calls."""
    prompt = market.assessment_prompt(host, evidence, rivals, inputs, include_edits=True,
                                      opportunities=opportunities)
    advice = assess(prompt)
    retried = False
    try:
        edits = three(advice, "actions", 550)
    except (KeyError, TypeError, ValueError):
        retried = True
        repaired = assess('The prior edits failed validation. Give each question a different edit. '
                       'Use only three short strings in the actions array. ' + prompt)
        edits = three(repaired, "actions", 550)
        if not isinstance(advice, dict) or not advice.get("campaign"):
            advice = repaired
    campaign = None
    for attempt in range(2):
        try:
            campaign = market.evaluate(host, evidence, rivals, inputs, advice, opportunities=opportunities)
            break
        except (KeyError, TypeError, ValueError):
            # Repair once from the same evidence, without repeating any searches.
            if attempt or retried or not isinstance(advice, dict) or not advice.get("campaign"):
                break
            try:
                advice = assess(
                    "The prior campaign failed validation. Include every qualifying vendor. "
                    "Review every source ID once. Match the chosen buyer need, competitors and test to one "
                    "purchase decision. Use verbatim quotes from the correct pages and integer IDs. "
                    "Choose a distinct workflow headline without discounts. " + prompt)
            except market.SEARCH_ERRORS:
                break
    if campaign is None:
        logging.getLogger(__name__).warning("Campaign evidence unavailable")
    for check, action in zip(checks, edits):
        check["action"] = action
    return dict(host=host, pages=read, cited=sum(c["cited"] for c in checks),
                total=len(checks), checks=checks, campaign=campaign, opportunities=opportunities)
