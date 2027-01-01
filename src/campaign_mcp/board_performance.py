"""On-demand delivery for the private board, independent of saved monitoring reports."""
from copy import deepcopy
from datetime import date, timedelta
from functools import partial
import json
import logging
from secrets import choice
from string import ascii_letters, digits

import anyio

from . import (ads_mcp, board_returns, connections, google, history_sources, linkedin_ads, openai_ads,
               provider_ad_reporting as provider, reddit, reporting, storage, summary, telos_sign_in)


async def _read(session, tool, local, **args):
    if session is None:
        return await anyio.to_thread.run_sync(partial(local, **args), abandon_on_cancel=True)
    response = await session.call_tool(tool, args)
    if response.isError:
        raise provider.Unavailable()
    data = history_sources.payload(response)
    if data.get("error") or data.get("error_code") or data.get("partial"):
        raise provider.Unavailable()
    return data


def _metrics(code, spend, impressions, clicks):
    return dict(currency=provider.currency(code), **reporting.delivery_metrics(
        provider.amount(spend), provider.count(impressions), provider.count(clicks) if clicks is not None else None))


def _meta_link_clicks(item):
    value = item.get("link_click")
    if value is None:
        return None
    try:
        return provider.count(value)
    except (ArithmeticError, ValueError, KeyError, TypeError):
        return None


async def _entities(call, args):
    seen = set()
    while True:
        page = await call("ads_get_ad_entities", args)
        rows = page["ad_entities"]
        for row in json.loads(rows) if isinstance(rows, str) else rows:
            yield row
        cursor = (page.get("pagination") or {}).get("next_cursor")
        if not cursor:
            return
        if cursor in seen:
            raise provider.Unavailable()
        seen.add(cursor)
        args = dict(args, cursor=cursor)


def _card_counts(row, size, total):
    counts = {}
    for key, value in row.items():
        if not key.startswith("link_click:"):
            continue
        number = key.split(":", 2)[1].strip()
        if number.isdigit() and 1 <= int(number) <= size:
            counts[int(number)] = provider.count(value)
    complete = total is not None and sum(counts.values()) == total
    return [counts.get(i, 0 if complete else None) for i in range(1, size + 1)]


async def _carousel_clicks(call, args, ads):
    creative_ids = list(dict.fromkeys(a["creative_id"] for a in ads if a.get("creative_id")))
    for offset in range(0, len(creative_ids), 100):
        batch = creative_ids[offset:offset + 100]
        response = await call("ads_get_creatives", dict(creative_ids=batch, fields=["id", "title", "child_attachments"]))
        creatives = {str(c["id"]): c for c in response["ad_creatives"]}
        sizes = {}
        for ad in ads:
            creative = creatives.get(str(ad.get("creative_id")))
            if creative:
                ad["headline"] = creative.get("title")
                sizes[ad["creative_id"]] = len(creative.get("child_attachments") or [])
        carousels = {a["id"]: a for a in ads if sizes.get(a.get("creative_id"), 0) > 1}
        if not carousels:
            continue
        for ad in carousels.values():
            ad["cards"] = [None] * sizes[ad["creative_id"]]
        query = dict(args, object_ids=list(carousels), fields=["id", "link_click"],
                     breakdowns=["action_carousel_card_name"])
        async for row in _entities(call, query):
            ad = carousels.get(str(row["id"]))
            if ad:
                ad["cards"] = _card_counts(row, len(ad["cards"]), ad["link_clicks"])


async def _meta_ads(call, account, start, end, result):
    args = dict(ad_account_id=str(account["ad_account_id"]), level="ad",
                fields=["id", "name", "creative_id", "campaign_id", "campaign_name", "delivery", "amount_spent",
                        "impressions", "link_click"],
                time_range=json.dumps({"since": start, "until": end}),
                reporting_purpose=["metric_lookup"], include_additional_context=False)
    async for ad in _entities(call, args):
        status = (ad.get("delivery") or {}).get("status", "unknown")
        if status == "completed" and not ad.get("impressions"):
            continue
        links = _meta_link_clicks(ad)
        item = dict(id=str(ad["id"]), name=ad.get("name"), campaign=ad.get("campaign_name"),
                    status=status, creative_id=ad.get("creative_id"), campaign_id=str(ad.get("campaign_id") or ""),
                    clicks=links, link_clicks=links)
        if all(ad.get(k) is not None for k in ("amount_spent", "impressions")):
            item.update(_metrics(account["currency"], ad["amount_spent"], ad["impressions"], links))
        result.append(item)
    await _carousel_clicks(call, args, result)


