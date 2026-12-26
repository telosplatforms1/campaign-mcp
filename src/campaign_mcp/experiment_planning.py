"""A proposal is private state. No provider write clients or budget controls here."""

import random
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_DOWN, Decimal
from math import sqrt
from statistics import NormalDist, mean, pstdev
from typing import Any

from pydantic import Field, model_validator

from . import designs
from .discovery import Economics, discovery_report, totals
from .discovery_history import (
    Code,
    Key,
    Money,
    ProductContext,
    Record,
    current,
    database,
    digest,
    get,
    put,
)


class Scenario(Record):
    platform: Key
    account: Key | None = None
    buyer_fit: Key
    cpa: Money | None = Field(None, gt=0, description="Cost per paying customer, never cost per lead.")
    baseline: float | None = Field(None, gt=0, description="Mature baseline paid ROAS.")
    value_cv: float | None = Field(
        None, ge=0, description="Standard deviation divided by mean payment value."
    )
    plausible_gain: float | None = Field(None, gt=0, description="Plausible absolute ROAS increase to model.")
    minimum_per_arm: Money = Decimal(0)
    daily_per_arm: Money | None = Field(None, gt=0)
    randomized: bool = False


class TestRequest(ProductContext):
    budget: Money = Field(gt=0)
    currency: Code
    platforms: list[Scenario] = Field(
        min_length=1, max_length=8, description="Buyer-fit shortlist in priority order."
    )
    control: Key
    challenger: Key
    audience: Key
    offer: Key
    window: Key
    start: date
    delivery_days: int = Field(ge=1, le=365)
    payback_days: int = Field(ge=1, le=3650)
    unit: Money = Field(default=Decimal(".01"), gt=0, description="Smallest permitted spend increment.")

    @model_validator(mode="after")
    def validate_test(self):
        if self.product_family and not self.product:
            raise ValueError("Pick one product for both hooks")
        if self.control.casefold() == self.challenger.casefold():
            raise ValueError("Choose two different hooks")
        if len({s.platform.casefold() for s in self.platforms}) != len(self.platforms):
            raise ValueError("Duplicate platform")
        return self


def size(s, econ, comparisons, unit):
    """Planning approximation only. Independent paid orders with random order sizes."""
    if not econ or None in (s.cpa, s.baseline, s.value_cv, s.plausible_gain):
        return {
            "status": "pilot",
            "reason": "Missing paid-order assumptions. Estimate purchase frequency and value spread.",
        }
    baseline = Decimal(str(s.baseline))
    gain, target = econ.thresholds(baseline)
    hurdle = max(float(gain), float(target - baseline))
    gap = s.plausible_gain - hurdle
    if gap <= 0:
        return {
            "status": "revise",
            "reason": "Even the modeled gain misses the business threshold.",
            "hurdle": hurdle,
        }
    # For compound Poisson sales, Var(revenue/spend) = r² * CPA * (1 + CV²) / spend.
    variance = (s.baseline**2 + (s.baseline + s.plausible_gain) ** 2) * float(s.cpa) * (1 + s.value_cv**2)
    critical = NormalDist().inv_cdf(1 - 0.05 / (2 * comparisons))
    estimate = variance * ((critical + NormalDist().inv_cdf(0.8)) / gap) ** 2
    cost = (Decimal(str(estimate)) / unit).to_integral_value(rounding=ROUND_CEILING) * unit
    return {
        "status": "estimate",
        "required_per_arm": str(max(cost, s.minimum_per_arm)),
        "hurdle": hurdle,
        "variance": variance,
        "critical": critical,
        "gap": gap,
    }


