"""Evidence and economic checks for text hooks. All comparisons are observational."""

import os
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache
from math import comb
from typing import Any

from pydantic import Field

from . import ad_results, designs, reporting
from .discovery_history import (
    Code,
    Key,
    Money,
    Observation,
    Record,
    coverage,
    current,
    database,
    digest,
    get,
    put,
    records,
    split_key,
)
from .hook_text import VERSION, feature_map, normal, shared, text_id
from .product_learning import ProductIndex, product_groups

RULE = "paired-campaign-2"
MAX_CANDIDATES = 5
SCOPE = (
    "platform",
    "account",
    "currency",
    "timezone",
    "window",
    "mature_days",
    "audience",
    "offer",
    "acquisition",
    "destination",
    "product_family",
    "product",
)


class Economics(Record):
    currency: Code
    expected_spend: Money = Field(
        gt=0, description="Spend to move over the payback period, not the test budget."
    )
    margin: Decimal = Field(gt=0, le=1)
    switching_cost: Money
    payback_days: int = Field(ge=1, le=3650)
    target_roas: Decimal = Field(ge=0)
    override_gain: Decimal | None = Field(
        None, ge=0, description="Founder override in absolute ROAS multiples."
    )
    challenger_margin: Decimal | None = Field(None, gt=0, le=1)
    challenger_spend: Money | None = Field(None, gt=0)

    def thresholds(self, baseline):
        spend = self.challenger_spend or self.expected_spend
        margin = self.challenger_margin or self.margin
        # Preserve the incumbent's contribution after advertising and recover switching costs.
        required = (self.expected_spend * (baseline * self.margin - 1) + spend + self.switching_cost) / (
            spend * margin
        )
        gain = self.override_gain if self.override_gain is not None else max(Decimal(0), required - baseline)
        return gain, max(self.target_roas, 1 / margin + self.switching_cost / (spend * margin))


@lru_cache(maxsize=512)
def lower_index(n, comparisons):
    """One-sided sign-test lower bound for a median. Split 5% over both endpoints and all candidates."""
    if n < 1:
        return -1
    # Use a conservative bounded sample for very large histories.
    if n > 2000:
        from math import floor, log, sqrt

        return floor(n / 2 - sqrt(n * log(40 * comparisons) / 2)) - 1
    count = 0
    for i in range(n):
        count += comb(n, i)
        if count * 40 * comparisons > (1 << n):
            return i - 1
    return -1


def bounds(pairs, comparisons):
    i = lower_index(len(pairs), comparisons)
    if i < 0:
        return None
    return sorted(a - b for a, b in pairs)[i], sorted(a for a, b in pairs)[i]


def totals(rows):
    revenue = sum(o.revenue for o in rows)
    spend = sum(o.spend for o in rows)
    return {"revenue": str(revenue), "spend": str(spend), "roas": float(revenue / spend), "rows": len(rows)}


def ratio(rows):
    return sum(o.revenue for o in rows) / sum(o.spend for o in rows)


def candidate_groups(rows, features, trait):
    """Only compare with a measured alternative on the same dimension. Unknown labels are not controls."""
    prefix = trait.split(":", 1)[0] + ":"
    a, b = [], []
    for row in rows:
        labels = features[row.key]
        if trait in labels:
            a.append(row)
        elif any(x.startswith(prefix) for x in labels):
            b.append(row)
    return a, b


