"""Private per-account Campaign files and the hosted research scheduler."""

import logging
from pathlib import Path
from uuid import UUID

import anyio

from . import local_research, research
from .research_sources import CampaignResearchError
from .storage import managed_file, use_campaign_file

META = "campaignManaged"
logger = logging.getLogger("uvicorn.error").getChild("campaign")


def owner_file(root: Path, owner: UUID) -> Path:
    return root / f"{owner.hex}.sqlite3"


def setup_campaign() -> dict:
    """Open private Distribution Factory storage. Safe to repeat and keeps saved research topics and findings."""
    state = local_research.get_topic()
    return {
        "status": "ready",
        "storage": state["storage"],
        "topic": state["topic"],
        "topics": state["topics"],
        "timezone": state["timezone"],
        "local_times": state["local_times"],
        "next_run_at": state["next_run_at"],
    }


def run_campaign_research_now(topic: str | None = None) -> dict:
    """Search all saved Distribution Factory research topics now, or supply one saved topic. Managed searches run in the background. Use get_campaign_research_topic for status and list_campaign_opportunities for findings."""
    if topic is not None:
        topic = research.validate_topic(topic)
    if managed_file():
        return local_research.request_research_now(topic)
    if research.uses_telos():
        raise CampaignResearchError("Run on-demand Telos research through the hosted Distribution Factory.")
    result = local_research.run_search(topic=topic)
    if result is None:
        return {"status": "running"}
    return {"status": "completed" if result["successful_sources"] else "failed", **result}


def run_due(path: Path):
    with use_campaign_file(path):
        from . import haro_slack
        try:
            result = local_research.run_search(due_only=True)
        finally:
            haro_slack.run_pending()
    if result is not None:
        logger.info(
            "campaign_research_run saved=%d successful=%d failed=%d",
            result["saved"], len(result["successful_sources"]), len(result["source_errors"]),
        )
    return result


async def scheduler(root: Path):
    limiter = anyio.CapacityLimiter(8)

    async def run_file(path: Path):
        try:
            await anyio.to_thread.run_sync(run_due, path, limiter=limiter)
        except Exception:
            logger.warning("campaign_research_run_failed")

    while True:
        async with anyio.create_task_group() as tasks:
            for path in root.glob("*.sqlite3"):
                if not path.is_symlink() and path.is_file():
                    tasks.start_soon(run_file, path)
        await anyio.sleep(15)
