"""Past ads and their results, so campaigns can build on the taglines that worked."""

from collections import defaultdict
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field

from . import designs, drafts, reporting

COUNTS = ("spend", "revenue", "impressions", "clicks", "landing_page_views", "conversions")
HIGHER = "better than the rest"
LOWER = "worse than the rest"


class AdResult(reporting.Traffic):
    platform: str = Field(min_length=1, description="Where the ad ran, such as google, linkedin, reddit, meta, x or openai.")
    tagline: str | None = Field(default=None, description="The headline people saw, exactly as it ran. Never the ad's name in the account.")
    ad_id: str | None = Field(default=None, description="The platform's ad ID, when known.")
    name: str | None = Field(default=None, description="The ad's own name in the ad account.")
    campaign: str | None = Field(default=None, description="Campaign name. Needed when one tagline ran more than once without ad IDs.")
    hook: str | None = Field(default=None, description=drafts.HOOK)
    picture: str | None = Field(default=None, description="What the picture shows, in one or two words.")
    wedge: str | None = Field(default=None, description="The wedge this ad tests, named exactly as in HYPOTHESIS.md. Leave out for ads that were not testing one.")
    destination: Literal["website", "platform"] | None = Field(default=None, description=(
        "Where a click leads: website for the advertiser's own site or app, platform for anything that stays on the ad platform, "
        "such as a post, lead form, profile or video. Take it from the ad's link. If the platform gives none, ask the user; never guess."))
    start_date: date | None = None
    end_date: date | None = None
    currency: str | None = Field(default=None, description="Shared three-letter currency for spend and revenue, such as USD.")
    spend: float | None = Field(default=None, ge=0, allow_inf_nan=False, description="In whole currency units, not millionths.")
    revenue: float | None = Field(default=None, ge=0, allow_inf_nan=False, description=(
        "Actual paid revenue attributed to this ad in the spend currency and period. Omit if unknown. "
        "Use zero only for confirmed zero sales. Exclude assigned lead values and predicted LTV."))
    attribution_window: str | None = Field(default=None, description="Revenue attribution rule, e.g. 7-day click. Use consistent labels.")
    conversions: float | None = Field(default=None, ge=0, description="Signups, sales or the goal the platform counted.")
    source: Literal["ad_account", "user"] = Field(description="ad_account if read from the platform, user if the user supplied it.")


def _same(text: str | None) -> str:
    return " ".join((text or "").split()).casefold()


