"""Bounded reads of public ad details. Only provider-owned, fixed endpoint URLs."""

import csv
import io
import json
import os
import re
import time
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit

import httpx

from . import connector_store
from .competitor_sampling import MAX_NEW
from .competitor_signals import Evidence, today
from .creative_history import _date

BING = "https://adlibrary.api.bingads.microsoft.com/api/v1"
APPLE = "https://adrepository.apple.com/api/v1/ad-repository-"
TOP = "https://ads.tiktok.com/business/creativecenter/inspiration/topads/pc/en"
TIKTOK = "https://open.tiktokapis.com/v2/research/adlib/ad/detail/"


def evidence(source, scope, **metrics):
    values = {k: v for k, v in metrics.items() if v is not None and v != ""}
    if not values:
        return []
    return [Evidence(source=source, scope=scope, metrics=values)]


def packed(value):
    if not value:
        return None
    if isinstance(value, list) and all(isinstance(v, dict) for v in value):
        if all("Country" in v and "ImpressionShare" in v for v in value):
            value = {v["Country"]: v["ImpressionShare"] for v in value}
        elif all("TargetType" in v for v in value):
            value = [("Exclude " if v.get("UsedForExclusion") else "") + v["TargetType"] for v in value]
    if isinstance(value, dict):
        text = " · ".join(f"{k} {v}" for k, v in value.items())
    elif isinstance(value, list) and all(isinstance(v, str) for v in value):
        text = ", ".join(value)
    else:
        text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 470 else text[:465] + "…"


def _ended(stop):
    # A scheduled stop is distinct from the last time an archive saw an ad.
    try:
        return "ended" if date.fromisoformat(str(stop)[:10]) < today() else None
    except ValueError:
        return None


def bing_detail(client, key):
    response = client.get(f"{BING}/Ads/{key}", params={"expand": "AdDetails(expand=ImpressionsByCountry,Targets)"})
    row = response.raise_for_status().json()
    row = row.get("value", row)
    if isinstance(row, list):
        row = row[0]
    if str(row["AdId"]) != key:
        raise ValueError("Different ad")
    d = row["AdDetails"]
    return evidence(
        "bing",
        "EEA",
        impressions=d.get("TotalImpressionsRange"),
        first=d.get("StartDate"),
        last=d.get("EndDate"),
        status=_ended(d.get("EndDate")),
        countries=packed(d.get("ImpressionsByCountry")),
        targeting=packed(d.get("Targets")),
    )


def connected_meta_observations(row):
    """Record an exact ID match from the connector's active-only sample."""
    def delivery_day(field):
        value = row.get(field)
        if type(value) is int:
            try:
                return datetime.fromtimestamp(value, tz=UTC).date()
            except (OSError, OverflowError, ValueError):
                return None
        return _date(value)

    first, last = delivery_day("ad_delivery_start_time"), delivery_day("ad_delivery_stop_time")
    day = today()
    if last and last < day:
        # A stale active listing can disagree with an explicit stop. Keep the dates.
        return evidence("meta", "Meta connector · active sample", first=first and str(first), last=str(last))
    return evidence("meta", "Meta connector · active sample", first=str(first) if first and first <= day else None,
                    status="active")


def api_observations(kind, row):
    if kind == "meta":
        reach = {
            r["key"]: r["value"]
            for r in row.get("total_reach_by_location") or []
            if isinstance(r, dict) and "key" in r and "value" in r
        }
        return evidence(
            kind,
            "EU / UK",
            reach=row.get("eu_total_reach", reach.get("EU")),
            uk_reach=reach.get("UK"),
            first=row.get("ad_delivery_start_time"),
            last=row.get("ad_delivery_stop_time"),
            status=_ended(row.get("ad_delivery_stop_time")),
            platforms=", ".join(row.get("publisher_platforms") or []),
            demographics=packed(row.get("age_country_gender_reach_breakdown")),
        )
    if kind == "reddit":
        return evidence(
            kind,
            "Observed posts",
            sightings=row.get("sightings"),
            communities=len(set(row["subreddits"])) if row.get("subreddits") else None,
            first=row.get("first_seen_at"),
            last=row.get("last_seen_at"),
        )
    if kind == "google":
        return evidence(
            kind,
            "Library · " + row.get("market", "all regions"),
            first=row.get("first_shown"),
            last=row.get("last_shown"),
            impressions=row.get("impressions"),
            search=row.get("search"),
            youtube=row.get("youtube"),
        )
    return []


