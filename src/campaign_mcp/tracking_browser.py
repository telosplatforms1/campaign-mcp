"""Playwright helpers for a site's trusted test adapter. No browser is started by an MCP argument."""

from urllib.parse import parse_qsl, urlencode, urlsplit


def tagged_visit(request):
    """Keep all real campaign parameters, add the test click ID only on this isolated visit."""
    url = urlsplit(request["url"])
    query = dict(parse_qsl(url.query, keep_blank_values=True))
    query.update(request["tags"])
    return url._replace(query=urlencode(query)).geturl()


def observation(request, kind, url):
    values = dict(parse_qsl(urlsplit(url).query))
    return {"kind": kind, "tags": {k: values[k] for k in request["tags"] if k in values}}


def preview_signup(request, *, trusted_page, cta, browser_channel=None, prepare=None):
    """Follow a local preview to its outgoing signup link without contacting the app or an ad network.

    The operator supplies a fixed local origin and path. The site adapter can install fixtures, e.g.
    a mocked rate card, and supply a selector for the intended signup link. This is diagnostic only.
    """
    from playwright.sync_api import sync_playwright

    target = urlsplit(trusted_page)
    if target.hostname not in ("127.0.0.1", "localhost", "::1") or target.scheme not in ("http", "https"):
        raise ValueError("Use an operator-selected local site preview.")
    if not request["preview"] or urlsplit(request["url"])._replace(query="").geturl() != trusted_page:
        raise ValueError("The preview origin or route changed.")

    def local_only(route):
        url = urlsplit(route.request.url)
        if (route.request.method == "GET" and (url.scheme, url.netloc) == (target.scheme, target.netloc)
                and (url.path == target.path or route.request.resource_type in ("stylesheet", "script", "image", "font"))):
            route.continue_()
        else:
            route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=browser_channel)
        try:
            context = browser.new_context(service_workers="block")
            context.route("**/*", local_only)
            page = context.new_page()
            page.set_default_timeout(8000)
            if prepare:
                prepare(page)
            page.goto(tagged_visit(request), wait_until="networkidle")
            if urlsplit(page.url)._replace(query="").geturl() != trusted_page:
                raise ValueError("Unexpected landing page.")
            anchor = page.locator(cta)
            page.evaluate("""() => document.addEventListener('click', event => {
                if (event.target.closest('a')) event.preventDefault();
            })""")
            anchor.click()
            href = anchor.evaluate("element => element.href")
            return href, [observation(request, "landing", page.url), observation(request, "cta", href)]
        finally:
            browser.close()
