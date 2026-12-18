"""One bounded public library check per outstanding source in the installed connector."""
import asyncio
import json
import re
from urllib.parse import urlsplit

from mcp import types
from playwright.async_api import Error, TimeoutError as BrowserTimeout

from . import competitor_ads, competitor_sampling, designs, google_library

_KEYS = {"Microsoft": "bing", "ChatGPT Ads": "openai"}
_BLOCK = re.compile(r"captcha|security verification|verify (?:that )?you are human|access denied|"
                    r"select \d+ objects that are the same shape|drag the puzzle|complete the puzzle|"
                    r"accept (?:all )?cookies|allow (?:all )?cookies|sign in to (?:continue|view)|"
                    r"log in to (?:continue|view)|join linkedin to", re.I)
_EMPTY = re.compile(r"\b(?:no (?:matching )?(?:ads|results) (?:found|for|match)|"
                    r"no ads to show|we (?:couldn.t|didn.t) find (?:any )?(?:ads|results))\b", re.I)
_CARDS = {
    "LinkedIn": "li:has(a[href*='/ad-library/detail/']), article:has(a[href*='/ad-library/detail/'])",
    "TikTok": "a[href*='/ads/detail/'], [data-testid='ad-card']",
    "Microsoft": "article, [role='row']:has(a)",
    "Reddit": "article, [data-testid='ad-card']",
    "X": "article, [role='row']:has(a)",
}


def _unavailable(reason):
    return {"status": "unavailable", "reason": reason}


async def _search(page, task):
    platform, query = task["platform"], task["search"]
    if platform == "LinkedIn":
        return None
    if platform == "ChatGPT Ads":
        # The public directory is a limited third-party sample, not an API.
        box = page.locator('input[type="search"][placeholder*="advertiser" i]').first
        await box.fill(query)
        await box.press("Enter")
        links = page.locator('tr a[href^="/library/advertiser/"]:visible')
        await links.first.wait_for()
        # Match the visible advertiser label, not industry or rank columns.
        exact = links.filter(has_text=re.compile(r"^\s*" + re.escape(query.strip()) + r"\s*$", re.I))
        if await exact.count() == 1:
            path = await exact.get_attribute("href")
            if path and re.fullmatch(r"/library/advertiser/[a-zA-Z0-9_-]+/?", path):
                source = "https://elada.ai" + path
                response = await page.goto(source, wait_until="domcontentloaded", timeout=6500)
                if not response or not response.ok or urlsplit(page.url).netloc != "elada.ai":
                    return _unavailable("Could not verify the public advertiser page.")
                body = await page.locator("body").inner_text()
                if _BLOCK.search(body):
                    return _unavailable("Advertiser page requires consent or verification.")
                sections = re.split(r"(?im)^sponsored[ \t]*$", body)
                if len(sections) == 1:
                    return _unavailable("Directory match only. No readable sponsored examples.")
                return {"status": "needs_review", "reason": "Unofficial Elada sample. Verify individual ads.",
                        "source_url": source, "sample_context": sections[0][:650],
                        "excerpts": list(dict.fromkeys(s.strip()[:900] for s in sections[1:] if s.strip()))[:competitor_sampling.MAX_NEW]}
        return _unavailable("No exact advertiser in the visible Elada sample. Individual ads unverified.")
    if platform == "TikTok":
        await page.locator('button[aria-haspopup="listbox"]').first.click()
        await page.get_by_role("option", name="All countries", exact=True).click()
        dates = await page.get_by_role("button", name=re.compile(r"\d+/\d+/\d+")).first.inner_text()
        await page.get_by_placeholder("Search by name or keyword").fill(query)
        await page.get_by_role("button", name="Search", exact=True).click()
        task["scope"] = "All available library countries, " + dates[:50]
    else:
        # Never interact with a generic marketing page, login, or campaign form.
        if platform == "Reddit" and not await page.get_by_text("Ad Inspiration", exact=True).count():
            return _unavailable("No public Reddit Ad Inspiration search on this page.")
        box = page.locator('input[placeholder*="advertiser" i]:visible, input[placeholder*="keyword" i]:visible')
        if await box.count() != 1:
            return _unavailable("No public advertiser search available on this page.")
        await box.fill(query)
        await box.press("Enter")
    return None


