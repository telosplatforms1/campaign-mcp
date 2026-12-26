"""Score measured Google terms after relevance review. No network or model calls."""
from math import log10

LIMIT = 10


def _family(keyword):
    # Group comparison paraphrases without stripping intent, product symbols or version numbers.
    words = keyword.casefold().split()
    if any(w in {"compare", "comparing", "comparison", "comparisons"} for w in words):
        return ("comparison", *(w for w in words if w not in {
            "compare", "comparing", "comparison", "comparisons", "side-by-side"}))
    return tuple(words)


def score_all(rows):
    """Use the model's product fit and the provider's original measurements."""
    scored = []
    for row in rows:
        term = row["keyword"]
        volume = row["monthly_searches"] or 0
        difficulty = row.get("difficulty")
        kd = difficulty if type(difficulty) in (int, float) and 0 <= difficulty <= 100 else 50
        ranks = [v for v in row.get("indexed", {}).values() if type(v) is int and v > 0]
        best = min(ranks, default=None)
        own = row.get("own_indexed_position")
        # Evidence of an existing win reduces the gap. Missing own rank is inconclusive.
        gap = 0.25 if best and type(own) is int and 0 < own <= best else 1
        points = dict(
            relevance={"direct": 35, "related": 17.5}[row["relevance"]],
            demand=15 * min(1, log10(1 + volume) / 4),
            ease=20 * (1 - kd / 100),
            intent={"transactional": 15, "commercial": 14, "informational": 6,
                    "navigational": 2}.get(row.get("intent"), 7.5),
            rival_strength=10 * gap / (1 + (best - 1) / 10) if best else 0,
            rival_breadth=min(5, len(ranks)) * gap,
        )
        parts = {k: round(v, 2) for k, v in points.items()}
        metrics = {k: row[k] for k in ("keyword", "monthly_searches", "difficulty", "intent", "source") if k in row}
        scored.append(dict(metrics, score=round(sum(parts.values()), 2), components=parts))
    return sorted(scored, key=lambda r: (-r["score"], -(r["monthly_searches"] or 0), r["keyword"]))


def shortlist(scored):
    chosen = {}
    for row in scored:
        chosen.setdefault(_family(row["keyword"]), row)
        if len(chosen) == LIMIT:
            break
    return list(chosen.values())
