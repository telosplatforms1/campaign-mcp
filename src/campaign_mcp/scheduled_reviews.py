"""A separate stdio process for scheduled production reads, independent of reset."""
from pathlib import Path

import anyio
from mcp.types import ToolAnnotations

from . import connections, history_sources, local_research, oauth, provider_ad_reporting, telos_sign_in, test_profiles
from .catalog import AD_ACCOUNT_TOOLS, register_tools

TOOLS = frozenset("""
ad_connections complete_ad_sign_in connect_ad_accounts ads_summary check_conversion_tracking
google_ads_get_performance google_ads_search linkedin_ads_list_inventory linkedin_ads_get_performance
reddit_ads_list_businesses reddit_ads_list_ad_accounts reddit_ads_list_campaigns reddit_ads_get_performance
openai_ads_list_inventory openai_ads_get_performance get_campaign_research_topic list_campaign_opportunities
backlink_report backlink_search_plan record_backlink_observations monitoring_report editorial_report
answer_visibility_report discovery_report compare_ad_results autopilot_status
search_console_performance search_console_keywords search_console_opportunities
search_console_inspect_url search_console_sitemap_status search_console_last_day
meta_ads_get_hourly_performance x_ads_get_hourly_performance
""".split())
AUTH = {"reconnect", "not_connected", "signed_out", "expired", "invalid_grant", "unauthorized"}
TRANSIENT = {"unavailable", "timeout", "rate_limited", "temporary_error", "refresh_failed"}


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


def check_profile(home: Path):
    root = home.resolve()
    ledger = root / "campaign-mcp" / "research.sqlite3"
    if (not home.is_absolute() or telos_sign_in.isolated() or test_profiles._root().parent.resolve() in root.parents
            or oauth.credential_path("telos").resolve() != ledger.with_name("telos.json")
            or local_research._path().resolve() != ledger or not ledger.is_file()):
        raise ValueError("Scheduled review profile unavailable. Restore the original production configuration.")


def review_server(home: Path):
    from .cli import LocalServer

    check_profile(home)

    class Reviews(LocalServer):
        async def call_tool(self, name, arguments):
            check_profile(home)
            if name not in TOOLS and name != "review_preflight":
                raise ValueError("Unavailable in scheduled reviews.")
            return await super().call_tool(name, arguments)

        async def _dispatch(self, name, arguments):
            if name not in AD_ACCOUNT_TOOLS:
                return await super()._dispatch(name, arguments)
            if name == "connect_ad_accounts":
                if (arguments or {}).get("read_only", True) is not True or not (arguments or {}).get("platforms"):
                    raise ValueError("Choose affected platforms and reporting access only.")
                arguments = dict(arguments, read_only=True)
            # Never fall through to developer credentials if the original Telos grant disappears.
            grant = telos_sign_in.grant()
            if not grant:
                raise ValueError("Reconnect Telos through review_preflight before reading ad accounts.")
            if name in ("connect_ad_accounts", "complete_ad_sign_in"):
                return await telos_sign_in.call_tool(grant, name, arguments or {})
            return await telos_sign_in.report_read(grant, name, arguments or {})

    server = Reviews("Distribution Factory scheduled reviews", instructions=(
        "Only for production scheduled reviews and their recovery. Start with review_preflight. "
        "Lead with any required reconnect and a fresh reporting-only link. Retry temporary reads once. "
        "After consent verify affected accounts and rerun the missed review. Never change spend."))

    register_tools(server, allowed_names=TOOLS)

    @server.tool()
    async def review_preflight(platforms: list[connections.Provider] | None = None) -> dict:
        """Verify the pinned production ledger. Only specify ad providers required by this review.
        For reconnect or renew use connect_ad_accounts with read_only=true and the affected platforms.
        After consent call complete_ad_sign_in. Never store private sign-in links in a report.
        """
        result = {"profile": "production", "actions": {}}
        if not platforms:
            return result
        actions = await telos_actions(platforms)
        if "telos" in actions:
            return dict(result, actions=actions, sign_in_url=telos_sign_in.link(True))
        if "retry" in actions.values():
            result["warning"] = "Status retry exhausted. Report unavailable providers separately."
        return dict(result, actions=actions)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
    async def meta_ads_get_hourly_performance(starts_at: str, ends_at: str) -> dict:
        """Read Meta campaign delivery for one completed 24-hour window, on the pinned production account.

        Pass ISO 8601 timestamps with offsets and treat the end as exclusive. Uses all saved
        Telos Meta reporting sign-ins. Returns observed spend, impressions and clicks by currency,
        campaign totals, account coverage and gaps. Empty or unverifiable rows remain unavailable.
        """
        return await provider_report("meta", "Meta Ads", provider_ad_reporting.meta_hourly_report,
                                             starts_at, ends_at)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
    async def x_ads_get_hourly_performance(starts_at: str, ends_at: str) -> dict:
        """Read X Ads for one completed 24-hour window through the pinned production Telos connection.

        Pass ISO 8601 timestamps with offsets and an exclusive end. Verified metrics are
        grouped by currency and account. Missing series stay unavailable.
        """
        return await provider_report("x", "X Ads", provider_ad_reporting.x_hourly_report,
                                             starts_at, ends_at)

    return server