async def _inventory(platform, read, call, day):
    if platform == "meta":
        for a in await provider.pages(call, "ads_get_ad_accounts", {}, "ad_accounts"):
            yield a["ad_account_id"], a.get("business_name") or a.get("ad_account_name"), a
    elif platform == "x":
        accounts, _ = provider.x_reader(call, day)
        for a in await accounts():
            yield a["id"], a.get("name"), a
    elif platform == "microsoft":
        args, seen = {"day": day}, set()
        while True:
            page = provider.payload(await read("microsoft_ads_report", None, **args))
            for entity in page["Entities"]:
                a = entity["AdvertiserAccount"]
                yield a["Id"], a.get("Name"), entity
            token = page.get("NextPageToken")
            if not token:
                return
            if token in seen:
                raise provider.Unavailable()
            seen.add(token)
            args["next_page_token"] = token
    elif platform == "google":
        data = await read("google_ads_auth_status", google.connection_status)
        for name in data["accounts"]:
            yield name.removeprefix("customers/"), None, name
    elif platform == "linkedin":
        for a in (await read("linkedin_ads_list_inventory", linkedin_ads.list_inventory))["data"]:
            yield a["id"], a.get("name"), a
    elif platform == "reddit":
        for business in (await read("reddit_ads_list_businesses", reddit.list_businesses))["data"]:
            data = await read("reddit_ads_list_ad_accounts", reddit.list_ad_accounts, business_id=business["id"])
            for a in data["data"]:
                yield a["id"], a.get("name"), a
    elif platform == "openai":
        a = (await read("openai_ads_auth_status", openai_ads.connection_status))["account"]
        yield a["id"], a.get("name"), a


async def _microsoft_range(read, start, end):
    # The Microsoft tool accepts one day per request. Bound concurrent reads.
    first = date.fromisoformat(start)
    limit = anyio.CapacityLimiter(3)
    accounts = {}

    async def collect(day):
        async with limit:
            try:
                async for ident, name, entity in _inventory("microsoft", read, None, day):
                    accounts.setdefault(ident, (name, {}))[1][day] = entity
            except Exception as exc:
                logging.getLogger(__name__).warning("Microsoft day unavailable (%s)", type(exc).__name__)

    async with anyio.create_task_group() as tasks:
        for offset in range((date.fromisoformat(end) - first).days + 1):
            tasks.start_soon(collect, (first + timedelta(days=offset)).isoformat())
    if not accounts:
        raise provider.Unavailable()
    for ident, (name, days) in accounts.items():
        yield ident, name, days