def apple_observations(row):
    locales = row.get("adLocaleVariations")
    flags = [
        key.removesuffix("Target")
        for key, flag in (row.get("audienceRefinement") or {}).items()
        if str(flag).lower() == "true"
    ]
    return evidence(
        "apple",
        "EU · " + str(row.get("countryOrRegion", "unknown")),
        placement=row.get("placement"),
        impressions=row.get("totalImpressions"),
        first=(row.get("firstImpressionDate") or "")[:10],
        last=(row.get("lastImpressionDate") or "")[:10],
        targeting=", ".join(flags),
        variants=len(locales) if isinstance(locales, list) and locales else None,
    )


def apple_detail(client, key):
    row = (
        client.get(
            APPLE + "ads/" + key, headers={"Accept": "application/json"}, params={"datePreset": "LAST_90_DAYS"}
        )
        .raise_for_status()
        .json()["data"]
    )
    if str(row["adId"]) != key:
        raise ValueError("Different Apple ad")
    return apple_observations(row)


def apple_search(name):
    """Names are candidates. A founder's domain is not evidence of an App Store ID."""
    if len(name.strip()) < 2:
        return []
    with httpx.Client(timeout=4, headers={"Accept": "application/json"}) as client:
        entities = (
            client.get(APPLE + "entities", params={"name": name, "limit": 10}).raise_for_status().json()["data"]
        )
        results = []
        for entity in [
            e
            for e in entities
            if e["type"] in ("APP", "DEVELOPER")
            and re.match(re.escape(name.strip()) + r"(?:$|[:, \-–])", e["name"], re.IGNORECASE)
        ][:2]:
            query = f"type=={entity['type']};id=={int(entity['id'])};datePreset==LAST_90_DAYS"
            ads = client.get(APPLE + "ads", params={"ql": query, "limit": MAX_NEW}).raise_for_status().json()["data"]
            for row in ads:
                field = "appId" if entity["type"] == "APP" else "developerId"
                if str(row.get(field)) != str(entity["id"]):
                    continue
                key = str(row["adId"])
                if not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", key) or any(a["library_id"] == key for a in results):
                    continue
                results.append(
                    {
                        **{
                            k: row[k]
                            for k in (
                                "appName",
                                "appId",
                                "developerName",
                                "legalName",
                                "countryOrRegion",
                                "placement",
                                "format",
                            )
                            if k in row
                        },
                        "library_id": key,
                        "source_url": "https://adrepository.apple.com/",
                        "match": "verify_app_and_developer",
                        "signals": serial(apple_observations(row)),
                    }
                )
        return results[:MAX_NEW]


def serial(items):
    return [v.model_dump(mode="json", exclude_none=True) for v in items]


def tiktok_detail(client, key):
    token = os.getenv("CAMPAIGN_MCP_TIKTOK_LIBRARY_TOKEN")
    if not token:
        return []
    obj = (
        client.post(
            TIKTOK,
            headers={"Authorization": "Bearer " + token},
            params={"fields": "ad.id,ad.first_shown_date,ad.last_shown_date,ad.reach,ad.status"},
            json={"ad_id": int(key)},
        )
        .raise_for_status()
        .json()["data"]["ad"]
    )
    if str(obj["id"]) != key:
        raise ValueError("Different TikTok ad")
    reach = obj.get("reach") or {}
    return evidence(
        "tiktok",
        "Commercial library",
        reach=reach.get("unique_users_seen"),
        countries=packed(reach.get("unique_users_seen_by_country")),
        status=obj.get("status"),
        first=str(obj.get("first_shown_date", "")),
        last=str(obj.get("last_shown_date", "")),
    )


def x_rows(contents):
    """Use the same exact post identifiers for discovery and later refreshes."""
    if len(contents) > 2_000_000:
        raise ValueError("Use a smaller CSV report.")
    for raw in csv.DictReader(io.StringIO(contents.lstrip("\ufeff"))):
        row = {re.sub("[^a-z0-9]", "", k.lower()): v.strip() for k, v in raw.items() if k and v}
        for column in ("posturl", "tweeturl", "promotedtweeturl", "promotedposturl", "adurl", "postlink", "tweetlink", "adlink"):
            match = re.fullmatch(r"https://(?:www\.)?(?:twitter|x)\.com/(?:\w+|i/web)/status/([0-9]{1,24})(?:[/?#].*)?",
                                 row.get(column, ""), re.I)
            if match:
                row["linkedpostid"] = match[1]
                break
        yield row


