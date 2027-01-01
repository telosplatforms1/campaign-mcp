"""Read account delivery from the provider-specific Meta and X reporting tools."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, DecimalException
import json
import re
from secrets import choice
from string import ascii_letters, digits
from zoneinfo import ZoneInfo

import anyio

from . import summary

PLATFORMS = ("meta", "x")
META_HOUR = "hourly_stats_aggregated_by_advertiser_time_zone"


class Unavailable(ValueError):
    def __init__(self, message="", status="unavailable"):
        super().__init__(message)
        self.status = status


class XDeliveryMismatch(Unavailable):
    """X funding and campaign reads may straddle a live delivery update."""


def payload(result):
    # The hosted tool wraps the provider MCP reply. Local callers return the
    # provider reply directly.
    if result.get("isError"):
        raise Unavailable()
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    if result.get("content"):
        return json.loads(result["content"][0]["text"])
    return result


async def pages(call, name, arguments, key):
    rows, seen, cursor = [], set(), None
    while True:
        page = await call(name, {**arguments, **({"cursor": cursor} if cursor else {})})
        items = page[key]
        if isinstance(items, str):
            items = json.loads(items)
        if not isinstance(items, list):
            raise Unavailable()
        rows.extend(items)
        cursor = page.get("next_cursor") or (page.get("pagination") or {}).get("next_cursor")
        if not cursor:
            return rows
        if cursor in seen:
            raise Unavailable()
        seen.add(cursor)


def amount(value):
    if isinstance(value, dict):
        value = value["value"]
    number = Decimal(str(value))
    if not number.is_finite():
        raise Unavailable()
    return number


def count(value):
    number = amount(value)
    if number < 0 or number != number.to_integral_value():
        raise Unavailable()
    return int(number)


def currency(code):
    if not (isinstance(code, str) and len(code) == 3 and code.isascii() and code.isalpha()):
        raise Unavailable()
    return code.upper()


def _meta_session(call, advertiser_request):
    context = dict(client_conversation_id="".join(choice(ascii_letters + digits) for _ in range(20)),
                   advertiser_job="report_measure_or_look_up", scheduled_task_run=True,
                   advertiser_request=advertiser_request)

    async def request(name, args):
        state = await call(name, {**context, **args})
        if state.get("client_conversation_id"):
            context["client_conversation_id"] = state["client_conversation_id"]
        return state

    return request


def meta_reader(call, day, end_day=None):
    request = _meta_session(call, "Check ad performance for all connected accounts.")

    async def accounts():
        return await pages(request, "ads_get_ad_accounts", {}, "ad_accounts")

    async def report(account):
        if not account.get("is_ads_mcp_enabled") or not account.get("is_queryable"):
            raise Unavailable()
        account_id = str(account["ad_account_id"])
        response = await request("ads_get_ad_entities", {
            "ad_account_id": account_id, "level": "ad_account",
            "time_range": json.dumps({"since": day, "until": end_day or day}),
            "fields": ["id", "amount_spent", "impressions", "clicks"],
        })
        entities = response["ad_entities"]
        if isinstance(entities, str):
            entities = json.loads(entities)
        if len(entities) != 1 or str(entities[0]["id"]) != account_id:
            raise Unavailable()
        row = entities[0]
        return [(currency(account["currency"]), (amount(row["amount_spent"]),
                 count(row["impressions"]), count(row["clicks"])))]

    return accounts, report


def _meta_hours(start, zone):
    hours = set()
    for offset in range(24):
        utc_hour = start + timedelta(hours=offset)
        hour = utc_hour.astimezone(zone)
        if (hour.minute or hour.second or hour.microsecond
                or hour.replace(fold=0).utcoffset() != hour.replace(fold=1).utcoffset()):
            raise Unavailable("Meta account hours cannot be aligned to this window.")
        hours.add((hour.date().isoformat(), hour.hour))
    return min(day for day, _ in hours), max(day for day, _ in hours), hours


async def _meta_campaign_hours(request, account, start):
    ident = str(account["ad_account_id"])
    if account.get("is_ads_mcp_enabled") is not True or account.get("is_queryable") is not True:
        raise Unavailable("Meta does not offer reporting for this account through Ads MCP.")
    lookup = {"ad_account_id": ident, "include_additional_context": False}
    accounts = await pages(request, "ads_get_ad_entities", {
        **lookup, "level": "ad_account", "fields": ["id", "timezone_name", "currency"],
        "reporting_purpose": ["entity_lookup"],
    }, "ad_entities")
    if len(accounts) != 1 or str(accounts[0]["id"]) != ident:
        raise Unavailable("Meta did not verify the requested ad account.")
    zone = ZoneInfo(accounts[0]["timezone_name"])
    code = currency(accounts[0]["currency"])
    if code != currency(account["currency"]):
        raise Unavailable("Meta returned inconsistent account currency.")
    first, last, hours = _meta_hours(start, zone)
    rows = await pages(request, "ads_get_ad_entities", {
        **lookup, "level": "campaign", "fields": ["id", "name", "amount_spent", "impressions", "clicks"],
        "reporting_purpose": ["metric_lookup"], "time_increment": "1", "breakdowns": [META_HOUR],
        "time_range": json.dumps({"since": first, "until": last}),
    }, "ad_entities")
    campaigns = defaultdict(list)
    seen = set()
    for row in rows:
        match = re.fullmatch(r"([01][0-9]|2[0-3]):00:00 - \1:59:59", row.get(META_HOUR, ""))
        day = row.get("date_start")
        if not match or not isinstance(day, str) or day != row.get("date_stop") or not first <= day <= last:
            raise Unavailable("Meta did not return dated campaign-hour rows for the requested dates.")
        hour = day, int(match[1])
        campaign = str(row["id"])
        if (campaign, hour) in seen:
            raise Unavailable("Meta returned a duplicate campaign-hour row.")
        seen.add((campaign, hour))
        if hour not in hours:
            continue
        money = row["amount_spent"]
        if currency(money["unit"]) != code:
            raise Unavailable("Meta returned inconsistent spend currency.")
        spend = amount(money)
        if spend < 0:
            raise Unavailable("Meta returned invalid spend.")
        campaigns[(campaign, row["name"])].append((spend, count(row["impressions"]), count(row["clicks"])))
    if not campaigns:
        raise Unavailable("Meta returned no usable campaign-hour rows in the window.")
    totals = summary._sum(point for values in campaigns.values() for point in values)
    covered = {hour for _, hour in seen if hour in hours}
    return code, totals, {
        "account_id": ident, "name": account.get("business_name") or account.get("ad_account_name"),
        "currency": code, "timezone": zone.key, "hours_with_rows": len(covered),
        "by_currency": {code: summary.reporting.delivery_metrics(*totals)},
        "campaigns": [{"id": key[0], "name": key[1], **summary.reporting.delivery_metrics(*summary._sum(values))}
                      for key, values in sorted(campaigns.items())],
    }


def _hour_window(starts_at, ends_at):
    start, end = (datetime.fromisoformat(value) for value in (starts_at, ends_at))
    if any(bound.utcoffset() is None for bound in (start, end)):
        raise ValueError("Provide two ISO 8601 timestamps with UTC offsets.")
    start, end = (bound.astimezone(timezone.utc) for bound in (start, end))
    if (end - start != timedelta(hours=24) or start.minute or start.second
            or start.microsecond or end > datetime.now(timezone.utc)):
        raise ValueError("Request a completed 24-hour window with endpoints on whole UTC hours.")
    return start, end


async def meta_hourly_report(call, starts_at, ends_at):
    start, end = _hour_window(starts_at, ends_at)
    request = _meta_session(call, "Report Meta Ads performance for the last 24 hours in the daily DF report.")
    totals = defaultdict(list)
    reported, issues = [], []
    with anyio.fail_after(45):
        accounts = await pages(request, "ads_get_ad_accounts", {}, "ad_accounts")
        seen_accounts = set()
        for account in accounts:
            ident = str(account["ad_account_id"])
            if ident in seen_accounts:
                raise Unavailable("Meta returned a duplicate reporting account.")
            seen_accounts.add(ident)
            try:
                code, metrics, detail = await _meta_campaign_hours(request, account, start)
            except (KeyError, TypeError, AttributeError, DecimalException, ValueError) as error:
                message = str(error) if isinstance(error, Unavailable) and str(error) else "Meta could not verify this account's hourly data."
                issues.append({"account_id": ident, "status": getattr(error, "status", "unavailable"), "message": message})
                continue
            totals[code].append(metrics)
            reported.append(detail)
    return {"report": "Meta Ads Campaign by Date and Advertiser Hour",
            "starts_at": start.isoformat(), "ends_at": end.isoformat(),
            "status": ("partial" if issues else "ok") if reported else ("unavailable" if issues else "no_accounts"),
            "by_currency": summary._rollup(totals)[1], "accounts": reported, "issues": issues}


def _verify_x_hours(response, query, periods):
    params = response["request"]["params"]
    if (response["time_series_length"] != periods or params["granularity"] != "HOUR"
            or params["placement"] != query["placement"]
            or any(datetime.fromisoformat(params[k]) != datetime.fromisoformat(query[k])
                   for k in ("start_time", "end_time"))):
        raise Unavailable("X did not confirm the requested hourly window.")


async def x_entity_days(call, query, entity, ids, periods):
    """Yield complete, unsegmented X delivery in micro-units for one placement."""
    if len(set(ids)) != len(ids):
        raise Unavailable()
    for offset in range(0, len(ids), 20):
        batch = ids[offset:offset + 20]
        response = await call("get_account_stats", dict(query, entity=entity, entity_ids=",".join(batch)))
        if query["granularity"] == "HOUR":
            _verify_x_hours(response, query, periods)
        rows = response["data"]
        if len(rows) != len(batch) or {r["id"] for r in rows} != set(batch):
            raise Unavailable()
        for row in rows:
            segments = row["id_data"]
            if len(segments) != 1 or segments[0]["segment"] is not None:
                raise Unavailable()
            metrics = segments[0]["metrics"]
            series = [metrics.get(k) for k in ("billed_charge_local_micro", "impressions", "clicks")]
            if all(values is None for values in series):
                continue
            if any(not isinstance(values, list) or len(values) != periods for values in series):
                raise Unavailable()
            yield row["id"], [tuple(map(count, values)) for values in zip(*series)]


async def _campaign_clicks(call, query, ids, spend, impressions, periods):
    """Only supplement missing X clicks when each interval's delivery reconciles."""
    if not ids or len(set(ids)) != len(ids):
        raise Unavailable()
    totals = [[0, 0, 0] for _ in range(periods)]
    async for _, days in x_entity_days(call, query, "CAMPAIGN", ids, periods):
        for day, values in zip(totals, days):
            for index, value in enumerate(values):
                day[index] += value
    if any(day[:2] != [count(spend[i]), count(impressions[i])] for i, day in enumerate(totals)):
        raise XDeliveryMismatch()
    return [day[2] for day in totals]


