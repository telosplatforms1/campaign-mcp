import argparse
import json
import sys
import webbrowser
from getpass import getpass
from pathlib import Path
from typing import get_args

import anyio
from mcp.server.fastmcp import FastMCP

from . import campaign_research, monitoring, visibility

from . import competitor_tracking, history_sources, sales_sources

from .catalog import AD_ACCOUNT_TOOLS, AD_MANAGEMENT_TOOLS, AD_CREATIVE_CHECK, CONNECTION_META, CREATIVE_DIRECTION, EXISTING_CONNECTORS, KEEP_HYPOTHESES_CURRENT, LANDING_PAGE_GUIDANCE, ONBOARDING, REPLY_STYLE, ROAS_POLICY, campaign, find_wedge, get_started, register_tools
from . import ads_mcp, board_server, connector_guides, connector_store, boards, drafts, instinct, linkedin, local_research, oauth, openai_ads, reddit, research, summary, telos_sign_in


class LocalServer(FastMCP):
    async def list_tools(self):
        tools = await super().list_tools()
        if not (grant := telos_sign_in.connector_grant()):
            return tools
        # A signed-in client delegates connections to Telos, which can offer
        # platforms beyond the ones supported by local developer apps.
        hosted = {}
        available = set()
        if not telos_sign_in.isolated() and telos_sign_in.WRITE_SCOPE not in grant.scopes:
            tools = [t for t in tools if t.name not in AD_MANAGEMENT_TOOLS]
        try:
            with anyio.fail_after(8):
                async with telos_sign_in.mcp_session(telos_sign_in.mcp_url(), grant.access_token) as remote:
                    cursor = None
                    while True:
                        page = await remote.list_tools(cursor=cursor)
                        available.update(t.name for t in page.tools)
                        hosted.update({t.name: t for t in page.tools if (t.meta or {}).get(CONNECTION_META)
                                       or (t.name in AD_ACCOUNT_TOOLS and "ad_connection_id" in t.inputSchema.get("properties", {}))})
                        cursor = page.nextCursor
                        if not cursor:
                            break
        except (TimeoutError, ExceptionGroup):
            return tools
        if not telos_sign_in.isolated():
            tools = [t for t in tools if t.name not in AD_MANAGEMENT_TOOLS or t.name in available]
        for tool in tools:
            if telos_sign_in.isolated() and tool.name not in telos_sign_in.CONNECTOR_TOOLS:
                continue
            if tool.name in hosted:
                tool.inputSchema = hosted[tool.name].inputSchema
                tool.description = hosted[tool.name].description
        return tools

    async def call_tool(self, name, arguments):
        campaign_research.before_tool(name, arguments or {})
        started = campaign_research.check_start(name, arguments or {})
        if name == "find_competitor_ads" and arguments and "campaign_brand" in arguments:
            # The local advertiser context must not be sent to a delegated provider.
            arguments = {k: v for k, v in arguments.items() if k != "campaign_brand"}
        result = await self._dispatch(name, arguments)
        if name == "find_competitor_ads" and not result.isError:
            from . import library_browser
            result = await library_browser.complete(result, arguments["name"], arguments["website"])
        if started:
            campaign_research.checked(name, arguments, result, started)
        # Enrich locally after provider delegation, never in the hosted process or saved history.
        if name in history_sources.HISTORY_TOOLS or name in sales_sources.REPORTS:
            return await sales_sources.enrich(self.get_context(), name, result)
        return result

    async def _dispatch(self, name, arguments):
        if name == "find_competitor_ads" and (grant := telos_sign_in.grant()):
            if {"campaign:research", "campaign:read"} <= set(grant.scopes):
                # The hosted worker may have supplemental research credentials.
                try:
                    async with telos_sign_in.mcp_session(telos_sign_in.mcp_url(), grant.access_token) as remote:
                        result = await remote.call_tool(name, arguments)
                    if not result.isError:
                        from .competitor_ads import complete_hosted_lookup
                        return await complete_hosted_lookup(result, arguments["name"], arguments["website"])
                except (TimeoutError, ExceptionGroup):
                    pass
            # Missing scopes or a failed lookup must never select a local account.
            from .credential_context import use_grants
            with use_grants({}):
                return await super().call_tool(name, arguments)
        if name in AD_ACCOUNT_TOOLS and name not in {tool.name for tool in await super().list_tools()}:
            raise ValueError("This ad tool is unavailable.")
        if name == "connect_ad_accounts":
            # The gateway may default to management for a write-capable grant.
            arguments = {"read_only": True, **(arguments or {})}
        if telos_sign_in.isolated() and name in telos_sign_in.CONNECTOR_TOOLS:
            if saved := telos_sign_in.connector_grant():
                return await telos_sign_in.call_tool(saved, name, arguments or {})
        if name in AD_ACCOUNT_TOOLS and (grant := telos_sign_in.grant()):
            # Check before forwarding images. A provider grant does not expand this client's Telos scopes.
            if name in AD_MANAGEMENT_TOOLS and telos_sign_in.WRITE_SCOPE not in grant.scopes:
                raise telos_sign_in.TelosError(
                    "This DF session has reporting access only. Ad drafts and changes require campaign:ads. "
                    "Choose Enable ad management in Connectors → Telos or use connect_ad_accounts with "
                    "read_only=false for the requested platform. Ad creation still requires approval."
                )
            needs_write = name == "connect_ad_accounts" and not arguments.get("read_only")
            if not needs_write or telos_sign_in.WRITE_SCOPE in grant.scopes:
                result = await telos_sign_in.call_tool(grant, name, arguments)
                if name in history_sources.HISTORY_TOOLS and history_sources.payload(result).get("error_code") == "unknown_tool":
                    # Older Telos deployments expose the component reports only.
                    async with telos_sign_in.mcp_session(telos_sign_in.mcp_url(), grant.access_token) as remote:
                        with history_sources.hosted_reports(remote):
                            return await super().call_tool(name, arguments)
                return result
        return await super().call_tool(name, arguments)


