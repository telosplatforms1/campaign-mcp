"""ChatGPT Ads inventory, reporting and paused ad creation with an Advertiser API key."""

import hashlib
import json
import re
from decimal import Decimal
from typing import Annotated, Any, Literal

import httpx

from pydantic import Field

from . import connector_store, credential_context, drafts, oauth, reporting, storage

API = "https://api.ads.openai.com/v1"
KEY_ENV = "OPENAI_ADS_API_KEY"
Inventory = Literal["campaign", "ad_group", "ad"]
ReportLevel = Literal["ad_account", "campaign", "ad_group", "ad"]
PageSize = Annotated[int, Field(ge=1, le=500)]


class OpenAIAdsError(ValueError):
    """A ChatGPT Ads error safe to show to the client."""

    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status


def _key() -> str:
    # The hosted service receives the advertiser's key from Telos like any other platform grant.
    try:
        grant = credential_context.request_grant("openai")
    except oauth.GrantUnavailable:
        return ""
    return grant.access_token if grant else connector_store.get(KEY_ENV)


def is_configured() -> bool:
    return bool(_key())


def _client() -> httpx.Client:
    key = _key()
    if not key:
        if credential_context.uses_reporting_grants():
            raise OpenAIAdsError("signed_out", "Connect ChatGPT Ads with an Advertiser API key in Telos.")
        raise OpenAIAdsError("signed_out", f"Set {KEY_ENV} in the local Distribution Factory process.")
    if not re.fullmatch(r"[!-~]+", key):
        raise OpenAIAdsError("unauthorized", f"Check the format of {KEY_ENV}.")
    return httpx.Client(base_url=API, headers={"Authorization": f"Bearer {key}"}, timeout=20)


def _request(client: httpx.Client, method: str, path: str, **kwargs) -> dict[str, Any]:
    try:
        response = client.request(method, path, **kwargs)
    except httpx.RequestError:
        message = "Could not reach ChatGPT Ads."
        if method == "POST":
            message += " Retry the same approved revision to reconcile creation."
        raise OpenAIAdsError("unavailable", message) from None
    if not response.is_success:
        status, message = {
            401: ("unauthorized", "ChatGPT Ads did not accept the Advertiser API key."),
            403: ("access_denied", "The Advertiser API key cannot access this resource."),
            429: ("rate_limited", "ChatGPT Ads rate-limited the request. Try again later."),
        }.get(response.status_code, ("api_error", f"ChatGPT Ads returned HTTP {response.status_code}."))
        raise OpenAIAdsError(status, message)
    try:
        body = response.json()
        if isinstance(body, dict):
            return body
    except ValueError:
        pass
    raise OpenAIAdsError("invalid_response", "ChatGPT Ads returned an unexpected response.")


def _account(client: httpx.Client) -> dict[str, Any]:
    account = _request(client, "GET", "ad_account")
    if any(not isinstance(account.get(field), str) or not account[field] for field in ("id", "currency_code", "timezone")):
        raise OpenAIAdsError("invalid_response", "ChatGPT Ads did not return the account ID, currency and time zone.")
    return account


def _page(client: httpx.Client, path: str, params: list[tuple[str, str]], limit: int, after: str | None) -> dict[str, Any]:
    params = [*params, ("limit", str(limit))]
    if after is not None:
        params.append(("after", after))
    response = _request(client, "GET", path, params=params)
    rows, has_more, last_id = response.get("data"), response.get("has_more"), response.get("last_id")
    if (not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)
            or not isinstance(has_more, bool)
            or (has_more and (not isinstance(last_id, str) or not last_id or last_id == after))):
        raise OpenAIAdsError("invalid_response", "ChatGPT Ads returned an invalid page of results.")
    return response


def get_account() -> dict[str, Any]:
    """Get the ChatGPT Ads account associated with the Advertiser API key."""
    with _client() as client:
        return _account(client)


def connection_status() -> dict[str, Any]:
    """Verify the ChatGPT Ads Advertiser API key and account."""
    try:
        account = get_account()
    except OpenAIAdsError as error:
        return {"status": error.status, "message": str(error)}
    return {"status": "connected", "message": "ChatGPT Ads accepted the connection.", "account": account}