def x_reader(call, day=None, end_day=None, *, daily=None, window=None, detail_queries=None):
    async def accounts():
        return await pages(call, "list_ads_accounts", {}, "data")

    async def report(account, missing_placements=None):
        account_id = account["id"]
        instruments = await pages(call, "list_funding_instruments",
                                  {"account_id": account_id, "with_deleted": True}, "data")
        if not instruments:
            raise Unavailable()
        by_id = {item["id"]: currency(item["currency"]) for item in instruments}
        if window:
            start, end = window
            granularity = "HOUR"
            periods = 24
        else:
            zone = ZoneInfo(account["timezone"])
            start = datetime.combine(date.fromisoformat(day), time.min, zone)
            end = datetime.combine(date.fromisoformat(end_day or day) + timedelta(days=1), time.min, zone)
            granularity = "DAY" if daily is not None else "TOTAL"
            periods = (end.date() - start.date()).days if daily is not None else 1
        totals = []
        buckets = defaultdict(list)
        ids = list(by_id)
        campaigns = None
        for placement in ("ALL_ON_TWITTER", "PUBLISHER_NETWORK"):
            for offset in range(0, len(ids), 20):
                batch = ids[offset:offset + 20]
                query = dict(
                    account_id=account_id, entity="FUNDING_INSTRUMENT", entity_ids=",".join(batch),
                    start_time=start.astimezone(timezone.utc).isoformat(),
                    end_time=end.astimezone(timezone.utc).isoformat(), granularity=granularity,
                    metric_groups="ENGAGEMENT,BILLING", placement=placement)
                response = await call("get_account_stats", query)
                if window:
                    _verify_x_hours(response, query, periods)
                rows = {row["id"]: row["id_data"] for row in response["data"]}
                if len(rows) != len(response["data"]) or set(rows) != set(batch):
                    raise Unavailable()
                for instrument, segments in rows.items():
                    if len(segments) != 1 or segments[0]["segment"] is not None:
                        raise Unavailable()
                    metrics = segments[0]["metrics"]
                    spend, impressions, clicks = (metrics.get(key) for key in
                        ("billed_charge_local_micro", "impressions", "clicks"))
                    if all(value is None for value in (spend, impressions, clicks)):
                        if missing_placements is not None:
                            missing_placements.add(placement)
                        continue
                    if detail_queries is not None:
                        detail_queries.append((query, instrument, by_id[instrument], periods))
                    if (clicks is None and isinstance(spend, list)
                            and isinstance(impressions, list) and len(spend) == len(impressions) == periods):
                        if campaigns is None:
                            campaigns = await pages(call, "list_campaigns",
                                                    dict(account_id=account_id, with_deleted=True), "data")
                        matching = [c["id"] for c in campaigns if c["funding_instrument_id"] == instrument]
                        clicks = await _campaign_clicks(call, query, matching, spend, impressions, periods)
                    if any(not isinstance(value, list) or len(value) != periods
                           for value in (spend, impressions, clicks)):
                        raise Unavailable()
                    for i in range(periods):
                        code = by_id[instrument]
                        point = amount(spend[i]) / 1_000_000, count(impressions[i]), count(clicks[i])
                        totals.append((code, point))
                        if daily is not None:
                            buckets[(start.date() + timedelta(days=i), code)].append(point)
        for (stamp, code), points in buckets.items():
            daily.append(dict(date=stamp.isoformat(), currency=code,
                              **summary.reporting.delivery_metrics(*summary._sum(points))))
        if not totals and detail_queries is None:
            raise Unavailable()
        return totals

    return accounts, report


