"""Read the first public Google Ads Transparency Center previews on demand."""

import asyncio
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.async_api import Error, TimeoutError as BrowserTimeout, async_playwright

from .competitor_sampling import MAX_NEW

ORIGIN = "https://adstransparency.google.com"
MAX_PREVIEWS = MAX_NEW


def _recognize(image: bytes) -> str:
    # The creative is often a rasterized text ad. Keep the image authoritative.
    if sys.platform == "darwin":
        import objc
        import Vision
        from Foundation import NSData

        with objc.autorelease_pool():
            request = Vision.VNRecognizeTextRequest.alloc().init()
            data = NSData.dataWithBytes_length_(image, len(image))
            handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, {})
            ok, _ = handler.performRequests_error_([request], None)
            if ok:
                return "\n".join(line.topCandidates_(1)[0].string() for line in request.results())
    elif executable := shutil.which("tesseract"):
        result = subprocess.run([executable, "stdin", "stdout"], input=image, capture_output=True, timeout=4)
        if not result.returncode:
            return result.stdout.decode().strip()
    return ""


def _creative_url(url: str) -> bool:
    parsed = urlsplit(url)
    parts = parsed.path.split("/")
    return (url.startswith(ORIGIN + "/advertiser/") and len(parts) == 5 and parts[3] == "creative"
            and parts[2].startswith("AR") and parts[2][2:].isdigit()
            and parts[4].startswith("CR") and parts[4][2:].isdigit())


class Unavailable(Exception):
    pass


class BrowserUnavailable(Unavailable):
    pass


class Blocked(Unavailable):
    pass


async def _visit(page, url, selector):
    response = await page.goto(url, wait_until="domcontentloaded", timeout=10000)
    if response and response.status in (401, 403, 429):
        raise Blocked(f"Google returned HTTP {response.status}.")
    if not response or not response.ok:
        raise Unavailable(f"Google returned HTTP {response.status}." if response else "Google did not respond.")
    requested, loaded = urlsplit(url), urlsplit(page.url)
    if (not page.url.startswith(ORIGIN + "/") or loaded.path != requested.path
            or parse_qs(loaded.query).get("domain") != parse_qs(requested.query).get("domain")):
        raise Blocked("Google redirected the lookup. Review the library manually.")
    # A consent page, challenge or unrendered app is never evidence of zero ads.
    ready = await page.wait_for_function("""selector => {
        if (document.querySelector('iframe[src*="recaptcha"][src*="bframe"]') ||
            /unusual traffic|verify you are human|not a robot/i.test(document.body.innerText)) return 'blocked';
        return !!document.querySelector(selector) || document.body.innerText.includes('No ads found');
    }""", arg=selector, timeout=7000)
    if await ready.json_value() == "blocked":
        raise Blocked("Google requested verification. Review the library manually.")


async def _preview(page, url, advertiser):
    await _visit(page, url, "creative img")
    image = page.locator("creative img:visible").first
    await image.wait_for(timeout=4000)
    await page.wait_for_function("""() => Array.from(document.querySelectorAll('creative img')).some(
        img => img.getClientRects().length && img.complete && img.naturalWidth > 40 && img.naturalHeight > 20
    )""", timeout=4000)
    png = await image.screenshot(timeout=4000)
    lines = (await page.locator("body").inner_text()).splitlines()
    from .signal_sources import google_metrics
    ad = {"advertiser": advertiser, "source_url": url, **google_metrics("\n".join(lines))}
    region = parse_qs(urlsplit(url).query).get("region", [""])[0]
    if len(region) == 2 and region.isalpha():
        ad["market"] = region.upper()
    for label, field in (("Last shown:", "last_shown"), ("Format:", "format")):
        value = next((s.removeprefix(label).strip() for s in lines if s.startswith(label)), "")
        if value:
            ad[field] = value
    try:
        text = await asyncio.to_thread(_recognize, png)
        if text:
            ad["ocr_text"] = text[:2500]
    except Exception:
        # Optional native OCR must not discard a successfully rendered preview.
        pass
    return ad, png