async def provider_report(platform, label, read, *window):
    """Read each saved sign-in and deduplicate advertisers across grants."""
    grant = telos_sign_in.grant()
    empty = {"accounts": [], "by_currency": {}}
    if not grant:
        return dict(empty, status="telos_reconnect")

    try:
        response = await telos_sign_in.report_read(grant, "ad_connections", {"platforms": [platform]})
        rows = history_sources.payload(response).get("connections")
        if response.isError or not isinstance(rows, list):
            return dict(empty, status="retry")
    except (telos_sign_in.TelosError, TimeoutError):
        return dict(empty, status="retry" if telos_sign_in.grant() else "telos_reconnect")
    reports = []
    for row in rows:
        if row.get("platform") != platform:
            continue
        if row.get("status") in ("connected", "expiring"):
            report = await _report_connection(grant, platform, label, read, row.get("connection_id"), *window)
        else:
            report = dict(empty, status=recovery(row.get("status")))
        name = row.get("label")
        if name:
            for account in report["accounts"]:
                account["connection_label"] = name
        reports.append((name, report))
    if not reports:
        return dict(empty, status="reconnect")
    if len(reports) == 1:
        return reports[0][1]
    return provider_ad_reporting.combine_hourly(reports)


async def _report_connection(grant, platform, label, read, cid, *window):
    empty = {"accounts": [], "by_currency": {}}

    async def call(name, arguments):
        try:
            response = await telos_sign_in.report_read(grant, platform + "_ads_call_tool", {
                "name": name, "arguments": arguments, **({"ad_connection_id": cid} if cid else {}),
            })
        except telos_sign_in.TelosError:
            raise provider_ad_reporting.Unavailable(f"Could not read {label}.", "retry") from None
        data = history_sources.payload(response)
        if response.isError or data.get("error_code") or data.get("partial") or data.get("truncated"):
            code = data.get("error_code") or data.get("status")
            if code in AUTH:
                raise provider_ad_reporting.Unavailable(f"Reconnect {label} for reporting.", "reconnect")
            if code in {"access_denied", "missing_scope", "insufficient_scope", "permission_denied"}:
                raise provider_ad_reporting.Unavailable(f"Check the {label} reporting permission.", "check_access")
            raise provider_ad_reporting.Unavailable(f"The {label} reporting request failed.", "retry")
        return provider_ad_reporting.payload(data)

    try:
        return await read(call, *window)
    except (telos_sign_in.TelosError, TimeoutError):
        return dict(empty, status="retry" if telos_sign_in.grant() else "telos_reconnect")
    except provider_ad_reporting.Unavailable as error:
        return dict(empty, status=error.status, message=str(error))


async def telos_actions(platforms, connected_only=False):
    """Only return safe labels for persisted digests. Consent URLs belong in live chat."""
    actions = {"telos": "retry"} if platforms is None else {p: "retry" for p in platforms}
    for attempt in range(2):
        if attempt:
            await anyio.sleep(1)
        grant = telos_sign_in.grant()
        if not grant:
            return {"telos": "reconnect"}
        try:
            with anyio.fail_after(15):
                response = await telos_sign_in.report_read(
                    grant, "ad_connections", {"platforms": platforms} if platforms is not None else {})
            rows = history_sources.payload(response).get("connections")
            if response.isError or not isinstance(rows, list):
                continue
            states = {}
            for row in rows:
                if isinstance(row, dict) and states.get(row.get("platform")) not in ("connected", "expiring"):
                    states[row.get("platform")] = row.get("status")
            actions = {p: recovery(states.get(p, "unavailable")) for p in (states if platforms is None else platforms)
                       if not connected_only or states.get(p) in ("connected", "expiring")}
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
                response = await telos_sign_in.report_read(
                    grant, "ads_summary", {"days": 1, "platforms": platforms})
            data = history_sources.payload(response)
            if (not response.isError and isinstance(data.get("by_currency"), dict)
                    and isinstance(data.get("platforms"), dict) and data.get("end_date")):
                return data
        except (telos_sign_in.TelosError, TimeoutError):
            continue
    return None


async def x_day_summary(day):
    """Read the completed date in each X account's own reporting timezone."""
    return await provider_report("x", "X Ads", provider_ad_reporting.x_day_report, day)


async def provider_summary(platform, connector, day):
    from . import ads_mcp, provider_ad_reporting as reporting

    if platform == "x" and connector == "telos":
        return await x_day_summary(day)

    async def call(name, arguments):
        if connector == "open_source":
            try:
                response = await anyio.to_thread.run_sync(ads_mcp.PLATFORMS[platform].call_tool, name, arguments)
            except (ads_mcp.AdsMCPError, oauth.GrantUnavailable):
                raise reporting.Unavailable() from None
        else:
            grant = telos_sign_in.grant()
            if not grant:
                raise reporting.Unavailable()
            try:
                result = await telos_sign_in.report_read(grant, platform + "_ads_call_tool",
                                                        {"name": name, "arguments": arguments})
            except telos_sign_in.TelosError:
                raise reporting.Unavailable() from None
            if result.isError:
                raise reporting.Unavailable()
            response = history_sources.payload(result)
        return reporting.payload(response)

    return await reporting.read(platform, call, day)


def access_message(actions):
    labels = {"google": "Google Ads", "linkedin": "LinkedIn", "reddit": "Reddit",
              "openai": "ChatGPT Ads", "telos": "Telos", "meta": "Meta Ads", "x": "X Ads",
              "tiktok": "TikTok Ads", "microsoft": "Microsoft Advertising"}
    messages = []
    for key, verb in (("reconnect", "Reconnect"), ("renew", "Renew access to"),
                      ("check_access", "Check permissions for"), ("retry", "Retry later for")):
        names = [labels.get(p, p) for p, action in actions.items() if action == key]
        if names:
            messages.append(verb + " " + ", ".join(names) + ".")
    return " ".join(messages)
