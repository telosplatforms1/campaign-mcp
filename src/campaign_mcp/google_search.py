"""Single-account, non-shared, fixed-total Search campaigns. No fallback to daily budgets."""

import os
import re
from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx

from . import ad_creation, campaign_tracking, conversion_tracking, google
from . import local_research as jobs


def _client():
    ad_creation.require_local_account()
    if os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") == "1":
        raise ValueError("Use a local Google Ads connection with write access.")
    return httpx.Client(headers=google._headers(), timeout=30)


def _name(card):
    return "Distribution Factory " + card["id"]


def _resource(card):
    value = card["resource"]
    if not re.fullmatch(f"customers/{card['account']}/campaigns/[0-9]+", value):
        raise ValueError("Check the saved campaign ID.")
    return value


def _account(client, card):
    account = google._customer_id(card["account"])
    rows = google._query(
        client, account, "SELECT customer.id, customer.currency_code, customer.time_zone FROM customer"
    )
    customer = rows[0]["customer"]
    if len(rows) != 1 or customer["id"] != account or customer["currencyCode"] != card["currency"]:
        raise ValueError("Google account or currency mismatch.")
    return jobs._now().astimezone(ZoneInfo(customer["timeZone"])).date()


def _tracking(card):
    conversion_tracking.check_landing_page(card["url"])
    today = jobs._now().date()
    result = conversion_tracking._google(card["account"], card["account"], today - timedelta(days=7))
    if not conversion_tracking.recent_purchase(result, card["purchase_action"], today):
        raise ValueError("Verify the primary purchase conversion and the latest test event.")


def search_ad(card):
    """The single source for the Google Search preview and create operation."""
    return {
        "finalUrls": [card["url"]] if card.get("url") else [],
        "responsiveSearchAd": {
            key: [{"text": value} for value in card[key]] for key in ("headlines", "descriptions")
        },
    }


def _operations(card, geo):
    customer = "customers/" + card["account"]
    budget = customer + "/campaignBudgets/-1"
    campaign = customer + "/campaigns/-2"
    group = customer + "/adGroups/-3"
    create = google._create
    return [
        create(
            "campaignBudget",
            {
                "resourceName": budget,
                "name": _name(card),
                "explicitlyShared": False,
                "period": "CUSTOM_PERIOD",
                "totalAmountMicros": str(int(Decimal(card["amount"]) * 1_000_000)),
            },
        ),
        create(
            "campaign",
            {
                "resourceName": campaign,
                "name": _name(card),
                "campaignBudget": budget,
                "status": "ENABLED",
                "advertisingChannelType": "SEARCH",
                "targetSpend": {},
                "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING",
                "startDateTime": card["start"] + " 00:00:00",
                "endDateTime": card["end"] + " 23:59:59",
                "geoTargetTypeSetting": {"positiveGeoTargetType": "PRESENCE"},
                "networkSettings": {
                    "targetGoogleSearch": True,
                    "targetSearchNetwork": False,
                    "targetContentNetwork": False,
                    "targetPartnerSearchNetwork": False,
                },
            },
        ),
        create("campaignCriterion", {"campaign": campaign, "location": {"geoTargetConstant": geo}}),
        create(
            "adGroup",
            {
                "resourceName": group,
                "name": _name(card),
                "status": "ENABLED",
                "type": "SEARCH_STANDARD",
                "campaign": campaign,
            },
        ),
        create(
            "adGroupCriterion",
            {
                "adGroup": group,
                "status": "ENABLED",
                "keyword": {"text": card["keyword"], "matchType": "EXACT"},
            },
        ),
        create(
            "adGroupAd",
            {
                "adGroup": group,
                "status": "ENABLED",
                "ad": search_ad(card),
            },
        ),
    ]


def _lookup(client, card):
    rows = google._query(
        client,
        card["account"],
        "SELECT campaign.resource_name, campaign.status, campaign.start_date_time, campaign.end_date_time, "
        "campaign_budget.total_amount_micros, campaign_budget.explicitly_shared FROM campaign "
        f"WHERE campaign.name = {google._quote(_name(card))}",
    )
    if not rows:
        return None
    campaign, budget = rows[0]["campaign"], rows[0]["campaignBudget"]
    if (
        len(rows) != 1
        or budget.get("explicitlyShared")
        or int(budget["totalAmountMicros"]) != int(Decimal(card["amount"]) * 1_000_000)
        or campaign["startDateTime"][:10] != card["start"]
        or campaign["endDateTime"][:10] != card["end"]
        or campaign["resourceName"] != card.get("resource", campaign["resourceName"])
    ):
        raise ValueError("Google campaign changed. Check the account before continuing.")
    return campaign


