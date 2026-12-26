"""Choose a trigger for the local Autopilot loop. Never infer permissions from a client name."""
from typing import Literal

import anyio
from mcp.server.fastmcp import Context

from . import autopilot as ap

TIMEOUT = 45 * 60
Trigger = Literal["heartbeat", "scheduled"]


def describe(db, state):
    preference = state.get("execution", "local" if state["settings"] else "auto")
    mode = preference if preference != "auto" else "local"
    info = {"preference": preference, "mode": mode if state["enabled"] else "off"}
    if state["enabled"] and preference == "auto":
        row = db.execute("SELECT * FROM autopilot_host WHERE site=?", (state["site"],)).fetchone()
        if row:
            info.update(host=row["host"], last_seen=ap.jobs._iso(row["seen"]))
            if row["seen"] + TIMEOUT > ap._clock():
                info["mode"] = row["trigger"]
    return info


def check_in(website, host, heartbeat, scheduled, trigger):
    if not website:
        if trigger:
            raise ValueError("A recurring callback must specify one website.")
        with ap._store() as db:
            sites = [row[0] for row in db.execute(
                """SELECT site FROM autopilot WHERE json_extract(payload,'$.enabled')=1
                   AND json_extract(payload,'$.execution')='auto' ORDER BY site"""
            )]
        return {"host": host, "sites": {site: check_in(site, host, heartbeat, scheduled, None) for site in sites}}
    site = ap._site(website)
    with ap._store() as db:
        state = ap._load(db, site)
        info = describe(db, state)
        if not state["enabled"] or info["preference"] != "auto":
            return dict(info, action="stop", next="Remove only this site's Distribution Factory callback.")
        if trigger:
            # Heartbeats take priority over timers. A stale timer cannot steal their work.
            if info["mode"] in ("heartbeat", "scheduled") and (
                info["host"] != host or info["mode"] != trigger
            ) and not (trigger == "heartbeat" and info["mode"] == "scheduled"):
                return dict(info, action="standby")
            db.execute("INSERT OR REPLACE INTO autopilot_host VALUES(?,?,?,?)",
                       (site, host, trigger, ap._clock()))
        elif info["mode"] in ("heartbeat", "scheduled") and not (
            heartbeat and info["mode"] == "scheduled"
        ):
            return dict(info, action="connected")
        else:
            preferred = "heartbeat" if heartbeat else "scheduled" if scheduled else "local"
            if preferred == "local":
                return dict(info, action="local", worker=ap.monitoring.worker_status())
            return dict(info, action="register", preferred=preferred, interval_minutes=15,
                        key="distribution-factory/" + site,
                        callback={"tool": "marketing_check_in", "website": site, "trigger": preferred},
                        next="Upsert one callback with this key using the host's native facility. "
                             "Run it immediately and every 15 minutes. If unavailable leave local polling on.")
    result = ap.run_site(site, trigger, host)
    with ap._store() as db:
        state = ap._load(db, site)
        info = describe(db, state)
        due = state["due"]
        reply = dict(info, action=result, next_run_at=ap.jobs._iso(due) if due is not None else None)
        if (result in ("reviewed", "idle") and state["enabled"] and state.get("draft_requested")
                and not state["lease"] and info.get("host") == host and info["mode"] == trigger
                and not ap._blocked(state) and state.get("draft_offered", 0) + 1800 <= ap._clock()):
            state["draft_offered"] = ap._clock()
            ap._save(db, state)
            reply.update(action="draft", website=site, version=state["version"],
                         next="Use autopilot_brief and save_autopilot_draft for one private experiment. "
                              "Respect the current version and budget. Never publish or launch.")
        return reply


async def marketing_check_in(ctx: Context, website: str = "", heartbeat: bool = False,
                             scheduled: bool = False, trigger: Trigger | None = None) -> dict:
    """Discover execution for one site or all sites opted into Automatic. Report only available native heartbeat or recurring task tools.
    Omit trigger during discovery. Only real recurring callbacks supply trigger. Follow the returned action.
    Does not enable Autopilot or authorize new spend.
    """
    try:
        params = ctx.session.client_params
    except (LookupError, ValueError):
        params = None
    host = params.clientInfo.name[:100] if params else "local"
    capabilities = (params.capabilities.experimental or {}).get("distributionFactory") if params else None
    if isinstance(capabilities, dict):
        heartbeat |= capabilities.get("heartbeat") is True
        scheduled |= capabilities.get("scheduled") is True
    return await anyio.to_thread.run_sync(check_in, website, host, heartbeat, scheduled, trigger)