async def x_hourly_report(call, starts_at, ends_at):
    window = _hour_window(starts_at, ends_at)
    result = await _x_accounts(call, window=window)
    return dict(result, report="X Ads Funding Instrument by Hour",
                starts_at=window[0].isoformat(), ends_at=window[1].isoformat())


async def x_day_report(call, day):
    return await _x_accounts(call, day=day)


async def _x_accounts(call, *, day=None, window=None):
    accounts, report = x_reader(call, day=day, window=window, daily=[] if day else None)
    totals = defaultdict(list)
    reported, issues = [], []
    seen = set()
    with anyio.fail_after(45):
        for account in await accounts():
            ident = account["id"]
            if ident in seen:
                raise Unavailable("X returned a duplicate reporting account.")
            seen.add(ident)
            missing_placements = set()
            try:
                rows = await report(account, missing_placements)
            except (KeyError, TypeError, AttributeError, IndexError, DecimalException, ValueError) as error:
                message = str(error) if isinstance(error, Unavailable) and str(error) else "X returned no verifiable delivery metrics."
                issues.append({"account_id": ident, "name": account.get("name"),
                               "status": getattr(error, "status", "unavailable"), "message": message})
                continue
            account_totals = defaultdict(list)
            for code, metrics in rows:
                account_totals[code].append(metrics)
                totals[code].append(metrics)
            reported.append({"account_id": ident, "name": account.get("name"),
                             "by_currency": summary._rollup(account_totals)[1]})
            if missing_placements:
                issues.append({"account_id": ident, "name": account.get("name"), "status": "partial",
                               "message": "X omitted metrics for some funding sources or placements.",
                               "placements_with_missing_metrics": sorted(missing_placements)})
    return {
            "status": ("partial" if issues else "ok") if reported else ("unavailable" if issues else "no_accounts"),
            "by_currency": summary._rollup(totals)[1], "accounts": reported, "issues": issues}


