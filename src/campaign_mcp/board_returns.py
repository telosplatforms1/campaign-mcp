"""Read-only ROAS sources. Never combine competing attribution systems."""
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import json
import logging
import os

import anyio

from . import google, provider_ad_reporting as provider, reddit, reporting


def _set(target, value, source, window):
    if target["spend"] > 0 and value is not None and 0 <= value < float("inf"):
        target.update(roas=float(value), roas_source=source, window=window)


def _stripe_totals(charges):
    totals = defaultdict(Decimal)
    seen = set()
    for charge in charges:
        if (not charge.livemode or charge.status != "succeeded" or not charge.captured
                or charge.disputed or charge.id in seen):
            continue
        seen.add(charge.id)
        tags = charge.metadata.to_dict() if hasattr(charge.metadata, "to_dict") else charge.metadata
        platform, account, campaign = (tags.get(k) for k in ("ad_platform", "ad_account_id", "campaign_id"))
        if not (platform and account and campaign):
            continue
        code = charge.currency.upper()
        # Only use known two-decimal billing currencies. Never convert unlike currencies.
        if code not in {"CAD", "USD", "EUR", "GBP", "AUD", "NZD", "CHF"}:
            continue
        stamp = datetime.fromtimestamp(charge.created, UTC).date().isoformat()
        amount = Decimal(charge.amount_captured - charge.amount_refunded) / 100
        key = (platform.lower(), account, code)
        totals[key, "campaign", campaign] += amount
        totals[key, "day", stamp] += amount
    return totals


def _stripe_read(key, first, last):
    from stripe import RequestsClient, StripeClient

    def midnight(day):
        return int(datetime.combine(day, datetime.min.time(), UTC).timestamp())

    client = StripeClient(key, http_client=RequestsClient(timeout=5), max_network_retries=0)
    page = client.v1.charges.list(params={"limit": 100, "created": {
        "gte": midnight(date.fromisoformat(first)),
        "lt": midnight(date.fromisoformat(last) + timedelta(days=1)),
    }})
    return _stripe_totals(page.auto_paging_iter())


async def apply_stripe(report, site):
    # The board process cannot inherit an interactive chat connector's authentication.
    if not site or site != os.environ.get("DF_STRIPE_SITE") or not report.get("providers"):
        return
    key = os.environ.get("DF_STRIPE_READ_KEY", "")
    if not key.startswith("rk_live_"):
        return
    try:
        with anyio.fail_after(10):
            totals = await anyio.to_thread.run_sync(_stripe_read, key, report["day"], report["end"],
                                                   abandon_on_cancel=True)
    except Exception as exc:
        logging.getLogger(__name__).warning("Stripe reporting unavailable (%s)", type(exc).__name__)
        return
    for source in report["providers"]:
        for account in source["accounts"]:
            for group, kind, field in [("daily", "day", "date"), ("campaigns", "campaign", "id")]:
                for target in account.get(group, []):
                    scope = source["platform"], account["id"], target["currency"]
                    revenue = totals.get((scope, kind, target[field]))
                    _set(target, reporting.ratio(revenue, target["spend"]), "Stripe", "Payment date · UTC")


async def _google_values(read, ident, first, last):
    query = ("SELECT campaign.id, segments.date, segments.conversion_action_category, "
             "metrics.all_conversions_value, metrics.all_conversions FROM campaign "
             f"WHERE segments.date BETWEEN '{first}' AND '{last}'")
    token = None
    while True:
        data = await read("google_ads_search", google.search, customer_id=ident, query=query, page_token=token)
        for item in data.get("results", []):
            if item["segments"].get("conversionActionCategory") != "PURCHASE":
                continue
            value = item["metrics"].get("allConversionsValue")
            if value is not None:
                yield item["segments"]["date"], str(item["campaign"]["id"]), provider.amount(value), None
        token = data.get("nextPageToken")
        if not token:
            break


async def _reddit_values(read, ident, first, last):
    tomorrow = date.fromisoformat(last) + timedelta(days=1)
    data = await read("reddit_ads_get_performance", reddit.get_performance, ad_account_id=ident,
                      starts_at=first + "T00:00:00Z", ends_at=f"{tomorrow}T00:00:00Z",
                      fields=["SPEND", "CONVERSION_ROAS"], breakdowns=["DATE", "CAMPAIGN_ID"])
    if data.get("warning"):
        return
    for item in data["data"]:
        if item.get("conversion_roas") is not None:
            spend = provider.amount(item["spend"]) / 1_000_000
            yield item["date"], str(item["campaign_id"]), spend * provider.amount(item["conversion_roas"]), spend


async def apply_provider(platform, read, call, entities, first, last, account):
    ident = account["id"]
    if platform == "meta":
        for level, group, field in [("ad_account", "daily", "date"), ("campaign", "campaigns", "id")]:
            args = dict(ad_account_id=ident, level=level, fields=["id", "purchase_roas"],
                        time_range=json.dumps({"since": first, "until": last}),
                        reporting_purpose=["metric_lookup"], include_additional_context=False)
            if level == "ad_account":
                args["time_increment"] = "1"
            targets = {item[field]: item for item in account.get(group, [])}
            async for item in entities(call, args):
                if level == "ad_account" and (str(item["id"]) != ident or item.get("date_start") != item.get("date_stop")):
                    continue
                key = item.get("date_start") if level == "ad_account" else str(item["id"])
                if key in targets and item.get("purchase_roas") is not None:
                    _set(targets[key], provider.amount(item["purchase_roas"]), "Meta Ads", "Provider attribution")
        return
    reader = {"google": _google_values, "reddit": _reddit_values}.get(platform)
    if not reader:
        return
    revenue, costs = defaultdict(Decimal), defaultdict(Decimal)
    async for stamp, campaign, amount, cost in reader(read, ident, first, last):
        for key in (("daily", stamp), ("campaigns", campaign)):
            revenue[key] += amount
            if cost is not None:
                costs[key] += cost
    for group, field in [("daily", "date"), ("campaigns", "id")]:
        for target in account.get(group, []):
            key = group, target[field]
            if key in costs and abs(costs[key] - provider.amount(target["spend"])) > Decimal("0.000001"):
                continue
            _set(target, reporting.ratio(revenue.get(key), target["spend"]),
                 platform.title() + " Ads", "Provider attribution")