async def _read(page, url, ads, images, *, limit=MAX_PREVIEWS):
    selector = 'creative-preview a[href*="/creative/"]'
    await _visit(page, url, selector)
    cards = await page.locator(selector).evaluate_all("""(links, limit) => links.slice(0, limit).map(a =>
        [a.href, a.closest('creative-preview').innerText.split('\\n')[0].trim()])""", limit * 2)
    if not cards:
        if await page.get_by_text("No ads found", exact=True).first.is_visible():
            return
        raise Unavailable("Google did not show a result or an explicit empty search.")
    seen = set()
    missing = 0
    for link, advertiser in cards:
        if len(ads) >= limit:
            break
        if not _creative_url(link) or not advertiser:
            missing += 1
            continue
        creative = urlsplit(link).path
        if creative in seen:
            continue
        seen.add(creative)
        try:
            ad, image = await _preview(page, link, advertiser)
        except BrowserTimeout:
            missing += 1
            continue
        if image not in images:
            images.append(image)
            ads.append({**ad, "preview_number": len(images)})
    if missing:
        raise Unavailable(f"Could not verify {missing} Google ad preview{'s' if missing != 1 else ''}.")


def library_url(site: str) -> str:
    today = datetime.now(UTC).date()
    return ORIGIN + "/?" + urlencode({"region": "anywhere", "domain": site,
                                      "start-date": today - timedelta(days=364), "end-date": today})


async def _launch(driver, *, headless=True):
    # Prefer Playwright's installed Chromium, otherwise use desktop Chrome.
    env = {key: os.environ[key] for key in ("HOME", "PATH", "TMPDIR", "LANG", "SYSTEMROOT") if key in os.environ}
    for channel in (None, "chrome"):
        try:
            return await driver.chromium.launch(channel=channel, headless=headless, chromium_sandbox=True, timeout=8000, env=env)
        except Error:
            continue
    raise BrowserUnavailable("Could not start a sandboxed browser. Check Chrome or install Chromium "
                      "with python -m playwright install chromium.")


async def _history(page, site, ads):
    """Only positive creative ID matches in a dated listing establish prior appearances."""
    today = datetime.now(UTC).date()
    start, end = str(today - timedelta(days=180)), str(today - timedelta(days=90))
    url = ORIGIN + "/?" + urlencode({"region": "anywhere", "domain": site,
                                    "start-date": start, "end-date": end})
    selector = 'creative-preview a[href*="/creative/"]'
    await _visit(page, url, selector)
    links = await page.locator(selector).evaluate_all("(links) => links.map(a => a.href)")
    matched = set()
    for link in links:
        parts = urlsplit(link)
        query = parse_qs(parts.query)
        if (_creative_url(link) and query.get("start-date") == [start]
                and query.get("end-date") == [end] and query.get("region") == ["anywhere"]):
            matched.add(parts.path)
    for ad in ads:
        if urlsplit(ad["source_url"]).path in matched:
            ad.update(prior_window=f"{start} to {end}", prior_url=url)


async def search(site: str, *, limit: int = MAX_PREVIEWS, history=False, expanded=False) -> tuple[dict, list[bytes]]:
    url = library_url(site)
    ads, images = [], []
    result = {"google_library_url": url}
    try:
        async with asyncio.timeout(165 if expanded else 36), async_playwright() as driver:
            browser = await _launch(driver)
            try:
                page = await browser.new_page(device_scale_factor=2 if expanded else 1, locale="en-US", accept_downloads=False, service_workers="block")
                if expanded:
                    from .ad_windows import collect
                    await collect(page, site, ads, images, result, min(limit, MAX_PREVIEWS))
                    result["google_ads"] = ads
                    return result, images
                try:
                    await _read(page, url, ads, images, limit=min(limit, MAX_PREVIEWS))
                except Unavailable as exc:
                    if not ads or isinstance(exc, Blocked):
                        raise
                    result["google_error"] = str(exc)
                if history and ads:
                    await _history(page, site, ads)
            finally:
                await browser.close()
    except BrowserUnavailable as exc:
        from .credential_context import uses_reporting_grants
        result["google_browser_unavailable"] = True
        result["google_error"] = ("Hosted browser unavailable. Use the Google library link in your browser."
                                  if uses_reporting_grants() else str(exc))
    except Unavailable as exc:
        result["google_error"] = str(exc)
        if isinstance(exc, Blocked):
            result["google_blocked"] = True
    except (TimeoutError, BrowserTimeout):
        result["google_error"] = "Google timed out before the ad lookup finished."
    except (Error, OSError):
        result["google_error"] = "The browser could not read Google's ad library."
    if ads or "google_error" not in result:
        result["google_ads"] = ads
    return result, images
