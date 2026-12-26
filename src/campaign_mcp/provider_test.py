"""Operator-owned test transport and a read-only Telos browser diagnostic."""
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .tracking_browser import tagged_visit

SITES = {"telosplatforms.com", "www.telosplatforms.com"}
APP = "app.telosplatforms.com"


def probe(request):
    if request["preview"]:
        return {}
    host = urlsplit(request["url"]).netloc
    endpoint = os.getenv("DF_PROVIDER_TEST_URL", "")
    token = os.getenv("DF_PROVIDER_TEST_TOKEN")
    approved = os.getenv("DF_PROVIDER_TEST_HOSTS", "").split(",")
    if endpoint and token and host and host in approved and request["account"] and request["currency"]:
        try:
            return provider_test(request, endpoint, token)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            pass
    if host not in SITES:
        return {}
    # Keep synchronous Playwright off the MCP event loop. Do not forward credentials.
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH", "DF_TELOS_BACKEND") if k in os.environ}
    result = subprocess.run([sys.executable, "-m", "campaign_mcp.provider_test"], input=json.dumps(request),
                            text=True, capture_output=True, env=env, timeout=28, check=True,
                            cwd=Path(__file__).resolve().parent.parent)
    return json.loads(result.stdout)


def provider_test(request, endpoint, token):
    """Start a sandbox journey, then independently fetch the observed trace and test receipts."""
    url = urlsplit(endpoint)
    if url.scheme != "https" or not url.hostname or url.username or url.query or url.fragment:
        raise ValueError("Invalid operator test service")
    # Never follow a job URL from the campaign or response. No live mode or provider write fallback.
    path = endpoint.rstrip("/") + "/test-runs"
    with httpx.Client(headers={"Authorization": "Bearer " + token}, timeout=6, trust_env=False,
                      follow_redirects=False) as client:
        start = client.post(path, json=dict(request, mode="provider_test"))
        start.raise_for_status()
        if start.json().get("challenge") != request["challenge"]:
            raise ValueError("Mismatched test run")
        with client.stream("GET", path + "/" + request["challenge"]) as response:
            response.raise_for_status()
            data = bytearray()
            for part in response.iter_bytes():
                data.extend(part)
                if len(data) > 65536:
                    raise ValueError("Oversized test trace")
    trace = json.loads(data)
    if not isinstance(trace, dict) or trace.get("mode") != "provider_test":
        raise ValueError("No test evidence")
    return trace


def browser_trace(request, browser, backend, routes=None):
    """Only GET the marketing page, signup and static assets. No form submissions or vendor scripts."""
    context = browser.new_context(service_workers="block")
    landing = urlsplit(request["url"])
    allowed = {landing.netloc: landing.path or "/", APP: "/signup"}

    def restrict(route):
        req = route.request
        target = urlsplit(req.url)
        if (req.method == "GET" and target.scheme == "https" and target.netloc in allowed
                and (req.resource_type == "document" and target.path == allowed[target.netloc]
                     or req.resource_type in ("script", "stylesheet", "font") and target.path.startswith("/assets/"))):
            return routes(route) if routes else route.continue_()
        route.abort()

    context.route("**/*", restrict)
    context.add_init_script("""window.getCkyConsent = () => ({isUserActionCompleted:true,
        categories: {advertisement:location.hostname === 'app.telosplatforms.com'}});""")
    page = context.new_page()
    page.set_default_timeout(6500)
    observed = """() => (window.dataLayer || []).filter(e => ['df_landing','df_cta'].includes(e?.event))
      .map(e => ({kind:e.event.slice(3), tags:e.tags}))"""
    try:
        page.goto(tagged_visit(request))
        link = page.locator('a[href^="https://app.telosplatforms.com/signup"]').first
        link.wait_for(state="attached")
        before = page.evaluate(observed)
        page.evaluate("""() => {
          window.getCkyConsent = () => ({isUserActionCompleted:true, categories:{advertisement:true}});
          document.dispatchEvent(new CustomEvent('cookieyes_consent_update',{detail:{accepted:['advertisement']}}));
          window.dfAttribution?.consent?.(true);
          document.addEventListener('click', e => e.preventDefault(), {capture:true, once:true});
        }""")
        href = link.evaluate("a => {a.click(); return a.href}")
        events = page.evaluate(observed)
        if urlsplit(href).netloc != APP or urlsplit(href).path != "/signup":
            raise ValueError("Unexpected signup destination")
        page.goto(href)
        page.wait_for_function("() => sessionStorage.getItem('telos.signup-attribution') !== null")
        tags = page.evaluate("JSON.parse(sessionStorage.getItem('telos.signup-attribution'))")
        # Only the expected synthetic tags cross into the disposable measurement database.
        tags = {k: v for k, v in request["tags"].items() if tags.get(k) == v}
        events.extend(backend(tags))
        return dict(mode="simulation", challenge=request["challenge"], revision=request["revision"],
                    destination=request["url"], before_consent=before, consent_granted=True,
                    click_capture=request["challenge"] in tags.values(), events=events, receipts=[])
    finally:
        context.close()


def sandbox(tags):
    backend = Path(os.getenv("DF_TELOS_BACKEND", Path.home() / "Documents/Codex/Telos/apiBackEnd"))
    if not backend.is_absolute():
        raise ValueError("Use an absolute path to the trusted Telos backend")
    result = subprocess.run([backend / "venv/bin/python", "-m", "scripts.campaign_attribution_test"],
                            input=json.dumps(tags), cwd=backend, text=True, capture_output=True, check=True, timeout=6)
    return json.loads(result.stdout)


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright

    request = json.load(sys.stdin)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome" if sys.platform == "darwin" else None)
        print(json.dumps(browser_trace(request, browser, sandbox)))
        browser.close()