def matched(rows, features, trait):
    by_campaign = defaultdict(list)
    for row in rows:
        by_campaign[row.campaign].append(row)
    result = []
    single_arm = defaultdict(lambda: ([], []))
    for campaign, group in sorted(by_campaign.items()):
        periods = defaultdict(list)
        for o in group:
            periods[o.start, o.end].append(o)
        left, right = [], []
        for period in periods.values():
            a, b = candidate_groups(period, features, trait)
            if a and b and {o.ad_id for o in a}.isdisjoint(o.ad_id for o in b):
                left.extend(a)
                right.extend(b)
        if left and right:
            result.append((campaign, left, right))
        else:
            # Some providers separate the arms into distinct campaigns. Pair contemporaneous
            # single-arm campaigns once, without looking at either arm's revenue.
            a, b = candidate_groups(group, features, trait)
            if bool(a) != bool(b):
                side = int(bool(b))
                bounds_key = tuple(sorted(periods))
                single_arm[bounds_key][side].append((campaign, a or b))
    for candidates, controls in single_arm.values():
        for (ca, a), (cb, b) in zip(candidates, controls):
            if identifiers(a).isdisjoint(identifiers(b)):
                result.append((f"{ca} vs {cb}", a, b))

    # Large spend differences can reflect different points on the saturation curve.
    def balanced(group):
        costs = [sum(row.spend for row in arm) for arm in group[1:]]
        return max(costs) <= 2 * min(costs)

    return [g for g in result if balanced(g)]


def flatten(groups, side):
    return [row for group in groups for row in group[side]]


def discover(rows, features):
    # Screen features on the discovery campaigns only, never on the held-out results.
    support = Counter(trait for row in rows for trait in features[row.key])
    candidates = []
    # Limit the open-ended phrase scan to the most repeated phrases, using copy alone.
    themes = sorted(
        (t for t, n in support.items() if n >= 2 and t.startswith("theme:")), key=lambda t: (-support[t], t)
    )[:100]
    for trait, n in support.items():
        if n < 2 or (trait.startswith("theme:") and trait not in themes):
            continue
        groups = matched(rows, features, trait)
        if len(groups) < 2:
            continue
        a, b = flatten(groups, 1), flatten(groups, 2)
        lift = ratio(a) - ratio(b)
        if lift > 0 and sum(ratio(x) > ratio(y) for _, x, y in groups) > len(groups) / 2:
            candidates.append((lift, trait))
    return [
        trait
        for _, trait in sorted(candidates, key=lambda x: (-x[0], x[1].startswith("theme:"), x[1]))[
            :MAX_CANDIDATES
        ]
    ]


def identifiers(group):
    return (
        {("ad", o.ad_id) for o in group}
        | {("text", normal(v.text)) for o in group for v in o.variants}
        | {("buyer", p.buyer) for o in group for p in o.payments if p.buyer}
    )


def partition(rows, cutoff):
    """Keep entire campaigns on one side and drop repeats from independent validation."""
    groups = defaultdict(list)
    for o in rows:
        groups[o.campaign].append(o)
    train = []
    held = []
    excluded = []
    seen = set()
    for campaign, group in sorted(groups.items(), key=lambda p: (min(o.start for o in p[1]), p[0])):
        ids = identifiers(group)
        if max(o.end for o in group) < cutoff:
            train.extend(group)
        elif min(o.start for o in group) < cutoff or not seen.isdisjoint(ids):
            excluded.append(campaign)
        else:
            held.extend(group)
        seen.update(ids)
    return train, held, excluded


def fragility(groups, gain, target):
    a, b = flatten(groups, 1), flatten(groups, 2)
    ra, sa, rb, sb = (sum(getattr(r, f) for r in rows) for rows in (a, b) for f in ("revenue", "spend"))

    def survives(left=0, cost=0, right=0, other=0):
        if sa <= cost or sb <= other:
            return False
        observed = (ra - left) / (sa - cost)
        return observed > target and observed - (rb - right) / (sb - other) > gain

    problems = []
    if not survives():
        problems.append("pooled return below threshold")
    for field in ("campaign", "ad_id"):
        changes = defaultdict(lambda: [Decimal(0)] * 4)
        for i, arm in [(0, a), (2, b)]:
            for row in arm:
                values = changes[getattr(row, field)]
                values[i] += row.revenue
                values[i + 1] += row.spend
        if any(not survives(*change) for change in changes.values()):
            problems.append("depends on one " + field)
    buyer_check = all((not r.revenue or r.payments) and all(p.buyer for p in r.payments) for r in a + b)
    if buyer_check:
        amounts = defaultdict(lambda: [Decimal(0), Decimal(0)])
        for i, arm in enumerate((a, b)):
            for row in arm:
                for p in row.payments:
                    amounts[p.buyer][i] += p.amount
        if amounts:
            left, right = max(amounts.values(), key=sum)
            if not survives(left, 0, right):
                problems.append("depends on one buyer")
    return problems, buyer_check


