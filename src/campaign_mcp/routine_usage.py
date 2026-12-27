"""Local subscription routing and run receipts. No prompts, responses or credentials."""

import json
import logging
import re
import sqlite3
import subprocess
import sys
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field

from .routine_store import jobs, store

Policy = Literal["auto", "economy", "balanced", "default"]
MODELS = {
    "codex": {"economy": "gpt-6-luna", "balanced": "gpt-6.1-terra"},
    "claude": {"economy": "haiku", "balanced": "sonnet"},
}
_active = ContextVar("distribution_run", default=None)
_phase = ContextVar("distribution_phase", default="worker")


@contextmanager
def phase(name):
    token = _phase.set(name)
    try:
        yield
    finally:
        _phase.reset(token)


def policy_model(client, task, policy):
    if policy == "auto":
        policy = (
            "balanced"
            if task
            in {
                "draft_articles",
                "audit_articles",
                "review_article",
                "autopilot",
                "research",
                "competitors",
                "articles",
                "content",
                "monitoring",
            }
            else "economy"
        )
    return MODELS[client].get(policy)


def route(client):
    state = _active.get()
    if not state:
        return None
    return policy_model(client, state["task"], state["policy"])


def _count(value):
    return value if type(value) is int and value >= 0 else None


def record(client, model, response, success):
    state = _active.get()
    if state is None:
        return
    usage, actual = {}, None
    if client == "codex":
        for line in response.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("type") == "turn.completed":
                usage = event.get("usage")
                actual = event.get("model")
    elif isinstance(response, dict):
        usage = response.get("usage")
        models = response.get("modelUsage")
        if isinstance(models, dict) and len(models) == 1:
            actual = next(iter(models))
    if not isinstance(usage, dict):
        usage = {}
    inp, out = _count(usage.get("input_tokens")), _count(usage.get("output_tokens"))
    if client == "codex":
        cached = _count(usage.get("cached_input_tokens"))
        fresh = inp - cached if inp is not None and cached is not None and inp >= cached else None
        writes = None
    else:
        cached = _count(usage.get("cache_read_input_tokens", 0)) if usage else None
        writes = _count(usage.get("cache_creation_input_tokens", 0)) if usage else None
        fresh = inp + writes if inp is not None and writes is not None else None
    if not isinstance(actual, str) or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,100}", actual):
        actual = None
    state["calls"].append(
        dict(
            client=client,
            requested=model or "default",
            reported=actual,
            phase=_phase.get(),
            success=success,
            uncached_input=fresh,
            cached_input=cached,
            cache_write_subset=writes,
            output=out,
            at=jobs._now().isoformat(),
        )
    )


@contextmanager
def run(site, task, policy="auto", run_id=None):
    if _active.get() is not None:
        yield _active.get()
        return
    state = dict(run_id=run_id or uuid4().hex, task=task, policy=policy, calls=[])
    token = _active.set(state)
    try:
        yield state
    finally:
        _active.reset(token)
        if state["calls"]:
            try:
                with store(site) as (db, canonical, _, _):
                    now = jobs._now().timestamp()
                    db.execute(
                        "INSERT INTO agent_runs VALUES(?,?,?,?,?)",
                        (canonical, state["run_id"], task, now, json.dumps(state["calls"])),
                    )
                    db.execute("DELETE FROM agent_runs WHERE site=? AND stamp<?", (canonical, now - 90 * 86400))
            except (sqlite3.Error, ValueError, OSError):
                logging.getLogger(__name__).warning("Could not save local model usage receipt")


def automation_usage(
    website: str,
    days: Annotated[int, Field(ge=1, le=90)] = 7,
    task: str = "",
    run_id: str = "",
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
) -> dict:
    """Daily UTC tokens by task, client and model plus individual invocation receipts. Missing usage is unknown."""
    if not 1 <= days <= 90 or not 1 <= limit <= 100:
        raise ValueError("Invalid period or result limit.")
    start = jobs._now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)
    totals = defaultdict(lambda: dict(calls=0, missing=0, uncached_input=0, cached_input=0, output=0))
    recent = []
    with store(website) as (db, site, _, _):
        for ident, name, stamp, raw in db.execute(
            """SELECT id,task,stamp,calls FROM agent_runs WHERE site=? AND stamp>=?
            AND (?='' OR task=?) AND (?='' OR id=?) ORDER BY stamp DESC""",
            (site, start.timestamp(), task, task, run_id, run_id),
        ):
            calls = json.loads(raw)
            if len(recent) < limit:
                recent.append(dict(run_id=ident, task=name, ended=jobs._iso(stamp), calls=calls))
            for c in calls:
                if c["at"] < start.isoformat():
                    continue
                group = totals[c["at"][:10], name, c["client"], c["reported"] or c["requested"]]
                group["calls"] += 1
                fields = ("uncached_input", "cached_input", "output")
                if any(c[key] is None for key in fields):
                    group["missing"] += 1
                for key in fields:
                    if c[key] is not None:
                        group[key] += c[key]
    return dict(
        site=site,
        daily=[dict(day=d, task=t, client=c, model=m, **v) for (d, t, c, m), v in sorted(totals.items())],
        runs=recent,
        note="Known tokens only. Missing counters are unknown. Model falls back to requested route. No billing estimate.",
    )


def notify(task, status):
    """Only fixed task names and a coarse result may reach the lock screen."""
    message = (
        "Distribution Factory: "
        + task.replace("_", " ")
        + (
            " needs attention"
            if status in {"failed", "partial", "held", "uncertain", "drafted", "blocked", "error"}
            else " finished"
        )
    )
    try:
        if sys.platform == "darwin":
            cmd = [
                "osascript",
                "-e",
                "on run argv",
                "-e",
                "display notification (item 1 of argv)",
                "-e",
                "end run",
                message,
            ]
        elif sys.platform.startswith("linux"):
            cmd = ["notify-send", "Distribution Factory", message]
        else:
            return False
        return subprocess.run(cmd, capture_output=True, timeout=5, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
