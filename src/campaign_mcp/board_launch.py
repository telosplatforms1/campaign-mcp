"""Read-only discovery and revision-bound, separately confirmed launch steps."""

import re
import secrets
from datetime import date

from starlette.concurrency import run_in_threadpool

from . import board_instagram as ig
from . import (
    board_performance,
    delivery_launch,
    drafts,
    linkedin_ads,
    telos_sign_in,
)
from .drafts import DraftError


async def launch_modes(grant, provider):
    if not grant or provider == "x":
        return True, provider in ("linkedin", "google", "openai")
    from .ads_mcp import AdsMCP

    async with telos_sign_in.mcp_session(
        telos_sign_in.mcp_url(), grant.access_token
    ) as session:
        names = {tool.name for tool in await AdsMCP._tools(session)}
        available = "launch_approved_delivery" in names and (
            provider != "meta" or "prepare_feed_launch" in names
        )
        single = (
            provider in ("linkedin", "google", "openai")
            and {"prepare_paid_campaign", "launch_paid_campaign"} <= names
        )
        return available, single


async def available(grant, provider):
    return (await launch_modes(grant, provider))[0]


def can_upgrade(provider, state):
    return (
        provider in ("linkedin", "google", "openai")
        and state.get("pending")
        and not state["inputs"].get("paid_launch")
        and not any(
            state.get(key)
            for key in ("sending", "finished", "campaign_id", "activation")
        )
    )


async def options(grant, provider, cmd, state):
    """Use the same account inventory as performance, never ask a model for IDs."""
    from . import ads_mcp, provider_ad_reporting

    if state:
        if state.get("sending"):
            raise DraftError(
                "Submission is unconfirmed. Check Ad performance before trying again."
            )
        inputs = state["inputs"].copy()
        if can_upgrade(provider, state) and (await launch_modes(grant, provider))[1]:
            inputs.update(paid_launch=True, review_launch=True)
        status = state.get("status")
        serving = state.get("serving")
        if provider == "linkedin" and state.get("active") and state.get("ad"):
            # Never show a stale live badge when the provider cannot confirm delivery.
            try:
                query = dict(
                    account_id=inputs["account"],
                    level="ad",
                    campaign_id=state["campaign_id"].split(":")[-1],
                )
                inventory = (
                    ig._unpack(
                        await ig._call(grant, "linkedin_ads_list_inventory", query)
                    )
                    if grant
                    else await run_in_threadpool(linkedin_ads.list_inventory, **query)
                )
                (creative,) = [
                    ad
                    for ad in inventory["data"]
                    if ad.get("id") == state["ad"]
                    and ad.get("campaign") == state["campaign_id"]
                ]
                serving = creative.get("isServing")
                status = (creative.get("review") or {}).get("status") or "Enabled"
                if creative.get("intendedStatus") == "PAUSED":
                    status = "PAUSED"
            except Exception:
                serving, status = None, "UNKNOWN"
        return {
            "inputs": inputs,
            "pending_paid": bool(
                grant and state["inputs"].get("paid_launch") and state.get("pending")
                and state.get("review") and not state.get("finished")
            ),
            "done": bool(state.get("finished")),
            "campaign": state.get("campaign_id"),
            "active": state.get("active", False),
            "status": status,
            "serving": serving,
            "staged": bool(state.get("activation") or state.get("needs_launch")),
        }

    async def read(name, local, **kwargs):
        if grant:
            return ig._unpack(await ig._call(grant, name, kwargs))
        return await run_in_threadpool(local, **kwargs)

    async def call(name, arguments):
        if provider == "meta":
            arguments = dict(
                arguments,
                client_conversation_id=secrets.token_hex(10),
                advertiser_job="report_measure_or_look_up",
                scheduled_task_run=False,
                advertiser_request="List available ad accounts for this placement.",
            )
        result = await read(
            provider + "_ads_call_tool",
            ads_mcp.PLATFORMS[provider].call_tool,
            name=name,
            arguments=arguments,
        )
        return provider_ad_reporting.payload(result)

    if cmd.account and provider == "linkedin":
        result = await read(
            "linkedin_ads_list_inventory",
            linkedin_ads.list_inventory,
            account_id=cmd.account,
            level="campaign_group",
        )
        return {
            "groups": [
                {"id": str(g["id"]), "name": g.get("name") or str(g["id"])}
                for g in result["data"]
                if g.get("status") == "ACTIVE"
            ]
        }
    accounts = []
    async for ident, name, raw in board_performance._inventory(
        provider, read, call, date.today().isoformat()
    ):
        if (
            isinstance(raw, dict)
            and provider == "linkedin"
            and raw.get("status") != "ACTIVE"
        ):
            continue
        currency = (
            (raw.get("currency") or raw.get("currency_code"))
            if isinstance(raw, dict)
            else None
        )
        accounts.append(
            {"id": str(ident), "name": name or str(ident), "currency": currency}
        )
    enabled, single = await launch_modes(grant, provider)
    return {"accounts": accounts, "launch_available": enabled, "paid_launch": single}


