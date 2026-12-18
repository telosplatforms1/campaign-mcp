"""Resolve a public advertiser through the visible Ad Library picker, never private endpoints."""
import asyncio
import os
import re
import time
import unicodedata
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Error, TimeoutError as BrowserTimeout, async_playwright

from . import drafts, google_library
from .storage import database
from .drafts import DraftError
from .library_browser import _BLOCK

LIBRARY = "https://www.facebook.com/ads/library/?active_status=all&ad_type=all&country=ALL&media_type=all"
NATIVE = ("In Claude use Claude in Chrome. In Codex use the in-app browser. "
          "Open the Meta Ad Library in a new tab, select All ads, type the advertiser name and "
          "use the Advertisers suggestions. Verify the page name, handle and domain. "
          "Read view_all_page_id from the selected page URL, then call search_meta_library "
          "with that page_id for ACTIVE and INACTIVE separately. If the identity is ambiguous, "
          "report it as unverified. Never guess an ID or retry a block.")
_lock = asyncio.Lock()
_recent = {}


def normalized(name):
    return "".join(c for c in unicodedata.normalize("NFKC", name).casefold() if c.isalnum())


def page_number(url):
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    values = query.get("view_all_page_id", [])
    if (parts.scheme == "https" and parts.netloc == "www.facebook.com"
            and parts.path.rstrip("/") == "/ads/library" and query.get("search_type") == ["page"]
            and len(values) == 1 and re.fullmatch("[0-9]{1,30}", values[0])):
        return values[0]
    return ""


def _directory():
    return database(drafts.store_path().with_name("meta-advertisers.sqlite3"))


def remember_meta_advertiser(page_name: str, library_url: str) -> dict:
    """Remember an exact public Meta advertiser picker selection locally for 30 days.

    Pass the displayed page name and the Meta Ad Library URL after selecting that advertiser.
    Never use a keyword link, an ad ID or a guessed ID. Name matches still require domain verification.
    """
    page_name = page_name.strip()
    key = page_number(library_url)
    if not key or not normalized(page_name) or len(page_name) > 100:
        raise DraftError("Provide the displayed name and a Meta advertiser selection URL.")
    with _directory() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS advertisers (
            name TEXT, label TEXT, page TEXT, seen INTEGER, PRIMARY KEY(name,page))""")
        db.execute("DELETE FROM advertisers WHERE seen < ?", (time.time() - 30 * 86400,))
        db.execute("INSERT OR REPLACE INTO advertisers VALUES (?,?,?,?)",
                   (normalized(page_name), page_name, key, int(time.time())))
    return {"page_id": key, "page_name": page_name, "state": "name_match"}


def _known(name):
    if not drafts.store_path().with_name("meta-advertisers.sqlite3").exists():
        return None
    with _directory() as db:
        rows = db.execute("SELECT label,page,seen FROM advertisers WHERE name=? AND seen>=?",
                          (normalized(name), time.time() - 30 * 86400)).fetchall()
    if len(rows) > 1:
        return {"state": "ambiguous", "exact_matches": len(rows)}
    if rows:
        label, key, seen = rows[0]
        return {"state": "name_match", "page_id": key, "page_name": label, "source": "saved_picker",
                "observed_at": seen, "source_url": LIBRARY + "&search_type=page&view_all_page_id=" + key}


async def _pick(page, name):
    page.set_default_timeout(5500)
    response = await page.goto(LIBRARY, wait_until="domcontentloaded", timeout=12000)
    if not response or not response.ok:
        return {"state": "unavailable", "reason": f"Library HTTP {response.status}" if response else "No response"}
    if urlsplit(page.url).netloc != "www.facebook.com" or _BLOCK.search(await page.locator("body").inner_text()):
        return {"state": "unavailable", "reason": "Redirect, login, consent or access check"}
    category = page.get_by_role("combobox", name="Ad category")
    if await category.count():
        await category.click()
        await page.get_by_text("All ads", exact=True).first.click()
    box = page.get_by_role("searchbox")
    await box.fill(name)
    # Scope to the visible advertiser suggestions, excluding keyword matches and deleted pages.
    heading = page.get_by_role("heading", name="Advertisers", exact=True)
    await heading.wait_for()
    options = heading.locator("xpath=following::*[self::ul or @role='list'][1]").get_by_role("heading")
    await options.first.wait_for()
    names = await options.all_inner_texts()
    matches = [i for i, label in enumerate(names) if normalized(label) == normalized(name)]
    if len(matches) != 1:
        return {"state": "ambiguous" if matches else "unverified", "exact_matches": len(matches)}
    chosen = options.nth(matches[0])
    label = (await chosen.inner_text()).strip()
    if normalized(label) != normalized(name):
        return {"state": "unverified"}
    await chosen.click()
    await page.wait_for_url(lambda url: bool(page_number(url)), wait_until="commit")
    key = page_number(page.url)
    if not key:
        return {"state": "unverified"}
    return {"state": "name_match", "page_id": key, "page_name": label,
            "source_url": LIBRARY + "&search_type=page&view_all_page_id=" + key}


async def resolve(name):
    """Single flight per local server. Share the same picker result between both status calls."""
    if known := _known(name):
        return known
    if os.environ.get("CAMPAIGN_MCP_META_PICKER") == "off":
        return {"state": "unavailable", "reason": "Interactive picker disabled. Using public API evidence only."}
    async with _lock:
        now = time.monotonic()
        for key in list(_recent):
            if _recent[key][0] <= now:
                del _recent[key]
        key = name.casefold()
        if None in _recent:
            return _recent[None][1]
        if key in _recent:
            return _recent[key][1]
        try:
            async with asyncio.timeout(30), async_playwright() as driver:
                browser = await google_library._launch(driver, headless=False)
                try:
                    page = await browser.new_page(locale="en-US", accept_downloads=False, service_workers="block")
                    result = await _pick(page, name)
                finally:
                    await browser.close()
        except (BrowserTimeout, TimeoutError):
            result = {"state": "unavailable", "reason": "Advertiser picker did not load or selection timed out"}
        except (Error, OSError, google_library.BrowserUnavailable):
            result = {"state": "unavailable", "reason": "Interactive advertiser browser unavailable"}
        if result.get("page_id"):
            remember_meta_advertiser(result["page_name"], result["source_url"])
        if result.get("reason") in {"Library HTTP 401", "Library HTTP 403", "Library HTTP 429",
                                    "Redirect, login, consent or access check"}:
            _recent[None] = (time.monotonic() + 900, result)
        _recent[key] = (time.monotonic() + 300, result)
        return result