@contextmanager
def _database():
    with drafts._database() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS ad_results (
                brand TEXT NOT NULL, platform TEXT NOT NULL, ad TEXT NOT NULL,
                tagline TEXT NOT NULL, has_ad_id INTEGER NOT NULL, result TEXT NOT NULL,
                PRIMARY KEY (brand, platform, ad)
            )
        """)
        yield connection


def save_ad_results(brand: str, results: Annotated[list[AdResult], Field(min_length=1, max_length=500)]) -> dict[str, Any]:
    """Save legacy snapshots only. Prefer save_discovery_history for dated ad text, hook learning and recommendations.

    Take them from the ad platform tools connected in this client, or from a
    report, spreadsheet or text the user gives. Save one entry per ad and
    platform with its totals for the whole time it ran. Saving an ad again
    updates what you give and keeps the rest, so wording can be added later.

    With confirmed zero sales, save verified landing_page_views and impressions to guide creative tests.
    Check spend, currency and attributed sales revenue for ROAS.
    Only use conversion_value if verified to be actual sales in the same currency.
    Otherwise inspect app code and authorized billing for each ad, using consistent attribution
    windows. Never allocate account revenue by clicks. Refresh revenue with spend
    or period changes. Include confirmed zero revenue only with working tracking.

    When reading from a platform, cover the account's full history rather than
    recent days, include paused and ended ads, and request conversions or
    signups as well as spend, views and clicks. Leave a number out when the
    source does not give it; never estimate one or enter zero for it. Say a
    platform does not report something only after you asked it for that. If it
    returns zero conversions for every ad, tracking may be missing: leave them
    out and follow sales_sources or inspect the app with authorized repository tools first.

    Give tagline only when you have the words people saw. An ad's name in the
    account is not its tagline. Put it in name. For rotating copy use save_discovery_history
    with every text variant. Never infer the hook from an ad name. Give each
    ad's destination from its link: a click that stays on the platform is easier
    to get, so it is never ranked against one that leaves for a site. For an ad made
    here, use the hook list_ad_drafts or the campaign saved with it. Then call
    compare_ad_results, which also ranks ads without a tagline, and only after
    checking app code and authorized records ask about a specific unresolved gap.
    """
    brand = designs.brand_key(brand)
    rows = {}
    for result in results:
        if not result.ad_id and not _same(result.tagline):
            raise ValueError("Give each ad its tagline or its ad ID.")
        platform = _same(result.platform)
        ad = f"id:{result.ad_id}" if result.ad_id else f"text:{_same(result.tagline)}|{_same(result.campaign)}"
        if (platform, ad) in rows:
            raise ValueError(f"{result.tagline or result.ad_id!r} appears twice for {platform}. Give each one its ad ID or campaign name.")
        rows[platform, ad] = result
    with _database() as connection:
        for (platform, ad), result in rows.items():
            saved = connection.execute(
                "SELECT result FROM ad_results WHERE brand = ? AND platform = ? AND ad = ?", (brand, platform, ad)).fetchone()
            if saved:
                previous = AdResult.model_validate_json(saved[0]).model_dump()
                updates = result.model_dump(exclude_none=True)
                # Keep metadata edits incremental, but never pair different reporting snapshots.
                if any(key in updates and previous[key] is not None and _same(str(previous[key])) != _same(str(updates[key]))
                       for key in ("currency", "start_date", "end_date", "attribution_window")):
                    for field in (*COUNTS, "completed_sales"):
                        previous[field] = None
                if "spend" in updates and updates["spend"] != previous["spend"]:
                    previous["revenue"] = previous["completed_sales"] = None
                    previous["landing_page_views"] = None
                if any(k in updates and previous[k] != updates[k] for k in ("clicks", "impressions", "destination")):
                    previous["landing_page_views"] = None
                if "revenue" in result.model_fields_set and result.revenue != previous["revenue"]:
                    previous["completed_sales"] = None
                for field in ("completed_sales", "landing_page_views"):
                    if field in result.model_fields_set:
                        updates[field] = getattr(result, field)
                if "revenue" in result.model_fields_set:
                    updates["revenue"] = result.revenue
                result = AdResult.model_validate(previous | updates)
            if result.impressions is not None and max(result.clicks or 0, result.conversions or 0) > result.impressions:
                raise ValueError(f"{result.tagline or result.name!r} has more clicks or conversions than views. Check which column is which.")
            tagline = _same(result.tagline)
            if result.ad_id and tagline:
                # The platform's own rows replace what the user typed in earlier for the same tagline.
                connection.execute(
                    "DELETE FROM ad_results WHERE brand = ? AND platform = ? AND tagline = ? AND has_ad_id = 0",
                    (brand, platform, tagline))
            connection.execute(
                "INSERT OR REPLACE INTO ad_results VALUES (?, ?, ?, ?, ?, ?)",
                (brand, platform, ad, tagline, bool(result.ad_id), result.model_dump_json()))
        ads = _ads(connection, brand)
    missing = {field: [{"platform": ad.platform, "ad_id": ad.ad_id, "name": ad.name or ad.tagline} for ad in ads if not _same(getattr(ad, field))]
               for field in ("tagline", "destination")}
    return {"brand": brand, "saved": len(rows), "total": len(ads),
            "sales_status": reporting.sales_status(ads),
            "need_for_roas": [{"platform": ad.platform, "ad_id": ad.ad_id, "name": ad.name or ad.tagline,
                               "missing": needs} for ad in ads if (needs := _needs(ad))],
            "need_a_tagline": missing["tagline"], "need_a_destination": missing["destination"]}


def _ads(connection, brand: str) -> list[AdResult]:
    return [AdResult.model_validate_json(row[0]) for row in connection.execute(
        "SELECT result FROM ad_results WHERE brand = ? ORDER BY platform, ad", (brand,))]


def _total(ads: list[AdResult], field: str):
    values = [getattr(ad, field) for ad in ads]
    return None if None in values else sum(values)


def _needs(ad: AdResult) -> list[str]:
    missing = []
    currency = (ad.currency or "").strip()
    if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
        missing.append("currency")
    if not ad.spend:
        missing.append("positive spend")
    if ad.revenue is None:
        missing.append("attributed revenue")
    return missing


def _money(ad: AdResult) -> tuple[Decimal, Decimal]:
    return Decimal(str(ad.revenue)), Decimal(str(ad.spend))


def _verdicts(totals: dict[str, tuple[Decimal, Decimal]]) -> dict[str, str]:
    """Compare observed ROAS against pooled peers. Aggregate revenue cannot establish significance."""
    revenue = sum(pair[0] for pair in totals.values())
    spend = sum(pair[1] for pair in totals.values())
    verdicts = {}
    for label, (earned, cost) in totals.items():
        if not cost or spend == cost:
            verdicts[label] = "not enough data"
        else:
            difference = earned * spend - revenue * cost
            verdicts[label] = HIGHER if difference > 0 else LOWER if difference < 0 else "no clear difference"
    return verdicts


def _compare(groups: dict[str, list[AdResult]], group_by: str, limit: int, traffic: bool) -> dict[str, Any]:
    entries = []
    amounts = {}
    for label, ads in groups.items():
        totals = {field: _total(ads, field) for field in COUNTS}
        roas = None
        if not any(_needs(ad) for ad in ads):
            revenue, spend = (sum(column) for column in zip(*map(_money, ads)))
            amounts[label] = revenue, spend
            totals.update(revenue=float(revenue), spend=float(spend))
            roas = float(revenue / spend)
        entries.append({
            "roas": roas,
            "label": label, group_by: getattr(ads[0], group_by), "ads": len(ads), **totals,
            **({"name": ads[0].name} if not _same(ads[0].tagline) and group_by == "tagline" else {}),
            **({"ad_ids": [ad.ad_id for ad in ads if ad.ad_id]} if group_by == "tagline" else {}),
            **reporting.traffic_rates(totals["impressions"], totals["clicks"], totals["landing_page_views"]),
            "conversions_per_1000_views": reporting.ratio(totals["conversions"], totals["impressions"], 1000),
            "cost_per_conversion": reporting.ratio(totals["spend"], totals["conversions"]),
        })
    if traffic:
        measured = [e for e in entries if e["landing_page_ctr_pct"] is not None]
        measured.sort(key=lambda e: -e["landing_page_ctr_pct"])
        missing = [e for e in entries if e["landing_page_ctr_pct"] is None]
        for entry in entries:
            entry.pop("label")
            entry["verdict"] = "traffic guidance only" if entry["landing_page_ctr_pct"] is not None else "traffic missing"
        return {"ranked_by": "landing_page_ctr_pct" if measured else None,
                "results": (measured + missing)[:limit], "unranked": len(missing),
                "left_out_of_the_middle": 0, "guidance_only": True}
    verdicts = _verdicts(amounts)
    if group_by != "tagline":
        found = {key: value for key, value in verdicts.items() if value in (HIGHER, LOWER)}
        for label, (revenue, spend) in amounts.items():
            for ad in groups[label] if found else ():
                earned, cost = _money(ad)
                without = _verdicts(amounts | {label: (revenue - earned, spend - cost)})
                for key, verdict in found.items():
                    if without[key] != verdict:
                        verdicts[key] = "depends on one ad"
    for entry in entries:
        entry["verdict"] = verdicts.get(entry.pop("label"), "results missing")
    ranked = sorted((e for e in entries if e["roas"] is not None), key=lambda e: -e["roas"])
    unranked = [e for e in entries if e["roas"] is None]
    if len(ranked) > limit:
        shown = ranked[:limit - limit // 2] + ranked[-(limit // 2):]
    else:
        shown = ranked + unranked[:limit - len(ranked)]
    return {"ranked_by": "roas", "results": shown, "unranked": len(unranked),
            "left_out_of_the_middle": max(0, len(ranked) - limit)}


def compare_ad_results(
    brand: str, group_by: Literal["tagline", "hook", "picture", "wedge"] = "tagline",
    limit: Annotated[int, Field(ge=2, le=100)] = 20,
) -> dict[str, Any]:
    """Rank a brand's saved ads by how they performed, separately for each platform, currency and destination.

    With confirmed zero sales, use landing-page CTR to guide creative tests only.
    Otherwise rank by observed paid ROAS. Show amounts, rates and unranked entries.
    Never substitute raw clicks, conversions, CPA or projected LTV for sales. Check sales_sources and authorized records before
    asking for missing inputs. Compare only like attribution windows and mature cohorts.
    Better or worse describes the observed difference from pooled measured peers,
    never statistical proof or profitability. Do not generalize a result marked
    depends on one ad. A lone ad has no comparison. Check the founder's target
    ROAS and margin before recommending scaling. Use ad_ids to correct saved ads.

    This legacy report cannot establish a winner. For decisions use discovery_report
    with separate verified snapshots in save_discovery_history.
    """
    brand = designs.brand_key(brand)
    with _database() as connection:
        ads = _ads(connection, brand)
    sales = reporting.sales_status(ads)
    traffic = sales == "confirmed_zero" or (sales == "unverified" and any(a.landing_page_views is not None for a in ads))
    platforms: dict[tuple, dict[str, list[AdResult]]] = defaultdict(lambda: defaultdict(list))
    unlabeled = 0
    for ad in ads:
        label = _same(getattr(ad, group_by))
        if not label and group_by == "tagline":
            label = f"ad:{ad.ad_id}"  # Still ranked, under its account name, until the user gives the wording.
        if not label:
            unlabeled += 1
            continue
        period = (ad.start_date, ad.end_date) if traffic else (None, None)
        platforms[_same(ad.platform), (ad.currency or "").strip().upper() or None, ad.destination,
                  _same(ad.attribution_window) or None, period][label].append(ad)
    return {
        "brand": brand, "ads": len(ads), "without_a_label": unlabeled, "sales_status": sales,
        "platforms": [{"platform": platform, "currency": currency, "destination": destination, "attribution_window": window,
                       **({"start_date": period[0], "end_date": period[1], "provisional": sales == "unverified"} if traffic else {}),
                       **_compare(groups, group_by, limit, traffic)}
                      for (platform, currency, destination, window, period), groups in platforms.items()],
    }
