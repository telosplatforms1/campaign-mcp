"""Campaign research tools with local storage by default and an optional Telos backend."""

from datetime import datetime
import os
from typing import Literal

import httpx

from . import local_research, telos
from .research_sources import CampaignResearchError
from .storage import managed_file, sandbox_file


def uses_telos() -> bool:
    if managed_file():
        return False
    backend = os.getenv("CAMPAIGN_MCP_RESEARCH_BACKEND", "local").strip().lower()
    if backend not in {"local", "telos"}:
        raise CampaignResearchError("Choose local or telos as the Distribution Factory research backend.")
    if sandbox_file() is not None and backend == "telos":
        raise CampaignResearchError("Sandbox research requires local file storage.")
    return backend == "telos"


def _request(method: str, path: str, **options) -> dict:
    origin, headers = telos.account(CampaignResearchError, "research",
                                    "automations:read" if method == "GET" else "automations:write")
    try:
        response = httpx.request(
            method, f"{origin}/api/automations/campaign-research/{path}",
            headers=headers,
            timeout=15, follow_redirects=False, **options,
        )
        response.raise_for_status()
        result = response.json()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status in {401, 403}:
            raise CampaignResearchError("Telos rejected the account key or its automation permissions.") from None
        if status == 422:
            raise CampaignResearchError("Telos could not validate the supplied topic or date range.") from None
        raise CampaignResearchError(f"Telos campaign research returned HTTP {status}.") from None
    except (httpx.RequestError, ValueError):
        raise CampaignResearchError("Could not reach Telos campaign research.") from None
    if not isinstance(result, dict):
        raise CampaignResearchError("Telos returned an invalid campaign research response.")
    return result


def validate_topic(topic: str) -> str:
    topic = topic.strip()
    if not 1 <= len(topic) <= 500:
        raise CampaignResearchError("Enter a topic of 1 to 500 characters.")
    return topic


def set_campaign_research_topic(topic: str, source: Literal["providers", "codex", "claude"] | None = None) -> dict:
    """Add a Distribution Factory research topic for daily searches at 11 AM and 4 PM Eastern. Call once per topic. Saving the same topic again keeps its search progress.
    For local web leads, select codex or claude only with consent to use that signed-in plan.
    Omission preserves the current source, defaulting to configured research providers for new topics."""
    topic = validate_topic(topic)
    if source is not None and source not in ("providers", "codex", "claude"):
        raise CampaignResearchError("Unknown research source.")
    if source in ("codex", "claude") and (uses_telos() or managed_file()):
        raise CampaignResearchError("Personal subscriptions are only available in local research.")
    if uses_telos():
        return _request("PUT", "topic", json={"topic": topic})
    return local_research.save_topic(topic, source)


def get_campaign_research_topic() -> dict:
    """List your saved Distribution Factory research topics with each topic's next search, source progress and managed run status."""
    if uses_telos():
        return _request("GET", "topic")
    return local_research.get_topic()


def list_campaign_opportunities(
    since: datetime | None = None, until: datetime | None = None, limit: int = 30, topic: str | None = None,
) -> dict:
    """Read saved opportunities across all Distribution Factory research topics, newest first. Supply a saved topic to filter and timezone-aware bounds for a requested period. When a finding supports or contradicts a hypothesis in the brand's HYPOTHESIS.md, add it there as evidence with save_brand_profile."""
    if not 1 <= limit <= 100:
        raise CampaignResearchError("Choose a limit between 1 and 100.")
    if any(item is not None and item.utcoffset() is None for item in (since, until)):
        raise CampaignResearchError("Supply a timezone offset for each date.")
    if since is not None and until is not None and since >= until:
        raise CampaignResearchError("The start time must be before the end time.")
    if topic is not None:
        topic = validate_topic(topic)
    if not uses_telos():
        return local_research.get_opportunities(since, until, limit, topic)
    params = {"limit": limit}
    if topic is not None:
        params["topic"] = topic
    if since is not None:
        params["since"] = since.isoformat()
    if until is not None:
        params["until"] = until.isoformat()
    return _request("GET", "opportunities", params=params)
