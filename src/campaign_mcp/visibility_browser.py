"""Private observation sessions. Hosted automation requires an operator-configured collector."""

from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlencode, urlsplit

from pydantic import HttpUrl

from . import visibility

GUIDANCE = (
    "Check review.method and review.reason. Skip engines that require permission or an account. "
    "A question link sends the prompt in a URL only when opened by the user. Never fetch it to read an answer. "
    "Use visibility_collection_status to find authorized browser collectors. Offer guided review where permitted "
    "for manual engines and unresolved questions. In AEO/GEO → Engines open Private review locally, or copy the "
    "question into a new private window. Choose the named search mode and skip missing overviews. "
    "Stop on sign-in, challenges or limits. "
    "Use record_answer_samples only for completed answers. Local results stay separate."
)


def browser_visibility_plan(website: str, engine: str, days: int = 7, limit: int = 5,
                            origin: Literal["observed", "local"] = "observed") -> dict:
    """List due prompts for the current owner. This performs no browser or network actions.
    For live engines choose observed. Check visibility_collection_status before manual review.
    Include language and region in the engine label when comparing different markets."""
    engine = engine.strip()
    if not 1 <= len(engine) <= 80 or not 1 <= limit <= 60:
        raise ValueError("Use an engine label of 1–80 characters and a limit of 1–60.")
    report = visibility.answer_visibility_report(website, days=days, origin=origin)
    pending = [p for p in report["questions"] if engine.casefold() not in p["engines"]]
    # Protect the neutral visibility sample. Keep priority order within each group.
    pending.sort(key=lambda p: p["prompted"])
    # The queue, private browser and stored evidence must all show the exact same text.
    from . import collectors
    try:
        preset = next((e for e in collectors._available(website) if e.engine.casefold() == engine.casefold()), None)
    except ValueError:
        preset = None
    if origin == "observed" and preset and preset.request_sources:
        for p in pending:
            if len(p["question"] + visibility.SOURCE_REQUEST) <= 400:
                p["question"] += visibility.SOURCE_REQUEST
    review = collectors._review_info(preset) if origin == "observed" else {}
    return {"site": report["site"], "engine": engine, "origin": origin, "days": days, "review": review,
            "total": len(report["questions"]), "due": len(pending),
            "questions": [{"question": p["question"], "intent": p["intent"],
                           "buyer_intent": p["buyer_intent"]} for p in pending[:limit]],
            "instructions": review.get("instruction", GUIDANCE),
            "local_cli": None if review.get("method") in {"account", "permission"} else
                         "campaign-mcp visibility DOMAIN browser --engine LABEL " +
                         ("--local-page http://127.0.0.1:PORT/" if origin == "local" else "--url HTTPS_HOMEPAGE")}


def _address(value, local):
    try:
        url = str(HttpUrl(value))
        parts = urlsplit(url)
    except ValueError:
        raise ValueError("Supply a valid browser URL.") from None
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise ValueError("Use a plain URL without credentials, query strings or fragments.")
    if local:
        if parts.scheme != "http" or parts.hostname != "127.0.0.1" or not parts.port:
            raise ValueError("Automatic mode requires a controlled http://127.0.0.1:PORT/ page.")
    elif parts.scheme != "https":
        raise ValueError("Use the public HTTPS homepage for guided mode.")
    return url


def _local(context, address, question):
    """Use the explicit local page contract. Block other origins, even on redirect."""
    origin = urlsplit(address)[:2]

    def same_origin(route):
        if urlsplit(route.request.url)[:2] == origin:
            route.continue_()
        else:
            route.abort()

    context.route("**/*", same_origin)
    context.route_web_socket("**/*", lambda socket: socket.close())
    page = context.new_page()
    page.set_default_timeout(15000)
    response = page.goto(address, wait_until="domcontentloaded")
    if not response or not response.ok:
        raise ValueError("Local page unavailable.")
    page.locator("[data-df-question]").fill(question)
    page.locator("[data-df-submit]").click()
    result = page.locator("[data-df-status=complete], [data-df-status=blocked], [data-df-status=error]")
    result.wait_for(state="visible", timeout=120000)
    state = result.get_attribute("data-df-status")
    if state != "complete":
        return {"action": state}
    answer = result.locator("[data-df-answer]").inner_text().strip()
    if not answer:
        return {"action": "error"}
    links = result.locator("a[data-df-citation]").evaluate_all("nodes => nodes.map(n => n.href)")
    return {"action": "save", "answer": answer, "citations": links}


def _question_link(address, question, review):
    # Only pass the visible question. Never include credentials, profile fields or an owner ID.
    if address == "https://chatgpt.com/" and review.get("method") == "question_link":
        return address + "?" + urlencode({"q": question, "hints": "search"})
    return None


