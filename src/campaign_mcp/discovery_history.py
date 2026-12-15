"""Owner-local, append-only revisions of explicitly selected ad history."""

import hashlib
import json
from collections import defaultdict
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import ad_results, designs, reporting

Key = Annotated[str, Field(min_length=1, max_length=300)]
Money = Annotated[Decimal, Field(ge=0, max_digits=24, decimal_places=8)]
Code = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Message(Record):
    asset_id: Key
    field: Literal["headline", "body", "description", "caption", "message"] = "headline"
    text: str = Field(min_length=1, max_length=12000)
    language: Key = "und"


class Payment(Record):
    transaction: Key = Field(
        description="Stable pseudonymous transaction key across sources. Never send customer contact details."
    )
    buyer: Key | None = None
    amount: Money


class ProductContext(Record):
    product_family: Key | None = Field(None, description="Stable product line, separate from offer and hook.")
    product: Key | None = Field(
        None, description="Confirmed product or model. Omit for mixed or unknown ads."
    )

    @field_validator("product_family", "product")
    @classmethod
    def normalize_product(cls, value):
        return " ".join(value.casefold().split()) if value else value

    @model_validator(mode="after")
    def check_product(self):
        if self.product and not self.product_family:
            raise ValueError("Supply the product family with the product")
        return self

    @property
    def product_key(self):
        return self.product_family, self.product


class ProductRule(ProductContext):
    product_family: Key
    product: Key
    aliases: list[Key] = Field(default_factory=list, max_length=40)


class Observation(ProductContext, reporting.Traffic):
    platform: Key
    account: Key
    campaign: Key | None = None
    ad_id: Key
    start: date
    end: date
    currency: Code
    timezone: Key | None = None
    source: Key
    spend: Money | None = None
    revenue: Money | None = None
    paid_source: Literal["verified_purchases", "billing", "founder"] | None = None
    payments: list[Payment] = Field(default_factory=list)
    window: Key | None = None
    mature_days: int | None = Field(None, ge=0, description="Completed days of paid revenue for this cohort.")
    audience: Key | None = None
    offer: Key | None = None
    acquisition: Literal["prospecting", "retargeting", "branded", "other"] | None = None
    destination: Key | None = None
    variants: list[Message] = Field(default_factory=list)
    complete: bool = Field(False, description="All eligible message variants for this period were verified.")
    asset: Key | None = Field(
        None, description="Only for separately attributed, disjoint asset spend AND revenue."
    )

    @model_validator(mode="after")
    def check(self):
        self.platform = self.platform.casefold()
        if self.end < self.start:
            raise ValueError("Invalid reporting period")
        if self.complete and not self.variants:
            raise ValueError("Complete rotations need verified text")
        if len({(m.asset_id, m.field) for m in self.variants}) != len(self.variants):
            raise ValueError("Duplicate asset field")
        if self.asset and (
            not self.complete or len(self.variants) != 1 or self.variants[0].asset_id != self.asset
        ):
            raise ValueError("Asset reporting requires its single verified message")
        if self.payments:
            total = sum(p.amount for p in self.payments)
            if self.revenue is not None and self.revenue != total:
                raise ValueError("Payments must reconcile to revenue")
            self.revenue = total
        if self.asset and (self.spend is None or self.revenue is None):
            raise ValueError("Separate asset reporting requires both attributed spend and revenue")
        if (self.revenue is None) != (self.paid_source is None):
            raise ValueError(
                "Only verified paid revenue is eligible. Supply both revenue and paid_source or neither."
            )
        return self

    @property
    def identity(self):
        return self.platform, self.account, self.ad_id

    @property
    def key(self):
        return digest([*self.identity, self.asset, self.start, self.end])

    @property
    def scope(self):
        return (
            self.platform,
            self.account,
            self.currency,
            self.timezone,
            self.window,
            self.mature_days,
            self.audience,
            self.offer,
            self.acquisition,
            self.destination,
            *self.product_key,
        )


def serialize(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)


def digest(value):
    return hashlib.sha256(serialize(value).encode()).hexdigest()


def split_key(scope):
    # Preserve validation locks on pre-catalog histories.
    return digest(scope[:-2] if scope[-2:] == (None, None) else scope)


@contextmanager
def database():
    with ad_results._database() as db:
        db.executescript("""
          CREATE TABLE IF NOT EXISTS discovery_history_v1 (
            brand TEXT, id TEXT, revision INTEGER, creative TEXT, payload TEXT,
            PRIMARY KEY (brand,id,revision));
          CREATE TABLE IF NOT EXISTS discovery_cache_v1 (
            brand TEXT, kind TEXT, id TEXT, payload TEXT,
            PRIMARY KEY (brand,kind,id));
        """)
        db.execute("BEGIN IMMEDIATE")
        yield db


def put(db, brand, kind, key, data):
    db.execute(
        "INSERT OR REPLACE INTO discovery_cache_v1 VALUES (?,?,?,?)", (brand, kind, key, serialize(data))
    )


def get(db, brand, kind, key, default=None):
    row = db.execute(
        "SELECT payload FROM discovery_cache_v1 WHERE brand=? AND kind=? AND id=?", (brand, kind, key)
    ).fetchone()
    return json.loads(row[0]) if row else default


