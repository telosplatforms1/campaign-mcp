"""Read hourly campaign metrics only where a provider can verify the requested window."""

import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import (
    connections,
    distribution,
    google,
    history_sources,
    monitoring,
    reddit,
    summary,
    telos_sign_in,
)
from . import provider_ad_reporting as metrics
from .routine_store import jobs, store


async def _rows(platform, call, account, start, end):
    ident = account["id"]
    if platform == "google":
        info = await call(
            "google_ads_search",
            customer_id=ident,
            query="SELECT customer.time_zone, customer.currency_code, customer.manager FROM customer",
        )
        customer = info["results"][0]["customer"]
        if customer.get("manager"):
            raise metrics.Unavailable()
        zone = ZoneInfo(customer["timeZone"])
        first, last, hours = metrics._meta_hours(start, zone)
        code = metrics.currency(customer["currencyCode"])
        args = dict(
            customer_id=ident,
            query=(
                "SELECT campaign.id, segments.date, segments.hour, metrics.cost_micros, metrics.impressions, "
                f"metrics.clicks FROM campaign WHERE segments.date BETWEEN '{first}' AND '{last}'"
            ),
        )
        seen, rows = set(), []
        while True:
            data = await call("google_ads_search", **args)
            rows.extend(data.get("results", []))
            if not (cursor := data.get("nextPageToken")):
                break
            if cursor in seen:
                raise metrics.Unavailable()
            seen.add(cursor)
            args["page_token"] = cursor
    else:
        code = metrics.currency(account["currency"])
        result = await call(
            "reddit_ads_get_performance",
            ad_account_id=ident,
            starts_at=start.strftime("%Y-%m-%dT%H:00:00Z"),
            ends_at=end.strftime("%Y-%m-%dT%H:00:00Z"),
            breakdowns=["HOUR", "CAMPAIGN_ID"],
            fields=["SPEND", "IMPRESSIONS", "CLICKS"],
            time_zone_id="UTC",
        )
        if result.get("pagination", {}).get("next_url"):
            raise metrics.Unavailable()
        rows = result["data"]
    seen = set()
    groups = defaultdict(list)
    for row in rows:
        if platform == "google":
            hour = (row["segments"]["date"], int(row["segments"]["hour"]))
            if hour not in hours:
                continue
            campaign, values = row["campaign"]["id"], row["metrics"]
            cost = values["costMicros"]
        else:
            hour = datetime.fromisoformat(row["hour"])
            if hour.minute or hour.second or hour.microsecond:
                raise metrics.Unavailable()
            if not start <= hour < end:
                continue
            campaign, values, cost = row["campaign_id"], row, row["spend"]
        if (campaign, hour) in seen:
            raise metrics.Unavailable()
        seen.add((campaign, hour))
        groups[campaign].append(
            (
                metrics.amount(metrics.count(cost)) / 1_000_000,
                metrics.count(values["impressions"]),
                metrics.count(values["clicks"]),
            )
        )
    if not groups:
        raise metrics.Unavailable()
    return dict(
        account_id=ident,
        currency=code,
        hours_with_rows=len({h for _, h in seen}),
        campaigns=[
            dict(id=k, **summary.reporting.delivery_metrics(*summary._sum(v))) for k, v in groups.items()
        ],
    )


async def _report(site, platforms, end):
    start = end - timedelta(hours=24)
    grant = telos_sign_in.grant()
    if not grant and distribution.setup_approach(site) == "telos":
        return {"status": "reconnect"}
    readers = {
        "ad_connections": connections.ad_connections,
        "google_ads_auth_status": google.connection_status,
        "google_ads_search": google.search,
        "reddit_ads_list_businesses": reddit.list_businesses,
        "reddit_ads_list_ad_accounts": reddit.list_ad_accounts,
        "reddit_ads_get_performance": reddit.get_performance,
    }

    async def call(tool, **args):
        if not grant:
            return await asyncio.to_thread(readers[tool], **args)
        response = await telos_sign_in.call_tool(grant, tool, args)
        data = history_sources.payload(response)
        if response.isError or data.get("error_code") or data.get("partial") or data.get("truncated"):
            raise metrics.Unavailable()
        return metrics.payload(data)

    async def meta(name, args):
        return await call("meta_ads_call_tool", name=name, arguments=args)

    platforms_data = {}
    actions = await call("ad_connections", **({"platforms": platforms} if platforms else {}))
    totals = defaultdict(list)
    for entry in actions["connections"]:
        key = entry["platform"]
        if platforms and key not in platforms:
            continue
        if entry["status"] not in ("connected", "expiring"):
            platforms_data[key] = {"status": entry["status"]}
            continue
        report = {"status": "hourly_unavailable", "accounts": [], "issues": []}
        platforms_data[key] = report
        try:
            if key == "meta" and grant:
                report.update(await metrics.meta_hourly_report(meta, start.isoformat(), end.isoformat()))
            elif key in ("google", "reddit"):
                if key == "google":
                    accounts = [
                        {"id": s.removeprefix("customers/")}
                        for s in (await call("google_ads_auth_status"))["accounts"]
                    ]
                else:
                    accounts = []
                    for biz in (await call("reddit_ads_list_businesses"))["data"]:
                        accounts.extend(
                            (await call("reddit_ads_list_ad_accounts", business_id=biz["id"]))["data"]
                        )
                for ident, account in {a["id"]: a for a in accounts}.items():
                    try:
                        report["accounts"].append(await _rows(key, call, account, start, end))
                    except Exception:
                        report["issues"].append(dict(account_id=ident, status="unavailable"))
                if report["accounts"]:
                    report["status"] = "partial" if report["issues"] else "ok"
        except Exception:
            report["status"] = "unavailable"
        values = defaultdict(list)
        for account in report["accounts"]:
            for campaign in account["campaigns"]:
                values[account["currency"]].append(
                    (metrics.amount(campaign["spend"]), campaign["impressions"], campaign["clicks"])
                )
        for code, rows in values.items():
            totals[code].extend(rows)
        report["by_currency"] = summary._rollup(values)[1]
    for name in platforms:
        platforms_data.setdefault(name, {"status": "unavailable"})
    return dict(
        start=start.isoformat(),
        end=end.isoformat(),
        platforms=platforms_data,
        by_currency=summary._rollup(totals)[1],
        status="unavailable"
        if not totals
        else "partial"
        if any(
            row["status"] not in ("ok", "not_connected", "setup_required") for row in platforms_data.values()
        )
        else "ok",
    )


def ad_performance_last_day(
    website: str, platforms: list[monitoring.Platform] | None = None, ends_at: str = ""
) -> dict:
    """Read 24 elapsed hours of Google, Reddit and Telos Meta campaign delivery. Other providers show coverage only.
    Defaults to the last full UTC hour. No calendar-day substitutes. Accounts belong to the connected profile."""
    with store(website) as (_, site, _, _):
        pass
    now = jobs._now()
    end = datetime.fromisoformat(ends_at) if ends_at else now.replace(minute=0, second=0, microsecond=0)
    if not end.tzinfo or end > now:
        raise ValueError("Supply a completed hour with a UTC offset.")
    end = end.astimezone(timezone.utc)
    if end.minute or end.second or end.microsecond:
        raise ValueError("Choose a whole UTC hour.")
    try:
        return asyncio.run(_report(site, platforms or [], end))
    except Exception:
        return {"status": "unavailable", "action": "Check reporting access."}
