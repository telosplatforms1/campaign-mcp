"""Synthetic saved topics and search runs for the Telos campaign demo."""

from datetime import datetime
from zoneinfo import ZoneInfo

from .local_research import EASTERN


def sample_research() -> dict:
    return {
        "source": "synthetic",
        "timezone": EASTERN,
        "saved_topics": [
            _topic(
                "Inference API pricing and switching costs",
                "2026-11-22 09:20",
                [
                    ("2026-12-05 16:00", 2, "Teams asked how to estimate costs before switching providers."),
                    ("2026-12-01 11:00", 1, "Developers compared per-token pricing and minimum spend."),
                    ("2026-11-22 11:00", 2, "Migration discussions focused on endpoint and SDK compatibility."),
                ],
            ),
            _topic(
                "Inference latency and throughput benchmarks",
                "2026-11-22 14:35",
                [
                    ("2026-12-04 16:00", 2, "Teams compared time to first token under concurrent load."),
                    ("2026-11-29 11:00", 1, "Developers asked for p95 latency by region."),
                    ("2026-11-23 11:00", 0, "No new benchmark comparisons surfaced."),
                ],
            ),
            _topic(
                "Open-weight model launches and hosted availability",
                "2026-11-23 08:50",
                [
                    ("2026-12-05 11:00", 1, "Developers asked which providers served newly released weights."),
                    ("2026-11-30 16:00", 2, "Launch discussions compared context windows and license terms."),
                    ("2026-11-24 11:00", 1, "Teams looked for hosted quantized versions of open models."),
                ],
            ),
            _topic(
                "Inference reliability, rate limits, and failover",
                "2026-11-23 12:15",
                [
                    ("2026-12-03 11:00", 2, "Developers compared retry behavior and secondary provider routing."),
                    ("2026-11-28 16:00", 1, "Teams asked how providers handle sudden traffic spikes."),
                    ("2026-11-23 16:00", 1, "Operators looked for clearer rate-limit headers."),
                ],
            ),
            _topic(
                "Batch inference for high-volume workloads",
                "2026-11-24 10:05",
                [
                    ("2026-12-04 11:00", 1, "Teams compared turnaround times for overnight jobs."),
                    ("2026-12-01 16:00", 2, "Developers evaluated batch pricing and partial retry support."),
                    ("2026-11-25 11:00", 0, "No new production batch workflows surfaced."),
                ],
            ),
            _topic(
                "API key setup and first inference call",
                "2026-11-25 09:40",
                [
                    ("2026-12-05 11:00", 2, "Developers asked for examples covering key creation through first response."),
                    ("2026-12-02 16:00", 1, "Teams discussed troubleshooting authentication in local development."),
                    ("2026-11-26 11:00", 2, "Developers compared Python and TypeScript quickstarts."),
                ],
            ),
            _topic(
                "Canadian data residency for hosted inference",
                "2026-11-26 13:10",
                [
                    ("2026-12-04 16:00", 1, "Canadian teams asked where inference logs and prompts are stored."),
                    ("2026-12-01 11:00", 2, "Buyers compared regional endpoints and retention policies."),
                    ("2026-11-27 16:00", 0, "No new Canadian hosting announcements surfaced."),
                ],
            ),
            _topic(
                "Self-hosted GPUs versus managed inference",
                "2026-11-28 10:25",
                [
                    ("2026-12-05 16:00", 2, "Infrastructure teams compared GPU utilization and operating costs."),
                    ("2026-12-02 11:00", 1, "Teams asked when unpredictable traffic favors a managed API."),
                    ("2026-11-28 16:00", 1, "Developers compared the work needed to deploy and maintain model serving."),
                ],
            ),
        ],
    }


def _topic(topic: str, saved_at: str, searches: list[tuple[str, int, str]]) -> dict:
    return {
        "topic": topic,
        "saved_at": _timestamp(saved_at),
        "search_history": [
            {
                "searched_at": _timestamp(searched_at),
                "sources_checked": ["x", "reddit", "news"],
                "opportunities_found": count,
                "summary": summary,
            }
            for searched_at, count, summary in searches
        ],
    }


def _timestamp(local_time: str) -> str:
    return datetime.fromisoformat(local_time).replace(tzinfo=ZoneInfo(EASTERN)).isoformat()