async def _delivery(platform, read, call, day, end, account, row, x_queries=None):
    ident = row["id"]
    dates = dict(start_date=day, end_date=end)
    daily = []
    if platform == "meta":
        if not account.get("is_ads_mcp_enabled") or not account.get("is_queryable"):
            row["status"] = "Reporting access unavailable"
            return
        code = account["currency"]
        args = dict(ad_account_id=ident, level="ad_account",
                    time_range=json.dumps({"since": day, "until": end}),
                    fields=["id", "amount_spent", "impressions", "link_click"],
                    reporting_purpose=["metric_lookup"], include_additional_context=False)
        try:
            async for item in _entities(call, dict(args, time_increment="1")):
                if str(item["id"]) != ident or item["date_start"] != item["date_stop"]:
                    raise provider.Unavailable()
                daily.append(dict(date=item["date_start"], **_metrics(code,
                                  item["amount_spent"], item["impressions"], _meta_link_clicks(item))))
        except (ValueError, KeyError, TypeError):
            daily.clear()
        if daily:
            clicks = sum(m["clicks"] for m in daily) if all(m["clicks"] is not None for m in daily) else None
            total = _metrics(code, sum(provider.amount(m["spend"]) for m in daily),
                             sum(m["impressions"] for m in daily), clicks)
        else:
            totals = [item async for item in _entities(call, args)]
            if len(totals) != 1 or str(totals[0]["id"]) != ident:
                raise provider.Unavailable()
            item = totals[0]
            total = _metrics(code, item["amount_spent"], item["impressions"], _meta_link_clicks(item))
        row.update(metrics=[total], daily=daily if day != end else [dict(total, date=day)], status="Reported")
        return
    elif platform == "x":
        amounts = []
        first, last = date.fromisoformat(day), date.fromisoformat(end)
        queries = [] if x_queries is None else x_queries
        while first <= last:
            stop = min(first + timedelta(days=6), last)
            _, report = provider.x_reader(call, str(first), str(stop), daily=daily, detail_queries=queries)
            amounts.extend(await report(account))
            first = stop + timedelta(days=1)
        if not amounts:
            raise provider.Unavailable()
    elif platform == "microsoft":
        amounts = []
        for stamp, entity in sorted(account.items()):
            values = entity["PerformanceData"]
            daily.append(dict(date=stamp, **_metrics(entity["AdvertiserAccount"]["CurrencyCode"],
                              values["Spend"], values["Impressions"], values["Clicks"])))
            amounts.append((entity["AdvertiserAccount"]["CurrencyCode"],
                            (values["Spend"], values["Impressions"], values["Clicks"])))
        if len(amounts) != (date.fromisoformat(end) - date.fromisoformat(day)).days + 1:
            row["status"] = "Incomplete date coverage"
            return
    else:
        if platform == "google":
            metadata = await read("google_ads_search", google.search, customer_id=ident,
                                  query="SELECT customer.descriptive_name, customer.currency_code, customer.manager FROM customer")
            customer = metadata["results"][0]["customer"]
            row["name"] = customer.get("descriptiveName")
            if customer.get("manager"):
                row["status"] = "Manager account"
                return
            data = await read("google_ads_get_performance", google.get_performance,
                              customer_id=ident, level="account", daily=True, **dates)
            code = customer["currencyCode"]
            values = [dict(r["performance"], date=r.get("segments", {}).get("date")) for r in data["data"]]
        elif platform == "reddit":
            tomorrow = date.fromisoformat(end) + timedelta(days=1)
            data = await read("reddit_ads_get_performance", reddit.get_performance, ad_account_id=ident,
                              starts_at=day + "T00:00:00Z", ends_at=f"{tomorrow}T00:00:00Z",
                              fields=["SPEND", "IMPRESSIONS", "CLICKS"], breakdowns=["DATE"])
            code = account["currency"]
            values = [dict(r, spend=provider.amount(r["spend"]) / 1_000_000) for r in data["data"]]
        elif platform == "linkedin":
            data = await read("linkedin_ads_get_performance", linkedin_ads.get_performance,
                              account_id=ident, pivot="ACCOUNT", daily=True, fields=["costInLocalCurrency", "impressions", "clicks"], **dates)
            code = data["currency"]
            values = []
            for item in data["data"]:
                stamp = item.get("dateRange", {}).get("start")
                values.append(dict(item, spend=item["costInLocalCurrency"],
                                   date=date(**stamp).isoformat() if stamp else None))
        else:
            data = await read("openai_ads_get_performance", openai_ads.get_performance, granularity="daily", **dates)
            if str(data["account_id"]) != ident or data.get("has_more"):
                raise provider.Unavailable()
            code = data["currency"]
            values = [dict(r, date=str(r.get("metadata.readable_time") or
                           (r.get("metadata") or {}).get("readable_time") or "")[:10]) for r in data["data"]]
        if not values or data.get("warning"):
            row["status"] = "No metrics reported"
            return
        amounts = [(code, (r["spend"], r["impressions"], r["clicks"])) for r in values]
        daily = [dict(date=r["date"], **_metrics(code, r["spend"], r["impressions"], r["clicks"]))
                 for r in values if r.get("date") and day <= r["date"] <= end]
    grouped = {}
    for code, values in amounts:
        grouped.setdefault(provider.currency(code), []).append(
            (provider.amount(values[0]), provider.count(values[1]), provider.count(values[2])))
    row["metrics"] = [_metrics(code, *summary._sum(items)) for code, items in grouped.items()]
    row["daily"] = daily if day != end else [dict(m, date=day) for m in row["metrics"]]
    row["status"] = "Reported"