def _from_history(brand, request):
    """Only backfill planning inputs from one comparable, fully measured segment."""
    with database() as db:
        rows = [o for _, o in current(db, brand).values()]
        if not request.product and (
            get(db, brand, "settings", "product_catalog") or any(o.product_family for o in rows)
        ):
            raise ValueError("Select a product family and product for this experiment")
    inputs = []
    for scenario in request.platforms:
        matched = [
            o
            for o in rows
            if o.platform == scenario.platform.casefold()
            and o.product_key == request.product_key
            and (not scenario.account or o.account == scenario.account)
            and (o.currency, o.audience, o.offer, o.window, o.mature_days)
            == (request.currency, request.audience, request.offer, request.window, request.payback_days)
            and (date.today() - o.end).days >= request.payback_days
        ]
        if (
            not matched
            or len({o.scope for o in matched}) != 1
            or any(o.spend is None or o.revenue is None or (o.revenue and not o.payments) for o in matched)
        ):
            inputs.append(scenario)
            continue
        sales = [float(p.amount) for o in matched for p in o.payments if p.amount]
        spend = sum(o.spend for o in matched)
        if len(sales) < 2 or not spend:
            inputs.append(scenario)
            continue
        inferred = {
            "baseline": sum(sales) / float(spend),
            "cpa": (spend / len(sales)).quantize(Decimal(".00000001")),
            "value_cv": pstdev(sales) / mean(sales),
        }
        inputs.append(
            scenario.model_copy(
                update={
                    k: v
                    for k, v in inferred.items()
                    if getattr(scenario, k) is None and (v > 0 or k == "value_cv")
                }
            )
        )
    return request.model_copy(update={"platforms": inputs})


def _sensitivity(s, cap, q):
    """Scenario analysis using the same normal approximation, not a validation verdict."""
    rng = random.Random(991)
    offsets = [rng.gauss(0, 1) for _ in range(2000)]
    result = []
    for factor in (0.75, 1, 1.25):
        gain = s.plausible_gain * factor
        var = (s.baseline**2 + (s.baseline + gain) ** 2) * float(s.cpa) * (1 + s.value_cv**2)
        se = sqrt(var / float(cap))
        chance = sum(gain + z * se > q["hurdle"] + q["critical"] * se for z in offsets) / len(offsets)
        result.append({"assumed_gain": round(gain, 5), "detection_chance": chance})
    return result


