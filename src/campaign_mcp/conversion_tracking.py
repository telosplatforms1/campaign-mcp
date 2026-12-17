"""Read whether each connected ad account is set up to count conversions."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Any
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from pydantic import Field

from . import editorial_scan, google, linkedin_ads, openai_ads, reddit, summary

STATUS_MESSAGES = {
    "receiving": "The platform received a conversion event in the period.",
    "no_recent_events": "Conversion events are set up, but the platform shows none received in the period.",
    "tag_only": "A pixel or tag exists, but no conversion event is set up or has fired.",
    "not_set_up": "No pixel, tag or conversion event was found.",
    "unverified": "Conversion tracking is set up, but the platform does not show whether events are arriving.",
}


def _from_ms(value: int | None) -> str | None:
    return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat() if value else None


def _latest(*values: str | None) -> str | None:
    return max(filter(None, values), key=datetime.fromisoformat, default=None)


def _reddit(_account_id, account, _start):
    tags, events = [], []
    for pixel in reddit.list_pixels(account["id"])["data"]:
        fired = dict(pixel["last_fired_at"])
        # custom and breakdown repeat custom_events. A page visit shows the pixel works; it is not a conversion.
        custom = {row["name"]: row["last_fired_at"] for row in fired.pop("custom_events", None) or []}
        fired.pop("breakdown", None)
        if custom:
            fired.pop("custom", None)
        visited = fired.pop("page_visit", None)
        fired = {name: at for name, at in {**fired, **custom}.items() if at}
        tags.append({"id": pixel["id"], "name": pixel.get("name"), "last_received_at": _latest(visited, *fired.values())})
        events.extend({"name": name, "tag_id": pixel["id"], "last_received_at": at} for name, at in fired.items())
    return {"account_name": account.get("name"), "tags": tags, "conversion_events": events}


# Only surface names, never values, IDs, scripts or the site's raw markup.
_SCRIPT_HINTS = {
    "Google tag": ("googletagmanager.com/", "gtag("),
    "Meta Pixel": ("fbevents.js", "fbq("),
    "LinkedIn Insight Tag": ("snap.licdn.com/", "lintrk("),
    "Reddit Pixel": ("redditstatic.com/ads/pixel", "rdt("),
    "TikTok Pixel": ("analytics.tiktok.com/", "ttq."),
    "X Pixel": ("static.ads-twitter.com/", "twq("),
    "PostHog": ("posthog.init(", "posthog.com/"),
    "Mixpanel": ("mixpanel.init(", "cdn.mxpnl.com/"),
}


def check_landing_page(url):
    body, response = editorial_scan.Reader(urlsplit(url).hostname).read(url)
    if not body and not response.startswith("HTTP "):
        raise OSError("Landing page check unavailable.")
    page = BeautifulSoup(body, "html.parser")
    if response != "HTTP 200" or not page.select_one("a[href],button,form"):
        raise ValueError("Cannot verify a live landing page with a call to action.")
    scripts = " ".join(str(node) for node in page.select("script")).lower()
    return [label for label, patterns in _SCRIPT_HINTS.items() if any(p in scripts for p in patterns)]


def recent_purchase(result, action, today):
    matches = [e for e in result["conversion_events"]
               if e["id"] == action and e["category"] == "PURCHASE" and e["primary"] and e["last_received_at"]]
    return (len(matches) == 1
            and today - timedelta(days=7) <= date.fromisoformat(matches[0]["last_received_at"][:10]) <= today)


def _google(_account_id, account, _start):
    customer = google.search(account, "SELECT customer.descriptive_name, customer.manager FROM customer")["results"][0]["customer"]
    if customer.get("manager"):
        raise summary.SummarySourceError("This is a Google Ads manager account. Check its advertiser accounts directly.")
    rows = google.search(account, (
        "SELECT conversion_action.id, conversion_action.name, conversion_action.type, conversion_action.category, "
        "conversion_action.primary_for_goal, metrics.conversion_last_received_request_date_time, "
        "metrics.conversion_last_conversion_date FROM conversion_action WHERE conversion_action.status = 'ENABLED'"
    )).get("results", [])
    events = []
    for row in rows:
        action, seen = row["conversionAction"], row.get("metrics", {})
        events.append({
            "id": action["id"], "name": action["name"], "type": action.get("type"), "category": action.get("category"),
            "primary": action.get("primaryForGoal"),
            "last_received_at": _latest(seen.get("conversionLastReceivedRequestDateTime"), seen.get("conversionLastConversionDate")),
        })
    return {"account_name": customer.get("descriptiveName"), "tags": [], "conversion_events": events}


def _linkedin_accounts():
    return {str(account["id"]): account for account in linkedin_ads.list_inventory()["data"]}


def _linkedin(account_id, account, _start):
    setup = linkedin_ads.conversion_setup(account_id)
    events = [{
        "id": rule["id"], "name": rule["name"], "type": rule.get("type"), "method": rule.get("conversionMethod"),
        "campaigns": len(rule.get("campaigns", [])), "last_received_at": _from_ms(rule.get("lastCallbackAt")),
    } for rule in setup["conversions"] if rule.get("enabled", True)]
    tags = [{"id": domain["insightTag"], "name": domain["domainName"], "last_received_at": _from_ms(domain.get("lastCallbackAt"))}
            for domain in setup["domains"] if not domain.get("blocked")]
    # lastCallbackAt covers rules matched by the Insight Tag, so it stays empty for events sent by a server.
    server_only = any(event["method"] == "CONVERSIONS_API" and not event["last_received_at"] for event in events)
    return {"account_name": account.get("name"), "tags": tags, "conversion_events": events, "unverified": server_only}


def _openai(_account_id, account, start):
    setup = openai_ads.conversion_setup(account, str(start), str(date.today()))
    received = {}
    tags = []
    for pixel in setup["pixels"]:
        for event in pixel["recent_events"]:
            key = (event["event_type"], event.get("custom_event_name"))
            received[key] = max(received.get(key, 0), event["received_at_ms"])
        tags.append({"id": pixel["pixel_id"], "name": pixel.get("name"), "last_received_at": _from_ms(
            max((event["received_at_ms"] for event in pixel["recent_events"]), default=None))})
    events = [{
        "id": setting["id"], "name": setting["name"], "type": setting["event_type"],
        "campaigns": len(setting.get("campaigns", [])),
        "last_received_at": _from_ms(received.get((setting["event_type"], setting.get("custom_event_name")))),
    } for setting in setup["event_settings"] if not setting.get("archived")]
    # The platform samples only the last 15 minutes of events, so silence does not mean tracking is broken.
    return {"account_name": account.get("name"), "tags": tags, "conversion_events": events,
            "attributed_conversions": setup["attributed_conversions"], "unverified": bool(events)}


def _status(found: dict, unverified: bool, start: date) -> str:
    def recent(item):
        return item["last_received_at"] and datetime.fromisoformat(item["last_received_at"]).date() >= start

    if found.get("attributed_conversions") or any(map(recent, found["conversion_events"])):
        return "receiving"
    if unverified:
        return "unverified"
    if found["conversion_events"]:
        return "no_recent_events"
    return "tag_only" if found["tags"] else "not_set_up"


SOURCES = {
    "reddit": (summary._reddit_accounts, _reddit),
    "google": (summary._google_accounts, _google),
    "linkedin": (_linkedin_accounts, _linkedin),
    "openai": (summary._openai_accounts, _openai),
}


def _check(platform: summary.ReportingProvider, start: date) -> dict[str, Any]:
    discover, inspect = SOURCES[platform]
    accounts, issues = [], []

    def attempt(read, **context):
        try:
            return read()
        except summary.SOURCE_ERRORS as error:
            issues.append({**context, "status": getattr(error, "status", "unavailable"), "message": str(error)})
        except (AttributeError, KeyError, IndexError, TypeError, ValueError):
            issues.append({**context, "status": "invalid_response", "message": "The platform returned unexpected conversion data."})

    for account_id, account in (attempt(discover) or {}).items():
        found = attempt(lambda: inspect(account_id, account, start), account_id=account_id)
        if found:
            status = _status(found, found.pop("unverified", False), start)
            accounts.append({"account_id": account_id, "status": status, "message": STATUS_MESSAGES[status], **found})
    status = ("partial" if accounts else "unavailable") if issues else ("ok" if accounts else "no_accounts")
    return {"status": status, "accounts": accounts, "issues": issues}


def check_conversion_tracking(
    platforms: list[summary.ReportingProvider] | None = None, days: Annotated[int, Field(ge=1, le=90)] = 7,
) -> dict[str, Any]:
    """Check whether Reddit, Google, LinkedIn and ChatGPT Ads accounts are set up to count conversions.

    Call it after an ad account is connected, and before reporting CPA or ROAS
    or trusting a zero conversion count. Each account returns its pixels or
    tags, its conversion events, when the platform last received each one, and
    a status for the last days: receiving, no_recent_events, tag_only,
    not_set_up or unverified. An event received is not always an ad conversion.
    Names show what is counted, so point out when only early steps such as
    ViewContent arrive and nothing records a signup or sale. Unverified means
    the platform cannot confirm delivery; suggest a test in its Events Manager.
    It is read-only and changes no pixel, event or campaign. For Meta, TikTok and X,
    find read-only tools for pixels, datasets or conversion events with
    meta_ads_list_tools, tiktok_ads_list_tools and x_ads_list_tools. If none fit, say that platform
    was not checked. ChatGPT Ads is included by default when it is configured.
    """
    start = date.today() - timedelta(days=days)
    selected = list(dict.fromkeys(platforms or summary.default_platforms()))
    with ThreadPoolExecutor(max_workers=len(selected)) as workers:
        pending = {platform: workers.submit(copy_context().run, _check, platform, start) for platform in selected}
        return {"since": str(start), "platforms": {platform: task.result() for platform, task in pending.items()}}