server = LocalServer(
    "Distribution Factory",
    instructions=(
        f"{REPLY_STYLE} {ONBOARDING}{ROAS_POLICY} "
        f"{visibility.CONTENT} For AEO/GEO call distribution_setup and answer_visibility_report. "
        "For backlinks and HARO use distribution_setup. The user receives and submits through their own "
        "HARO account. Never route HARO through ad sign-in. "
        "For custom recurring tasks use distribution_automations after website setup. Preview selected tasks with "
        "configure_distribution_automations, avoid duplicate schedules and confirm only with explicit consent. "
        "Review outcomes with automation_history. Never ask for credentials in chat. "
        "For Start Distribution Factory Autopilot, call start_autopilot first. Share its private board link. "
        "Do not enable scheduling or spending yourself. For regular Autopilot reviews use autopilot_status. "
        "On Autopilot startup or reconnect, discover opted-in sites via marketing_check_in. After enabling Automatic, "
        "repeat for that domain. Report available native heartbeat and scheduled task capabilities. Follow register once per key. "
        "On recurring calls follow draft requests privately and remove the callback on stop. "
        "For 'Start Distribution Factory' or explicit onboarding, always call start_distribution_factory first, "
        "even for returning users. It opens the web app. Call wait_for_setup with the returned session, then "
        "get_started with the chosen approach. Never substitute chat choices, ad status checks or a second launch. "
        f"{EXISTING_CONNECTORS} "
        "Use the same audit when the user asks to audit their website, product or competitors. "
        "During competitor analysis, follow find_competitor_ads sampling instructions and call "
        "review_competitor_sample per provider before saving. Assess every verified ad using current evidence and saved history. "
        "Compare impressions, longevity and frequency via creative.peer_comparisons against the advertiser's other ads. "
        "Weigh creative.durations with variations and reuse, keeping capture windows separate from provider delivery. "
        "Save the verdict, confidence, reason and hook takeaway in each item’s assessment. "
        "For competitor ads, call search_competitor_history before find_competitor_ads. Check current and "
        "previous ads for every provider. Report saved evidence separately from live library coverage. "
        "Read browser_checks. Use search_meta_library with existing access for ACTIVE and INACTIVE separately, "
        "using Claude in Chrome for Meta advertiser discovery in Claude, or the Codex in-app browser in Codex. "
        "Start with fresh=true and name only, then use the page_id from the selected advertiser URL. "
        "Treat name matches as candidates only. Never retry an access block. "
        "Complete open_in_browser tasks "
        "using the available interactive browser in Claude or Codex "
        "where permitted. A web search or page fetch cannot verify an ad. Report specific blockers and user_opens links. "
        "When the user wants to work out, change or review who to win first, or what is assumed, proven or disproven, call the find_wedge tool and follow it. "
        f"{KEEP_HYPOTHESES_CURRENT} "
        f"{campaign_research.ROUTING} "
        "For other marketing requests, first call get_started with any supplied website before asking questions. "
        f"{connector_guides.INSTRUCTIONS} "
        "For a requested Telos ad login, use connect_ad_accounts with read_only=true for reports. "
        "Show the links, let the user authorize each account, then call complete_ad_sign_in. "
        "For ChatGPT Ads, use openai_ads_auth_status to verify the Advertiser API key. "
        "Never ask a user to paste app secrets or OAuth tokens in chat. "
        "For an overall ad performance summary, use ads_summary and show the date range, "
        "overall totals, a compact table by platform, and any missing accounts. "
        "After an ad account is connected, and before reporting CPA or ROAS, use check_conversion_tracking and name "
        "what is missing. "
        "When the user asks for sample or test ads data, use sample_ads_summary. In a sample budget recommendation, "
        "optimize only for ROAS by campaign. Keep cost per qualified signup, acquisition cost and projected ROI as context. "
        "Report branded search separately and account for the full budget. Describe LTV-based ROI as projected "
        "and the sample figures as synthetic. "
        f"{AD_CREATIVE_CHECK} {CREATIVE_DIRECTION} This applies when using connected platform tools or Ads Manager. "
        "For all customer-facing writing and revisions, including private outreach drafts, journalist replies, "
        "email subjects, articles, social posts, captions and scripts, call load_writing_skill for humanizer/SKILL.md "
        "and apply the entire skill privately before sharing, saving, recording or publishing. Hold incomplete "
        "reviews. Preserve evidence, exact quotations, approved copy, source rules and approval requirements. "
        "To make a paused Reddit copy of an existing ad, use reddit_ads_preview_paused_copy "
        "and use reddit_ads_create_paused_copy only when the user has approved that copy. "
        "For a shared ad upload, use prepare_ad to save the proposed paused ads. "
        "Use the host's available tools to prepare proposed image and headline variations. "
        "When the user wants to see how graphics or copy would look on a platform, save them in a campaign with "
        "save_creative_board and give the link from open_creative_board, then call wait_for_board_review. "
        "Show the advertiser the preview, including the image variations from ad_preview_image. "
        "Keep shared restrictions such as countries on every platform. "
        "The advertiser can review and approve the exact preview in the local approve-ad command. "
        "When asked separately to create the approved ads, use only the approved "
        "revision and selected platforms. Verify the account, audience, placement and paused state. "
        f"{LANDING_PAGE_GUIDANCE} "
        "For a landing page, use get_brand_design with the brand identifier. If the brand has "
        "no saved design and the user provided a reference website, inspect it with the host's "
        "browser tools at desktop and mobile sizes and save a DESIGN.md using save_brand_design. "
        "Record the source URL, observed colors, typography, spacing, layout, components, "
        "interaction states and uncertainties. If inspection fails, report the limitation "
        "rather than inventing a design. Preserve the project's DESIGN.md unless the user requests "
        "an edit. Report any preview limitations. For a reusable example, save the verified page URL "
        "or absolute local path "
        "using save_example_landing_page. Publishing is a separate action, only when requested. "
        "For ad tasks, discover the tools exposed by the platform's connected MCP server "
        "and use them for the actions they support. For a requested action with no "
        "available MCP capability, use the host's browser tool in the platform's "
        "official Ads Manager, if browser access is available and the user allows it. Verify the correct ad "
        "account and check the current state before retrying an action that may have "
        "already taken effect. Carry over the user's creative, destination, targeting, "
        "budget, and requested draft or live status. Follow the same permissions and "
        "approval requirements through either route. Report what was verified and any "
        "remaining blocker."
    ),
)