def evaluate(train, held, features, trait, economics, comparisons):
    initial = matched(train, features, trait)
    validation = matched(held, features, trait)
    winners = flatten(initial, 1)
    result = {
        "trait": trait,
        "status": "validate",
        "discovery_campaigns": [x[0] for x in initial],
        "discovery_dates": [str(min(o.start for o in winners)), str(max(o.end for o in winners))],
        "discovery": totals(winners),
        "discovery_control": totals(flatten(initial, 2)),
        "examples": [v.text[:300] for o in winners[:2] for v in o.variants[:1]],
        "control_examples": [v.text[:300] for o in flatten(initial, 2)[:2] for v in o.variants[:1]],
        "metric": "observed paid ROAS",
        "uncertainty_method": "One-sided sign bounds for median paired campaign returns, adjusted for both endpoints, scopes, traits and repeated looks.",
        "validation_campaigns": [x[0] for x in validation],
        "limitations": [],
    }
    if not validation:
        result["limitations"].append("No independent matched campaigns")
        return result
    a, b = flatten(validation, 1), flatten(validation, 2)
    base = ratio(b)
    lift = ratio(a) - base
    result.update(
        validation=totals(a),
        control=totals(b),
        gain=float(lift),
        validation_dates=[str(min(o.start for o in a)), str(max(o.end for o in a))],
    )
    if lift <= 0:
        result.update(status="maintain", limitations=["Independent history did not repeat the lead"])
        return result
    if not economics:
        result["limitations"].append("Need payback, margin, expected spend, switching cost and target")
        return result
    gain, target = economics.thresholds(base)
    result.update(required_gain=float(gain), target=float(target))
    pitfalls, customers = fragility(validation, gain, target)
    result["confidence"] = "reduced" if not customers else "buyer data available"
    if not customers:
        result["limitations"].append(
            "One large customer could explain the lead. Only aggregate revenue available."
        )
    result["limitations"].extend(pitfalls)
    intervals = bounds([(ratio(x), ratio(y)) for _, x, y in validation], comparisons)
    if not intervals:
        result["limitations"].append("Too few independent campaigns for adjusted bounds")
        return result
    lower_gain, lower_return = intervals
    result.update(median_gain_lower=float(lower_gain), median_roas_lower=float(lower_return))
    if lower_gain <= gain or lower_return <= target:
        result["limitations"].append("Lower bounds do not clear both economic thresholds")
    elif not pitfalls:
        result["status"] = "supported"
    return result


def blockers(o, economics, as_of, require_product=False):
    reasons = []
    if not o.spend:
        reasons.append("positive spend")
    if o.revenue is None:
        reasons.append("verified paid revenue")
    if not o.complete:
        reasons.append("complete copy")
    if not o.campaign:
        reasons.append("campaign")
    reasons.extend(k for k, v in zip(SCOPE[:-2], o.scope) if v is None)
    if require_product and not o.product:
        reasons.append("confirmed product")
    if o.mature_days is not None and (
        (as_of - o.end).days < o.mature_days or (economics and o.mature_days != economics.payback_days)
    ):
        reasons.append("matching mature payback window")
    if economics and o.currency != economics.currency:
        reasons.append("matching currency")
    return reasons