async def _x_details(call, row, queries):
    """Use the same instrument, placement, currency and daily windows as Overview."""
    args = dict(account_id=row["id"], with_deleted=True)
    campaigns = await provider.pages(call, "list_campaigns", args, "data")

    async def delivery(entity, items):
        totals = {}
        for query, instrument, code, periods in queries:
            ids = [item["id"] for item in items if item["funding_instrument_id"] == instrument]
            async for key, days in provider.x_entity_days(call, query, entity, ids, periods):
                totals.setdefault((code, key), []).extend(days)
        for (code, key), days in totals.items():
            micros, views, clicks = summary._sum(days)
            if micros or views or clicks:
                yield key, _metrics(code, micros / 1_000_000, views, clicks)

    inventory = {c["id"]: c for c in campaigns}
    active = {}
    async for key, metrics in delivery("CAMPAIGN", campaigns):
        item = inventory[key]
        active[key] = dict(id=key, name=item.get("name") or key,
                           status=item.get("effective_status") or item.get("entity_status"), **metrics)
    row["campaigns"] = list(active.values())
    if not active:
        row["campaign_warning"] = "X campaign details unavailable"
        return
    try:
        lines = await provider.pages(call, "list_line_items", args, "data")
        parents = {line["id"]: line["campaign_id"] for line in lines if line["campaign_id"] in active}
        posts = await provider.pages(call, "list_promoted_posts", args, "data")
        ads = []
        for post in posts:
            campaign = parents.get(post["line_item_id"])
            if campaign:
                ads.append(dict(post, campaign_id=campaign,
                                funding_instrument_id=inventory[campaign]["funding_instrument_id"]))
        by_id = {ad["id"]: ad for ad in ads}
        async for key, metrics in delivery("PROMOTED_TWEET", ads):
            ad = by_id[key]
            campaign = active[ad["campaign_id"]]
            row["ads"].append(dict(id=key, name=ad.get("name") or f'{campaign["name"]} · {key}',
                                   campaign_id=campaign["id"], campaign=campaign["name"],
                                   status=ad.get("entity_status"), **metrics))
        if not row["ads"]:
            row["ad_warning"] = "X promoted post details unavailable"
    except Exception as exc:
        row["ad_warning"] = "X promoted post details incomplete"
        logging.getLogger(__name__).warning("X promoted posts unavailable (%s)", type(exc).__name__)


async def _openai_pages(read, ident, level, start=None, end=None):
    cursor, seen = None, set()
    while True:
        if start:
            page = await read("openai_ads_get_performance", openai_ads.get_performance,
                              start_date=start, end_date=end, level=level, after=cursor)
            if str(page["account_id"]) != ident:
                raise provider.Unavailable()
        else:
            page = await read("openai_ads_list_inventory", openai_ads.list_inventory, level=level, after=cursor)
        for item in page["data"]:
            yield item
        if not page.get("has_more"):
            return
        cursor = page.get("last_id")
        if not cursor or cursor in seen:
            raise provider.Unavailable()
        seen.add(cursor)