def validate(card):
    with _client() as client:
        campaign_tracking.require_current(card)
        today = _account(client, card)
        if today.isoformat() != card["start"] or _lookup(client, card):
            raise ValueError("Recheck the account date and existing campaigns.")
        geo = google._locations(client, card["account"], [card["country"]])
        operations = _operations(card, geo[card["country"]])
        google.mutate(client, card["account"], operations, validate_only=True)
        return operations


def launch(card, payload):
    campaign_tracking.require_current(card)
    if (not isinstance(payload, list) or not payload
            or payload[-1].get("adGroupAdOperation", {}).get("create", {}).get("ad") != search_ad(card)):
        raise ValueError("The Search ad differs from the verified landing page or creative.")
    with _client() as client:
        campaign_tracking.require_current(card)
        result = google.mutate(client, card["account"], payload, validate_only=False)
        resource = result["mutateOperationResponses"][1]["campaignResult"]["resourceName"]
        found = _lookup(client, dict(card, resource=resource))
        if not found or found["status"] != "ENABLED":
            raise ValueError("Launch readback pending.")
        return resource


def change(card, enable):
    status = "ENABLED" if enable else "PAUSED"
    with _client() as client:
        if enable:
            campaign_tracking.require_current(card)
        today = _account(client, card)
        resource = _resource(card)
        if enable and (today.isoformat() > card["end"] or _lookup(client, card)["status"] != "PAUSED"):
            raise ValueError("Review campaign dates and current status first.")
        if enable:
            rows = google._query(client, card["account"],
                "SELECT ad_group_ad.ad.final_urls FROM ad_group_ad "
                f"WHERE campaign.resource_name = {google._quote(resource)} AND ad_group_ad.status = 'ENABLED'")
            if len(rows) != 1 or rows[0]["adGroupAd"]["ad"].get("finalUrls") != [card["url"]]:
                raise ValueError("The active ad destination changed. Review its tracking before resuming.")
            campaign_tracking.require_current(card)
        op = {"update": {"resourceName": resource, "status": status}, "updateMask": "status"}
        google.mutate(client, card["account"], [{"campaignOperation": op}], validate_only=False)
        if _lookup(client, card)["status"] != status:
            raise ValueError("Check the campaign status.")


def read(card):
    """Only the explicitly confirmed purchase action counts toward sales. Keep missing values unknown."""
    with _client() as client:
        today = _account(client, card)
        campaign = _lookup(client, card)
        if not campaign:
            raise ValueError("No matching campaign yet.")
        resource = _resource(dict(card, resource=campaign["resourceName"]))
        where = f"FROM campaign WHERE campaign.resource_name = {google._quote(resource)}"
        rows = google._query(client, card["account"], "SELECT metrics.cost_micros, metrics.clicks " + where)
        metrics = rows[0]["metrics"]
        spend = Decimal(metrics["costMicros"]) / 1_000_000
        status = {"ENABLED": "active", "PAUSED": "paused", "REMOVED": "ended"}[campaign["status"]]
        if today.isoformat() > card["end"]:
            status = "ended"
        revenue = None
        try:
            action = f"customers/{card['account']}/conversionActions/{card['purchase_action']}"
            sales = google._query(
                client,
                card["account"],
                "SELECT segments.conversion_action, metrics.conversions, metrics.conversions_value "
                + where
                + f" AND segments.conversion_action = {google._quote(action)}",
            ) if card["purchase_action"] else []
            if len(sales) == 1 and sales[0]["segments"]["conversionAction"] == action:
                data = sales[0]["metrics"]
                if Decimal(str(data["conversions"])) > 0 and data.get("conversionsValue") is not None:
                    revenue = Decimal(str(data["conversionsValue"]))
            if status == "active":
                _tracking(card)
            tracking = "verified" if status == "active" else "inactive"
        except Exception:  # noqa: BLE001 - preserve spend and fail closed on any tracking error
            tracking, revenue = "unverified", None
        return {
            "resource": resource,
            "status": status,
            "metrics": {
                "at": jobs._now().isoformat(),
                "spend": str(spend),
                "clicks": int(metrics.get("clicks", 0)),
                "revenue": str(revenue) if revenue is not None else None,
                "roas": str(revenue / spend) if revenue is not None and spend else None,
                "tracking": tracking,
            },
        }
