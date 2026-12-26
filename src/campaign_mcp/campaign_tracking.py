"""Campaign-scoped tracking. The board and the agent can request a test, never supply its result."""

import json
import os
import subprocess
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

from . import conversion_tracking, local_research as jobs
from .discovery_history import digest

# Use the actual click parameter where one is available; click_id is a test correlation key.
CLICK_KEYS = {"google": "gclid", "reddit": "rdt_cid", "linkedin": "li_fat_id", "openai": "click_id",
              "meta": "fbclid", "tiktok": "ttclid", "x": "twclid"}
MAX_AGE = 3600


def binding(card):
    """Exclude mutable review/budget bookkeeping and the Search reservation created after validation."""
    fields = ("id", "platform", "settings", "profile", "url", "site_preview", "page_title", "page_body", "cta",
              "keyword", "headlines", "descriptions", "image_id", "video_id", "name")
    return digest(["tracking-v2", card.get("signup_url"), *(card.get(k) for k in fields), None if card["platform"] == "google" else card.get("delivery")])


def status(card, now):
    result = card.get("tracking_check")
    if not result or result["binding"] != binding(card):
        return {"status": "unverified", "issues": ["Check the current campaign and signup flow."]}
    if not 0 <= now - result["checked"] < MAX_AGE and result["status"] == "verified":
        return {"status": "unverified", "issues": ["Tracking check expired. Run it again."]}
    return result


def require_current(card):
    check = status(card, jobs._now().timestamp())
    if check.get("unsafe_destination"):
        raise ValueError("The provider destination is missing, unsafe or points to a different URL.")
    if not card.get("url") or check.get("binding") != binding(card):
        raise ValueError("Review the current campaign destination and account before delivery.")
    if card["platform"] == "google" and card.get("account") and check.get("target") != digest(
            [card["account"], card.get("purchase_action"), card.get("currency")]):
        raise ValueError("Review the current campaign destination and account before delivery.")


def _probe(request):
    """The owner configures one trusted test adapter. No command, credentials or scripts in tool inputs."""
    path = os.environ.get("CAMPAIGN_MCP_TRACKING_PROBE")
    if not path:
        from .provider_test import probe
        return probe(request)
    if not Path(path).is_absolute():
        return {}
    result = subprocess.run([path], input=json.dumps(request), capture_output=True, text=True,
                            check=True, timeout=45, cwd=Path(path).parent)
    if len(result.stdout) > 65536:
        raise ValueError("Unexpected tracking response.")
    return json.loads(result.stdout)


def _amount(value):
    try:
        amount = Decimal(str(value))
        return amount if amount.is_finite() and amount > 0 else None
    except InvalidOperation:
        return None


def _trace(request, evidence, broken, missing):
    """Compare observations, never accept a pass/fail flag or account-wide totals as delivery proof."""
    if not evidence or evidence.get("challenge") != request["challenge"]:
        missing.append("Connect the site's tracking test and rerun it for this campaign.")
        return
    if evidence.get("mode") != "provider_test":
        missing.append("Simulated events do not verify platform delivery.")
    if evidence.get("revision") != request["revision"]:
        missing.append("Test the exact campaign revision.")
    if evidence.get("before_consent") != []:
        if evidence.get("before_consent"):
            broken.append("Tracking fired before consent.")
        else:
            missing.append("Test the declined consent path.")
    if evidence.get("consent_granted") is not True:
        missing.append("Confirm the opt-in path.")
    events = evidence.get("events", [])
    expected = request["tags"]
    funnel = ["landing", "cta", "signup", "purchase"]
    observed = [row["kind"] for row in events if row["kind"] in funnel]
    if set(observed) == set(funnel) and observed != funnel:
        broken.append("Check attribution event order and duplicates.")
    by_kind = {}
    for kind in ("landing", "cta", "signup", "purchase"):
        rows = [row for row in events if row["kind"] == kind]
        if not rows:
            missing.append(f"No {kind} event observed.")
            continue
        if len(rows) != 1:
            broken.append(f"Duplicate {kind} events.")
            continue
        row = by_kind[kind] = rows[0]
        if any(row.get("tags", {}).get(key) != value for key, value in expected.items()):
            broken.append(f"Attribution lost at {kind}.")
    if evidence.get("destination") != request["url"]:
        broken.append("The tested destination differs from the campaign URL.")
    if evidence.get("click_capture") is False:
        broken.append("The signup flow did not capture the ad click.")
    elif evidence.get("click_capture") is not True:
        missing.append("Confirm ad click capture after the signup redirect.")
    receipts = evidence.get("receipts", [])
    ids, receipt_ids = set(), set()
    for kind in ("signup", "purchase"):
        event = by_kind.get(kind, {})
        key = event.get("event_id")
        if not isinstance(key, str) or not key.strip() or key in ids:
            if event:
                broken.append(f"Missing or reused {kind} event ID.")
            continue
        ids.add(key)
        if kind == "purchase" and (not _amount(event.get("value")) or request["currency"] and event.get("currency") != request["currency"]):
            broken.append("Verify the purchase amount and currency.")
        rows = [row for row in receipts if row.get("kind") == kind]
        if not rows:
            missing.append(f"No matching {kind} receipt from the ad platform.")
            continue
        receipt = rows[0]
        proof = receipt.get("receipt_id")
        if (len(rows) != 1 or receipt.get("event_id") != key or not isinstance(proof, str) or not proof.strip()
                or proof in receipt_ids or receipt.get("click_id") != request["challenge"]
                or any(receipt.get(k) != request[k] for k in ("platform", "account", "campaign_id"))
                or receipt.get("status") != "accepted"):
            broken.append(f"Duplicate, rejected or mismatched {kind} receipt.")
        receipt_ids.add(proof)
        if kind == "purchase" and (
            _amount(receipt.get("value")) != _amount(event.get("value"))
            or receipt.get("currency") != request["currency"]
            or request["purchase_action"] and receipt.get("action_id") != request["purchase_action"]
        ):
            broken.append("The platform purchase differs from the order or selected action.")


