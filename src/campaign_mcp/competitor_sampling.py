"""Bounded discovery and semantic review of verified competitor creatives."""

from typing import Annotated, Literal

from pydantic import Field

from . import boards, competitor_signals, creative_history
from .drafts import DraftError

BATCH = 4
MAX_NEW = 24
MAX_CANDIDATES = 120
PROVIDERS = Literal["meta", "google", "bing", "linkedin", "reddit", "tiktok", "apple", "x", "openai"]

INSTRUCTIONS = (
    "Use review_competitor_sample for each provider, including browser cards, API samples and exports. "
    "Read the saved board first. Skip exact duplicates, previously saved IDs, unrelated advertisers, jobs, "
    "events and follow ads. Keep different executions of the same idea. In library order, verify four new "
    "ads at a time and assign each a specific creative_family. Match saved labels or hooks for the same "
    "buyer promise, even when wording or artwork differs. Call with the cumulative verified candidates for "
    "this provider and board before saving. While continue_review is true, review next_batch_size more "
    "from the available results or the next permitted public page. Never retry access blocks. "
    "Set more_available=false at the end of the accessible sample. Record a coverage_gap for partial or "
    "blocked access. Save only selected_indexes from this discovery, with their assessments, plus updates "
    "to prior ads. Include counts and stop_reason per source in COMPETITION.md. A sample never proves absence."
)


def plan():
    return {"tool": "review_competitor_sample", "batch_size": BATCH, "quiet_batches": 2,
            "max_new_per_provider": MAX_NEW, "instructions": INSTRUCTIONS}


def review_competitor_sample(
    provider: PROVIDERS,
    candidates: Annotated[list[boards.BoardItem], Field(max_length=MAX_CANDIDATES)],
    board_id: str | None = None,
    more_available: bool = True,
    coverage_gap: str = "",
    max_new: Annotated[int, Field(ge=1, le=MAX_NEW)] = MAX_NEW,
) -> dict:
    """Select verified new ads for one competitor and provider. Read only, no network calls.

    Pass the existing competitor board_id when available. Send the cumulative candidates in library
    order, before saving. Use the same placement, text, media, market, library ID or individual URL
    and creative_family as on the board. Only include ads whose advertiser and concept you verified.
    Use one label across different executions of a concept. Give distinct concepts different labels.
    Stop after two full batches without a new concept, at max_new, or at a source limit or gap.
    selected_indexes are zero-based. Preserve all historical ads and refresh due IDs independently.
    """
    board = boards.get_creative_board(board_id)["board"] if board_id else {
        "brand": "", "competitor_of": "new", "items": []
    }
    if not board.get("competitor_of"):
        raise DraftError("Use a competitor board for sampling.")
    families, versions, ids = set(), set(), set()

    def describe(item):
        identity, source, key = competitor_signals.identify(board, item)
        market = item.get("market", "")
        concept = creative_history._normalize(item.get("creative_family") or item["hook"])
        signature = creative_history._version(board, item)
        return source, identity if key else None, (market, concept), (market, signature) if signature else None

    for item in board["items"]:
        source, identity, family, version = describe(item)
        if source == provider:
            if identity:
                ids.add(identity)
            if version:
                versions.add(version)
            families.add(family)
    prior = ids.copy()
    new_families = []
    selected, batches = [], []
    known = duplicates = quiet = novelty = inspected = 0
    reason = ""
    for index, candidate in enumerate(candidates):
        inspected += 1
        source, identity, family, version = describe(candidate.model_dump())
        if source != provider or not identity or not family[1] or not version:
            raise DraftError("Use this provider's verified ad ID, concept and actual copy or media.")
        if identity in prior:
            known += 1
            continue
        if identity in ids or version in versions:
            duplicates += 1
            continue
        ids.add(identity)
        versions.add(version)
        selected.append(index)
        if family not in families:
            novelty += 1
            new_families.append(index)
        families.add(family)
        if len(selected) % BATCH == 0:
            batches.append(novelty)
            quiet = 0 if novelty else quiet + 1
            novelty = 0
        if quiet >= 2 or len(selected) >= max_new:
            reason = "concept_saturation" if quiet >= 2 else "cap_reached"
            break
    if not reason:
        if coverage_gap:
            reason = "coverage_gap"
        elif not more_available:
            reason = "sample_exhausted"
        elif inspected >= MAX_CANDIDATES:
            reason = "scan_limit"
        else:
            reason = "continue"
    remaining = min(BATCH - len(selected) % BATCH, max_new - len(selected))
    return {
        "provider": provider, "selected_indexes": selected, "reviewed": inspected,
        "previously_saved": known, "duplicates": duplicates, "selected": len(selected),
        "new_concepts": len(new_families), "new_concept_indexes": new_families, "new_concepts_per_batch": batches,
        "partial_batch_size": len(selected) % BATCH, "partial_batch_new_concepts": novelty,
        "max_new": max_new, "stop_reason": reason, "coverage_gap": coverage_gap,
        "continue_review": reason == "continue", "next_batch_size": min(remaining, MAX_CANDIDATES - inspected) if reason == "continue" else 0,
    }