def x_report(contents, key, scope):
    """Accept a single exact ad or promoted post ID. Never add overlapping targeting rows."""
    matches = [row for row in x_rows(contents) if key in [
        row.get(k) for k in ("adid", "tweetid", "postid", "promotedtweetid", "promotedpostid", "linkedpostid")]]
    if len(matches) != 1 or not (signals := x_evidence(matches[0], scope)):
        raise ValueError("Provide exactly one X report row for the saved ad ID and date range.")
    return signals


def x_evidence(row, scope):
    period = re.fullmatch(r"[A-Za-z]{2} · (\d{4}-\d{2}-\d{2}) – (\d{4}-\d{2}-\d{2})", scope)

    def count(*columns):
        for name in columns:
            value = row.get(name, "").replace(",", "")
            if value.isdigit():
                return int(value)

    return evidence(
        "x",
        scope,
        impressions=count("impressions", "impression", "totalimpressions"),
        reach=count("reach", "totalreach"),
        targeting=row.get("targetingparameters"),
        window_first=period[1] if period else row.get("reportstartdate"),
        window_last=period[2] if period else row.get("reportenddate"),
        # Export start/end can describe the report itself. Only take ad-level columns.
        first=row.get("firstshown") or row.get("firstimpressiondate") or row.get("adstartdate"),
        last=row.get("lastshown") or row.get("lastimpressiondate") or row.get("adenddate"),
    )


def extract(pattern, body):
    match = re.search(pattern, body, re.IGNORECASE | re.MULTILINE)
    return match[1].strip() if match else None


COUNT = r"([<>≤≥~]?\s*\d[\d,.]*[KMB]?\+?(?:\s*(?:–|-|to)\s*[\d,.]+[KMB]?)?)"


def google_metrics(body):
    result = {}
    for key, label in (
        (
            "impressions",
            r"(?:Total impressions|Impressions|Times shown|Number of times (?:the |this )?ad was shown)",
        ),
        ("reach", r"(?:Total number of recipients|Unique users reached|Reach)"),
        ("search", "Google Search"),
        ("youtube", "YouTube"),
    ):
        if value := extract(r"^" + label + r":?\s*" + COUNT + r"\s*$", body):
            result[key] = value
    for key, label in (("first_shown", "First shown"), ("last_shown", "Last shown")):
        if value := extract("^" + label + r":\s*([^\n]{1,45})$", body):
            result[key] = value
    return result


def page_observations(kind, body, market=""):
    """Parse only an individual creative page, never search totals or other ads."""
    if kind == "google":
        return api_observations("google", {**google_metrics(body), "market": market or "all regions"})
    if kind == "linkedin":
        period = re.search(r"^Ran from ([A-Za-z]+ \d{1,2}, \d{4}) to ([A-Za-z]+ \d{1,2}, \d{4})\s*$", body, re.M)
        return evidence(
            kind,
            market or "EU-targeted",
            impressions=extract(r"^(?:Estimated (?:total )?|Total )?impressions:?\s*" + COUNT + r"\s*$", body),
            countries=extract(r"^Impressions by country:?\s*((?:[^\n]{1,45}\s+<?\d+%\s*){1,6})", body),
            targeting=extract(r"^Targeting includes\s+([^\n]{1,120})", body)
            or extract(r"^Targeting(?: parameters)?:[ \t]*([^\n]{1,120})", body),
            first=period[1] if period else extract(r"^First shown:?\s*([^\n]+)", body),
            last=period[2] if period else extract(r"^Last shown:?\s*([^\n]+)", body),
        )
    if kind == "top_ads":
        metrics = {}
        for name, label in (("ctr_top", "CTR"), ("cvr_top", "CVR")):
            value = extract(r"^" + label + r"\s*Top\s*(\d+(?:\.\d+)?)%\s*$", body)
            if value:
                metrics[name] = float(value) if "." in value else int(value)
        for key in ("likes", "comments", "shares"):
            value = extract("^" + key + r"\s+([\d,.]+[KMB]?)\s*$", body)
            if value:
                v = value.replace(",", "").upper()
                metrics[key] = round(float(v.rstrip("KMB")) * {"K": 1000, "M": 10**6, "B": 10**9}.get(v[-1], 1))
        for key, seconds in (("two_second_pct", 2), ("six_second_pct", 6)):
            value = extract(r"^" + str(seconds) + r"[- ]second views? rate:?\s*(\d+(?:\.\d+)?)%\s*$", body)
            if value:
                metrics[key] = float(value)
        return evidence(
            kind,
            market or "Creative Center",
            **metrics,
            impressions=extract(r"^(?:Total )?Impressions:?\s*" + COUNT + r"\s*$", body),
            first=extract(r"^First shown:?\s*([^\n]+)", body),
            last=extract(r"^Last shown:?\s*([^\n]+)", body),
            budget=extract(r"^Budget\s+(High|Medium|Low)\b", body),
            highlights=extract(r"highlight frames for CTR occur at ([\d ,and]+) seconds", body),
        )
    if kind == "tiktok":
        return evidence(
            kind,
            market or "Commercial library",
            impressions=extract(r"^(?:Total )?Impressions:?\s*" + COUNT + r"\s*$", body),
            reach=extract(r"^Unique users seen:?\s*" + COUNT, body),
            first=extract(r"^First shown:?\s*([^\n]+)", body),
            last=extract(r"^Last shown:?\s*([^\n]+)", body),
        )
    if kind == "openai":
        count = extract(r"(?:seen|shown|appeared)\s+([\d,]+)\s+times", body) or extract(
            r"([\d,]+)\s+appearances", body
        )
        prompts = extract(r"([\d,]+)\s+(?:different )?(?:questions|prompts)", body)
        seen = re.search(r"Seen ([\d,]+)× · (\d{1,2} [A-Za-z]+ \d{4}) to (\d{1,2} [A-Za-z]+ \d{4})", body)
        return evidence(
            kind,
            market or "Elada captures",
            first=seen[2] if seen else None,
            last=seen[3] if seen else None,
            appearances=int(seen[1].replace(",", "")) if seen else int(count.replace(",", "")) if count else None,
            prompts=int(prompts.replace(",", "")) if prompts else None,
        )
    return []