async def _inspect(browser, task):
    page = await browser.new_page(locale="en-US", accept_downloads=False, service_workers="block")
    page.set_default_timeout(3500)
    origin = urlsplit(task["url"]).netloc

    def allowed(url):
        parts = urlsplit(url)
        return parts.scheme == "https" and parts.netloc == origin

    async def restrict(route):
        request = route.request
        if request.is_navigation_request() and not allowed(request.url):
            return await route.abort()
        await route.continue_()

    try:
        await page.context.route("**/*", restrict)
        response = await page.goto(task["url"], wait_until="domcontentloaded", timeout=10000)
        if not allowed(page.url):
            return _unavailable("Library redirected off site. No search performed.")
        if not response or not response.ok:
            return _unavailable(f"Public library returned HTTP {response.status}." if response else "No response.")
        body = page.locator("body")
        if _BLOCK.search(await body.inner_text()) or await page.locator('input[type=password]:visible').count():
            return _unavailable("Access check, sign-in or consent required.")
        detail = await _search(page, task)
        if detail:
            return detail
        cards = page.locator(_CARDS[task["platform"]]).filter(visible=True)
        # Wait for actual rendered evidence. Empty controls and loading screens do not count.
        empty = page.get_by_text(_EMPTY)
        try:
            await cards.or_(empty).or_(page.get_by_text(_BLOCK)).first.wait_for()
        except BrowserTimeout:
            pass
        if not allowed(page.url) or _BLOCK.search(await body.inner_text()):
            return _unavailable("Search stopped at a redirect or access check.")
        excerpts = []
        for card in (await cards.all())[:competitor_sampling.MAX_NEW * 2]:
            if len(excerpts) >= competitor_sampling.MAX_NEW:
                break
            text = (await card.inner_text()).strip()[:650]
            if text and task["platform"] == "LinkedIn":
                path = await card.locator("a[href*='/ad-library/detail/']").first.get_attribute("href")
                match = re.fullmatch(r"/ad-library/detail/(\d+)/?", urlsplit(path or "").path)
                if match:
                    text += "\nhttps://www.linkedin.com/ad-library/detail/" + match.group(1)
            if text and text not in excerpts:
                excerpts.append(text)
        if excerpts:
            return {"status": "needs_review", "excerpts": excerpts,
                    "reason": "Check advertiser, domain and dates before counting these candidates."}
        if await empty.first.is_visible():
            return {"status": "no_matches", "reason": "The library explicitly returned no matches in this scope."}
        return _unavailable("No readable ad cards or explicit empty result.")
    except BrowserTimeout:
        return _unavailable("Public page or required search controls did not load.")
    except Error:
        return _unavailable("Public navigation or search was interrupted.")
    finally:
        await page.close()


async def _run(tasks, checks):
    async with google_library.async_playwright() as driver:
        browser = await google_library._launch(driver)
        try:
            async def check(task):
                try:
                    checks[task["platform"]] = await _inspect(browser, task)
                except Error:
                    checks[task["platform"]] = _unavailable("Browser page was unavailable.")
            await asyncio.gather(*(check(t) for t in tasks))
        finally:
            await browser.close()


async def complete(result, name, website):
    """Keep API evidence and numbered Google previews even when the browser fails."""
    found = dict(result.structuredContent or {})
    if "open_in_browser" not in found:
        return result
    pending = {t.get("platform") for t in found["open_in_browser"] if isinstance(t, dict)}
    site = designs.brand_key(competitor_ads._site(website))
    # Rebuild URLs locally, never navigate to arbitrary URLs supplied by a remote result.
    sources = dict(found, google_library_url=google_library.library_url(site))
    # Keep the native task even for older workers that consumed or omitted it.
    native, tasks = [], []
    for task in competitor_ads._browser_tasks(name, site, sources):
        if task.get("browser") == "harness_native":
            native.append(task)
        elif task["platform"] in pending:
            tasks.append(task)
    # A signed-in client can be paired with a worker that searched recent ads only.
    # Offer a separate historical window, without recasting that worker's sample.
    unknown = found.get("unverified_windows", ()) if "history_instructions" in found else ("google", "bing")
    if unknown:
        for provider, platform, url, term in (
            ("google", "Google", google_library.library_url(site), site),
            ("bing", "Microsoft", "https://adlibrary.ads.microsoft.com/", name),
        ):
            if (provider in unknown and provider + "_ads" in found
                    and not found.get(provider + "_error") and not found.get(provider + "_blocked")):
                native.append(dict(platform=platform, url=url, search=term, browser="harness_native",
                                   scope="Previous 365 days where available. Verify displayed date filters.",
                                   instructions=competitor_ads.HISTORY))
    checks = {}
    public = [t for t in tasks if t["platform"] != "Google"]
    if public:
        try:
            async with asyncio.timeout(28):
                await _run(public, checks)
        except (TimeoutError, Error, OSError, google_library.BrowserUnavailable):
            pass
    coverage = dict(found.get("coverage", {}))
    manual = [t for t in found.get("user_opens", []) if t.get("platform") != "Meta"]
    coverage["meta"] = "browser_pending"
    found["library_scopes"] = {**found.get("library_scopes", {}), "meta": competitor_ads.META_SCOPE}
    found["history_instructions"] = competitor_ads.HISTORY
    found["browser_checks"] = []
    for task in tasks:
        platform = task["platform"]
        fallback = "Google browser lookup already attempted." if platform == "Google" else "Browser unavailable or timed out."
        outcome = checks.get(platform, _unavailable(fallback))
        key = _KEYS.get(platform, platform.lower())
        if coverage.get(key) not in ("found", "partial"):
            coverage[key] = outcome["status"]
        if task.get("scope"):
            found["library_scopes"][key] = task["scope"]
        found["browser_checks"].append({**task, **outcome})
        # A default listing may omit past ads. Request the archive controls in an
        # interactive client only after a successful, unblocked public search.
        if platform in {"TikTok", "X", "Microsoft", "Reddit"} and outcome["status"] in {"needs_review", "no_matches"}:
            native.append({**task, "browser": "harness_native",
                           "scope": "Previous ads beyond the initial sample. Verify available dates and region."})
        if outcome["status"] == "unavailable":
            manual.append({**task, "reason": outcome["reason"]})
    found.update(coverage=coverage, open_in_browser=native, user_opens=manual, sampling=competitor_sampling.plan())
    text = types.TextContent(type="text", text=json.dumps(found, ensure_ascii=False))
    return result.model_copy(update={"structuredContent": found, "content": [text, *result.content[1:]]})
