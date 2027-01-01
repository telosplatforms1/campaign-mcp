"""Read-only provider lookups for the placement editor. No browser-supplied tool names."""
import asyncio
import json
import secrets

from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import ads_mcp, boards, google, linkedin_ads, microsoft_reporting, openai_ads, reddit, telos_sign_in
from . import board_instagram as ig
from .drafts import DraftError


class Lookup(BaseModel, extra="forbid", str_strip_whitespace=True):
    placement: str
    facet: str
    query: str = Field(default="", max_length=100)
    account: str = Field(default="", max_length=100, pattern=r"^[a-zA-Z0-9_-]*$")
    plan: boards.AudiencePlan | None = None


def options(pairs, source="Provider catalog"):
    unique = {str(value): str(label) for label, value in pairs if value and label}
    return dict(source=source, options=[dict(label=v, value=k) for k, v in unique.items()])


def rows(data, key):
    items = data[key]
    return json.loads(items) if isinstance(items, str) else items


def linkedin_sizes():
    """Ranges understood by the delivery connector, independent of account access."""
    pairs = []
    for low, high in linkedin_ads.STAFF_RANGES:
        label = f"{int(low):,}–{int(high):,} employees"
        if low == high:
            label = "1 employee"
        elif high == "2147483647":
            label = "10,001+ employees"
        pairs.append((label, f"{low}-{high}"))
    return dict(options(pairs, "DF delivery ranges · live catalog unavailable"), fallback=True)


async def linkedin(req, read, hosted):
    if req.facet == "estimate":
        plan = req.plan
        if not plan or plan.age_min or plan.language.lower() not in ("", "english", "en", "en_us"):
            raise DraftError("Check your targeting before estimating reach.")
        return await read("linkedin_ads_estimate_audience", linkedin_ads.estimate_audience,
                          countries=plan.countries, terms=plan.terms)
    if req.facet not in {"titles", "industries", "staffCountRanges", "seniorities", "locations", "interfaceLocales"}:
        raise DraftError("Unsupported LinkedIn filter.")
    if req.facet == "staffCountRanges":
        try:
            data = await asyncio.wait_for(read("linkedin_ads_targeting_options", linkedin_ads.targeting_options,
                                               facet=req.facet, query=""), timeout=4)
            allowed = {f"{low}-{high}" for low, high in linkedin_ads.STAFF_RANGES}
            valid = [(row["label"], row["value"]) for row in data["options"] if row["value"] in allowed]
            if valid:
                return options(valid, "LinkedIn")
        except Exception:
            # Missing grants, older hosted workers, invalid replies and timeouts
            # must not prevent editing a draft. Launch still verifies access.
            pass
        return linkedin_sizes()
    try:
        return await read("linkedin_ads_targeting_options", linkedin_ads.targeting_options,
                          facet=req.facet, query=req.query)
    except DraftError:
        # Earlier hosted connectors expose typeahead matches through read-only validation.
        if not hosted or req.facet not in {"titles", "industries"} or len(req.query) < 2:
            raise
    if any(c in req.query for c in "\n\r,|:") or ". " in req.query:
        raise DraftError("Search for one title or industry at a time.")
    accounts = await read("linkedin_ads_list_inventory", linkedin_ads.list_inventory)
    account = next(a for a in accounts["data"] if a.get("status") == "ACTIVE")
    aid = str(account["id"])
    groups = await read("linkedin_ads_list_inventory", linkedin_ads.list_inventory,
                        account_id=aid, level="campaign_group")
    group = next(g for g in groups["data"] if g.get("status") == "ACTIVE")
    label = "Industries" if req.facet == "industries" else "Job titles"
    # Budget is a required validation argument. This operation creates no proposal or ad.
    result = await read("linkedin_ads_check_launch_settings", linkedin_ads.check_launch_settings,
                        account_id=aid, group_id=str(group["id"]), budget=account["currency"] + " 10/day",
                        terms=label + ": " + req.query)
    if result.get("verified"):
        return options([(req.query, req.query)], "LinkedIn match")
    reason = result.get("reason", "")
    if "could not uniquely match" not in reason:
        raise DraftError("LinkedIn search is unavailable for this account.")
    suggestions = reason.partition("Available matches include ")[2].removesuffix(".")
    suggestions = suggestions.replace("Transportation, Logistics, Supply Chain and Storage",
                                      "Transportation| Logistics| Supply Chain and Storage")
    return options([(s.replace("|", ","), s.replace("|", ",")) for s in suggestions.split(", ")],
                   "LinkedIn suggestions")