def autopilot_prompt(website: str = "") -> str:
    """Set up or resume Autopilot on the private board."""
    return "Start Distribution Factory Autopilot. Call start_autopilot with website=" + json.dumps(website)


def register_interface(target):
    target.prompt(name="autopilot", title="Start Distribution Factory Autopilot")(autopilot_prompt)
    target.prompt(title="Get started")(get_started)
    target.prompt(title="Find a wedge")(find_wedge)
    target.prompt(title="Start a campaign")(campaign)
    register_tools(target)


register_interface(server)


def main() -> None:
    parser = argparse.ArgumentParser(prog="campaign-mcp")
    commands = parser.add_subparsers(dest="command", required=True)
    updates = commands.add_parser("updates", help="Manage verified releases of the local MCP worker")
    updates.add_argument("action", choices=["status", "enable", "check", "disable", "rollback"])
    console = commands.add_parser("search-console", help="Local Google Search Console connector")
    console.add_argument("action", choices=["connect", "status", "performance", "inspect", "sitemap", "submit", "keywords", "opportunities"])
    console.add_argument("--site", required=True)
    console.add_argument("--url")
    console.add_argument("--allow-sitemaps", action="store_true")
    console.add_argument("--confirm", action="store_true")
    console.add_argument("--production", action="store_true", help="Require the original local production profile")
    reviews = commands.add_parser("serve-reviews", help="Production-only scheduled review connector")
    reviews.add_argument("--config-home", type=Path, required=True)
    from . import editorial_view
    inbox = commands.add_parser("haro", help="Open the private local HARO question inbox")
    inbox.add_argument("website")
    inbox.add_argument("--topic", action="append", help="Match a topic in place of the saved profile (repeatable)")
    inbox.add_argument("--imap-host", help="Optional read-only IMAP server over TLS")
    inbox.add_argument("--imap-user", help="IMAP username, with password prompted privately")
    inbox.add_argument("--port", type=int, default=0)
    inbox.add_argument("--no-open", action="store_true")
    editor = editorial_view.add_cli(commands)
    audit = commands.add_parser("visibility", help="Offline AEO/GEO checks and research")
    audit.add_argument("website", help="Brand domain or URL")
    audit.add_argument("action", choices=["setup", "audit", "import", "report", "briefs", "prompts", "probe", "browser", "worksheet", "collect", "review", "queue", "evidence", "dashboard"])
    audit.add_argument("--offset", type=int, default=0, help="Starting row of saved evidence")
    audit.add_argument("--config", help="Trusted local collector JSON file")
    audit.add_argument("--every-minutes", type=int, help="Repeat unattended collect runs at this interval")
    audit.add_argument("--resume", action="store_true", help="Resume one paused engine after resolving the problem")
    audit.add_argument("--guided", action="store_true", help="Offer interactive review after collection")
    audit.add_argument("--engine", help="Browser observation label, including market if needed")
    target = audit.add_mutually_exclusive_group()
    target.add_argument("--url", help="HTTPS homepage for manual observations")
    target.add_argument("--local-page", help="Controlled loopback page for local automation")
    audit.add_argument("--locale", help="Browser locale, e.g. en-CA")
    audit.add_argument("--timezone", help="Browser timezone, e.g. America/Toronto")
    audit.add_argument("--executable-path", help="Optional Chromium executable")
    audit.add_argument("--model", help="Local model for probe only")
    audit.add_argument("--port", type=int, default=8080, help="Loopback chat-completions port")
    audit.add_argument("--limit", type=int, default=5, help="Maximum questions per browser run or probe")
    audit.add_argument("--days", type=int, default=30)
    audit.add_argument("--origin", choices=["observed", "local"], default="observed")
    sign_in = commands.add_parser("login", help="Connect an ads account in the system browser")
    sign_in.add_argument("--client-id")
    sign_in.add_argument("--read-only", action="store_true",
                         help="Request only read access instead of every permission Distribution Factory uses")
    commands.add_parser("logout", help="Stop using Telos for ad accounts on this machine")
    status = commands.add_parser("status", help="Check ads account access")
    oauth_providers = {"linkedin": linkedin, "reddit": reddit, **ads_mcp.PLATFORMS}
    sign_in.add_argument("--provider", choices=tuple(oauth_providers), default="linkedin")
    status.add_argument("--provider", choices=(*oauth_providers, "openai"), default="linkedin")
    reset = commands.add_parser("reset", help="Select a blank test profile for local MCP and board sessions")
    mode = reset.add_mutually_exclusive_group()
    mode.add_argument("--restore", action="store_true", help="Return to normal client profiles")
    mode.add_argument("--status", action="store_true", help="Show the profile selected for the next launch")
    commands.add_parser("serve", help="Run the MCP server over stdio")
    commands.add_parser("serve-instinct", help="Connect Instinct to the shared Telos Distribution Factory")
    commands.add_parser("serve-http", help="Run the private shared Distribution Factory service over HTTP")
    summary_parser = commands.add_parser("summary", help="Summarize delivery across connected ad platforms")
    summary_parser.add_argument("--days", type=int, default=7)
    summary_parser.add_argument("--start-date")
    summary_parser.add_argument("--end-date")
    summary_parser.add_argument("--platform", action="append", choices=get_args(summary.ReportingProvider))
    commands.add_parser("competitor-due", help="Refresh due competitor ads once")
    commands.add_parser("competitor-worker", help="Watch saved competitor boards for weekly updates")
    commands.add_parser("research-worker", help="Run the local campaign research scheduler")
    research_now = commands.add_parser("research-now", help="Search the saved local topics now")
    research_now.add_argument("--topic", help="Search only this saved topic")
    commands.add_parser("research-due", help="Search the saved topics that are due")
    commands.add_parser("instinct-research-due", help="Run due research through the Telos gateway")
    import_image = commands.add_parser("import-ad-image", help="Import a local PNG or JPEG into an ad preview")
    import_image.add_argument("path", type=Path)
    import_video = commands.add_parser("import-ad-video", help="Import a local MP4, MOV or WebM video for a campaign")
    import_video.add_argument("path", type=Path)
    board = commands.add_parser("board", help="Open your campaigns in the browser")
    board.add_argument("board_id", nargs="?", help="Show this campaign instead of the list")
    board.add_argument("--haro-topic", action="append", default=[], help="Fallback topic for the inbox when no profile terms are saved")
    approve = commands.add_parser("approve-ad", help="Review and approve a revision for paused ad creation")
    approve.add_argument("draft_id")
    approve.add_argument("revision")
    approve.add_argument("platforms", nargs="+", choices=get_args(drafts.Platform))
    args = parser.parse_args()
    if args.command == "updates":
        from .updates import command
        command(args.action)
        return
    if args.command == "search-console":
        from . import search_console as sc
        if args.production:
            from .scheduled_reviews import check_profile
            check_profile(Path.home() / ".config")
        if args.action in ("connect", "status"):
            result = sc.search_console_connect(args.site, args.action == "connect", args.allow_sitemaps)
        else:
            if not args.url:
                console.error("--url is required for this action")
            if args.action == "submit":
                result = sc.search_console_submit_sitemap(args.site, args.url, args.confirm)
            else:
                handler = {"performance": sc.search_console_performance, "keywords": sc.search_console_keywords,
                           "opportunities": sc.search_console_opportunities, "inspect": sc.search_console_inspect_url,
                           "sitemap": sc.search_console_sitemap_status}[args.action]
                result = handler(args.site, args.url)
        print(json.dumps(result))
        return
    if args.command == "serve-reviews":
        from .scheduled_reviews import review_server
        target = review_server(args.config_home)
        competitor_tracking.start()
        monitoring.start()
        target.run()
        return
    if args.command == "serve":
        from .profile_server import serve
        serve()
        return
    if args.command in {"reset", "board"}:
        from . import test_profiles
        try:
            if args.command == "reset":
                test_profiles.reset(restore=args.restore, status=args.status)
                return
            test_profiles.activate()
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    if args.command == "haro":
        from . import haro
        try:
            haro.run(args)
        except (OSError, ValueError) as exc:
            inbox.error(str(exc))
        return

    if args.command == "editorial":
        try:
            print(editorial_view.command(args, sys.stdin))
        except (ValueError, TypeError, OSError) as exc:
            editor.error(str(exc))
        return

    if args.command == "visibility":
        try:
            if args.every_minutes is not None:
                from .collectors import watch
                watch(args)
            else:
                print(visibility.command(args, sys.stdin))
        except (ValueError, TypeError) as exc:
            audit.error(str(exc))
        return

    if args.command in {"board", "research-worker"}:
        competitor_tracking.start()
        if args.command != "research-worker":
            from . import routines
            monitoring.start()
            routines.start()
    if args.command == "competitor-due":
        print(json.dumps(anyio.run(competitor_tracking.due)))
        return
    if args.command == "competitor-worker":
        competitor_tracking.worker()
        return

    if args.command == "board":
        page = board_server.BoardServer(haro_topics=args.haro_topic)
        print(f"Campaigns: {page.link(args.board_id)}\nPress Ctrl+C to stop.", flush=True)
        webbrowser.open(page.link(args.board_id))
        page.run()
        return

    if args.command == "logout":
        print("Signed out of Telos on this machine." if telos_sign_in.sign_out() else "Not signed in to Telos on this machine.")
        return

    if args.command == "serve-instinct":
        anyio.run(instinct.serve_gateway)
        return

    if args.command == "serve-http":
        from .reporting_http import serve

        serve()
        return

    if args.command == "summary":
        try:
            result = summary.ads_summary(args.days, args.start_date, args.end_date, args.platform)
        except ValueError as error:
            summary_parser.error(str(error))
        print(json.dumps(result, indent=2))
        return

    if args.command in {"research-worker", "research-now", "research-due", "instinct-research-due"}:
        try:
            if args.command == "instinct-research-due":
                instinct.configure()
            if research.uses_telos():
                raise research.CampaignResearchError("Telos runs the schedule when its research backend is selected.")
            if args.command == "research-worker":
                local_research.run_worker()
            else:
                due_only = args.command != "research-now"
                options = {"fetch": instinct.fetch_research} if args.command == "instinct-research-due" else {}
                if not due_only and args.topic is not None:
                    options["topic"] = research.validate_topic(args.topic)
                result = local_research.run_search(due_only=due_only, **options)
                status = "no_due_search" if due_only else "search_in_progress"
                print(json.dumps(result or {"status": status}))
                if result and result["source_errors"]:
                    parser.exit(1)
        except research.CampaignResearchError as error:
            parser.exit(1, f"{error}\n")
        except KeyboardInterrupt:
            return
        return

    if args.command in {"import-ad-image", "import-ad-video", "approve-ad"}:
        try:
            if args.command == "import-ad-video":
                print(json.dumps(boards.import_media(args.path)))
                return
            if args.command == "import-ad-image":
                print(json.dumps(drafts.import_image(args.path)))
                return
            if not sys.stdin.isatty():
                approve.error("Run approval in an interactive terminal.")
            draft = drafts.get_preview(args.draft_id)
            if args.revision != draft["revision"]:
                approve.error("The preview changed. Review its latest revision before approving.")
            targets = draft["preview"]["platforms"]
            if any(platform not in targets for platform in args.platforms):
                approve.error("Approve only platforms in this preview.")
            print(json.dumps({platform: targets[platform] for platform in args.platforms}, indent=2))
            if input("Approve these paused ad proposals? Type yes to confirm: ").strip().lower() == "yes":
                result = drafts.approve_ad(args.draft_id, args.revision, args.platforms)
                print(json.dumps({"approved_platforms": result["approved_platforms"]}))
            return
        except drafts.DraftError as error:
            parser.exit(1, f"{error}\n")

    if args.command == "status":
        provider = openai_ads if args.provider == "openai" else oauth_providers[args.provider]
        result = provider.connection_status()
        print(result["message"])
        sys.exit(0 if result["status"] in {"connected", "no_ad_accounts"} else 1)

    provider = oauth_providers[args.provider]
    if isinstance(provider, ads_mcp.AdsMCP):
        if args.client_id:
            # The ID must stay set: rotating refresh tokens are exchanged with it later.
            sign_in.error(f"set {provider.client_id_env} instead of passing --client-id")
        try:
            result = provider.login(write=not args.read_only)
        except (oauth.SignInError, OSError) as error:
            parser.exit(1, f"{error}\n")
        print(result["message"])
        sys.exit(0 if result["status"] == "connected" else 1)

    client_id_env = {"linkedin": "LINKEDIN_CLIENT_ID", "reddit": "REDDIT_ADS_CLIENT_ID"}[args.provider]
    client_id = args.client_id or connector_store.get(client_id_env)
    if not client_id:
        sign_in.error(f"set {client_id_env} or pass --client-id")

    try:
        if provider is reddit:
            client_secret = connector_store.get("REDDIT_ADS_CLIENT_SECRET")
            if not client_secret and sys.stdin.isatty():
                client_secret = getpass("Reddit Ads app secret: ")
            if not client_secret:
                sign_in.error("set REDDIT_ADS_CLIENT_SECRET or run login in an interactive terminal")
            result = reddit.login(client_id, client_secret, write=not args.read_only)
        else:
            result = linkedin.login(client_id, read_only=args.read_only)
        print(result["message"])
    except oauth.SignInError as error:
        parser.exit(1, f"{error}\n")
    except OSError:
        parser.exit(1, "Could not complete local sign-in. Check local permissions and callback port availability.\n")


if __name__ == "__main__":
    main()
