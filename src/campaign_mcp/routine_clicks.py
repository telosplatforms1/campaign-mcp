"""Daily campaign aggregates only. No user identifiers, ad text, URLs or account credentials in events."""

import asyncio
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import connector_store, telos_sign_in
from .routine_store import jobs, store

DAY = timedelta(days=1)


class Account(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: Literal["google", "reddit", "linkedin", "meta", "x", "microsoft"]
    account_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    customer_id: str = Field(default="", pattern=r"^[0-9]{0,24}$")
    timezone: str = "UTC"
    labels: dict[str, str] = Field(default_factory=dict)


def unpack(data):
    if (
        data.get("error_code")
        or data.get("error")
        or data.get("isError")
        or data.get("partial")
        or data.get("truncated")
    ):
        raise ValueError("incomplete response")
    if "content" in data:
        return unpack(data.get("structuredContent") or json.loads(data["content"][0]["text"]))
    return data


async def call(session, tool, **params):
    res = await session.call_tool(tool, params)
    if res.isError:
        raise RuntimeError(tool)
    return unpack(res.structuredContent or json.loads(res.content[0].text))


async def reddit(s, a, b, config):
    r = await call(
        s,
        "reddit_ads_get_performance",
        ad_account_id=config.account_id,
        starts_at=f"{a}T00:00:00Z",
        ends_at=f"{b + DAY}T00:00:00Z",
        breakdowns=["DATE", "CAMPAIGN_ID"],
        fields=["CLICKS", "IMPRESSIONS"],
        time_zone_id="UTC",
    )
    if r.get("pagination", {}).get("next_url"):
        raise ValueError("incomplete")
    for v in r["data"]:
        # Reddit can include the next UTC bucket even with an earlier end hour.
        if a <= date.fromisoformat(v["date"]) <= b:
            yield v["date"], v["campaign_id"], v["clicks"]


async def google(s, a, b, config):
    args = dict(
        customer_id=config.account_id,
        query=f"SELECT campaign.id, segments.date, metrics.clicks, metrics.impressions FROM campaign WHERE segments.date BETWEEN '{a}' AND '{b}'",
    )
    while True:
        r = await call(s, "google_ads_search", **args)
        for v in r.get("results", []):
            yield v["segments"]["date"], v["campaign"]["id"], v["metrics"]["clicks"]
        if not r.get("nextPageToken"):
            break
        args["page_token"] = r["nextPageToken"]


async def linkedin(s, a, b, config):
    r = await call(
        s,
        "linkedin_ads_get_performance",
        account_id=config.account_id,
        start_date=str(a),
        end_date=str(b),
        daily=True,
        fields=["clicks", "impressions", "pivotValues", "dateRange"],
    )
    for v in r["data"]:
        yield str(date(**v["dateRange"]["start"])), v["pivotValues"][0].split(":")[-1], v["clicks"]


async def meta(s, a, b, config):
    args = dict(
        ad_account_id=config.account_id,
        level="campaign",
        fields=["id", "clicks", "impressions"],
        time_range=json.dumps(dict(since=str(a), until=str(b))),
        time_increment="1",
    )
    while True:
        r = await call(s, "meta_ads_call_tool", name="ads_get_ad_entities", arguments=args)
        for v in json.loads(r["ad_entities"]):
            if v["date_start"] != v["date_stop"]:
                raise ValueError("not daily")
            yield v["date_start"], v["id"], v["clicks"]
        cursor = r.get("next_cursor") or r.get("next_page_cursor")
        if not cursor:
            if r.get("has_more"):
                raise ValueError("incomplete")
            return
        args["cursor"] = cursor


def midnight(day, config):
    return (
        datetime.combine(day, datetime.min.time(), ZoneInfo(config.timezone))
        .astimezone(timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    )


async def x(s, a, b, config):
    async for row in x_campaign_clicks(s, a, b, [config]):
        yield row


async def x_campaign_clicks(s, a, b, accounts):
    """Resolve the configured advertisers to sign-ins without exporting other accounts."""
    from .provider_ad_reporting import pages

    pending = {config.account_id: config for config in accounts}
    connections = await call(s, "ad_connections", platforms=["x"])
    for entry in connections["connections"]:
        if entry["platform"] != "x" or entry["status"] not in ("connected", "expiring"):
            continue
        selection = {"ad_connection_id": entry["connection_id"]} if entry.get("connection_id") else {}

        async def read(name, arguments):
            return await call(s, "x_ads_call_tool", name=name, arguments=arguments, **selection)

        for account in await pages(read, "list_ads_accounts", {}, "data"):
            config = pending.get(account["id"])
            if not config:
                continue
            if account["timezone"] != config.timezone:
                raise ValueError("X reporting timezone differs from the configured day")
            async for row in _x_rows(read, a, b, config):
                yield row
            del pending[account["id"]]
        if not pending:
            return
    raise ValueError("An expected X advertiser was unavailable")


async def _x_rows(read, a, b, config):
    from .provider_ad_reporting import pages, count as click_count

    account = config.account_id
    args = dict(account_id=account, with_deleted=True)
    ids = [item["id"] for item in await pages(read, "list_campaigns", args, "data")]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate X campaign")
    for pos in range(0, len(ids), 20):
        totals = {}
        for placement in ["ALL_ON_TWITTER", "PUBLISHER_NETWORK"]:
            stats = dict(
                account_id=account,
                entity="CAMPAIGN",
                entity_ids=",".join(ids[pos : pos + 20]),
                start_time=midnight(a, config),
                end_time=midnight(b + DAY, config),
                granularity="DAY",
                metric_groups="ENGAGEMENT",
                placement=placement,
            )
            r = await read("get_account_stats", stats)
            params = r["request"]["params"]
            if (any(params[k] != stats[k] for k in ("granularity", "placement", "entity"))
                    or any(datetime.fromisoformat(params[k]) != datetime.fromisoformat(stats[k])
                           for k in ("start_time", "end_time"))
                    or sorted(item["id"] for item in r["data"]) != sorted(ids[pos:pos + 20])):
                raise ValueError("Unexpected X reporting scope")
            for v in r["data"]:
                if len(v["id_data"]) != 1 or v["id_data"][0]["segment"] is not None:
                    raise ValueError("Unexpected X breakdown")
                metrics = v["id_data"][0]["metrics"]
                clicks = metrics.get("clicks")
                if clicks is None:
                    if any(metrics.get("impressions") or []):
                        raise ValueError("Missing X clicks")
                    continue
                if len(clicks) != (b - a).days + 1:
                    raise ValueError("incomplete")
                for i, count in enumerate(clicks):
                    if count is not None:
                        key = (str(a + i * DAY), v["id"])
                        totals[key] = totals.get(key, 0) + click_count(count)
        for key, n in totals.items():
            yield *key, n


async def microsoft(s, a, b, config):
    args = dict(customer_id=int(config.customer_id), account_id=int(config.account_id))
    inventory = await call(s, "microsoft_ads_report", **args)
    if inventory["TotalCount"] == 0:
        return
    while a <= b:
        page = dict(args, day=str(a))
        while True:
            r = await call(s, "microsoft_ads_report", **page)
            for item in r["Entities"]:
                metrics = item.get("PerformanceData")
                if metrics is not None and metrics.get("Clicks") is not None:
                    yield str(a), item["Campaign"]["Id"], metrics["Clicks"]
                elif metrics:
                    raise ValueError("missing clicks")
            if not r.get("NextPageToken"):
                break
            page["next_page_token"] = r["NextPageToken"]
        a += DAY


def event(name, source, site, **props):
    return dict(
        event=name,
        distinct_id="df-ad-report:" + site,
        properties={
            "$process_person_profile": False,
            "$ip": None,
            "$geoip_disable": True,
            "channel_source": source,
            "report_origin": "DF",
            **props,
        },
    )


async def collect(fn, s, a, b, config, site):
    source = fn.__name__
    totals = {}
    async for day, cid, n in fn(s, a, b, config):
        cid = str(cid)
        if (
            not a <= date.fromisoformat(day) <= b
            or not re.fullmatch("[0-9a-z]{1,24}", cid)
            or not re.fullmatch("[0-9]{1,10}", str(n))
        ):
            raise ValueError("invalid row")
        label = config.labels.get(cid, source + "_" + cid)
        if (day, label) in totals:
            raise ValueError("duplicate")
        totals[day, label] = int(n)
    return [
        dict(
            event("df_ad_daily_clicks", source, site, campaign_label=k, reported_clicks=n),
            timestamp=d + "T00:00:00Z",
        )
        for (d, k), n in totals.items()
    ]


READERS = {fn.__name__: fn for fn in (google, reddit, linkedin, meta, x, microsoft)}


def accounts(site, settings):
    if settings.get("DF_POSTHOG_SITE") != site:
        raise ValueError("Set DF_POSTHOG_SITE for this exact website in the local worker.")
    try:
        result = [Account.model_validate(row) for row in json.loads(settings["DF_AD_ACCOUNTS"])]
        if not result or len(result) != len({r.platform for r in result}):
            raise ValueError
        for row in result:
            ZoneInfo(row.timezone)
            if row.platform == "reddit" and row.timezone != "UTC":
                raise ValueError
            if row.platform == "microsoft" and not (row.customer_id and row.account_id.isdigit()):
                raise ValueError
            if any(not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", value) for value in row.labels.values()):
                raise ValueError
        return result
    except (ValueError, KeyError, TypeError):
        raise ValueError("Set DF_AD_ACCOUNTS to one configured account per selected provider.") from None


def destination(settings):
    region = settings.get("DF_POSTHOG_REGION") or "us"
    key = settings.get("DF_POSTHOG_PROJECT_KEY", "")
    if region not in ("us", "eu") or not re.fullmatch(r"phc_[a-zA-Z0-9]+", key):
        raise ValueError("Configure a PostHog project key and us or eu region on this device.")
    return f"https://{region}.i.posthog.com/batch/", key


async def reports(site, selected, now, days):
    grant = telos_sign_in.grant()
    if not grant:
        raise ValueError("Connect read-only ad reporting through Telos first.")
    result = {}
    async with telos_sign_in.mcp_session(telos_sign_in.mcp_url(), grant.access_token) as session:
        for account in selected:
            platform = account.platform
            end = now.astimezone(ZoneInfo(account.timezone)).date() - DAY
            start = end - (days - 1) * DAY
            try:
                rows = await asyncio.wait_for(
                    collect(READERS[platform], session, start, end, account, site), 180
                )
                status = "reported" if rows else "no_data"
            except Exception:
                rows, status = [], "unavailable"
            total = sum(r["properties"]["reported_clicks"] for r in rows) if rows else None
            result[platform] = dict(start=str(start), end=str(end), status=status, clicks=total, rows=rows)
    return result


def sync_ad_clicks(website: str, days: int = 1, send: StrictBool = False) -> dict:
    """Preview completed campaign days via Telos. Only send aggregates and status to PostHog with explicit approval."""
    with store(website) as (_, site, _, _):
        return export(site, days, send)


def export(site, days, send, expected=None):
    settings = connector_store.bundle("ad_export")
    selected = accounts(site, settings)
    if expected and expected != binding(site, settings):
        return dict(status="held", action="Review the new export destination and accounts.")
    if not 1 <= days <= 7:
        raise ValueError("Choose 1–7 completed days.")
    if send:
        url, key = destination(settings)
    try:
        data = asyncio.run(reports(site, selected, jobs._now(), days))
    except Exception:
        raise ValueError("Check the Telos reporting connection and retry.") from None
    events = []
    for platform, report in data.items():
        rows = report.pop("rows")
        report["campaign_days"] = len(rows)
        for row in rows:
            props = row["properties"]
            row["uuid"] = str(
                uuid5(NAMESPACE_URL, json.dumps([site, platform, row["timestamp"], props["campaign_label"]]))
            )
        events.extend(rows)
        events.append(event("df_ad_sync_status", platform, site, **report))
    if send:
        for offset in range(0, len(events), 100):
            try:
                response = httpx.post(
                    url,
                    json={"api_key": key, "batch": events[offset : offset + 100]},
                    timeout=30,
                    follow_redirects=False,
                    trust_env=False,
                )
                response.raise_for_status()
                if response.json().get("status") not in (1, "Ok"):
                    raise ValueError
            except Exception:
                return dict(
                    status="uncertain",
                    platforms=data,
                    confirmed_events=offset,
                    action="Verify ingestion in PostHog before retrying.",
                )
    return dict(status="sent" if send else "preview", platforms=data, events=len(events))


def binding(site, values=None):
    """Reconfirm recurring exports if the project or account scope changes."""
    from hashlib import sha256

    values = values if values is not None else connector_store.bundle("ad_export")
    settings = [destination(values), [row.model_dump() for row in accounts(site, values)]]
    return sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
