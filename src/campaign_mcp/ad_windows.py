"""Dated Google creative sightings and country-specific public disclosures."""
import asyncio
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.async_api import Error

from . import google_library as library
from .signal_sources import COUNT, google_metrics

WINDOWS = (7, 30, 90, 180, 365)
MARKETS = {"DE": "Germany", "FR": "France", "IE": "Ireland"}
SELECTOR = 'creative-preview a[href*="/creative/"]'


def windows(today):
    previous = 0
    for days in WINDOWS:
        yield days, str(today - timedelta(days=days-1)), str(today - timedelta(days=previous))
        previous = days


def regional_metrics(body, region, url):
    if ("Shown in " + MARKETS[region]) not in body.splitlines():
        return None
    data = google_metrics(body)
    result = dict(region=region, url=url, **{k: data[k] for k in
                  ("reach", "impressions", "first_shown", "last_shown") if k in data})
    block = body.split("\nTimes shown\n", 1)
    if len(block) == 2:
        part = block[1].split("\nAudience selection", 1)[0][:550]
        period = re.search(r"selected location from ([A-Za-z]+ \d+, \d{4}) to ([A-Za-z]+ \d+, \d{4})", part)
        count = re.search(r"^" + COUNT + r"[ \t]*$", part, re.M)
        delayed = re.search(r"starting on ([A-Za-z]+ \d+, \d{4})", part)
        if count and period:
            result.update(impressions=count[1].strip(), period=f"{period[1]} to {period[2]}")
        elif delayed:
            result["available_on"] = delayed[1]
    return result


async def listing(page, site, start, end, region="anywhere"):
    params = {"region": region, "domain": site, "start-date": start, "end-date": end}
    url = library.ORIGIN + "/?" + urlencode(params)
    await library._visit(page, url, SELECTOR)
    rows = await page.locator(SELECTOR).evaluate_all("""links => links.slice(0, 80).map(a =>
        [a.href, a.closest('creative-preview').innerText.split('\\n')[0].trim()])""")
    found = {}
    for link, advertiser in rows:
        parts = urlsplit(link)
        query = parse_qs(parts.query)
        if (library._creative_url(link) and
                all(query.get(k) == [params[k]] for k in ("region", "start-date", "end-date"))):
            found[parts.path] = advertiser
    if rows and not found:
        raise library.Unavailable("Unconfirmed date or market filter")
    return found


async def _capture(page, rows, previews, budget):
    # Read only visible public listing cards. A listing gives a date band, not an exact date.
    for path, advertiser in rows.items():
        if budget <= 0:
            break
        if path in previews or not re.fullmatch(r"/advertiser/AR[0-9]+/creative/CR[0-9]+", path):
            continue
        link = page.locator(f'creative-preview a[href*="{path}?"]').first
        try:
            image = link.locator("img").first
            if not await image.count():
                image = link
            png = await image.screenshot(timeout=2200)
        except (Error, OSError):
            continue
        try:
            text = await asyncio.to_thread(library._recognize, png)
        except (OSError, ImportError):
            text = ""
        previews[path] = (advertiser, text, png)
        budget -= 1


async def collect_listings(page, site, ads, images, result, limit, today):
    start, end = str(today - timedelta(days=364)), str(today)
    region_rows, bands, previews = {}, {}, {}
    gaps = result["coverage_gaps"] = []
    result["windows_checked"] = []
    result["markets_checked"] = []
    try:
        for days, first, last in windows(today):
            try:
                bands[days] = await listing(page, site, first, last)
                result["windows_checked"].append(days)
                await _capture(page, bands[days], previews, min(6, limit-len(previews)))
            except library.Blocked:
                raise
            except (library.Unavailable, Error):
                gaps.append(str(days) + "d listing unavailable")
        for region in MARKETS:
            try:
                region_rows[region] = await listing(page, site, start, end, region)
                result["markets_checked"].append(region)
                await _capture(page, region_rows[region], previews, limit-len(previews))
            except library.Blocked:
                raise
            except (library.Unavailable, Error):
                gaps.append(region + " listing unavailable")
    finally:
        for path, (advertiser, text, image) in previews.items():
            images.append(image)
            ads.append(dict(source_url=library.ORIGIN + path, advertiser=advertiser,
                            ocr_text=text, preview_number=len(images),
                            windows=[d for d in bands if path in bands[d]],
                            markets=[m for m in region_rows if path in region_rows[m]],
                            checked_on=str(today), regional=[]))


async def collect(page, site, ads, images, result, limit):
    today = datetime.now(UTC).date()
    start, end = str(today - timedelta(days=364)), str(today)
    await collect_listings(page, site, ads, images, result, limit, today)
    gaps = result["coverage_gaps"]
    for ad in ads:
        path = urlsplit(ad["source_url"]).path
        for region in ad["markets"]:
            link = library.ORIGIN + path + "?" + urlencode({"region": region, "start-date": start, "end-date": end})
            try:
                await library._visit(page, link, "creative img")
                await page.wait_for_function("""() => /starting on |selected location from |Total number of recipients/i.test(document.body.innerText)""", timeout=2000)
            except library.Blocked:
                raise
            except library.BrowserTimeout:
                if page.url != link:
                    gaps.append(region + " detail timeout")
                    continue
            except (library.Unavailable, Error):
                gaps.append(region + " detail unavailable")
                continue
            metrics = regional_metrics(await page.locator("body").inner_text(), region, link)
            if metrics:
                ad["regional"].append(metrics)