async def _campaign_ads(platform, read, start, end, row):
    ident = row["id"]
    currency = row["metrics"][0]["currency"]
    campaigns = {c["id"]: c["name"] for c in row["campaigns"]}

    def add(campaign, ad_id, name, headline, status, cost, impressions, clicks):
        key = str(campaign)
        if key in campaigns and (cost or provider.count(impressions) or provider.count(clicks)):
            row["ads"].append(dict(id=str(ad_id), name=name, headline=headline, campaign_id=key,
                                   campaign=campaigns[key], status=status,
                                   **_metrics(currency, cost, impressions, clicks)))

    if platform == "linkedin":
        inventory = await read("linkedin_ads_list_inventory", linkedin_ads.list_inventory,
                               account_id=ident, level="ad")
        ads = {str(a["id"]).split(":")[-1]: a for a in inventory["data"]}
        report = await read("linkedin_ads_get_performance", linkedin_ads.get_performance,
                            account_id=ident, start_date=start, end_date=end, pivot="CREATIVE",
                            fields=["costInLocalCurrency", "impressions", "clicks"])
        for item in report["data"]:
            key = item["pivotValues"][0].split(":")[-1]
            ad = ads[key]
            add(str(ad["campaign"]).split(":")[-1], key, ad.get("name"), None, ad.get("intendedStatus"),
                item["costInLocalCurrency"], item["impressions"], item["clicks"])
    elif platform == "openai":
        groups = {g["id"]: g["campaign_id"] async for g in _openai_pages(read, ident, "ad_group")}
        ads = {a["id"]: a async for a in _openai_pages(read, ident, "ad")}
        async for item in _openai_pages(read, ident, "ad", start, end):
            key = item.get("ad.id") or item["ad"]["id"]
            ad = ads[key]
            add(groups[ad["ad_group_id"]], key, ad.get("name"), None, ad.get("status"),
                item["spend"], item["impressions"], item["clicks"])
    elif platform == "google":
        query = ("SELECT campaign.id, ad_group_ad.ad.id, ad_group_ad.ad.name, "
                 "ad_group_ad.ad.responsive_search_ad.headlines, ad_group_ad.ad.responsive_display_ad.headlines, "
                 "ad_group_ad.ad.responsive_display_ad.long_headline, "
                 "ad_group_ad.status, metrics.cost_micros, metrics.impressions, metrics.clicks "
                 f"FROM ad_group_ad WHERE segments.date BETWEEN '{start}' AND '{end}'")
        token = None
        while True:
            page = await read("google_ads_search", google.search, customer_id=ident, query=query, page_token=token)
            for item in page.get("results", []):
                ad, m = item["adGroupAd"]["ad"], item["metrics"]
                creative = ad.get("responsiveSearchAd") or ad.get("responsiveDisplayAd") or {}
                headlines = [h for h in (creative.get("headlines") or []) if (h.get("text") or "").strip()]
                default = headlines[0] if headlines else (creative.get("longHeadline") or {})
                primary = next((h for h in headlines if h.get("pinnedField") == "HEADLINE_1"), default)
                add(item["campaign"]["id"], ad["id"], ad.get("name"), primary.get("text"),
                    item["adGroupAd"].get("status"),
                    provider.amount(m.get("costMicros", 0)) / 1_000_000, m.get("impressions", 0), m.get("clicks", 0))
            token = page.get("nextPageToken")
            if not token:
                break
    elif platform == "reddit":
        inventory = await read("reddit_ads_list_ads", reddit.list_ads, ad_account_id=ident)
        ads = {str(a["id"]): a for a in inventory["data"]}
        tomorrow = date.fromisoformat(end) + timedelta(days=1)
        report = await read("reddit_ads_get_performance", reddit.get_performance, ad_account_id=ident,
                            starts_at=start + "T00:00:00Z", ends_at=f"{tomorrow}T00:00:00Z",
                            fields=["SPEND", "IMPRESSIONS", "CLICKS"], breakdowns=["AD_ID"])
        reported_ids = {str(item["ad_id"]) for item in report["data"]}
        unnamed = {ad_id for ad_id in reported_ids & ads.keys() if not (ads[ad_id].get("name") or "").strip()}
        if unnamed:
            try:
                with anyio.fail_after(5):
                    creative_inventory = await read("reddit_ads_list_ads", reddit.list_ads,
                                                    ad_account_id=ident, include_creative=True)
                for ad in creative_inventory["data"]:
                    if str(ad["id"]) in unnamed:
                        ads[str(ad["id"])]["creative"] = ad.get("creative")
            except Exception as exc:
                logging.getLogger(__name__).warning("Reddit ad headlines unavailable (%s)", type(exc).__name__)
        for item in report["data"]:
            ad = ads.get(str(item["ad_id"]))
            if ad:
                headline = (ad.get("creative") or {}).get("headline")
                add(ad["campaign_id"], ad["id"], ad.get("name"), headline, ad.get("effective_status"),
                    provider.amount(item["spend"]) / 1_000_000, item["impressions"], item["clicks"])