CHECKS = {
    "top_ads": {
        "url": TOP,
        "instruction": "Find the exact TikTok creative by brand and caption. Use its /topads/ link and See Analytics. Record ctr_top, cvr_top, two_second_pct, six_second_pct, budget, highlights when shown.",
    },
    "inspiration": {
        "url": "https://ads.reddit.com/",
        "instruction": "If authorized, match the live post ID in Ad Inspiration. Record featured=true, budget and objective. Keep RedditAPIs sightings separate.",
    },
    "x": {
        "url": "https://ads.x.com/ads-repository",
        "instruction": "Use the EU export for a verified post ID and market. Record impressions and reach from the same interval or import the CSV.",
    },
    "apple": {
        "url": "https://adrepository.apple.com/",
        "instruction": "Check app and developer. Save the adId as library_id. Use apple_search only for App Store examples.",
    },
    "linkedin": "Open the exact ad detail. Capture EU-targeted impressions, targeting and countries where available.",
    "google": "Use individual Transparency Center pages. Record delayed impressions, search and youtube ranges with the selected market.",
    "openai": "Match an Elada sponsored example by exact text. Record appearances and prompts only for that ad and capture period.",
    "peers": "For all providers record only verified impressions and appearances or sightings. Use the same scope for a shared sample. Include window_first and window_last for exact report bounds. Never substitute reach, engagement or library search counts for impressions.",
    "duration": "For every provider, capture individual ad first/last delivery dates or first/last sample sightings as metrics.first and metrics.last. Use ISO dates and explicit status where shown. Keep reporting intervals in scope only.",
    "format": "signals is a list of {source, scope, metrics, observed_on}. Use the source key above, scope for market and period, ISO date for observed_on. Leave unavailable fields out.",
}


def elada_card(body, item):
    # Advertiser totals and neighbouring ads must never become creative metrics.
    text = item["text"]
    phrases = [
        text.get(k)
        for k in ("headline", "description", "primary_text")
        if isinstance(text.get(k), str) and text[k]
    ]
    if len(phrases) < 2:
        return ""

    def normalize(s):
        return " ".join(s.casefold().split())

    cards = re.split(r"(?im)^sponsored[ \t]*$", body)[1:]
    matched = [card for card in cards if all(normalize(s) in normalize(card) for s in phrases)]
    return matched[0] if len(matched) == 1 else ""


def detail_url(provider, key, item):
    if provider == "google" and re.fullmatch(r"AR\d+/creative/CR\d+", key):
        region = item.get("market") or "anywhere"
        return f"https://adstransparency.google.com/advertiser/{key}?region={region}"
    if provider == "openai" and re.fullmatch(r"(ad|advertiser)/[a-zA-Z0-9_-]+", key):
        return "https://elada.ai/library/" + key
    if provider == "tiktok" and re.fullmatch(r"top-\d+", key):
        return "https://ads.tiktok.com/business/creativecenter/topads/" + key[4:] + "/pc/en"
    if key.isdigit():
        if provider == "linkedin":
            return "https://www.linkedin.com/ad-library/detail/" + key
        if provider == "tiktok":
            return "https://library.tiktok.com/ads/detail/" + key
    return ""


