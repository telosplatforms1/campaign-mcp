"""Read completed-day reports for connected ad accounts."""

from datetime import date, timedelta
from typing import get_args

import anyio

from .storage import managed_file
from .sweep_checks import result
from . import ad_results, history_sources, oauth, telos_sign_in

AUTH = {
    "reconnect",
    "not_connected",
    "signed_out",
    "expired",
    "invalid_grant",
    "unauthorized",
}
TRANSIENT = {
    "unavailable",
    "timeout",
    "rate_limited",
    "temporary_error",
    "refresh_failed",
}


def recovery(status):
    if status in AUTH:
        return "reconnect"
    if status == "expiring":
        return "renew"
    if status in TRANSIENT:
        return "retry"
    if status in ("connected", "managed_outside", "ok"):
        return "continue"
    return "check_access"


async def telos_actions(platforms, connected_only=False):
    """Only return safe labels for persisted digests. Consent URLs belong in live chat."""
    actions = (
        {"telos": "retry"} if platforms is None else {p: "retry" for p in platforms}
    )
    for attempt in range(2):
        if attempt:
            await anyio.sleep(1)
        grant = telos_sign_in.grant()
        if not grant:
            return {"telos": "reconnect"}
        try:
            with anyio.fail_after(15):
                response = await telos_sign_in.call_tool(
                    grant,
                    "ad_connections",
                    {"platforms": platforms} if platforms is not None else {},
                )
            rows = history_sources.payload(response).get("connections")
            if response.isError or not isinstance(rows, list):
                continue
            states = {
                r.get("platform"): r.get("status") for r in rows if isinstance(r, dict)
            }
            actions = {
                p: recovery(states.get(p, "unavailable"))
                for p in (states if platforms is None else platforms)
                if not connected_only or states.get(p) in ("connected", "expiring")
            }
            if "retry" not in actions.values():
                break
        except (telos_sign_in.TelosError, TimeoutError):
            if not telos_sign_in.grant():
                return {"telos": "reconnect"}
    return actions


async def telos_summary(platforms):
    """Read the last completed day through the same Telos grant as account status."""
    for attempt in range(2):
        if attempt:
            await anyio.sleep(1)
        grant = telos_sign_in.grant()
        if not grant:
            return None
        try:
            with anyio.fail_after(15):
                response = await telos_sign_in.call_tool(
                    grant, "ads_summary", {"days": 1, "platforms": platforms}
                )
            data = history_sources.payload(response)
            if (
                not response.isError
                and isinstance(data.get("by_currency"), dict)
                and isinstance(data.get("platforms"), dict)
                and data.get("end_date")
            ):
                return data
        except (telos_sign_in.TelosError, TimeoutError):
            continue
    return None


async def provider_summary(platform, connector, day):
    from . import ads_mcp, provider_ad_reporting as reporting

    async def call(name, arguments):
        if connector == "open_source":
            try:
                response = await anyio.to_thread.run_sync(
                    ads_mcp.PLATFORMS[platform].call_tool, name, arguments
                )
            except (ads_mcp.AdsMCPError, oauth.GrantUnavailable):
                raise reporting.Unavailable() from None
        else:
            grant = telos_sign_in.grant()
            if not grant:
                raise reporting.Unavailable()
            try:
                result = await telos_sign_in.call_tool(
                    grant,
                    platform + "_ads_call_tool",
                    {"name": name, "arguments": arguments},
                )
            except telos_sign_in.TelosError:
                raise reporting.Unavailable() from None
            if result.isError:
                raise reporting.Unavailable()
            response = history_sources.payload(result)
        return reporting.payload(response)

    return await reporting.read(platform, call, day)


def access_message(actions):
    labels = {
        "google": "Google Ads",
        "linkedin": "LinkedIn",
        "reddit": "Reddit",
        "openai": "ChatGPT Ads",
        "telos": "Telos",
        "meta": "Meta Ads",
        "x": "X Ads",
        "tiktok": "TikTok Ads",
        "microsoft": "Microsoft Advertising",
    }
    messages = []
    for key, verb in (
        ("reconnect", "Reconnect"),
        ("renew", "Renew access to"),
        ("check_access", "Check permissions for"),
        ("retry", "Retry later for"),
    ):
        names = [labels.get(p, p) for p, action in actions.items() if action == key]
        if names:
            messages.append(verb + " " + ", ".join(names) + ".")
    return " ".join(messages)


