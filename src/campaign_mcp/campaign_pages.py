"""Render an isolated landing-page draft or an integration kit for a chosen URL."""

from html import escape
from io import BytesIO
import json
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit, urlunsplit
from zipfile import ZipFile, ZIP_DEFLATED

from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, Response

from . import drafts, landing_pages, onboarding

ROOT = Path(__file__).parent
CHANNELS = {"facebook": "meta", "instagram": "meta", "chatgpt": "openai", "youtube": "google",
            "bing": "microsoft"}
GUIDE = (
    "Automatically reuse the selected matching destination or build the campaign route using the supplied "
    "private draft. Never assume that an example design URL is the destination. Check product, offer and CTA. "
    "Use site_files directly. Do not ask the user to install the ZIP. Inspect the actual site project, "
    "integrate the tracking helper with the site's consent manager, "
    "signup and first-payment handlers and existing server conversion APIs. Use the existing equivalent "
    "when already installed. Test click preservation through redirects and verify the live provider receipts. "
    "A private kit, a browser event or a screenshot cannot authorize delivery. Without site access, "
    "keep the draft private and identify the missing integration. Obtain approval before publishing."
)


def _text(value):
    if isinstance(value, list):
        value = next((v for v in value if v.strip()), "")
    return str(value or "").strip()


def describe(board_id, board, card=None, site=""):
    items = [i for i in board["items"] if i.get("status") not in {"skipped", "ran"}]
    if board.get("competitor_of") or (not card and board["items"] and not items):
        return None
    card = card or {}
    spec = board.get("landing_page") or {}
    site = site or spec.get("site", "")
    raw = card.get("url", "") if card else board.get("destination_url", "")
    if not site:
        try:
            site = onboarding.brand_key(raw or board["brand"]).removeprefix("www.")
        except ValueError:
            site = ""
    if "." not in site:
        site = ""
    cleaned = ""
    tagged = ""
    if raw:
        try:
            parts = urlsplit(raw)
            # A single reviewed ad may already have its own attribution tags.
            # Never carry one placement's source or click IDs onto another.
            if not card and parts.query and len(items) == 1:
                channel = items[0]["placement"].split("_")[0]
                pairs = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True)
                tags = dict(pairs)
                if (len(tags) == len(pairs) and set(tags) <= {
                        "utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term"}
                        and all(v.strip() for v in tags.values())
                        and tags.get("utm_source") == CHANNELS.get(channel, channel)
                        and tags.get("utm_medium") == "paid"
                        and tags.get("utm_campaign") and tags.get("utm_content")):
                    tagged = raw
            if card or tagged:
                raw = urlunsplit(parts._replace(query=""))
            cleaned = landing_pages.destination(raw, site or None)
        except ValueError:
            pass
    public = cleaned or (f"https://{site}/campaigns/{board_id}" if site else "")
    text = {**board.get("text", {}), **(items[0].get("text", {}) if items else {})}
    def copy(field, *keys):
        return _text(card.get(field) or spec.get(field)) or next(
            (_text(text[k]) for k in keys if _text(text.get(k))), "")
    title = copy("page_title", "headline", "headlines", "title") or board["name"]
    body = copy("page_body", "description", "descriptions", "primary_text", "body", "caption")
    signup = spec.get("signup_url") or card.get("signup_url", "")
    ready = bool(public and (cleaned or (signup and title and body)))
    links = {}
    if card and public:
        links[card["id"]] = card.get("url") or drafts._tagged(
            public, card["platform"], site, card["keyword"], card["id"])
    elif public:
        for item in items:
            channel = item["placement"].split("_")[0]
            links[item["id"]] = tagged if tagged and cleaned else drafts._tagged(public, CHANNELS.get(channel, channel), site,
                                                item.get("hook", ""), item["id"])
    return dict(mode="reuse" if cleaned else "build", public_url=public, signup_url=signup,
                tracking={card["id"]: card["tracking"]} if card.get("tracking") else {},
                campaign_id=board_id, brand=board["brand"], title=title, body=body,
                cta=copy("cta", "cta", "call_to_action") or "Get started", links=links,
                status="review" if ready else "needs_site_or_copy", preview_path=f"/campaigns/{board_id}/landing",
                kit_path=f"/campaigns/{board_id}/landing.zip",
                next=GUIDE if ready else "Supply the campaign site, verified page copy and signup URL before publication.")