def propose_hook_experiment(
    brand: str, request: TestRequest, economics: Economics | None = None
) -> dict[str, Any]:
    """Plan only. Pick the leading feasible buyer channels and two comparable hook promises.
    Keep the offer, attribution and intended buyer fixed. State assumptions. Never launch, change spend or
    treat a pilot as proof. Confirm founder constraints before changing the cap."""
    brand = designs.brand_key(brand)
    if economics and (
        economics.currency != request.currency or economics.payback_days != request.payback_days
    ):
        raise ValueError("Use the same currency and payback horizon as the decision")
    report = discovery_report(brand, economics)
    econ = Economics.model_validate(report["economics"]) if report["economics"] else None
    r = _from_history(brand, request)
    if econ and (econ.currency != r.currency or econ.payback_days != r.payback_days):
        raise ValueError("Use the same currency and payback horizon as the decision")
    scope = (report["leader"] or {}).get("scope", {})
    same_product = (scope.get("product_family"), scope.get("product")) == r.product_key
    channels = sorted(
        r.platforms, key=lambda s: not (same_product and s.platform.casefold() == scope.get("platform"))
    )

    def quote(s, n):
        q = size(s, econ, n, r.unit)
        minimum = max(s.minimum_per_arm, r.unit)
        cost = max(minimum, Decimal(q.get("required_per_arm", "0")))
        cost = (cost / r.unit).to_integral_value(rounding=ROUND_CEILING) * r.unit
        if s.daily_per_arm and cost > s.daily_per_arm * r.delivery_days:
            q.update(status="extend", reason="Delivery capacity too low. Extend dates or revise limits.")
        return q, cost

    chosen = []
    for n in range(len(channels), 0, -1):
        options = [(s, *quote(s, n)) for s in channels]
        candidates = [t for t in options if t[1]["status"] == "estimate" and 2 * t[2] <= r.budget]
        if len(candidates) >= n and sum(t[2] * 2 for t in candidates[:n]) <= r.budget:
            chosen = candidates[:n]
            break
    mode = "parallel" if len(chosen) > 1 else "one_platform"
    excluded = []
    if not chosen:
        mode = "review_constraints"
        for s in channels:
            q, _cost = quote(s, 1)
            if q["status"] in ("revise", "extend"):
                excluded.append(dict(platform=s.platform, **q))
                continue
            available = min(
                r.budget / 2, s.daily_per_arm * r.delivery_days if s.daily_per_arm else r.budget / 2
            )
            cap = (available / r.unit).to_integral_value(rounding=ROUND_DOWN) * r.unit
            if cap < s.minimum_per_arm or not cap or (s.cpa and cap < s.cpa):
                floor = max(s.minimum_per_arm, s.cpa or r.unit, r.unit)
                floor = (floor / r.unit).to_integral_value(rounding=ROUND_CEILING) * r.unit
                excluded.append(
                    dict(
                        q,
                        platform=s.platform,
                        estimated_extra_for_pilot=str(max(0, 2 * floor - r.budget)),
                        reason="Below the minimum or one expected purchase per arm. Recheck the cap and dates.",
                    )
                )
                continue
            mode = "pilot"
            chosen = [(s, q, cap)]
            break
    arms = []
    for s, q, cap in chosen:
        if "variance" in q:
            q["sensitivity"] = _sensitivity(s, cap, q)
            q["approx_detection_chance"] = round(
                NormalDist().cdf(q["gap"] * sqrt(float(cap) / q["variance"]) - q["critical"]), 3
            )
            q["estimated_extra_for_comparison"] = str(max(0, 2 * Decimal(q["required_per_arm"]) - r.budget))
        arms.append(
            {
                "platform": s.platform.casefold(),
                "per_arm": str(cap),
                "comparison": [r.control, r.challenger],
                "assignment": "native randomized split" if s.randomized else "observational",
                "planning": q,
            }
        )
    total = sum((2 * t[2] for t in chosen), Decimal(0))
    end = r.start + timedelta(days=r.delivery_days - 1)
    proposal = {
        "brand": brand,
        "decision_id": report["decision_id"],
        "inputs": r.model_dump(mode="json"),
        "provided_inputs": request.model_dump(mode="json"),
        "economics": report["economics"],
        "mode": mode,
        "attribution_warning": report["action"] == "verify_paid_revenue",
        "related_test_ideas": [
            {"platform": g["platform"], **idea}
            for g in report["product_groups"]
            if g["product_family"] == r.product_family
            and g["currency"] == r.currency
            and any(
                s.platform.casefold() == g["platform"] and (not s.account or s.account == g["account"])
                for s in r.platforms
            )
            for idea in g["test_ideas"]
            if r.product not in idea["supported_on"]
        ],
        "arms": arms,
        "total": str(total),
        "unallocated": str(r.budget - total),
        "excluded": excluded,
        "end": str(end),
        "readout": str(end + timedelta(days=r.payback_days)),
        "hypothesis": f"{r.challenger} improves paid ROAS over {r.control} for {r.audience} at the same offer.",
        "decision_rule": "Stop at the cap. Report tracking gaps and leave paid returns unknown until verified. Read once after maturity. A pilot only estimates feasibility. "
        "Use independent evidence and founder economics before suggesting a limited increase. Otherwise maintain or retest.",
        "caveat": "Approximate sizing assumes independent paid orders and stable costs. "
        "Delivery bias, repeat purchases and campaign clustering can require more data. No launch or spend authorized.",
    }
    key = digest(proposal)
    with database() as db:
        put(db, brand, "plan", key, proposal)
    return {"plan_id": key, **proposal}


class ArmReference(Record):
    platform: Key
    account: Key
    campaign: Key
    control_ids: list[Key] = Field(min_length=1)
    challenger_ids: list[Key] = Field(min_length=1)


