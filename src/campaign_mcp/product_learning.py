"""Keep product identity separate from persuasive traits and from measured lift."""

import re
from collections import defaultdict
from decimal import Decimal

from .hook_text import normal, text_id


class ProductIndex:
    def __init__(self, catalog, rows):
        self.names = defaultdict(set)
        for item in catalog:
            key = item["product_family"], item["product"]
            for alias in [key[1], *item["aliases"]]:
                self.names[normal(alias)].add(key)
        for row in rows:
            if row.product:
                self.names[row.product].add(row.product_key)
        self.active = bool(self.names) or any(o.product_family for o in rows)
        self.lengths = sorted({len(name.split()) for name in self.names})
        self.tokens = {word for name in self.names for word in re.findall(r"[^\W\d_]{2,}", name)}

    def identify(self, row):
        if row.product:
            return *row.product_key, "confirmed"
        matches = set()
        for v in row.variants:
            words = normal(v.text).split()
            for n in self.lengths:
                for i in range(len(words) - n + 1):
                    phrase = " ".join(words[i : i + n]).strip(".,:;!?()[]{}\"'“”")
                    matches.update(self.names.get(phrase, ()))
        families = {family for family, _ in matches}
        if row.product_family:
            families.add(row.product_family)
        if len(families) > 1:
            return None, None, "mixed families"
        if len(matches) == 1:
            return *next(iter(matches)), "copy only"
        if families:
            return next(iter(families)), None, "mixed products" if matches else "family only"
        return None, None, "unclassified"

    def is_product_theme(self, trait):
        return trait.startswith("theme:") and not self.tokens.isdisjoint(
            re.findall(r"[^\W\d_]{2,}", trait[6:])
        )


def summarize(rows):
    # An ad's spend appears once in its product group, never once per message.
    spend = sum((o.spend or Decimal(0)) for o in rows)
    measured = all(o.spend is not None and (o.revenue is not None or not o.spend) for o in rows)
    revenue = sum((o.revenue or Decimal(0)) for o in rows) if measured and spend else None
    return {
        "rows": len(rows),
        "known_spend": str(spend),
        "missing_spend": sum(o.spend is None for o in rows),
        "paid_revenue": str(revenue) if revenue is not None else None,
        "observed_roas": float(revenue / spend) if revenue is not None else None,
    }


def product_groups(rows, index, labels, features, cells):
    """Inventory is descriptive. Only independent, within-product comparisons inform transfers."""
    families = defaultdict(lambda: defaultdict(list))
    for o in rows:
        family, product, basis = index.identify(o)
        families[o.platform, o.account, o.currency, family][product, basis].append(o)
    supported = defaultdict(lambda: defaultdict(set))
    for cell in cells:
        s = cell["scope"]
        key = s["platform"], s["account"], s["currency"], s["product_family"]
        for f in cell["findings"]:
            if s["product"] and f["status"] == "supported":
                supported[key][f["trait"]].add(s["product"])

    results = []
    for key, groups in sorted(families.items(), key=lambda item: tuple(x or "" for x in item[0])):
        platform, account, currency, family = key
        members = []
        hooks = defaultdict(set)
        for (product, basis), group in sorted(
            groups.items(), key=lambda item: (item[0][0] or "", item[0][1])
        ):
            promises = sorted(
                {
                    label.removeprefix("promise:")
                    for o in group
                    for v in o.variants
                    for label in labels[text_id(v)]
                    if label.startswith("promise:")
                }
            )
            shared = sorted(
                {
                    label.removeprefix("promise:")
                    for o in group
                    if o.spend
                    for label in features[o.key]
                    if label.startswith("promise:")
                }
            )
            if product:
                for promise in promises:
                    hooks[promise].add(product)
            members.append(
                {
                    "product": product,
                    "basis": basis,
                    **summarize(group),
                    "hooks_in_copy": promises,
                    "hooks_shared_within_delivered_ads": shared,
                }
            )
        results.append(
            {
                "platform": platform,
                "account": account,
                "currency": currency,
                "product_family": family,
                **summarize([o for group in groups.values() for o in group]),
                "products": members,
                "recurring_copy": {k: sorted(v) for k, v in sorted(hooks.items()) if len(v) > 1},
                "test_ideas": [
                    {"trait": trait, "supported_on": sorted(products), "requires_new_validation": True}
                    for trait, products in sorted(supported[key].items())
                    if len(products) >= 2
                ],
            }
        )
    return results