def list_inventory(
    level: Inventory = "campaign", parent_id: str | None = None, limit: PageSize = 50, after: str | None = None,
) -> dict[str, Any]:
    """List ChatGPT Ads campaigns, ad groups or ads, including paused inventory.

    For ad groups, parent_id is a campaign ID. For ads, it is an ad group ID.
    If has_more is true, pass last_id as after with the same filters.
    """
    path, parent_field = {
        "campaign": ("campaigns", None), "ad_group": ("ad_groups", "campaign_id"), "ad": ("ads", "ad_group_id"),
    }[level]
    if parent_id is not None and (not parent_field or not parent_id.strip()):
        raise ValueError("Supply a nonempty parent_id only when listing ad groups or ads.")
    params = [(parent_field, parent_id)] if parent_field and parent_id is not None else []
    with _client() as client:
        return _page(client, path, params, limit, after)


def _insights(
    client: httpx.Client, account: dict, start: str, end: str, level: ReportLevel,
    granularity: str, fields: list[str], limit: int, after: str | None,
) -> dict[str, Any]:
    period = {"type": "date_range", "since": start, "until": end, "timezone": account["timezone"]}
    params = [("aggregation_level", level), ("time_granularity", granularity), ("time_ranges[]", json.dumps(period))]
    params.extend(("fields[]", field) for field in fields)
    return _page(client, "ad_account/insights", params, limit, after)


def get_performance(
    start_date: str, end_date: str, level: ReportLevel = "ad_account",
    granularity: Literal["none", "daily"] = "none", limit: PageSize = 50, after: str | None = None,
) -> dict[str, Any]:
    """Report ChatGPT Ads delivery by account, campaign, group or ad.

    Use inclusive YYYY-MM-DD dates in the account time zone. Spend, CPC and CPM
    use the account currency. CTR is a ratio. For another page, pass last_id as
    after and keep the other arguments the same.
    """
    start, end = reporting.date_range(start_date, end_date)
    fields = [f"{level}.id", "impressions", "clicks", "spend", "ctr", "cpc", "cpm", "conversions"]
    if granularity == "daily":
        fields.append("metadata.readable_time")
    with _client() as client:
        account = _account(client)
        page = _insights(client, account, str(start), str(end), level, granularity, fields, limit, after)
    return {**page, "account_id": account["id"], "currency": account["currency_code"], "time_zone": account["timezone"]}


def account_delivery(account: dict, start: str, end: str) -> list[dict]:
    """Return delivery-only totals for the specified account and inclusive dates."""
    with _client() as client:
        page = _insights(client, account, start, end, "ad_account", "none", ["impressions", "clicks", "spend"], 2, None)
    if page["has_more"] or len(page["data"]) > 1:
        raise OpenAIAdsError("invalid_response", "ChatGPT Ads returned more than one account total for the period.")
    return page["data"]


def conversion_setup(account: dict, start: str, end: str) -> dict[str, Any]:
    """Read conversion sources with sampled recent events, event settings and attributed conversions."""
    def every(client, path):
        rows, after = [], None
        while True:
            page = _page(client, path, [], 500, after)
            rows.extend(page["data"])
            if not page["has_more"]:
                return rows
            after = page["last_id"]

    with _client() as client:
        pixels, settings = every(client, "conversions/pixels"), every(client, "conversions/event_settings")
        for pixel in pixels:
            try:
                pixel["recent_events"] = _request(
                    client, "GET", "conversions/events", params={"pid": pixel["pixel_id"], "limit": 50})["data"]
            except OpenAIAdsError as error:
                # Only some accounts have the event stream; the rest get a 404.
                if error.status != "api_error":
                    raise
                pixel["recent_events"] = []
        totals = _insights(client, account, start, end, "ad_account", "none", ["conversions"], 2, None)["data"]
    return {"pixels": pixels, "event_settings": settings,
            "attributed_conversions": sum(row.get("conversions") or 0 for row in totals)}


