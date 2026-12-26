"""Read a competitor homepage without saving website setup or starting research."""
from base64 import b64encode
import json
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from pydantic import HttpUrl

from . import backlinks, logos, website_audit, x_competitor_ads


def _clean(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def _organization(page):
    for script in page.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.get_text())
        except (ValueError, RecursionError):
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else data
        if isinstance(nodes, list):
            for node in nodes:
                if isinstance(node, dict) and node.get("@type") in ("Organization", "Corporation", "LocalBusiness"):
                    return node
    return {}


def _logo(page, url, organization):
    mark = organization.get("logo")
    if isinstance(mark, dict):
        mark = mark.get("url")
    candidates = [mark] + [n.get("src") or n.get("href") for n in page.select(
        'header img[alt*="logo" i], nav img[src*="logo" i], link[rel~="apple-touch-icon"], link[rel~="icon"]')]
    for src in list(dict.fromkeys(s for s in candidates if isinstance(s, str) and s and
                                 not s.startswith("data:") and not s.lower().endswith(".svg")))[:2]:
        try:
            _, raw = logos._fetch(urljoin(url, src))
            image = logos._open(raw)
            image.thumbnail((180, 80))
            return "data:image/png;base64," + b64encode(logos._png(image)).decode("ascii")
        except Exception:
            # Missing or unsupported artwork must not prevent company review.
            continue
    return ""


def preview(site, value):
    if not isinstance(value, str) or len(value) > 2048 or "\\" in value:
        raise ValueError("Enter a public website URL.")
    target = HttpUrl(backlinks._website(value.strip()))
    domain = backlinks._host(target)
    if (target.port not in (80, 443, None) or len(domain) > 253 or
            not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain)):
        raise ValueError("Enter a valid competitor domain.")
    if backlinks._belongs(domain, site) or backlinks._belongs(site, domain):
        raise ValueError("Enter the competitor’s website instead of your own.")

    url, html, error = website_audit.Reader(domain).read(f"https://{target.host}/")
    if error or not html:
        raise ValueError("Could not read this website. Check the URL or try again later.")
    page = BeautifulSoup(html, "html.parser")
    title = _clean(page.title.get_text(" ")) if page.title else ""
    if re.search(r"domain (?:is )?for sale|buy this domain|domain parking|may be for sale|sedo domain|parked free|just a moment|access denied|"
                 r"verify you are human|website coming soon|default web site page|404 not found|"
                 r"welcome to nginx|this domain is parked", title + " " + page.get_text(" ", strip=True)[:500], re.I):
        raise ValueError("This looks like a placeholder or blocked page. Enter the company’s homepage.")

    def meta(selector):
        tag = page.select_one(selector)
        return _clean(tag.get("content")) if tag else ""

    org = _organization(page)
    name = meta('meta[property="og:site_name"]') or _clean(org.get("name")) or meta('meta[name="application-name"]')
    description = (meta('meta[name="description" i]') or meta('meta[property="og:description"]')
                   or _clean(org.get("description")))
    def key(text):
        return re.sub(r"[^a-z0-9]", "", text.lower())

    label = domain.split(".")[0]
    parts = re.split(r"\s+[–—-]\s+|[|:•]", title)
    if not name:
        name = next((p.strip() for p in parts if key(p) and key(p) in (key(label), key(domain))), "")
        if not name and description and len(parts) > 1:
            name = parts[0].strip()
    if (not 1 < len(name) <= 120 or not any(c.isalpha() for c in name)
            or name.lower() in {"home", "homepage", "welcome", "index", "sign in", "login", "coming soon"}
            or not (description or page.select_one("h1, main, header"))):
        raise ValueError("Could not identify a company on this page. Check the company’s homepage URL.")
    match = bool(key(name)) and (key(name) in key(domain) or (len(key(label)) >= 3 and key(label) in key(name)))
    return dict(name=name, domain=domain, description=description[:350], logo=_logo(page, url, org),
                mismatch=not match, x_handle=x_competitor_ads.handle(page, org),
                x_configured=x_competitor_ads.configured())