async def lookup(req, grant):
    if req.placement not in boards._placements() or req.placement == "apple_search":
        raise DraftError("Choose an editable placement.")
    channel = req.placement.split("_")[0]
    provider = {"instagram":"meta", "facebook":"meta", "youtube":"google",
                "bing":"microsoft", "chatgpt":"openai"}.get(channel, channel)
    facet = req.facet

    async def read(tool, local, **kwargs):
        if grant:
            return ig._unpack(await ig._call(grant, tool, kwargs))
        return await run_in_threadpool(local, **kwargs)

    async def native(tool, **args):
        if provider == "meta":
            args.update(client_conversation_id=secrets.token_hex(10), scheduled_task_run=False,
                        advertiser_job="report_measure_or_look_up",
                        advertiser_request="Read existing ad targeting for suggestions.")
        return await read(provider+"_ads_call_tool", ads_mcp.PLATFORMS[provider].call_tool,
                          name=tool, arguments=args)

    if provider == "linkedin":
        return await linkedin(req, read, bool(grant))
    if provider == "x" and facet == "language":
        data = await native("search_targeting_options", targeting_type="LANGUAGES")
        return options([(r["name"], r["targeting_value"]) for r in rows(data, "data")], "X languages")
    if provider == "x" and facet == "countries":
        data = await native("search_targeting_locations", location_type="COUNTRIES", count=1000)
        return options([(r["name"], r["country_code"]) for r in rows(data, "data")
                        if r.get("country_code") in boards.COUNTRY_CODES], "X countries")
    if provider == "reddit" and facet == "terms":
        return await read("reddit_ads_targeting_communities", reddit.targeting_communities, query=req.query)
    if provider == "openai" and facet == "terms":
        data = await read("openai_ads_list_inventory", openai_ads.list_inventory, level="ad_group")
        return options([(v, v) for g in data["data"] for v in g.get("context_hints") or []],
                       "Recent ChatGPT ad groups")
    if provider == "meta" and facet in ("terms", "language", "countries"):
        accounts = rows(await native("ads_get_ad_accounts"), "ad_accounts")
        ids = {str(a["ad_account_id"]): a.get("ad_account_name") or str(a["ad_account_id"]) for a in accounts}
        if len(ids) > 1 and not req.account:
            return {"accounts": ids}
        account = req.account or next(iter(ids))
        if account not in ids:
            raise DraftError("Choose a connected Meta account.")
        data = await native("ads_get_ad_entities", ad_account_id=account, level="adset", fields=["targeting"])
        pairs = []
        for row in rows(data, "ad_entities"):
            target = row.get("targeting") or {}
            if isinstance(target, str):
                target = json.loads(target)
            if facet == "terms":
                for group in [target, *(target.get("flexible_spec") or [])]:
                    pairs.extend((i.get("name") or i["id"], i["id"]) for i in group.get("interests") or [])
            elif facet == "language":
                pairs.extend(("Locale "+str(i), i) for i in target.get("locales") or [])
            else:
                pairs.extend((c, c) for c in target.get("geo_locations", {}).get("countries", []))
        return options(pairs, "Recent Meta ad sets")
    if provider == "google" and facet in ("countries", "language", "terms"):
        data = await read("google_ads_auth_status", google.connection_status)
        ids = {a.removeprefix("customers/"): a for a in data["accounts"]}
        if len(ids) > 1 and not req.account:
            return {"accounts": ids}
        account = req.account or next(iter(ids))
        if account not in ids:
            raise DraftError("Choose a connected Google Ads account.")
        queries = {
            "countries": "SELECT geo_target_constant.name, geo_target_constant.country_code FROM geo_target_constant WHERE geo_target_constant.target_type = 'Country' AND geo_target_constant.status = 'ENABLED'",
            "language": "SELECT language_constant.name, language_constant.code FROM language_constant WHERE language_constant.targetable = TRUE",
            "terms": "SELECT ad_group_criterion.keyword.text FROM keyword_view WHERE ad_group_criterion.negative = FALSE LIMIT 500",
        }
        result = await read("google_ads_search", google.search, customer_id=account, query=queries[facet])
        items = result.get("results", [])
        if facet == "terms":
            words = [r["adGroupCriterion"]["keyword"]["text"] for r in items]
            return options([(v, v) for v in words], "Google Ads account keywords")
        key, code = ("geoTargetConstant", "countryCode") if facet == "countries" else ("languageConstant", "code")
        return options([(r[key]["name"], r[key][code]) for r in items], "Google Ads")
    if provider == "microsoft" and facet == "language":
        data = await read("microsoft_ads_report", microsoft_reporting.microsoft_ads_report)
        accounts = [r["AdvertiserAccount"] for r in data["Entities"]]
        if len(accounts) > 1 and not req.account:
            return {"accounts": {str(a["Id"]): a["Name"] for a in accounts}}
        account = next(a for a in accounts if not req.account or str(a["Id"]) == req.account)
        data = await read("microsoft_ads_report", microsoft_reporting.microsoft_ads_report,
                          customer_id=account["ParentCustomerId"], account_id=account["Id"])
        return options([(v, v) for r in data["Entities"] for v in r["Campaign"].get("Languages") or []],
                       "Microsoft Ads campaigns")
    if provider == "tiktok" and facet == "language":
        catalog = await read("tiktok_ads_list_tools", ads_mcp.PLATFORMS["tiktok"].list_tools)
        for tool in catalog["tools"]:
            if tool["name"] in {"tool_language", "tool_language_get", "get_languages"} and not tool["input_schema"].get("required"):
                result = await native(tool["name"])
                items = result.get("data", result)
                return options([(i["name"], i.get("code") or i["name"]) for i in items["languages"]], "TikTok Ads")
        raise DraftError("This TikTok connection does not expose a language catalog.")
    raise DraftError("This connector does not offer this filter.")


async def handle(request):
    req = Lookup.model_validate_json(await request.body())
    try:
        return await asyncio.wait_for(lookup(req, telos_sign_in.grant()), timeout=35)
    except DraftError:
        raise
    except Exception:
        raise DraftError("Provider options unavailable. Check the connection and try again.") from None