async def _campaigns(platform, read, call, start, end, row, account=None, *, archive=False):
    """Independent campaign breakdown. Account totals remain authoritative."""
    ident = row["id"]
    currency = row["metrics"][0]["currency"]
    campaigns = []

    def add(key, name, status, spend, impressions, clicks):
        metrics = _metrics(currency, spend, impressions, clicks)
        if metrics["spend"] or metrics["impressions"] or metrics["clicks"]:
            campaigns.append(dict(id=str(key), name=name or str(key), status=status, **metrics))

    if platform == "meta":
        args = dict(ad_account_id=ident, level="campaign", fields=["id", "name", "delivery", "amount_spent",
                    "impressions", "link_click"], time_range=json.dumps({"since": start, "until": end}),
                    reporting_purpose=["metric_lookup"], include_additional_context=False)
        async for item in _entities(call, args):
            if item.get("impressions") is not None:
                add(item["id"], item["name"], (item.get("delivery") or {}).get("status"),
                    item.get("amount_spent", 0), item["impressions"], _meta_link_clicks(item))
    elif platform == "google":
        primary = "campaign.primary_status, " if archive else ""
        query = (f"SELECT campaign.id, campaign.name, campaign.status, {primary}metrics.cost_micros, "
                 "metrics.impressions, metrics.clicks FROM campaign "
                 f"WHERE segments.date BETWEEN '{start}' AND '{end}'")
        token = None
        while True:
            page = await read("google_ads_search", google.search, customer_id=ident, query=query, page_token=token)
            for item in page.get("results", []):
                c, m = item["campaign"], item["metrics"]
                status = "ENDED" if c.get("primaryStatus") == "ENDED" else c.get("status")
                add(c["id"], c["name"], status, provider.amount(m.get("costMicros", 0)) / 1_000_000,
                    m.get("impressions", 0), m.get("clicks", 0))
            token = page.get("nextPageToken")
            if not token:
                break
    elif platform == "reddit":
        inventory = await read("reddit_ads_list_campaigns", reddit.list_campaigns, ad_account_id=ident)
        names = {str(c["id"]): c for c in inventory["data"]}
        tomorrow = date.fromisoformat(end) + timedelta(days=1)
        report = await read("reddit_ads_get_performance", reddit.get_performance, ad_account_id=ident,
                            starts_at=start + "T00:00:00Z", ends_at=f"{tomorrow}T00:00:00Z",
                            fields=["SPEND", "IMPRESSIONS", "CLICKS"], breakdowns=["CAMPAIGN_ID"])
        for item in report["data"]:
            key = str(item["campaign_id"])
            c = names.get(key, {})
            add(key, c.get("name"), c.get("effective_status") or c.get("configured_status"),
                provider.amount(item["spend"]) / 1_000_000, item["impressions"], item["clicks"])
    elif platform == "linkedin":
        inventory = await read("linkedin_ads_list_inventory", linkedin_ads.list_inventory,
                               account_id=ident, level="campaign")
        names = {str(c["id"]): c for c in inventory["data"]}
        report = await read("linkedin_ads_get_performance", linkedin_ads.get_performance, account_id=ident,
                            start_date=start, end_date=end, pivot="CAMPAIGN",
                            fields=["costInLocalCurrency", "impressions", "clicks"])
        for item in report["data"]:
            key = item["pivotValues"][0].split(":")[-1]
            c = names.get(key, {})
            status = "ENDED" if "CAMPAIGN_END_DATE_HOLD" in (c.get("servingStatuses") or []) else c.get("status")
            add(key, c.get("name"), status, item["costInLocalCurrency"], item["impressions"], item["clicks"])
    elif platform == "openai":
        inventory = {str(c["id"]): c async for c in _openai_pages(read, ident, "campaign")} if archive else {}
        async for item in _openai_pages(read, ident, "campaign", start, end):
            key = item.get("campaign.id") or item["campaign"]["id"]
            c = inventory.get(str(key), {})
            add(key, c.get("name"), c.get("status"), item["spend"], item["impressions"], item["clicks"])
    elif platform == "microsoft":
        totals, names = {}, {}
        for stamp, source in sorted(account.items()):
            customer = source["AdvertiserAccount"]["ParentCustomerId"]
            args = dict(customer_id=int(customer), account_id=int(ident), day=stamp)
            seen = set()
            while True:
                page = provider.payload(await read("microsoft_ads_report", None, **args))
                for item in page["Entities"]:
                    m = item.get("PerformanceData")
                    if not m:
                        continue
                    campaign = item["Campaign"]
                    key = campaign["Id"]
                    names[key] = campaign
                    totals.setdefault(key, []).append((provider.amount(m["Spend"]),
                                                      provider.count(m["Impressions"]), provider.count(m["Clicks"])))
                token = page.get("NextPageToken")
                if not token:
                    break
                if token in seen:
                    raise provider.Unavailable()
                seen.add(token)
                args["next_page_token"] = token
        for key, points in totals.items():
            add(key, names[key].get("Name"), names[key].get("Status"), *summary._sum(points))
        row["ad_warning"] = "Microsoft provides account and campaign reporting only."
    row["campaigns"] = campaigns
    if not campaigns:
        row["campaign_warning"] = "Campaign details unavailable"


def _attach_roas(target, rows):
    if not rows or not target["spend"] or len({r.window for r in rows}) != 1:
        return
    if any(r.revenue is None or r.spend is None or not r.paid_source or not r.window for r in rows):
        return
    if sum(r.spend for r in rows) == provider.amount(target["spend"]):
        billing = all(r.paid_source == "billing" for r in rows)
        if not billing and target.get("roas") is not None:
            return
        target["roas_source"] = "Verified billing" if billing else "Saved purchases"
        target["roas"] = reporting.ratio(sum(r.revenue for r in rows), target["spend"])
        target["window"] = rows[0].window