async def confirm(board_id, cmd, row, provider, key, previous, state, grant, call):
    from . import board_delivery as flow

    ref = state["activation"]
    preview = await call("ad_preview_status", {"draft_id": ref["draft_id"]})
    action = drafts.variant_at(preview, ref["revision"], provider)
    args = action.get("arguments", {})
    source = state["source"]
    if (
        action.get("tool") != delivery_launch.ACTION
        or args.get("account") != cmd.account
        or args.get("campaign") != state["campaign_id"]
        or args.get("source") != source["draft_id"]
        or args.get("revision") != source["revision"]
        or args.get("ad") != state["ad"]
    ):
        raise DraftError("Launch details changed. Review the original placement.")
    original = await call("ad_preview_status", {"draft_id": source["draft_id"]})
    if original["revision"] != source["revision"]:
        raise DraftError("The source ad changed. Review the latest version.")
    if provider == "meta":
        if (
            args["group"] != state["adset_id"]
            or args["creative"] != state["creative_id"]
            or args["budget"] != state["budget"]
            or args["audience"] != state["audience"]
            or args["dates"] != state["dates"]
            or args["destination"] != row["url"]
        ):
            raise DraftError("Meta launch settings differ from this placement.")
    else:
        flow.exact_variant(provider, flow.typed_request(provider, row, cmd), original)
    card = await run_in_threadpool(
        flow.verify_plan, board_id, cmd, row, provider, source
    )
    if cmd.action == "prepare":
        state["token"] = secrets.token_hex(24)
        flow.store(key, previous, state)
        review = None
        if grant:
            if not re.fullmatch("[a-f0-9]{32}", ref["draft_id"]):
                raise DraftError("Invalid launch review.")
            review = (
                "https://app.telosplatforms.com/distribution-factory/connect?ad_draft="
                + ref["draft_id"]
            )
        return {
            "step": delivery_launch.ACTION,
            "preview": action,
            "inputs": state["inputs"],
            "tracking": card["tracking_check"].get("status"),
            "review": review,
            "token": state["token"],
        }
    if cmd.action != "launch" or (
        grant and provider not in preview["approved_platforms"]
    ):
        raise DraftError("Approve the exact paid launch in Distribution Factory first.")
    if flow.snapshot(board_id, cmd) != row or grant != telos_sign_in.grant():
        raise DraftError("Campaign or connection changed.")
    state["sending"] = True
    previous = flow.store(key, previous, state)
    result = ig._unpack(
        await call("launch_approved_delivery", dict(provider=provider, **ref))
    )
    if (
        result.get("active") is not True
        or result.get("campaign") != state["campaign_id"]
    ):
        raise DraftError("Launch not confirmed. Check Ad performance before retrying.")
    state.update(
        active=True, finished=True, status=result.get("review_status") or "Enabled"
    )
    state.pop("sending")
    state.pop("token")
    flow.store(key, previous, state)
    return {
        "done": True,
        "active": True,
        "campaign": state["campaign_id"],
        "status": state["status"],
    }