def _daily_budget(placement: dict, currency: str) -> int:
    match = re.fullmatch(r"([A-Z]{3}) ([0-9]{1,12}(?:\.[0-9]{1,6})?)/day", placement["budget"] or "")
    if not match or match[1] != currency or Decimal(match[2]) <= 0:
        raise ValueError(f"Use a positive daily budget in {currency}, for example {currency} 50/day.")
    return int(Decimal(match[2]) * 1_000_000)


def _approved_variant(draft_id: str, revision: str) -> dict:
    draft = drafts.get_preview(draft_id)
    variant = draft["preview"]["platforms"].get("openai")
    if draft["revision"] != revision or not variant or "openai" not in draft["approved_platforms"]:
        raise drafts.DraftError("Approve the current ChatGPT Ads preview before creating the paused ad.")
    return variant


def _saved_resource(client, operation: str, path: str, **kwargs) -> str:
    profile = storage.sandbox_file() or oauth.credential_path("openai")
    with storage.database(profile.with_suffix(".ads-creation.sqlite3"), timeout=25) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS resources (operation TEXT PRIMARY KEY, resource_id TEXT NOT NULL)")
        connection.execute("BEGIN IMMEDIATE")
        if saved := connection.execute("SELECT resource_id FROM resources WHERE operation = ?", (operation,)).fetchone():
            return saved[0]
        body = _request(client, "POST", path, **kwargs)
        resource_id = body.get("file_id" if path == "upload" else "id")
        if not isinstance(resource_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", resource_id):
            raise OpenAIAdsError("invalid_response", f"ChatGPT Ads did not return an ID for {path}.")
        connection.execute("INSERT INTO resources VALUES (?, ?)", (operation, resource_id))
        return resource_id


def _matches(actual: dict, expected: dict) -> bool:
    for field, value in expected.items():
        saved = actual.get(field)
        if isinstance(value, dict):
            if not isinstance(saved, dict) or not _matches(saved, value):
                return False
        elif field == "countries" and isinstance(saved, list) and all(isinstance(country, str) for country in saved):
            if sorted(saved) != value:
                return False
        elif saved != value:
            return False
    return True


def _create_paused(client, operation: str, path: str, payload: dict, parent_field: str | None = None) -> str:
    resource_id = _saved_resource(client, f"{operation}-{path}", path, json=payload,
                                  headers={"Idempotency-Key": f"{operation}-{path}"})
    expected = payload.copy()
    if parent_field:
        # Child resources omit the parent ID. Verify membership with a scoped list read.
        params = [(parent_field, expected.pop(parent_field)), ("name", payload["name"])]
        current, after, cursors = {}, None, set()
        while True:
            page = _page(client, path, params, 100, after)
            current = next((row for row in page["data"] if row.get("id") == resource_id), {})
            if current or not page["has_more"]:
                break
            after = page["last_id"]
            if after in cursors:
                raise OpenAIAdsError("invalid_response", "ChatGPT Ads repeated a pagination cursor during verification.")
            cursors.add(after)
    else:
        current = _request(client, "GET", f"{path}/{resource_id}")
    if current.get("id") != resource_id or not _matches(current, expected):
        raise OpenAIAdsError("verification_failed", f"Review {path}/{resource_id} in Ads Manager. It differs from the approved paused preview.")
    return resource_id


def validate_variant(variant):
    placement, audience = variant["placement"], variant["audience"]
    if (variant["format"] != "chat_card" or variant["extra_creative"] or len(variant["image_ids"]) != 1
            or placement["action"] != "new_campaign" or placement["campaign_id"] or placement["group_id"]):
        raise drafts.DraftError("Use a single-image chat_card with a new campaign and ad group.")
    if any(not name or not name.strip() or not 3 <= len(name) <= 1000
           for name in (placement["campaign_name"], placement["group_name"])):
        raise drafts.DraftError("Supply campaign and ad group names of 3 to 1000 characters.")
    hints = audience.get("context_hints", [])
    if (audience.keys() - {"bidding_strategy", "context_hints"} or audience.get("bidding_strategy") != "maximize_clicks"
            or not isinstance(hints, list) or any(not isinstance(hint, str) or not hint.strip() for hint in hints)):
        raise drafts.DraftError("Use Maximize Clicks and optional context hints in the ChatGPT Ads audience.")
    if (not variant["headline"].strip() or not 3 <= len(variant["headline"]) <= 50
            or len(variant["description"]) > 100 or len(variant["destination_url"]) > 2048):
        raise drafts.DraftError("Use a headline of 3 to 50 characters, a description of up to 100 and a destination URL of up to 2048.")
    return placement, hints


def create_paused_ad(draft_id: str, revision: str) -> dict[str, Any]:
    """Create a paused single-image ChatGPT ad from an approved local preview.

    Use the openai platform, format chat_card, and placement new_campaign with
    names for the campaign and group and a daily budget such as USD 50/day.
    Set audience.bidding_strategy to maximize_clicks and optionally supply
    audience.context_hints as a list of strings. Campaign targeting uses the
    brief's countries. Use a PNG or JPEG at least 640 by 640 pixels.
    The advertiser must approve the exact revision first.
    Retrying that revision reuses resources already created for it.
    """
    variant = _approved_variant(draft_id, revision)
    placement, hints = validate_variant(variant)

    with _client() as client:
        account = _account(client)
        if account["id"] != variant["account_id"]:
            raise drafts.DraftError("The Advertiser API key belongs to a different ad account than the approved preview.")
        budget = _daily_budget(placement, account["currency_code"])
        image_format, image_data = drafts.preview_image(draft_id, variant["image_ids"][0])
        # Edits to another platform keep this variant approved and must reuse its resources.
        variant_hash = hashlib.sha256(json.dumps(variant, sort_keys=True).encode()).hexdigest()
        operation = f"campaign-mcp-{draft_id}-{variant_hash}"
        _approved_variant(draft_id, revision)
        file_id = _saved_resource(client, f"{operation}-upload", "upload",
                                  files={"file": (f"creative.{image_format}", image_data, f"image/{image_format}")})
        campaign_id = _create_paused(client, operation, "campaigns", {
            "name": placement["campaign_name"], "status": "paused", "bidding_type": "clicks",
            "budget": {"daily_spend_limit_micros": budget}, "targeting": {"locations": {"countries": variant["countries"]}},
        })
        group_id = _create_paused(client, operation, "ad_groups", {
            "campaign_id": campaign_id, "name": placement["group_name"], "status": "paused",
            "context_hints": hints, "bidding_config": {"billing_event_type": "click", "strategy": "maximize_clicks"},
        }, parent_field="campaign_id")
        ad_id = _create_paused(client, operation, "ads", {
            "ad_group_id": group_id, "name": variant["headline"], "status": "paused", "creative": {
                "type": "chat_card", "title": variant["headline"], "body": variant["description"],
                "target_url": variant["destination_url"], "file_id": file_id,
            },
        }, parent_field="ad_group_id")
    return {"account_id": account["id"], "campaign_id": campaign_id, "ad_group_id": group_id,
            "ad_id": ad_id, "status": "paused"}


def enable_reviewed(variant, args, claim):
    """Recheck the stored resource tree and enable its parent last."""
    ids = {"campaigns":args["campaign"], "ad_groups":args["group"], "ads":args["ad"]}
    saved = create_paused_ad(args["source"], args["revision"])
    if (saved["campaign_id"], saved["ad_group_id"], saved["ad_id"]) != tuple(ids.values()):
        raise drafts.DraftError("The campaign resources have changed.")
    with _client() as client:
        if _account(client)["id"] != variant["account_id"]:
            raise drafts.DraftError("The connected account changed.")
        for key, parent, field in (("ad_groups","campaigns","campaign_id"), ("ads","ad_groups","ad_group_id")):
            page = _page(client,key,[(field,ids[parent])],100,None)
            if page.get("has_more") or [v["id"] for v in page["data"]] != [ids[key]]:
                raise drafts.DraftError("Unexpected delivery items in the approved campaign.")
        claim()
        for collection, ident in reversed(ids.items()):
            path = f"{collection}/{ident}"
            _request(client,"POST",path,json={"status":"active"})
            if _request(client,"GET",path).get("status") != "active":
                raise drafts.DraftError("The provider did not confirm activation. Check delivery before retrying.")
    return dict(active=True, campaign=args["campaign"], ad=args["ad"])