def _target(card, settings, variant, broken, missing):
    platform = card["platform"]
    url = card.get("url")
    if platform == "google":
        return card.get("account") or settings["account"], False
    if not variant:
        missing.append("Prepare the provider draft to check the account and destination.")
        return "", False
    if platform == "reddit":
        target = variant["create"].get("click_url")
        account = variant["ad_account_id"]
    elif "arguments" in variant:
        args = variant["arguments"]
        accounts = [args[k] for k in ("account_id", "ad_account_id", "advertiser_id", "account") if args.get(k)]
        links = [args[k] for k in ("destination_url", "landing_page_url", "website_url", "url") if args.get(k)]
        account = accounts[0] if len(accounts) == 1 else ""
        target = links[0] if len(links) == 1 else None
    else:
        account, target = variant.get("account_id"), variant.get("destination_url")
    if not target:
        missing.append("The provider draft has no verifiable landing URL.")
    elif target != url:
        broken.append("The provider draft points to a different URL or uses different tags.")
    return (str(account) if type(account) in (str, int) else ""), not target or target != url


def _account(platform, account, action, broken, missing):
    if not account:
        missing.append("Select the ad account.")
        return
    if platform not in conversion_tracking.SOURCES:
        # Dynamic MCP accounts require exact test receipts from their connected Events Manager.
        return
    result = conversion_tracking.check_conversion_tracking([platform])["platforms"][platform]
    match = next((a for a in result["accounts"] if str(a["account_id"]) == account), None)
    if not match:
        missing.append("Conversion data unavailable for the selected account.")
    elif match["status"] == "no_recent_events":
        missing.append("The selected account has no recent conversion activity.")
    elif match["status"] in ("not_set_up", "tag_only"):
        broken.append("The selected account has no conversion events configured.")
    if match and platform == "google":
        if not action:
            missing.append("Select a primary purchase action.")
        elif not conversion_tracking.recent_purchase(match, action, jobs._now().date()):
            broken.append("Google needs a primary purchase action with a receipt in the last seven days.")


def run(card, settings, variant=None, *, live_result=None):
    """Test mode only. Keep concise results, never raw events, customer data or process output."""
    broken, missing, scripts = [], [], []
    platform = card["platform"]
    url = card.get("url") or card.get("site_preview", {}).get("preview_url")
    account, unsafe = _target(card, settings, variant, broken, missing)
    action = (card.get("purchase_action") or settings["purchase_action"]) if platform == "google" else ""
    if live_result is not None:
        # The live provider already checked its purchase action and landing page in read().
        if live_result != "verified":
            missing.append("The live provider could not verify the landing page or purchase action.")
    elif not card.get("url"):
        missing.append("Publish and configure the live destination before launch.")
    else:
        try:
            scripts = conversion_tracking.check_landing_page(card["url"]) or []
        except ValueError:
            broken.append("Cannot verify a live page with a call to action.")
        except Exception:
            missing.append("Landing page check unavailable.")
    if live_result is None:
        try:
            _account(platform, account, action, broken, missing)
        except Exception:
            missing.append("Ad account check unavailable.")
    observed = []
    if url:
        params = parse_qsl(urlsplit(url).query, keep_blank_values=True)
        utms = [(k, v) for k, v in params if k.startswith("utm_")]
        tags = dict(utms)
        target = urlsplit(url)
        if card.get("url") and (target.scheme != "https" or not target.hostname or target.username is not None
                                or target.fragment or target.port not in (443, None)):
            unsafe = True
            broken.append("Use a live HTTPS destination without credentials or fragments.")
        if len(tags) != len(utms) or any(k.lower() in {*CLICK_KEYS.values(), "msclkid"} for k, _ in params):
            broken.append("Remove duplicate campaign tags and preset click IDs.")
        if not all(tags.get(k) for k in ("utm_source", "utm_medium", "utm_campaign", "utm_content")):
            broken.append("Campaign tags are incomplete.")
        if tags.get("utm_source") != platform or tags.get("utm_medium") != "paid":
            broken.append("The campaign source or medium does not match the selected provider.")
        if not (card.get("currency") or settings.get("currency")):
            missing.append("Confirm the account currency.")
        if not account or not str(account).strip():
            missing.append("Verify the exact provider account.")
        challenge = uuid4().hex
        tags[CLICK_KEYS[platform]] = challenge
        request = dict(campaign_id=card["id"], platform=platform, account=account, purchase_action=action,
                       currency=card.get("currency") or settings["currency"], url=url, tags=tags,
                       challenge=challenge, revision=binding(card), preview=not bool(card.get("url")))
        try:
            if not unsafe and (request["preview"] or target.scheme == "https" and target.username is None):
                evidence = _probe(request)
                _trace(request, evidence, broken, missing)
                if evidence and evidence.get("challenge") == challenge and evidence.get("revision") == binding(card):
                    observed = [row["kind"] for row in evidence.get("events", [])
                                if row.get("kind") in ("landing", "cta", "signup", "purchase")][:4]
        except Exception:
            missing.append("The site's tracking test failed or returned invalid evidence.")
    else:
        missing.append("Attach a landing page preview.")
    now = jobs._now().timestamp()
    return {"status": "broken" if broken else "unverified" if missing else "verified",
            "unsafe_destination": unsafe, "observed": observed,
            "target": digest([account, action, request["currency"]]) if url else None,
            "checked": now, "at": jobs._iso(now), "binding": binding(card), "issues": broken + missing, "scripts": scripts}