def report_cell(db, brand, scope, rows, features, econ, versions, scope_count):
    key = split_key(scope)
    previous = get(db, brand, "split", key)
    campaigns = defaultdict(list)
    for o in rows:
        campaigns[o.campaign].append(o)
    starts = sorted(min(o.start for o in group) for group in campaigns.values())
    cell = {"scope": dict(zip(SCOPE, scope)), "observed": totals(rows), "findings": []}
    if not previous and len(starts) < 2:
        cell["reason"] = "Need separate discovery campaigns"
        return cell
    if previous:
        cutoff = date.fromisoformat(previous["cutoff"])
    else:
        cutoff = starts[max(2, len(starts) // 2) - 1]
        cutoff = max(o.end for o in rows if o.start <= cutoff)
        reserved = get(db, brand, "reserve", digest(scope[:2]))
        if reserved:
            cutoff = max(cutoff, date.fromisoformat(reserved))
        cutoff += timedelta(days=1)
    train, held, excluded = partition(rows, cutoff)
    cell.update(validation_start=str(cutoff), excluded_campaigns=excluded)
    evidence = digest([(o.key, versions[o.key], sorted(features[o.key])) for o in train])
    if not econ:
        # Only discovery rows can contribute suggestions before the validation rule is locked.
        for trait in discover(train, features):
            cell["findings"].append(evaluate(train, [], features, trait, None, 1))
        cell["reason"] = "Supply business assumptions before inspecting independent validation results."
        return cell
    if previous and previous["training"] != evidence:
        cell["reason"] = (
            "Discovery history changed. Retire this split and reserve fresh validation campaigns."
        )
        return cell
    if not previous:
        candidates = discover(train, features)
        if not candidates:
            cell["reason"] = "No repeated lead in comparable campaigns. Plan a controlled comparison."
            return cell
        previous = {
            "training": evidence,
            "cutoff": str(cutoff),
            "candidates": candidates,
            "economics": econ.model_dump(mode="json") if econ else None,
            "seen": {},
        }
        put(db, brand, "split", key, previous)
    # Do not recycle validation outcomes to test changed labels, thresholds or corrected snapshots.
    settings = econ.model_dump(mode="json") if econ else None
    if previous["economics"] != settings:
        cell["reason"] = "Economic assumptions changed. Reserve new campaigns before validating."
        return cell
    eligible = []
    if not set(previous["seen"]).issubset({o.key for o in held}):
        cell["reason"] = (
            "Previously validated records are missing or no longer comparable. Refresh with fresh evidence."
        )
        return cell
    for o in held:
        fingerprint = digest([versions[o.key], sorted(features[o.key])])
        if previous["seen"].setdefault(o.key, fingerprint) != fingerprint:
            cell["reason"] = "Validation evidence changed. Withhold the previous recommendation."
            return cell
        eligible.append(o)
    # Allocate the error budget across scopes, shortlisted traits and successive distinct readouts.
    look = digest(previous["seen"])
    if previous.get("last_look") != look and eligible:
        previous["looks"] = previous.get("looks", 0) + 1
        previous["last_look"] = look
    number = max(1, previous.get("looks", 0))
    comparisons = scope_count * len(previous["candidates"]) * number * (number + 1)
    cell["validation_look"] = previous.get("looks", 0)
    put(db, brand, "split", key, previous)
    for trait in previous["candidates"]:
        cell["findings"].append(evaluate(train, eligible, features, trait, econ, comparisons))
    return cell


def traffic_guidance(rows, features, sales):
    """Compare only measured ad clicks that reached the site, within like periods and audiences."""
    groups = defaultdict(list)
    missing = 0
    for row in rows:
        if (row.destination or "").casefold() == "platform" or row.impressions == 0:
            continue
        if not row.impressions or row.landing_page_views is None:
            missing += 1
            continue
        groups[row.scope, row.start, row.end].append(row)

    comparisons = []
    for (scope, start, end), group in groups.items():
        entries = []
        for row in group:
            entries.append({
                "ad_id": row.ad_id, "campaign": row.campaign, "asset": row.asset,
                "impressions": row.impressions, "clicks": row.clicks,
                "landing_page_views": row.landing_page_views,
                **reporting.traffic_rates(row.impressions, row.clicks, row.landing_page_views),
                "shared_traits": sorted(features[row.key]),
                "copy": row.variants[0].text[:300] if row.complete and len(row.variants) == 1 else None,
            })
        entries.sort(key=lambda e: (-e["landing_page_ctr_pct"], -e["impressions"], e["ad_id"]))
        comparisons.append({
            "scope": dict(zip(SCOPE, scope)), "start": str(start), "end": str(end),
            "ads": entries[:10], "measured_ads": len(entries),
        })
    return {
        "metric": "landing_page_ctr_pct", "sales_status": sales, "provisional": sales == "unverified",
        "formula": "100 × distinct ad clicks with a verified landing-page load / impressions",
        "missing_measurement_rows": missing, "groups": comparisons,
        "next": ("Use measured rates and counts to choose the next creative to test. Check sample size, "
                 "comparable audiences and tracking coverage. Never infer sales or justify scaling."
                 if comparisons else
                 "Match website landing-page loads to ad clicks for the same period. "
                 "Without measured loads and impressions, leave the rate unknown."),
    }


def _ad_next_step(action: str) -> dict[str, Any]:
    """Route ad planning without treating a saved spend amount as new consent."""
    if action == "scale_limited":
        return {"type": "review_limited_increase", "use": "leader", "requires_approval": True}
    if action == "select_context":
        return {"type": "choose_comparable_segment", "then": "discovery_report"}
    return {
        "type": "plan_paid_ads",
        "tool": "propose_hook_experiment",
        "if_budget_unknown": "Ask for the total ad test budget and currency.",
        "if_budget_zero": "Offer private ad drafts only.",
        "hooks": 2,
        "metric": "paid_roas",
        "fix_attribution_first": action == "verify_paid_revenue",
        "requires_approval": True,
    }


def discovery_report(brand: str, economics: Economics | None = None) -> dict[str, Any]:
    """Refresh the evidence for this brand. Use this decision before recommending a platform or hook.
    Before attributed sales use traffic_guidance for creative tests. Keep unverified sales provisional. Compare matched landing-page
    loads per impression and show raw CTR separately. Keep missing measurements unknown.
    Supply founder economics when known. Only scale_limited permits a scaling recommendation.
    Never authorize spending. Findings are observational, scoped to each platform and audience.
    Retire stale BRAND.md advice and keep test ideas in HYPOTHESIS.md.
    """
    brand = designs.brand_key(brand)
    with database() as db:
        stored = current(db, brand)
        rows = [o for _, o in stored.values()]
        legacy = len(ad_results._ads(db, brand))
        if economics:
            put(db, brand, "settings", "economics", economics.model_dump(mode="json"))
        elif saved := get(db, brand, "settings", "economics"):
            economics = Economics.model_validate(saved)
        labels = feature_map(db, brand, rows)
        catalog = get(db, brand, "settings", "product_catalog", [])
        products = ProductIndex(catalog, rows)
        features = {o.key: {t for t in shared(o, labels) if not products.is_product_theme(t)} for o in rows}
        versions = {k: v for k, (v, _) in stored.items()}
        groups = defaultdict(list)
        missing = Counter()
        excluded = []
        today = date.today()
        for o in rows:
            reasons = blockers(o, economics, today, products.active)
            if reasons:
                missing.update(reasons)
                excluded.append(
                    {"account": o.account, "platform": o.platform, "ad_id": o.ad_id, "missing": reasons}
                )
            else:
                groups[o.scope].append(o)
        cells = []
        # Exclude an entire ad cohort if missing measurements would cherry-pick only successful rows.
        incomplete = {
            (o.platform, o.account, o.campaign, o.start, o.end)
            for o in rows
            if o.spend != 0 and blockers(o, economics, today, products.active)
        }
        for scope, group in sorted(groups.items()):
            comparable = [
                o for o in group if (o.platform, o.account, o.campaign, o.start, o.end) not in incomplete
            ]
            if not comparable:
                cells.append(
                    {
                        "scope": dict(zip(SCOPE, scope)),
                        "findings": [],
                        "reason": "Incomplete campaign coverage",
                    }
                )
                continue
            cell = report_cell(db, brand, scope, comparable, features, economics, versions, len(groups))
            cell["excluded_partial_rows"] = len(group) - len(comparable)
            by_trait = defaultdict(list)
            for o in comparable:
                for trait in sorted(features[o.key]):
                    by_trait[trait].append(o)
            common = sorted(by_trait, key=lambda t: (-len(by_trait[t]), t.startswith("theme:"), t))[:25]
            cell["traits"] = {trait: len(by_trait[trait]) for trait in common}
            cell["descriptive_only"] = (
                {trait: totals(by_trait[trait]) for trait in common}
                if "validation_start" not in cell or cell["findings"] and economics
                else {}
            )
            cell["note"] = (
                "Traits overlap. Never add their totals or use these descriptive numbers to recommend scaling."
            )
            cells.append(cell)
        choices = [(c["scope"], f) for c in cells for f in c["findings"]]
        winners = [(s, f) for s, f in choices if f["status"] == "supported"]
        enabled = os.getenv("CAMPAIGN_DISCOVERY_SCALING", "1") == "1"
        leader = None
        sales = reporting.sales_status(rows)
        traffic = traffic_guidance(rows, features, sales) if rows and sales != "recorded" else None
        if traffic and sales == "confirmed_zero":
            action = "guide_creative_test" if traffic["groups"] else "measure_landing_pages"
        elif winners:
            # Never rank unlike products, attribution rules or acquisition types against each other.
            contexts = {
                tuple(v for k, v in scope.items() if k not in ("platform", "account", "timezone"))
                for scope, _ in winners
            }
            # A historical lead in a different season is not a head-to-head comparison.
            overlap = max(f["validation_dates"][0] for _, f in winners) <= min(
                f["validation_dates"][1] for _, f in winners
            )
            if len(contexts) > 1 or not overlap:
                action = "select_context" if enabled else "review_only"
            else:
                scope, finding = max(
                    winners, key=lambda p: (p[1]["median_roas_lower"], p[1]["median_gain_lower"])
                )
                leader = {
                    "scope": scope,
                    "trait": finding["trait"],
                    "review_after_days": economics.payback_days,
                    "period": finding["validation_dates"],
                    "evidence": finding["validation"],
                    "comparison": finding["control"],
                    "confidence": finding["confidence"],
                    "limitations": finding["limitations"],
                    "basis": "Highest conservative median ROAS among independently supported combinations. Check for diminishing returns after a limited increase.",
                }
                action = "scale_limited" if enabled else "review_only"
        elif not rows:
            action = "reconcile_history" if legacy else "explore"
        elif not any(o.revenue is not None and o.spend for o in rows):
            action = "verify_paid_revenue"
        elif not cells:
            action = "complete_history"
        elif not economics:
            action = "supply_economics"
        elif choices and all(f["status"] == "maintain" for _, f in choices):
            action = "maintain"
        else:
            action = "validate"
        if action == "review_only":
            leader = None
            for _, finding in winners:
                finding["status"] = "review_only"
        result = {
            "brand": brand,
            "rule": RULE,
            "classifier": VERSION,
            "action": action,
            "leader": leader,
            "traffic_guidance": traffic,
            "coverage": coverage(rows),
            "missing": dict(missing),
            "reporting_periods": len(rows),
            "measurement": "Only independently repeated, attributable paid returns can support a limited increase. "
            "Platform ranking is descriptive and only among comparable supported combinations.",
            "excluded_examples": excluded[:10],
            "legacy_snapshots_excluded": legacy,
            "comparisons": cells,
            "product_groups": product_groups(rows, products, labels, features, cells),
            "product_guidance": "Recurring copy includes inventory without delivery. Compare hooks within "
            "a confirmed product. Related products supply test ideas only. Validate on the target product.",
            "scaling_enabled": enabled,
            "economics": economics.model_dump(mode="json") if economics else None,
            "caution": "Historical returns are observational. Do not add platform claims or infer incremental revenue. "
            "Review attribution overlap, recent performance and spend levels before any change. "
            "Fresh founder approval required for all spending.",
        }
        provenance = {"versions": versions, "labels": labels, "annotations": records(db, brand, "annotation")}
        decision = digest([result, provenance])
        result["decision_id"] = decision
        put(db, brand, "decision", decision, result)
        put(db, brand, "provenance", decision, provenance)
        put(db, brand, "settings", "last_decision", decision)
        # Keep workflow hints out of the immutable evidence digest and replay.
        result["ad_next_step"] = _ad_next_step(action)
        result["saved_plans"] = [
            {"plan_id": k, "readout": v["readout"], "mode": v["mode"]}
            for k, v in records(db, brand, "plan").items()
        ]
        return result


def reserve_new_validation(brand: str, platform: str, account: str) -> dict[str, Any]:
    """After a founder correction or changed economics, retire stale splits for this account.
    All existing campaigns become discovery only. Only future campaigns may validate new patterns."""
    brand = designs.brand_key(brand)
    with database() as db:
        rows = [
            o
            for _, o in current(db, brand).values()
            if (o.platform, o.account) == (platform.casefold(), account)
        ]
        if not rows:
            raise ValueError("No imported rows in this account")
        for key in {split_key(o.scope) for o in rows}:
            old = get(db, brand, "split", key)
            if old:
                put(db, brand, "archived_split", digest(old), old)
            db.execute("DELETE FROM discovery_cache_v1 WHERE brand=? AND kind='split' AND id=?", (brand, key))
        put(
            db,
            brand,
            "reserve",
            digest([platform.casefold(), account]),
            str(max(date.today(), max(o.end for o in rows))),
        )
    return {"retired": True, "next": "Refresh discovery_report. New independent campaigns are needed."}


def inspect_discovery_decision(
    brand: str, decision_id: Key, offset: int = 0, limit: int = 30
) -> dict[str, Any]:
    """Explain a historical decision using its original snapshots. Never use this for current advice.
    Returns the exact copy, supporting phrases and metrics without payment identifiers. Refresh discovery_report
    before acting. Historical corrections, account scope and economic settings can change the answer."""
    brand = designs.brand_key(brand)
    if offset < 0 or not 1 <= limit <= 100:
        raise ValueError("Use nonnegative offset and 1 to 100 rows")
    with database() as db:
        evidence = get(db, brand, "provenance", decision_id)
        result = get(db, brand, "decision", decision_id)
        if not result or not evidence:
            raise ValueError("No such decision for this brand")
        snapshots = []
        for key, rev in sorted(evidence["versions"].items())[offset : offset + limit]:
            payload = db.execute(
                "SELECT payload FROM discovery_history_v1 WHERE brand=? AND id=? AND revision=?",
                (brand, key, rev),
            ).fetchone()[0]
            row = Observation.model_validate_json(payload)
            copy = row.model_dump(mode="json", exclude={"payments"})
            for variant, original in zip(copy["variants"], row.variants):
                code = text_id(original)
                variant["labels"] = evidence["labels"].get(code, {})
                variant["source"] = evidence["annotations"].get(code, {}).get("source", result["classifier"])
            snapshots.append({"revision": rev, "record": copy})
        return {
            "archived_only": True,
            "decision_id": decision_id,
            "product_groups": result.get("product_groups", []),
            "economics": result["economics"],
            "rule": result["rule"],
            "rows": snapshots,
            "total": len(evidence["versions"]),
        }
