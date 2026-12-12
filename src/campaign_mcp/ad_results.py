"""Past ads and their results, so campaigns can build on the taglines that worked."""

from collections import defaultdict
from contextlib import contextmanager
from datetime import date
from math import sqrt
from statistics import NormalDist
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from . import designs, drafts, reporting

COUNTS = ("spend", "impressions", "clicks", "conversions")
# Proven entries lead and trail the list, so a lucky ad with few views cannot top it.
VERDICTS = ("better than the rest", "no clear difference", "not enough data", "results missing", "worse than the rest")
# Finding a rate half as high again needs this many views, at 5% significance and 80% power.
LIFT = 1.5
POWER = (NormalDist().inv_cdf(0.975) + NormalDist().inv_cdf(0.8)) ** 2


class AdResult(BaseModel):
    platform: str = Field(min_length=1, description="Where the ad ran, such as google, linkedin, reddit, meta, x or openai.")
    tagline: str = Field(min_length=1, description="The ad's headline exactly as it ran.")
    ad_id: str | None = Field(default=None, description="The platform's ad ID, when known.")
    campaign: str | None = Field(default=None, description="Campaign name. Needed when one tagline ran more than once without ad IDs.")
    hook: str | None = Field(default=None, description="Why someone would care, in one or two words, such as discount, ease, proof, comparison or problem. Reuse the same words across ads.")
    picture: str | None = Field(default=None, description="What the picture shows, in one or two words.")
    start_date: date | None = None
    end_date: date | None = None
    currency: str | None = Field(default=None, description="Three-letter code for spend, such as USD.")
    spend: float | None = Field(default=None, ge=0, description="In whole currency units, not millionths.")
    impressions: int | None = Field(default=None, ge=0)
    clicks: int | None = Field(default=None, ge=0)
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
    """Save past ads with their taglines and results in the brand's table.

    Take them from the ad platform tools connected in this client, or from a
    report, spreadsheet or text the user gives. Save one entry per ad and
    platform with its totals for the whole time it ran. Saving an ad again
    replaces its numbers. Leave a number out when the source does not give it;
    never estimate one or enter zero for it. Ask the user for wording a
    platform does not return. Label hook and picture yourself, and let the user
    correct them. Then call compare_ad_results.
    """
    brand = designs.brand_key(brand)
    rows = {}
    for result in results:
        if result.impressions is not None and max(result.clicks or 0, result.conversions or 0) > result.impressions:
            raise ValueError(f"{result.tagline!r} has more clicks or conversions than views. Check which column is which.")
        platform = _same(result.platform)
        ad = f"id:{result.ad_id}" if result.ad_id else f"text:{_same(result.tagline)}|{_same(result.campaign)}"
        if (platform, ad) in rows:
            raise ValueError(f"{result.tagline!r} appears twice for {platform}. Give each one its ad ID or campaign name.")
        rows[platform, ad] = result
    with _database() as connection:
        for (platform, ad), result in rows.items():
            tagline = _same(result.tagline)
            if result.ad_id:
                # The platform's own rows replace what the user typed in earlier for the same tagline.
                connection.execute(
                    "DELETE FROM ad_results WHERE brand = ? AND platform = ? AND tagline = ? AND has_ad_id = 0",
                    (brand, platform, tagline))
            connection.execute(
                "INSERT OR REPLACE INTO ad_results VALUES (?, ?, ?, ?, ?, ?)",
                (brand, platform, ad, tagline, bool(result.ad_id), result.model_dump_json()))
        total = connection.execute("SELECT COUNT(*) FROM ad_results WHERE brand = ?", (brand,)).fetchone()[0]
    return {"brand": brand, "saved": len(rows), "total": total}


def _total(ads: list[AdResult], field: str):
    values = [getattr(ad, field) for ad in ads]
    return None if None in values else sum(values)