def _load(board_id):
    from . import boards
    data = boards.get_creative_board(board_id)
    page = data.get("landing")
    if not page:
        raise drafts.DraftError("This board has no campaign landing page.")
    return page


def campaign_landing_page(board_id: str) -> dict:
    """Get the automatic page draft or reuse plan, per-item links and private site integration files.
    Open the preview and use the kit in the actual website project. Never publish private links.
    """
    from .board_server import running_board
    from . import boards
    page = _load(board_id)
    if page["mode"] == "reuse":
        data = boards.get_creative_board(board_id)
        if data.get("board") and data.get("kind") != "proposal":
            for item in data["board"]["items"]:
                key = item["id"]
                if item.get("status") != "approved" or key in page["tracking"]:
                    continue
                try:
                    page["tracking"][key] = check_board_attribution(board_id, data["revision"], key, "")
                except (ValueError, drafts.DraftError):
                    page["tracking"][key] = {"status": "unverified", "issues": ["Check the current placement."]}
    server = running_board()
    base = f"http://127.0.0.1:{server.socket.getsockname()[1]}"
    return dict(page, site_files=site_files(page), preview_url=base + page["preview_path"] + "?key=" + server.token,
                integration_zip=base + page["kit_path"] + "?key=" + server.token,
                workflow=GUIDE + " " + landing_pages.LANDING_PAGE_GUIDANCE)