def read_hook_experiment(
    brand: str, plan_id: Key, assignments: list[ArmReference] | None = None
) -> dict[str, Any]:
    """Read a saved proposal or bind the actual ad IDs once, before results are known.
    After an authorized history refresh, return scoped mature paid results. Never infer a causal effect from totals."""
    brand = designs.brand_key(brand)
    with database() as db:
        plan = get(db, brand, "plan", plan_id)
        if not plan:
            raise ValueError("Unknown plan for this brand")
        r = TestRequest.model_validate(plan["inputs"])
        mapping = get(db, brand, "assignment", plan_id)
        if assignments:
            submitted = [a.model_dump() for a in assignments]
            if mapping and mapping != submitted:
                raise ValueError("Assignment already locked")
            if not mapping and any(
                o.start >= r.start
                and any(
                    (o.platform, o.account, o.campaign) == (a.platform, a.account, a.campaign)
                    and o.ad_id in a.control_ids + a.challenger_ids
                    for a in assignments
                )
                for _, o in current(db, brand).values()
            ):
                raise ValueError("Results already imported. Use independent future arms.")
            if not mapping and date.today() > r.start:
                raise ValueError("Bind actual IDs before delivery")
            if sorted(a.platform for a in assignments) != sorted(a["platform"] for a in plan["arms"]):
                raise ValueError("Supply one binding for each planned platform")
            for a in assignments:
                if set(a.control_ids) & set(a.challenger_ids):
                    raise ValueError("Arms must be disjoint")
            mapping = submitted
            put(db, brand, "assignment", plan_id, mapping)
        result = {"plan_id": plan_id, "plan": plan, "assignments": mapping, "results": []}
        if not mapping or date.today() < date.fromisoformat(plan["readout"]):
            return dict(result, status="planned" if not mapping else "await_maturity")
        rows = [o for _, o in current(db, brand).values()]
        for arm in mapping:
            measured = {}
            scopes = set()
            limit = Decimal(next(x["per_arm"] for x in plan["arms"] if x["platform"] == arm["platform"]))
            for side in ("control_ids", "challenger_ids"):
                group = [
                    o
                    for o in rows
                    if (o.platform, o.account, o.campaign)
                    == (arm["platform"], arm["account"], arm["campaign"])
                    and o.ad_id in arm[side]
                    and r.start <= o.start
                    and str(o.end) <= plan["end"]
                ]
                if {o.ad_id for o in group} != set(arm[side]) or any(
                    not o.spend
                    or o.revenue is None
                    or o.mature_days != r.payback_days
                    or o.currency != r.currency
                    or o.product_key != r.product_key
                    or (o.audience, o.offer, o.window) != (r.audience, r.offer, r.window)
                    for o in group
                ):
                    return dict(result, status="incomplete")
                scopes.update(o.scope for o in group)
                for ad in arm[side]:
                    periods = sorted({(o.start, o.end) for o in group if o.ad_id == ad})
                    next_day = r.start
                    for start, end in periods:
                        if start != next_day:
                            return dict(result, status="incomplete")
                        next_day = end + timedelta(days=1)
                    if str(next_day - timedelta(days=1)) != plan["end"]:
                        return dict(result, status="incomplete")
                if len(scopes) > 1 or any(v is None for v in next(iter(scopes))[:-2]):
                    return dict(result, status="incomparable")
                if sum(o.spend for o in group) > limit:
                    return dict(result, status="cap_exceeded")
                measured[side.removesuffix("_ids")] = totals(group)
            measured["observed_gain"] = measured["challenger"]["roas"] - measured["control"]["roas"]
            measured["next"] = (
                "Refresh discovery_report for independent validation. Totals alone cannot establish a causal lift."
            )
            result["results"].append(dict(platform=arm["platform"], **measured))
        result["status"] = "pilot_only" if plan["mode"] == "pilot" else "observed_only"
        put(db, brand, "readout", digest(result), result)
        return result