def _verdict(hits, views, other_hits, other_views, comparisons: int) -> str:
    if not views or not other_views:
        return "not enough data"
    rate = (hits + other_hits) / (views + other_views)
    fewest = min(views, other_views)
    if fewest * min(rate, 1 - rate) >= 5:
        score = (hits / views - other_hits / other_views) / sqrt(rate * (1 - rate) * (1 / views + 1 / other_views))
        # More comparisons give luck more chances, so each one has to clear a higher bar.
        if abs(score) >= NormalDist().inv_cdf(1 - 0.025 / comparisons):
            return "better than the rest" if score > 0 else "worse than the rest"
    higher = min(rate * LIFT, 1)
    needed = POWER * (rate * (1 - rate) + higher * (1 - higher)) / (higher - rate) ** 2 if higher > rate else float("inf")
    return "no clear difference" if fewest >= needed else "not enough data"


def _compare(groups: dict[str, list[AdResult]], group_by: str, limit: int) -> dict[str, Any]:
    entries = []
    for ads in groups.values():
        totals = {field: _total(ads, field) for field in COUNTS}
        entries.append({
            group_by: getattr(ads[0], group_by), "ads": len(ads), **totals,
            "ctr_pct": reporting.ratio(totals["clicks"], totals["impressions"], 100),
            "conversions_per_1000_views": reporting.ratio(totals["conversions"], totals["impressions"], 1000),
            "cost_per_conversion": reporting.ratio(totals["spend"], totals["conversions"]),
        })
    # Conversions matter more than clicks, but only when every ad reports them and there are some to compare.
    converted = all(entry["conversions"] is not None for entry in entries) and sum(entry["conversions"] for entry in entries) >= 10
    hits, rate = ("conversions", "conversions_per_1000_views") if converted else ("clicks", "ctr_pct")
    usable = [entry for entry in entries if entry["impressions"] and entry[hits] is not None]
    all_hits, all_views = sum(entry[hits] for entry in usable), sum(entry["impressions"] for entry in usable)
    for entry in entries:
        entry["verdict"] = _verdict(
            entry[hits], entry["impressions"], all_hits - entry[hits], all_views - entry["impressions"], len(usable),
        ) if entry in usable else "results missing"
    entries.sort(key=lambda entry: (VERDICTS.index(entry["verdict"]), -(entry[rate] or 0)))
    shown = entries if len(entries) <= limit else entries[:limit - limit // 2] + entries[-(limit // 2):]
    return {"ranked_by": rate, "results": shown, "left_out_of_the_middle": len(entries) - len(shown)}


def compare_ad_results(
    brand: str, group_by: Literal["tagline", "hook", "picture"] = "tagline",
    limit: Annotated[int, Field(ge=2, le=100)] = 20,
) -> dict[str, Any]:
    """Rank a brand's saved ads by how they performed, separately for each platform and currency.

    Group by tagline, hook or picture. Ranks by conversions per view when every ad
    reports them, otherwise by click rate. Each verdict compares one entry with
    the rest on its platform. Call something a winner or loser only when its
    verdict says better or worse; those come first and last, and the order of
    the others may be chance. Give
    the numbers behind each claim, and say that audience, budget and dates can
    also explain a difference. Never compare rates between platforms.

    After saving new results, compare them by tagline and by hook, then update
    the What worked section of BRAND.md with save_brand_profile before replying.
    """
    brand = designs.brand_key(brand)
    with _database() as connection:
        ads = [AdResult.model_validate_json(row[0]) for row in connection.execute(
            "SELECT result FROM ad_results WHERE brand = ? ORDER BY platform, ad", (brand,))]
    platforms: dict[tuple, dict[str, list[AdResult]]] = defaultdict(lambda: defaultdict(list))
    unlabeled = 0
    for ad in ads:
        if not (label := _same(getattr(ad, group_by))):
            unlabeled += 1
            continue
        platforms[_same(ad.platform), (ad.currency or "").upper() or None][label].append(ad)
    return {
        "brand": brand, "ads": len(ads), "without_a_label": unlabeled,
        "platforms": [{"platform": platform, "currency": currency, **_compare(groups, group_by, limit)}
                      for (platform, currency), groups in platforms.items()],
    }