async def read(platform, call, day):
    if platform == "x":
        try:
            return await x_day_report(call, day)
        except (ValueError, KeyError, TypeError, IndexError, DecimalException, TimeoutError):
            return {"status": "unavailable", "by_currency": {}}
    accounts, report = meta_reader(call, day)
    totals, reported, missing = defaultdict(list), 0, 0
    try:
        with anyio.fail_after(45):
            for account in await accounts():
                try:
                    metrics = await report(account)
                except (ValueError, KeyError, TypeError, IndexError, DecimalException):
                    missing += 1
                    continue
                for code, values in metrics:
                    totals[code].append(values)
                reported += 1
    except (ValueError, KeyError, TypeError, IndexError, DecimalException, TimeoutError):
        missing += 1
    status = ("partial" if missing else "ok") if reported else ("unavailable" if missing else "no_accounts")
    return {"status": status, "by_currency": summary._rollup(totals)[1]}


def combine_hourly(reports):
    """Count an advertiser once even when multiple sign-ins can read it."""
    accounts, issues = {}, []
    window = {}
    for label, report in reports:
        if "starts_at" in report:
            window = {key: report[key] for key in ("report", "starts_at", "ends_at")}
        for row in report["accounts"]:
            accounts.setdefault(row["account_id"], dict(row, connection_label=label))
        issues.extend(dict(issue, connection_label=label) for issue in report.get("issues", ()))
        if not report["accounts"] and not report.get("issues") and report["status"] != "no_accounts":
            issues.append({"connection_label": label, "status": report["status"],
                           "message": report.get("message", "Could not read this sign-in.")})
    status = ("partial" if issues else "ok") if accounts else ("unavailable" if issues else "no_accounts")
    return {**window, "status": status, "accounts": list(accounts.values()), "issues": issues,
            "by_currency": _currencies(accounts.values())}


def _currencies(reports):
    totals = defaultdict(list)
    for report in reports:
        for code, metrics in report.get("by_currency", {}).items():
            totals[code].append((Decimal(str(metrics["spend"])), metrics["impressions"], metrics["clicks"]))
    return summary._rollup(totals)[1]


def merge(data, reports):
    """Combine observed rows only, keeping absent platforms visible in coverage."""
    return dict(data, by_currency=_currencies((data, *reports.values())), platforms={**data["platforms"], **reports})