def render(page, preview=True):
    info = {k: escape(str(v), quote=True) for k, v in page.items()}
    base = "/assets/" if preview else "./"
    reuse = page["mode"] == "reuse"
    title = info["title"]
    body = info["body"] or "Add the campaign offer and supporting details before publishing."
    cta = (f'<a href="{info["signup_url"]}" data-df-signup>{info["cta"]} ↗</a>'
           if page["signup_url"] else '<span>Signup destination pending</span>')
    notice = ""
    if preview:
        notice = f'<aside>Private preview <a href="{info["kit_path"]}">Download integration kit ↓</a></aside>'
        checks = page.get("tracking", {})
        verified = sum(checks.get(key, {}).get("status") == "verified" for key in page["links"])
        total = len(page["links"])
        if total:
            notice += f"<p>Attribution verified for {verified} of {total} destinations. "
            notice += ("Separate launch approval required." if verified == total
                       else "Attribution incomplete. Separate launch approval required.") + "</p>"
            issues = dict.fromkeys(issue for result in checks.values() for issue in result.get("issues", []))
            if issues:
                notice += "<ul>" + "".join(f"<li>{escape(issue)}</li>" for issue in issues) + "</ul>"
        if page["status"] == "needs_site_or_copy":
            notice += "<p>Draft only. Confirm the site, page copy and signup link before publishing.</p>"
        if reuse:
            notice += (f'<section><h2>Reuse the existing page</h2><a href="{info["public_url"]}" '
                       'rel="noreferrer noopener" target="_blank">Open destination ↗</a>'
                       '<p>Install or verify the tracking integration on that page. Check signup and first payment '
                       'before launch.</p></section>')
    content = "" if reuse else f"""
    <section class="hero"><small>{info["brand"]}</small><h1>{title}</h1>{cta}</section>
    <section><p>{body}</p></section><section><h2>{info["cta"]}</h2>{cta}</section>"""
    consent = "" if preview else """<aside data-df-consent hidden>
    Allow advertising measurement to link this visit to your signup and first payment?
    <button type="button" data-df-allow>Allow</button><button type="button" data-df-deny>Decline</button></aside>"""
    script = "" if preview else '<script defer src="./campaign-attribution.js"></script>'
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1"><meta name="referrer" content="no-referrer">
    <title>{title}</title><link rel="stylesheet" href="{base}campaign-landing.css">{script}</head>
    <body><main>{notice}{consent}{content}</main></body></html>"""


def site_files(page):
    """Provide the files directly to the coding client as well as in the board download."""
    assets = {
        "campaign-attribution.js": (ROOT / "board/campaign-attribution.js").read_text(),
        "attribution-server.mjs": (ROOT / "attribution-server.mjs").read_text(),
        "README.md": (ROOT / "attribution-install.md").read_text(),
    }
    if page["mode"] == "build":
        assets["index.html"] = render(page, preview=False)
        assets["campaign-landing.css"] = (ROOT / "board/campaign-landing.css").read_text()
    else:
        target = escape(page["signup_url"], quote=True)
        assets["tracking-snippet.html"] = (
            f'<script defer src="/campaign-attribution.js" data-signup-url="{target}"></script>'
        )
    return assets


def bundle(page):
    buf = BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as archive:
        # Keep private board routes and transient verification results out of deployable metadata.
        fields = ("brand", "mode", "campaign_id", "public_url", "signup_url", "links", "status")
        archive.writestr("campaign.json", json.dumps({k: page[k] for k in fields}, indent=2))
        for name, text in site_files(page).items():
            archive.writestr(name, text)
    return buf.getvalue()


async def serve(request):
    try:
        page = await run_in_threadpool(_load, request.path_params["board_id"])
    except drafts.DraftError:
        return Response(status_code=404)
    if request.url.path.endswith(".zip"):
        return Response(bundle(page), media_type="application/zip",
                        headers={"Content-Disposition": 'attachment; filename="campaign-site.zip"'})
    return HTMLResponse(render(page))


def check_board_attribution(board_id: str, revision: str, item_id: str, currency: str,
                            account: str = "", purchase_action: str = "",
                            draft_id: str = "", draft_revision: str = "") -> dict:
    """Verify a reviewed creative board placement after publication. Never launch.
    For Google supply the customer ID and purchase action. For other providers supply the exact
    prepared draft ID and revision. Prepare it with this item's tagged link. Use check_campaign_tracking
    instead for Autopilot. Results are diagnostic and never transfer to another ad or launch.
    """
    from . import boards, campaign_tracking as tracking

    found = boards.get_creative_board(board_id)
    if found.get("kind") == "proposal":
        raise ValueError("Use check_campaign_tracking with this campaign's current version.")
    if found["revision"] != revision:
        raise ValueError("The board changed. Read the latest revision.")
    item = boards._item(found["board"], item_id)
    if item["status"] != "approved":
        raise ValueError("Review and approve this placement first.")
    page = found.get("landing")
    if not page or page["mode"] != "reuse":
        raise ValueError("Publish the reviewed page and save its live destination on the campaign first.")
    channel = item["placement"].split("_")[0]
    platform = CHANNELS.get(channel, channel)
    if platform not in tracking.CLICK_KEYS:
        raise ValueError("This preview-only provider cannot verify delivery.")
    if currency and not re.fullmatch("[A-Z]{3}", currency):
        raise ValueError("Supply the account currency.")
    settings = dict(account=account, currency=currency, purchase_action=purchase_action)
    card = dict(id=board_id, profile=revision, settings=settings, platform=platform,
                url=page["links"][item_id], signup_url=page["signup_url"], keyword=item["hook"])
    variant = None
    if platform == "google":
        if (account and not re.fullmatch("[0-9]{10}", account)) or (purchase_action and not purchase_action.isdigit()):
            raise ValueError("Supply the Google customer ID and primary purchase action.")
    elif draft_id:
        variant = drafts.variant_at(drafts.get_preview(draft_id), draft_revision, platform)
        card["delivery"] = dict(draft_id=draft_id, revision=draft_revision)
    report = tracking.run(card, settings, variant)
    with boards._database() as db:
        boards._current(db, board_id, revision)
        if variant and drafts.variant_at(drafts._read(db, draft_id), draft_revision, platform) != variant:
            raise ValueError("The ad draft changed during verification.")
        db.execute("INSERT OR REPLACE INTO board_attribution VALUES (?,?,?,?,?)",
                   (board_id, item_id, revision, json.dumps(card), json.dumps(report)))
    return dict(report, item_id=item_id, revision=revision, delivery_authorized=False)


def results(db, board_id, revision):
    from . import campaign_tracking as tracking
    from . import local_research
    checks = {}
    for item, raw, report in db.execute(
            "SELECT item,card,report FROM board_attribution WHERE board=? AND revision=?", (board_id, revision)):
        card = json.loads(raw)
        ref = card.get("delivery")
        if ref and not db.execute("SELECT 1 FROM drafts WHERE id=? AND revision=?",
                                  (ref["draft_id"], ref["revision"])).fetchone():
            continue
        card["tracking_check"] = json.loads(report)
        checks[item] = tracking.status(card, local_research._now().timestamp())
    return checks
