"""Browser-only adapters. Read completed responses from visible controls and answer cards."""
import re
from time import monotonic
from urllib.parse import urlsplit


class Stop(Exception):
    """A non-observation. Never turn a challenge or an incomplete answer into evidence."""


def _gemini_service(item, parts):
    # Only Gemini's own app needs these web dependencies. Never forward browser
    # traffic to configured third-party origins or open these as documents.
    return (item.adapter == "gemini" and item.url == "https://gemini.google.com/"
            and parts.scheme == "https" and parts.netloc in {
                "geminiweb-pa.clients6.google.com", "waa-pa.clients6.google.com"})


def _guard(item, context, page):
    """Filter each request, including redirect hops, without buffering streamed answers."""
    origin = urlsplit(item.url)[:2]
    stopped = []
    session = context.new_cdp_session(page)

    def request(event):
        req = event["request"]
        parts = urlsplit(req["url"])
        same = parts[:2] == origin
        resource = event.get("resourceType")
        allowed = same or (parts.scheme == "https" and parts.netloc in item.assets
                            and req["method"] == "GET" and resource in {"Stylesheet", "Script", "Font", "Image"})
        if _gemini_service(item, parts) and resource in {"XHR", "Fetch", "Preflight"}:
            allowed = True
        if resource == "Document" and not same:
            stopped.append("Unexpected navigation")
        from playwright.sync_api import Error
        try:
            if allowed and not stopped:
                session.send("Fetch.continueRequest", {"requestId": event["requestId"]})
            else:
                session.send("Fetch.failRequest", {"requestId": event["requestId"], "errorReason": "BlockedByClient"})
        except Error:
            # A final analytics request can race private-context teardown.
            stopped.append("Browser session closed")

    def response(result):
        if urlsplit(result.url)[:2] != origin and not _gemini_service(item, urlsplit(result.url)):
            return
        if result.status in (401, 403, 407, 429):
            stopped.append(f"Access or rate limit (HTTP {result.status})")
        elif result.status >= 400 and result.request.resource_type in ("document", "xhr", "fetch", "eventsource"):
            stopped.append(f"Provider error (HTTP {result.status})")

    session.on("Fetch.requestPaused", request)
    session.send("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]})
    page.on("response", response)
    context.on("page", lambda popup: popup.close() if popup != page else None)
    blocked = page.locator(item.selectors.blocked + ',input[type=password],iframe[src*="captcha" i],'
                           '[autocomplete="one-time-code"],[id*="captcha" i],[class*="captcha" i]')

    def check():
        if stopped:
            raise Stop(stopped[0])
        if urlsplit(page.url)[:2] != origin:
            raise Stop("Unexpected navigation")
        if blocked.filter(visible=True).count():
            raise Stop("Challenge, login or provider error")
    return check


def _card(panel, selectors, *, gemini=False):
    # Remove citation chips before counting names. Ordinary search results outside the
    # completed answer and links hidden in scripts are deliberately excluded.
    answer = panel.locator(selectors.answer).filter(visible=True)
    if answer.count() != 1:
        raise Stop("Missing or ambiguous answer")
    links = panel.locator(selectors.citations).filter(visible=True).evaluate_all(
        "nodes => [...new Set(nodes.map(n => n.href).filter(u => /^https?:/.test(u)))]")
    text = answer.evaluate("""(el, citations) => {
      const copy = el.cloneNode(true);
      const old = el.querySelectorAll('*'), nodes = copy.querySelectorAll('*');
      old.forEach((n,i) => {
        if (n.hidden || n.getAttribute('aria-hidden') === 'true' || getComputedStyle(n).display === 'none'
             || getComputedStyle(n).visibility === 'hidden') nodes[i].remove();
      });
      copy.querySelectorAll('script,style,noscript,button,svg,sources-carousel-inline,source-inline-chip,'+citations).forEach(n=>n.remove());
      copy.querySelectorAll('p,li,div,br,h1,h2,h3,h4,tr,td').forEach(n=>n.after('\\n'));
      return copy.textContent;
    }""", "link-block" if gemini else selectors.citations)
    return {"answer": text, "citations": links}


def _overview(page, selectors, question):
    # A Gradio results table is a ranked search list. Only inline URLs explicitly
    # present in the AI overview qualify as citations.
    status = page.locator(selectors.complete).input_value().strip()
    if not status:
        return None
    if "successful" not in status.casefold() or "unsuccessful" in status.casefold():
        raise Stop("Search did not succeed")
    answer = page.locator(selectors.answer).input_value().strip()
    if not answer:
        raise Stop("No AI overview returned")
    if page.locator(selectors.prompt).input_value().strip() != question:
        raise Stop("Different question returned")
    links = list(dict.fromkeys(u.rstrip(".,;") for u in re.findall(r'https?://[^\s<>\]")]+', answer)))
    return {"answer": answer, "citations": links}


def _direct_sources(links):
    """Do not infer source addresses from Google search or redirect targets."""
    for link in links:
        parts = urlsplit(link)
        if (parts.hostname in {"google.com", "www.google.com", "gemini.google.com"}
                and parts.path.rstrip("/") in {"/search", "/url", "/app"}):
            continue
        yield link


def _read(page, item, question, check):
    sel = item.selectors
    prompt = page.locator(sel.prompt).filter(visible=True)
    prompt.first.wait_for(state="visible")
    check()
    if prompt.count() != 1:
        raise Stop("Ambiguous prompt")
    complete = page.locator(sel.complete).filter(visible=True)
    if item.adapter == "overview-form":
        if complete.input_value().strip() or page.locator(sel.answer).input_value().strip():
            raise Stop("Answer already present before submission")
        if sel.enable:
            page.locator(sel.enable).check()
    elif complete.count():
        raise Stop("Answer already present before submission")
    if item.adapter in {"assistant-turn", "search-panel"} and sel.enable:
        control = page.locator(sel.enable).filter(visible=True)
        if control.count() != 1:
            raise Stop("Search mode unavailable")
        if control.get_attribute("aria-pressed") != "true":
            control.click()
            check()
    prompt.fill(question)
    check()
    if sel.submit == "Enter":
        prompt.press("Enter")
    else:
        page.locator(sel.submit).filter(visible=True).click()
    deadline = monotonic() + item.timeout_seconds
    prior = stable = None
    enabled = False
    while monotonic() < deadline:
        check()
        if item.adapter == "search-card" and sel.enable and not enabled:
            switch = page.locator(sel.enable).filter(visible=True)
            if switch.count() == 1:
                switch.click()
                enabled = True
                continue
        data = None
        if item.adapter == "overview-form":
            data = _overview(page, sel, question)
        elif complete.count() == 1 and not (sel.busy and page.locator(sel.busy).filter(visible=True).count()):
            data = _card(complete, sel, gemini=item.adapter == "gemini")
        elif complete.count() > 1:
            raise Stop("Ambiguous completed answer")
        if data and data == prior and monotonic() - stable >= 1.2:
            check()
            text = data["answer"] = "\n".join(line.strip() for line in data["answer"].splitlines() if line.strip())
            if not text or re.match(r"(?i)^(?:error\b|failed to|unable to|verify (?:that )?you|sign in to |"
                                    r"log in to |too many requests|rate limit|access denied|captcha\b|"
                                    r"something went wrong|try again later|no results found)", text):
                raise Stop("Empty response, login or provider error")
            if item.adapter == "gemini":
                chips = complete.locator("sources-carousel-inline, source-inline-chip").filter(visible=True)
                links = data["citations"]
                data["citations"] = list(_direct_sources(links))[:30]
                if chips.count() or not links or len(links) != len(data["citations"]):
                    # A publisher chip without a visible URL is not a backlink lead.
                    # Keep the source names, but exclude this answer from URL rates.
                    data["source_labels"] = list(dict.fromkeys(label.strip()[:160] for label in
                                                   chips.all_inner_texts() if label.strip()))[:60]
                    data["citations_complete"] = False
            return dict(action="save", **data)
        if data != prior:
            prior, stable = data, monotonic()
        page.wait_for_timeout(300)
    raise Stop("No completed AI response")


def capture(item, context, question):
    from playwright.sync_api import Error
    context.route_web_socket("**/*", lambda socket: socket.close())
    page = context.new_page()
    page.set_default_timeout(min(30000, item.timeout_seconds * 1000))
    check = _guard(item, context, page)
    try:
        page.goto(item.url, wait_until="domcontentloaded")
        check()
        return _read(page, item, question, check)
    except Stop as exc:
        return {"action": str(exc)}
    except Error:
        try:
            check()
        except Stop as exc:
            return {"action": str(exc)}
        except Error:
            pass
        return {"action": "Browser unavailable or interface changed"}
