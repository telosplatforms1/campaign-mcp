"""Read-only adapters. Never assume current inventory was the copy served in an earlier period."""

import json
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import anyio

from . import google, linkedin_ads, openai_ads, reddit
from .discovery_history import Message, Observation

HISTORY_TOOLS = {"google_ad_history", "reddit_ad_history", "linkedin_ad_history", "openai_ad_history"}
_session = ContextVar("history_reporting_session", default=None)


def payload(response):
    data = response.structuredContent
    if data is None and response.content:
        try:
            data = json.loads(getattr(response.content[0], "text", ""))
        except ValueError:
            return {}
    return data if isinstance(data, dict) else {}


@contextmanager
def hosted_reports(session):
    """Scope the worker thread's reads to this request's Telos identity."""
    token = _session.set(session)
    try:
        yield
    finally:
        _session.reset(token)


def _read(name, local, **args):
    session = _session.get()
    if session is None:
        return local(**args)
    response = anyio.from_thread.run(
        session.call_tool, name, {k: v for k, v in args.items() if v is not None}
    )
    data = payload(response)
    if response.isError or data.get("error_code") or data.get("error") or data.get("partial"):
        raise ValueError(
            f"Telos could not provide a complete {name} report. Check access and the reporting period."
        )
    if name == "openai_ads_auth_status":
        if data.get("status") != "connected" or not data.get("account"):
            raise ValueError("Connect ChatGPT Ads before reading history.")
        return data["account"]
    if name == "google_ads_search":
        # Google omits results when there are no matches.
        if "results" not in data and "fieldMask" not in data:
            raise ValueError("Unexpected Google Ads response.")
    elif not isinstance(data.get("data"), list):
        raise ValueError(f"Unexpected {name} response.")
    return data


def _collect(fetch, token_name, data_name):
    token = None
    seen = set()
    rows = []
    while True:
        page = fetch(token)
        rows.extend(page.get(data_name, []))
        if token_name == "last_id" and not page.get("has_more"):
            return rows
        token = page.get(token_name)
        if not token:
            if page.get("has_more"):
                raise ValueError("Page cursor missing. Narrow the period.")
            return rows
        if token in seen:
            raise ValueError("Repeated page cursor. No partial history imported.")
        seen.add(token)


def _copy(fields):
    result = []
    for field, values in fields.items():
        for i, item in enumerate(values if isinstance(values, list) else [values]):
            text = item.get("text") if isinstance(item, dict) else item
            if isinstance(text, str) and text.strip():
                result.append(Message(asset_id=f"{field}-{i}", field=field, text=text))
    return result


def _output(
    platform,
    account,
    start,
    end,
    inventory,
    metrics,
    currency,
    timezone,
    verified,
    purchase_values=False,
    warning=None,
):
    if start > end:
        raise ValueError("Invalid date range")
    result = []
    seen = set()
    for ad, spend, value, campaign, *delivery in metrics:
        if not ad or ad in seen:
            raise ValueError("Need one unambiguous ad-level total per ID and period.")
        seen.add(ad)
        impressions, clicks = delivery or (None, None)
        parent, variants = inventory.get(ad, (None, []))
        revenue = value if purchase_values else None
        row = Observation(
            platform=platform,
            account=account,
            ad_id=ad,
            campaign=campaign or parent,
            start=start,
            end=end,
            currency=currency,
            timezone=timezone,
            source="provider",
            variants=variants,
            complete=bool(variants and verified),
            spend=spend,
            impressions=impressions,
            clicks=clicks,
            revenue=revenue,
            paid_source="verified_purchases" if revenue is not None else None,
        )
        result.append(row.model_dump(mode="json", exclude_none=True))
    return {
        "observations": result,
        "inventory_without_metrics": len(set(inventory) - seen),
        "missing_inventory": len(seen - set(inventory)),
        "warning": warning,
        "next": "Verify the copy was eligible throughout the period. Add measured window, mature_days, "
        "acquisition, audience, destination, offer, confirmed product_family and product, and matched sales to "
        "save_discovery_history. Use product_catalog for provisional matching across models. "
        "For confirmed zero sales, add completed_sales=0 and match landing_page_views using authorized "
        "analytics or an export. Count each ad click with a confirmed page load once. Never use clicks alone. "
        "For unknown sales check app code and authorized billing before asking the user. "
        "Do not fill gaps with estimates. Never treat ad names as copy.",
    }


def google_ad_history(
    account: str,
    start: date,
    end: date,
    verified_rotation: bool = False,
    verified_purchase_values: bool = False,
) -> dict[str, Any]:
    """Read Google ad history for a selected account. Only verify rotation for complete and historically
    confirmed responsive search or display text, and purchase values after checking all included actions are paid sales."""
    query = (
        "SELECT campaign.id, ad_group_ad.ad.id, ad_group_ad.ad.responsive_search_ad.headlines, "
        "ad_group_ad.ad.responsive_search_ad.descriptions, ad_group_ad.ad.responsive_display_ad.headlines, "
        "ad_group_ad.ad.responsive_display_ad.long_headline, ad_group_ad.ad.responsive_display_ad.descriptions "
        "FROM ad_group_ad"
    )
    ads = _collect(
        lambda token: _read(
            "google_ads_search", google.search, customer_id=account, query=query, page_token=token
        ),
        "nextPageToken",
        "results",
    )
    inventory = {}
    for item in ads:
        ad = item["adGroupAd"]["ad"]
        creative = ad.get("responsiveSearchAd") or ad.get("responsiveDisplayAd") or {}
        headlines = list(creative.get("headlines") or [])
        if creative.get("longHeadline"):
            headlines.append(creative["longHeadline"])
        inventory[str(ad["id"])] = (
            str(item["campaign"]["id"]),
            _copy({"headline": headlines, "description": creative.get("descriptions")}),
        )
    rows = _read(
        "google_ads_get_performance",
        google.get_performance,
        customer_id=account,
        start_date=str(start),
        end_date=str(end),
        level="ad",
    )["data"]
    customer = rows[0]["customer"] if rows else {}
    metrics = []
    for r in rows:
        m = r["metrics"]
        metrics.append(
            (
                str(r["adGroupAd"]["ad"]["id"]),
                Decimal(m["costMicros"]) / 1000000 if "costMicros" in m else None,
                m.get("conversionsValue"),
                str(r["campaign"]["id"]),
                m.get("impressions"), m.get("clicks"),
            )
        )
    return _output(
        "google",
        google._customer_id(account),
        start,
        end,
        inventory,
        metrics,
        customer.get("currencyCode"),
        customer.get("timeZone"),
        verified_rotation,
        verified_purchase_values,
    )