async def read_detail(browser, provider, key, item):
    from .library_browser import _BLOCK

    url = detail_url(provider, key, item)
    if not url:
        return []
    origin = urlsplit(url)
    page = await browser.new_page(locale="en-US", accept_downloads=False, service_workers="block")
    page.set_default_timeout(7000)

    async def guard(route):
        if route.request.is_navigation_request() and not route.request.url.startswith(
            "https://" + origin.netloc + "/"
        ):
            return await route.abort()
        await route.continue_()

    try:
        await page.context.route("**/*", guard)
        response = await page.goto(url, wait_until="domcontentloaded")
        if (
            not response
            or not response.ok
            or urlsplit(page.url).path.rstrip("/") != origin.path.rstrip("/")
            or urlsplit(page.url).netloc != origin.netloc
        ):
            raise ValueError("Unavailable ad")
        kind = "top_ads" if key.startswith("top-") else provider
        # Wait for client-rendered details or an access barrier, never interact with the ad.
        await page.wait_for_function(
            r"""(linkedin) => /impressions|shown|CTR|sponsored|unique users|captcha|consent|verification|sign in to/i.test(document.body.innerText)
                || (linkedin && /Ad Details/i.test(document.body.innerText) && /About the ad/i.test(document.body.innerText))""",
            arg=provider == "linkedin",
        )
        body = await page.locator("body").inner_text()
        if _BLOCK.search(body) or await page.locator("input[type=password]:visible").count():
            raise ValueError("Access check")
        if provider == "google":
            from urllib.parse import parse_qs

            region = parse_qs(origin.query).get("region")
            if region != parse_qs(urlsplit(page.url).query).get("region"):
                return []
        if key.startswith("advertiser/"):
            body = elada_card(body, item)
        return page_observations(kind, body, item.get("market", ""))
    finally:
        await page.close()


# Operations published in the X Ads Transparency Help Center. Never send the
# developer token to the export download location, even for an X-owned URL.
X_API = "https://api.twitter.com/graphql/"
X_CREATE = "e9OJa7fJKHtHftkNzcRkzw/CreateExportReportMutation"
X_STATUS = "0RTLTx4DunPS6rVj-1cLCg/GetExportReportStatusQuery"


def _field(data, names):
    if isinstance(data, dict):
        for key, value in data.items():
            if key in names and isinstance(value, (str, int)):
                return str(value)
        for value in data.values():
            if found := _field(value, names):
                return found


def x_token():
    return connector_store.get("CAMPAIGN_MCP_X_LIBRARY_TOKEN")


def x_export(client, user_id, country):
    end = today() - timedelta(days=1)
    start = end - timedelta(days=6)
    headers = {"Authorization": "Bearer " + x_token()}
    payload = {
        "user": user_id,
        "geoLocation": country,
        "deliveryRange": {"start_date": str(start), "end_date": str(end)},
    }
    response = client.post(X_API + X_CREATE, headers=headers, json={"variables": payload}).raise_for_status()
    export_id = _field(response.json()["data"], {"exportId", "export_id"})
    if not export_id:
        raise ValueError("No export ID")
    for attempt in range(3):
        if attempt:
            time.sleep(2)
        result = client.request(
            "GET",
            X_API + X_STATUS,
            headers=headers,
            json={"query": X_CREATE.split("/")[0], "variables": {"exportId": export_id}},
        ).raise_for_status()
        url = _field(result.json()["data"], {"downloadUrl", "download_url", "fileUrl", "url"})
        if not url:
            continue
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc not in {
            "ads.x.com",
            "ads.twitter.com",
            "api.twitter.com",
            "api.x.com",
            "ton.twitter.com",
            "ton.x.com",
        }:
            raise ValueError("Check the export location manually.")
        with client.stream("GET", url) as download:
            download.raise_for_status()
            data = bytearray()
            for chunk in download.iter_bytes():
                data.extend(chunk)
                if len(data) > 2_000_000:
                    raise ValueError("Use a smaller report")
        return data.decode("utf-8-sig"), f"{country} · {start} – {end}"
    raise ValueError("Export pending")