def advertising(checks):
    from . import provider_ad_reporting, summary

    supported = get_args(summary.ReportingProvider)
    platforms = checks.config["platforms"]
    connected_only = bool(checks.config.get("connected_reports") and not platforms)
    actions = {}
    if (platforms or connected_only) and not managed_file():
        from . import connections, distribution

        data = None
        if telos_sign_in.grant() or distribution.setup_approach(checks.site) == "telos":
            connector = "telos"
            if connected_only:
                actions = anyio.run(telos_actions, None, True)
                platforms = [p for p in actions if p != "telos"]
            else:
                actions = anyio.run(telos_actions, platforms)
            readable = [
                p
                for p in platforms
                if actions.get(p) in ("continue", "renew") and p in supported
            ]
            if readable:
                data = anyio.run(telos_summary, readable)
                if data is None:
                    for platform in readable:
                        if actions[platform] == "continue":
                            actions[platform] = "retry"
        else:
            connector = "open_source"
            local_platforms = [p for p in platforms if p in connections.ADS]
            saved = connections.ad_connections(
                None if connected_only else local_platforms
            )["connections"]
            if connected_only:
                saved = [c for c in saved if c["status"] in ("connected", "expiring")]
                platforms = [c["platform"] for c in saved]
            readable = [p for p in platforms if p in supported]
            if readable:
                data = summary.ads_summary(days=1, platforms=readable)
                if any(
                    recovery(issue["status"]) == "retry"
                    for report in data["platforms"].values()
                    for issue in report.get("issues", [])
                ):
                    data = summary.ads_summary(days=1, platforms=readable)
            for row in saved:
                platform = row["platform"]
                report = data["platforms"].get(platform, {}) if data else {}
                issues = report.get("issues", [])
                action = recovery(row["status"])
                if issues:
                    states = {recovery(issue["status"]) for issue in issues}
                    if "reconnect" in states:
                        action = "reconnect"
                    elif action == "continue":
                        action = "retry" if states == {"retry"} else "check_access"
                elif report and action != "renew":
                    action = "continue"
                actions[platform] = action
        day = data["end_date"] if data else str(date.today() - timedelta(days=1))
        extra = {}
        for platform in platforms:
            if platform in provider_ad_reporting.PLATFORMS and actions.get(
                platform
            ) in ("continue", "renew"):
                extra[platform] = anyio.run(provider_summary, platform, connector, day)
            elif platform not in (*supported, *provider_ad_reporting.PLATFORMS):
                extra[platform] = {"status": "reporting_not_available"}
        if extra:
            data = provider_ad_reporting.merge(
                data or dict(start_date=day, end_date=day, partial=False, platforms={}),
                extra,
            )
        if data is not None:
            totals = data["by_currency"]
            amounts = ", ".join(
                f"{c} {v['spend']}" for c, v in totals.items() if v["spend"] is not None
            )
            coverage = {
                p: data["platforms"].get(p, {}).get("status", "unavailable")
                for p in platforms
            }
            partial = data["partial"] or any(coverage.get(p) != "ok" for p in platforms)
            gaps = [p for p in platforms if coverage[p] != "ok"]
            label = "Connected accounts" if connected_only else "Selected accounts"
            return result(
                f"{label} · {data['end_date']} · {amounts or 'No spend data available'}. "
                + ("Incomplete coverage: " + ", ".join(gaps) + ". " if gaps else "")
                + "Verify conversion tracking separately.",
                "checked" if amounts and not partial else "partial",
                action=access_message(actions),
                connector=connector,
                urgent="reconnect" in actions.values(),
                totals=totals,
                coverage=coverage,
                start_date=data.get("start_date"),
                end_date=data["end_date"],
            )
    data = ad_results.compare_ad_results(checks.profile["brand"])
    return result(
        f"{data['ads']} saved ads for this site. Sales status {data['sales_status']}. "
        "No live account read.",
        "saved" if data["ads"] else "unavailable",
        action=access_message(actions) if actions else "",
        connector="telos" if actions else None,
        urgent="reconnect" in actions.values(),
        ads=data["ads"],
        sales=data["sales_status"],
    )