def records(db, brand, kind):
    return {
        k: json.loads(v)
        for k, v in db.execute(
            "SELECT id,payload FROM discovery_cache_v1 WHERE brand=? AND kind=? ORDER BY id", (brand, kind)
        )
    }


def current(db, brand):
    return {
        k: (rev, Observation.model_validate_json(payload))
        for k, rev, payload in db.execute(
            """
        SELECT h.id,h.revision,h.payload FROM discovery_history_v1 h
        JOIN (SELECT id,MAX(revision) r FROM discovery_history_v1 WHERE brand=? GROUP BY id) latest
        ON h.id=latest.id AND h.revision=latest.r WHERE h.brand=? ORDER BY h.id""",
            (brand, brand),
        )
    }


def check_unique(rows):
    transactions = set()
    by_ad = defaultdict(list)
    for obs in rows:
        by_ad[obs.identity].append(obs)
        for payment in obs.payments:
            if payment.transaction in transactions:
                raise ValueError(
                    "Duplicate transaction. Reconcile overlapping purchase claims before importing."
                )
            transactions.add(payment.transaction)
    for group in by_ad.values():
        ends = {}
        for row in sorted(group, key=lambda o: o.start):
            if any(
                end >= row.start and (not asset or not row.asset or asset == row.asset)
                for asset, end in ends.items()
            ):
                raise ValueError(
                    "Overlapping reporting periods or ad and asset totals. Use disjoint periods."
                )
            ends[row.asset] = row.end


def coverage(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row.platform, row.account, row.currency].append(row)
    results = []
    for (platform, account, currency), group in sorted(groups.items()):
        spend = sum((o.spend or Decimal(0)) for o in group)

        def percent(test, group=group, spend=spend):
            return (
                round(float(100 * sum(o.spend or 0 for o in group if test(o)) / spend), 2) if spend else None
            )

        results.append(
            {
                "platform": platform,
                "account": account,
                "currency": currency,
                "rows": len(group),
                "start": str(min(o.start for o in group)),
                "end": str(max(o.end for o in group)),
                "known_spend": str(spend),
                "missing_spend": sum(o.spend is None for o in group),
                "complete_text_pct": percent(lambda o: o.complete),
                "paid_revenue_pct": percent(lambda o: o.revenue is not None),
                "usable_pct": percent(lambda o: o.complete and o.revenue is not None),
            }
        )
    return results


def save_discovery_history(
    brand: str,
    observations: Annotated[list[Observation], Field(min_length=1, max_length=1000)],
    replace: bool = False,
    product_catalog: Annotated[list[ProductRule], Field(max_length=500)] | None = None,
) -> dict[str, Any]:
    """Save verified full snapshots from selected advertiser accounts, exports or billing joins.

    One row per account, ad and disjoint inclusive period. Never invent copy, allocation or revenue.
    Use stable IDs, verified paid sales in spend currency (zero only if confirmed), and no personal data.
    When there are no completed sales, save impressions, clicks and verified landing_page_views by ad.
    Use completed_sales=0 only with confirmation from the founder or verified records for the period.
    For changes pass replace=true with the entire corrected row. Missing fields then clear stale data.
    Only mark complete for all eligible variants in that period. Exclude demos and competitors.
    Set product_family and product from confirmed inventory. For multiple products, supply the brand's
    full product_catalog with distinctive aliases for automatic text grouping. Omit to retain it.
    Matches from copy are tentative until confirmed on the snapshot. Use replace for catalog changes.
    """
    brand = designs.brand_key(brand)
    with database() as db:
        if product_catalog is not None:
            catalog = [p.model_dump(mode="json") for p in product_catalog]
            old_catalog = get(db, brand, "settings", "product_catalog")
            if old_catalog is not None and old_catalog != catalog and not replace:
                raise ValueError("Review the full product catalog and use replace=true")
            put(db, brand, "settings", "product_catalog", catalog)
        existing = current(db, brand)
        pending = {}
        for obs in observations:
            if obs.key in pending:
                raise ValueError("Duplicate snapshot in batch")
            pending[obs.key] = obs
        check_unique([o for k, (_, o) in existing.items() if k not in pending] + list(pending.values()))
        saved = 0
        for key, row in pending.items():
            version, old = existing.get(key, (0, None))
            if old == row:
                continue
            if old and not replace:
                raise ValueError(
                    "Snapshot changed. Review and supply the full replacement with replace=true."
                )
            if old and old.product_key != row.product_key and get(db, brand, "split", split_key(old.scope)):
                raise ValueError(
                    "Product changed after validation was locked. Call reserve_new_validation for this "
                    "account before regrouping historical results."
                )
            creative = digest([v.model_dump() for v in row.variants])
            db.execute(
                "INSERT INTO discovery_history_v1 VALUES (?,?,?,?,?)",
                (brand, key, version + 1, creative, row.model_dump_json()),
            )
            saved += 1
        all_rows = [o for _, o in current(db, brand).values()]
        legacy = len(ad_results._ads(db, brand))
    return {
        "brand": brand,
        "saved": saved,
        "unchanged": len(pending) - saved,
        "coverage": coverage(all_rows),
        "missing_revenue": sum(o.revenue is None for o in all_rows),
        "sales_status": reporting.sales_status(all_rows),
        "legacy_snapshots_excluded": legacy,
        "next": "Review text labels, then call discovery_report.",
    }