def attach_returns(data, brand):
    from . import designs, discovery_history
    if not brand or not data.get("providers"):
        return
    with discovery_history.database() as db:
        records = discovery_history.current(db, designs.brand_key(brand))
    matched = {}
    daily = {}
    for _, obs in records.values():
        if obs.start == obs.end and data["day"] <= str(obs.start) <= data["end"]:
            key = (obs.platform, obs.account, str(obs.start), obs.currency)
            daily.setdefault(key, []).append(obs)
        if str(obs.start) == data["day"] and str(obs.end) == data["end"] and obs.campaign:
            key = (obs.platform, obs.account, obs.campaign, obs.currency)
            matched.setdefault(key, []).append(obs)
    for source in data["providers"]:
        for account in source["accounts"]:
            for point in account.get("daily", []):
                key = (source["platform"], account["id"], point["date"], point["currency"])
                _attach_roas(point, daily.get(key))
            for campaign in account.get("campaigns", []):
                key = (source["platform"], account["id"], campaign["id"], campaign["currency"])
                _attach_roas(campaign, matched.get(key))


async def _platform(platform, session, day, end, result, on_delivery=None, connection_id=None, *, archive_targets=None):
    selection = {"ad_connection_id": connection_id} if session and connection_id else {}
    read = partial(_read, session, **selection)
    context = {}
    if platform == "meta":
        context = dict(client_conversation_id="".join(choice(ascii_letters + digits) for _ in range(20)),
                       advertiser_job="report_measure_or_look_up", scheduled_task_run=False,
                       advertiser_request="Show connected ad accounts and live ads in Ad Performance.")

    # Reuse X campaign reads from click reconciliation within this sign-in only.
    cache = {}
    x_queries = {}

    async def call(name, arguments):
        key = (name, json.dumps(arguments, sort_keys=True)) if platform == "x" else None
        if key in cache:
            return cache[key]
        local = ads_mcp.PLATFORMS[platform].call_tool
        response = provider.payload(await read(platform + "_ads_call_tool", local, name=name,
                                               arguments={**arguments, **context}))
        if key is not None:
            cache[key] = response
        if response.get("client_conversation_id"):
            context["client_conversation_id"] = response["client_conversation_id"]
        return response

    seen = set()
    sources = []
    try:
        with anyio.fail_after(60):
            inventory = (_microsoft_range(read, day, end) if platform == "microsoft"
                         else _inventory(platform, read, call, day))
            async for ident, name, account in inventory:
                if archive_targets and not any(t.account == str(ident) for t in archive_targets):
                    continue
                if str(ident) in seen:
                    continue
                seen.add(str(ident))
                row = dict(id=str(ident), name=name, ads=[], metrics=[], status="Metrics unavailable")
                result["accounts"].append(row)
                sources.append((row, account))
            for row, account in sources:
                try:
                    if archive_targets and platform == "x":
                        from .board_archive import x_report
                        await x_report(call, account, row, day, end, archive_targets)
                        continue
                    if platform != "x":
                        await _delivery(platform, read, call, day, end, account, row)
                        continue
                    queries = x_queries[row["id"]] = []
                    try:
                        await _delivery(platform, read, call, day, end, account, row, queries)
                    except provider.XDeliveryMismatch:
                        # Refresh both snapshots once, never mix unreconciled totals.
                        cache.clear()
                        queries.clear()
                        await _delivery(platform, read, call, day, end, account, row, queries)
                except Exception as exc:
                    logging.getLogger(__name__).warning("%s metrics unavailable (%s)", platform, type(exc).__name__)
            result["status"] = "" if seen else "No accessible accounts"
            if on_delivery:
                on_delivery(result)
                on_delivery = None
            for row, account in sources:
                if archive_targets:
                    if platform != "x" and row["metrics"]:
                        try:
                            await _campaigns(platform, read, call, day, end, row, account, archive=True)
                        except Exception:
                            row["campaign_warning"] = "Campaign details unavailable"
                    continue
                if platform == "meta" and account.get("is_ads_mcp_enabled") and account.get("is_queryable"):
                    try:
                        await _meta_ads(call, account, day, end, row["ads"])
                    except Exception as exc:
                        logging.getLogger(__name__).warning("Meta ad list incomplete (%s)", type(exc).__name__)
                        row["ad_warning"] = "Ad list incomplete"
                if not any(m["spend"] or m["impressions"] or m["clicks"] for m in row["metrics"]):
                    continue
                try:
                    if platform == "x":
                        await _x_details(call, row, x_queries[row["id"]])
                    elif platform == "microsoft":
                        await _campaigns(platform, read, call, day, end, row, account)
                    else:
                        await _campaigns(platform, read, call, day, end, row)
                except Exception as exc:
                    row["campaign_warning"] = "Campaign details unavailable"
                    logging.getLogger(__name__).warning("%s campaigns unavailable (%s)", platform, type(exc).__name__)
                if row.get("campaigns") and platform in ("google", "reddit", "linkedin", "openai"):
                    try:
                        await _campaign_ads(platform, read, day, end, row)
                    except Exception as exc:
                        row["ad_warning"] = "Ad list incomplete"
                        logging.getLogger(__name__).warning("%s ads unavailable (%s)", platform, type(exc).__name__)
                try:
                    with anyio.fail_after(10):
                        await board_returns.apply_provider(platform, read, call, _entities, day, end, row)
                except Exception as exc:
                    logging.getLogger(__name__).warning("%s ROAS unavailable (%s)", platform, type(exc).__name__)
    except Exception as exc:
        logging.getLogger(__name__).warning("%s inventory unavailable (%s)", platform, type(exc).__name__)
        result["status"] = "Account list incomplete" if seen else "Account list unavailable"
    finally:
        if on_delivery:
            on_delivery(result)