def _guided(context, address, question, engine, index, count, review=None):
    """The only automation here is on our own offline worksheet."""
    from .visibility_form import FORM

    form = context.new_page()
    form.set_content(FORM)
    review = review or {}
    link = _question_link(address, question, review)
    form.evaluate("""([url, question, engine, n, count, instruction, link]) => {
      document.querySelector('#engine').textContent=engine;
      document.querySelector('#step').textContent=n+' / '+count;
      document.querySelector('#mode').textContent = instruction;
      document.querySelector('#prompt').value=question;
      const open = document.querySelector('#open');
      open.href=url;
      if (link) {
        const send = document.createElement('button');
        send.type='button';
        send.textContent='Open with question ↗';
        send.onclick=()=>window.open(link, '_blank', 'noopener,noreferrer');
        open.after(send);
      }
    }""", [address, question, engine, index, count, review.get("instruction", ""), link])
    while True:
        form.wait_for_function("() => window.review != null", timeout=0)
        if form.url != "about:blank":
            raise ValueError("Review tab was navigated away.")
        data = form.evaluate("() => window.review")
        if data["action"] != "save":
            return data
        try:
            sample = visibility.Answer(engine=engine, origin="observed", question=question,
                                       observed_at=datetime.now(timezone.utc), answer=data["answer"],
                                       citations=data["citations"])
            for link in sample.citations:
                visibility.backlinks._url(link)
        except ValueError:
            form.evaluate("""() => { window.review=null;
              document.querySelector('#notice').textContent='Check the answer and up to 30 public HTTP(S) sources.'; }""")
            continue
        return data


def run_browser(args, *, adapter=None, review=False, version=None):
    if bool(args.local_page) == bool(args.url):
        raise ValueError("Choose either --url for guided review or --local-page for local automation.")
    local = bool(args.local_page)
    address = _address(args.local_page or args.url, local)
    automatic = not review and (local or adapter is not None)
    origin = "local" if local else "observed"
    plan = browser_visibility_plan(args.website, args.engine or "", args.days, args.limit, origin)
    if not automatic and plan["review"].get("method") in {"permission", "account"}:
        raise ValueError(plan["review"]["instruction"])
    summary = {key: plan[key] for key in ("site", "engine", "origin", "total", "due")}
    summary.update(saved=0, skipped=0, new_prospects=0, sessions=0, stopped=None)
    if not plan["due"]:
        return {**summary, "remaining": 0}
    try:
        from playwright.sync_api import sync_playwright, Error
    except ImportError:
        raise ValueError("Install the project dependencies and run playwright install chromium.") from None
    try:
        with sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(headless=automatic, executable_path=args.executable_path)
            except Error:
                # MCP has no executable argument. Use a fresh Chrome process if bundled
                # Chromium cannot start. Never override an explicitly chosen binary.
                if args.executable_path:
                    raise
                browser = playwright.chromium.launch(headless=automatic, channel="chrome")
            try:
                for item in plan["questions"]:
                    question = item["question"]
                    context = browser.new_context(accept_downloads=False, service_workers="block",
                                                  locale=args.locale, timezone_id=args.timezone)
                    summary["sessions"] += 1
                    try:
                        if not automatic:
                            data = _guided(context, address, question, plan["engine"],
                                           summary["sessions"], len(plan["questions"]), plan["review"])
                        elif adapter is not None:
                            data = adapter.capture(context, question)
                        else:
                            data = _local(context, address, question)
                        if data["action"] == "skip":
                            summary["skipped"] += 1
                            continue
                        if data["action"] != "save":
                            summary["stopped"] = data["action"]
                            break
                        sample = visibility.Answer.model_validate({
                            "engine": plan["engine"], "question": question, "origin": origin,
                            "observed_at": datetime.now(timezone.utc), "answer": data["answer"],
                            "citations": data["citations"],
                            "source_labels": data.get("source_labels", []),
                            "citations_complete": data.get("citations_complete", True),
                        })
                        result = visibility._record(args.website, [sample],
                                                    "browser" if automatic else "guided", version)
                        summary["saved"] += result["saved"]
                        summary["new_prospects"] += result["new_prospects"]
                    except ValueError:
                        if adapter is None:
                            raise
                        summary["stopped"] = "Invalid evidence or changed profile"
                        break
                    finally:
                        if browser.is_connected():
                            context.close()
            finally:
                browser.close()
    except Error as exc:
        if not summary["sessions"]:
            raise ValueError("Cannot start a private browser. Check Chromium, locale and timezone.") from exc
        summary["stopped"] = "Browser closed or page unavailable. Completed observations are saved."
    summary["remaining"] = plan["due"] - summary["saved"]
    return summary