def reddit_ad_history(
    account: str, start: date, end: date, currency: str, verified_rotation: bool = False
) -> dict[str, Any]:
    """Read selected Reddit ads and UTC reporting periods. Use verified account currency. Only verify rotation
    after confirming every eligible text version, including historical edits. Supply billing separately."""
    ads = _read("reddit_ads_list_ads", reddit.list_ads, ad_account_id=account, include_creative=True)["data"]
    inventory = {}
    for ad in ads:
        creative = ad.get("creative") or {}
        inventory[ad["id"]] = (
            ad.get("campaign_id"),
            _copy(
                {
                    "headline": creative.get("headline"),
                    "body": [creative.get("body"), ad.get("supplementary_text")],
                }
            ),
        )
    report = _read(
        "reddit_ads_get_performance",
        reddit.get_performance,
        ad_account_id=account,
        starts_at=f"{start}T00:00:00Z",
        ends_at=f"{end + timedelta(days=1)}T00:00:00Z",
        breakdowns=["AD_ID"],
        fields=["SPEND", "IMPRESSIONS", "CLICKS"],
    )
    metrics = [
        (r.get("ad_id"), Decimal(r["spend"]) / 1000000 if "spend" in r else None, None, None,
         r.get("impressions"), r.get("clicks"))
        for r in report["data"]
    ]
    return _output("reddit", account, start, end, inventory, metrics, currency, "UTC", verified_rotation)


def _linkedin_amount(value):
    """LinkedIn can return more decimal places than the shared money schema supports."""
    if value is None:
        return None
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0:
        raise ValueError("Invalid LinkedIn amount")
    return amount.quantize(Decimal("0.00000001")) if amount.as_tuple().exponent < -8 else amount


def linkedin_ad_history(
    account: str, start: date, end: date, verified_purchase_values: bool = False
) -> dict[str, Any]:
    """Read LinkedIn creative totals for a selected account. Match copy from an authorized post or export.
    Verify purchase values only when all conversions counted represent realized sales in the local currency."""
    ads = _read("linkedin_ads_list_inventory", linkedin_ads.list_inventory, account_id=account, level="ad")[
        "data"
    ]
    inventory = {str(ad["id"]).split(":")[-1]: (ad.get("campaign"), []) for ad in ads}
    report = _read(
        "linkedin_ads_get_performance",
        linkedin_ads.get_performance,
        account_id=account,
        start_date=str(start),
        end_date=str(end),
        pivot="CREATIVE",
    )
    if len(report["data"]) >= 15000:
        raise ValueError("LinkedIn row limit. Use shorter, disjoint periods.")
    metrics = [
        (
            r["pivotValues"][0].split(":")[-1],
            _linkedin_amount(r.get("costInLocalCurrency")),
            _linkedin_amount(r.get("conversionValueInLocalCurrency")) if verified_purchase_values else None,
            None,
            r.get("impressions"), r.get("clicks"),
        )
        for r in report["data"]
    ]
    return _output(
        "linkedin",
        account,
        start,
        end,
        inventory,
        metrics,
        report["currency"],
        "UTC",
        False,
        verified_purchase_values,
        report.get("warning"),
    )


def openai_ad_history(account: str, start: date, end: date) -> dict[str, Any]:
    """Read selected ChatGPT Ads inventory and ad totals. Verify copy and join billing before analysis."""
    meta = _read("openai_ads_auth_status", openai_ads.get_account)
    if meta["id"] != account:
        raise ValueError("Selected account does not match the connected advertiser.")
    ads = _collect(
        lambda cursor: _read(
            "openai_ads_list_inventory", openai_ads.list_inventory, level="ad", limit=500, after=cursor
        ),
        "last_id",
        "data",
    )

    def fetch(cursor):
        report = _read(
            "openai_ads_get_performance",
            openai_ads.get_performance,
            start_date=str(start),
            end_date=str(end),
            level="ad",
            limit=500,
            after=cursor,
        )
        if report["account_id"] != account:
            raise ValueError("Reporting account changed.")
        return report

    rows = _collect(fetch, "last_id", "data")
    inventory = {
        r["id"]: (r.get("campaign_id"), _copy({k: r.get(k) for k in ("headline", "body", "description")}))
        for r in ads
    }
    metrics = [
        (r.get("ad.id") or (r.get("ad") or {}).get("id"), r.get("spend"), None, None,
         r.get("impressions"), r.get("clicks")) for r in rows
    ]
    return _output(
        "openai", account, start, end, inventory, metrics, meta["currency_code"], meta["timezone"], False
    )