def report_range(start=None, end=None):
    if start is None and end is None:
        start = end = date.today().isoformat()
    first, last = reporting.date_range(start or "", end or "")
    if last > date.today() or (last - first).days >= 31:
        raise ValueError("Choose up to 31 days ending today or earlier.")
    return first.isoformat(), last.isoformat()


async def live(approach, start=None, end=None, *, on_overview=None):
    start, end = report_range(start, end)
    if storage.sandbox_file() or telos_sign_in.isolated():
        return {"message": "Live reporting is unavailable in this profile."}
    grant = telos_sign_in.grant() if approach != "open_source" else None
    if approach == "telos" and not grant:
        return {"message": "Sign in to Telos to load accounts."}
    if grant is None:
        return await _connected(None, start, end, on_overview=on_overview)
    try:
        with anyio.fail_after(90):
            async with telos_sign_in.mcp_session(telos_sign_in.mcp_url(), grant.access_token) as session:
                return await _connected(session, start, end, on_overview=on_overview)
    except Exception as exc:
        logging.getLogger(__name__).warning("Telos reporting unavailable (%s)", type(exc).__name__)
        return {"message": "Could not reach Telos. Refresh to retry."}


async def _connected(session, day=None, end=None, *, on_overview=None):
    day = day or date.today().isoformat()
    end = end or day
    try:
        with anyio.fail_after(20):
            data = await _read(session, "ad_connections", connections.ad_connections)
            connected = [r for r in data["connections"]
                         if r["status"] in ("connected", "expiring", "reconnect", "managed_outside")]
    except Exception:
        return {"message": "Could not load connections. Refresh to retry."}
    results = {}
    delivered = {}
    pending = set()

    def by_platform(snapshots):
        # A manager login and a direct login can both see the same advertiser.
        groups = {}
        for index, source in snapshots.items():
            platform = source["platform"]
            accounts, issues = groups.setdefault(platform, ({}, []))
            label = connected[index].get("label")
            if source["status"]:
                issues.append(f"{label} · {source['status']}" if label else source["status"])
            for row in source["accounts"]:
                key = row["id"]
                if key not in accounts or (not accounts[key]["metrics"] and row["metrics"]):
                    accounts[key] = dict(row, connection_label=label) if label else row
        return [dict(platform=p, accounts=list(accounts.values()), status=", ".join(issues))
                for p, (accounts, issues) in groups.items()]

    def publish(index, source):
        pending.remove(index)
        # Detail requests can continue enriching the full report independently.
        delivered[index] = dict(source, accounts=[
            dict(id=row["id"], name=row["name"], status=row["status"],
                 metrics=deepcopy(row["metrics"]), daily=deepcopy(row.get("daily", [])), ads=[])
            for row in source["accounts"]
        ])
        accounts = by_platform({i: delivered.get(i, result) for i, result in results.items() if i not in pending})
        if any(row["metrics"] for entry in accounts for row in entry["accounts"]):
            waiting = dict.fromkeys(connected[i]["platform"] for i in results if i in pending)
            on_overview(dict(day=day, end=end, providers=accounts, pending_platforms=list(waiting)))

    async with anyio.create_task_group() as tasks:
        for index, connection in enumerate(connected):
            platform = connection["platform"]
            result = dict(platform=platform, accounts=[], status="Reporting unavailable")
            results[index] = result
            if connection["status"] == "reconnect":
                result["status"] = "Reconnect required"
            elif platform in (*summary.REPORTING_PLATFORMS, *provider.PLATFORMS) or (platform == "microsoft" and session):
                pending.add(index)
                tasks.start_soon(_platform, platform, session, day, end, result,
                                 partial(publish, index) if on_overview else None, connection.get("connection_id"))
    return dict(day=day, end=end, providers=by_platform(results))
