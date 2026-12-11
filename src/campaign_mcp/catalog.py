"""Canonical Campaign MCP tool definitions for local and hosted clients."""

import json
from dataclasses import dataclass
from functools import partial, wraps
from inspect import getdoc, iscoroutinefunction
from typing import Callable, Literal

from anyio import to_thread
from mcp.server.fastmcp import Image
from mcp.types import ToolAnnotations

from . import ad_creation, ads_mcp, connections, designs, drafts, google, linkedin, linkedin_ads, managed, openai_ads, reddit, research, sample_ads, summary

CONNECTION_META = "campaignConnection"
DRAFT_META = "campaignDraft"
WRITE_META = "campaignWrite"
APPROVE_TOOL = "approve_ad_revision"

CREATIVE_REFERENCE_CHECK = (
    "Check get_brand_design for the advertiser and check the current project and user-provided references. "
    "If DESIGN.md is missing or unusable, ask the user for the file or its path. If an example landing "
    "page is missing or unusable, ask for a working URL or local path. If the user cannot provide an item, "
    "offer to create it from their website and wait for permission. Ask for the website URL if needed. "
    "Wait until both references are usable before making ads."
)

AD_CREATIVE_CHECK = (
    "Before drafting ad copy, generating images, preparing an ad preview, or creating any ad "
    "including a paused copy, verify that the creative references are ready. "
    f"{CREATIVE_REFERENCE_CHECK} "
    "For a new ad, assume the user wants an accompanying landing page. If they have not asked "
    "to build it or supplied a destination, ask once whether to build it. Combine this with any "
    "question about missing references and wait for agreement before building."
)

LANDING_PAGE_GUIDANCE = (
    "Before designing, inspect the destination workspace for the existing marketing site. "
    "Read its project instructions and inspect a nearby campaign or marketing page, the route or "
    "content configuration, and the shared components. Use this evidence to choose the site, page "
    "location and public URL. If the site or route is ambiguous, ask a focused question before editing. "
    "When a marketing site exists, add the page through its established route or content entry. "
    "Check for URL collisions and follow the site's conventions for locales, navigation and indexing. "
    "Reuse its page shell, header and footer, sections, design tokens, CTA, form, and metadata or tracking "
    "helpers where applicable. Store campaign content and assets where the site keeps page-specific content. "
    "Use load_landing_page_skill and Impeccable when the connected client provides them. Follow "
    "the site's design system for implementation and the brand's DESIGN.md for campaign creative. Keep the "
    "copy concise and match the ad's promise. Ask before building if the audience, offer or CTA is unclear. "
    "Use exactly three content sections in order: a hero banner with the hook, a background image, "
    "and the primary CTA; one short section with the details visitors need; and a closing banner "
    "that repeats the same focused CTA. Run the site's relevant checks and preview the new URL through "
    "its normal router or use the connected private landing-page preview tool. Check the shared layout, hero readability and working CTA on desktop and mobile. "
    "In the review, give the page location and preview URL. For approved publication, use the existing "
    "site's deployment workflow when available."
)

def campaign(topic: str = "") -> str:
    """Start a guided campaign. Pass the topic if the user has already provided it."""
    topic = topic.strip()
    kickoff = (
        f"Use the topic supplied by the user. {json.dumps(topic, ensure_ascii=False)}"
        if topic else "Ask the user what topic the campaign should cover and wait for their answer."
    )
    return (
        f"{kickoff}\n\n"
        "Follow these steps in order. Reuse details the user has already supplied and keep each question concise.\n"
        f"1. Identify the advertiser from the request or the project. Ask if it is unclear. {CREATIVE_REFERENCE_CHECK}\n"
        "2. Ask which ad platform or platforms the campaign should target. Use their selection for "
        "the graphics. Ask about an ad format only when the choice affects the creative.\n"
        "3. Generate an ad graphic for each selected platform with the host's image tools. Use the verified "
        "brand references, the campaign hook, and each platform's ad format. Show the actual graphics, labeled "
        "by platform, and ask the user to approve them. Wait for explicit approval of the displayed graphics "
        "before building the campaign landing page. Show any revised graphic and ask again.\n"
        f"4. Build the accompanying landing page as a private or local preview. {LANDING_PAGE_GUIDANCE} "
        "Show the rendered preview and name its intended public URL or hosting destination. Ask for explicit "
        "approval to publish this version to that destination. Reconfirm if the page or destination changes.\n"
        "5. After the user approves publication, publish only the approved landing page to the agreed "
        "destination using the project's deployment workflow or the host's publishing tools. Verify the live "
        "page and its CTA, then share the URL. Keep the ad graphics as deliverables for review. "
        "Any ad upload or activation requires a separate request and the applicable ad approvals. "
        "If a required capability is unavailable, report the blocker and keep the work completed so far."
    )



async def complete_ad_sign_in(platforms: list[connections.Provider] | None = None):
    """Finish sign-ins after the user approves the links and verify account access."""
    import anyio
    return await anyio.to_thread.run_sync(connections.complete_ad_sign_in, platforms)


def linkedin_auth_status() -> dict[str, str]:
    """Check the locally authorized LinkedIn Ads connection."""
    return linkedin.connection_status()


def reddit_ads_auth_status() -> dict[str, str | bool]:
    """Check the locally authorized Reddit Ads connection."""
    return reddit.connection_status()


def ad_preview_image(draft_id: str, image_id: str) -> Image:
    """Show an imported source image or proposed variation from a stored ad preview."""
    image_format, data = drafts.preview_image(draft_id, image_id)
    return Image(data=data, format=image_format)


@dataclass(frozen=True)
class Tool:
    function: Callable
    annotations: ToolAnnotations
    name: str | None = None
    access: Literal["local", "local_report", "demo", "report", "managed", "connection", "draft", "write"] = "local"
    provider: str | None = None
    description: str | None = None
    connection_action: Literal["begin", "status"] | None = None


READ_PROVIDER = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=True)
READ_LOCAL = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
READ_RESEARCH = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
SAVE_STATE = ToolAnnotations(destructiveHint=False, openWorldHint=False)
SAVE_RESEARCH = ToolAnnotations(destructiveHint=False, idempotentHint=True, openWorldHint=True)
START_CAMPAIGN = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False)
CONNECT = ToolAnnotations(destructiveHint=False, openWorldHint=True)

TOOLS = (
    Tool(campaign, START_CAMPAIGN, access="managed"),
    Tool(connections.connect_ad_accounts, CONNECT, access="connection", connection_action="begin"),
    Tool(complete_ad_sign_in, CONNECT, access="connection", connection_action="status"),
    Tool(linkedin_auth_status, READ_RESEARCH, access="report", provider="linkedin"),
    Tool(reddit_ads_auth_status, READ_RESEARCH, access="report", provider="reddit"),
    Tool(google.connection_status, READ_PROVIDER, "google_ads_auth_status", "report", "google"),
    Tool(google.get_performance, READ_PROVIDER, "google_ads_get_performance", "report", "google"),
    Tool(google.search, READ_PROVIDER, "google_ads_search", "report", "google"),
    Tool(linkedin_ads.list_inventory, READ_PROVIDER, "linkedin_ads_list_inventory", "report", "linkedin"),
    Tool(linkedin_ads.get_performance, READ_PROVIDER, "linkedin_ads_get_performance", "report", "linkedin"),
    Tool(reddit.list_businesses, READ_PROVIDER, "reddit_ads_list_businesses", "report", "reddit"),
    Tool(reddit.list_ad_accounts, READ_PROVIDER, "reddit_ads_list_ad_accounts", "report", "reddit"),
    Tool(reddit.list_campaigns, READ_PROVIDER, "reddit_ads_list_campaigns", "report", "reddit"),
    Tool(reddit.list_ad_groups, READ_PROVIDER, "reddit_ads_list_ad_groups", "report", "reddit"),
    Tool(reddit.list_ads, READ_PROVIDER, "reddit_ads_list_ads", "report", "reddit"),
    Tool(reddit.preview_paused_copy, READ_PROVIDER, "reddit_ads_preview_paused_copy", "report", "reddit"),
    Tool(reddit.get_performance, READ_PROVIDER, "reddit_ads_get_performance", "report", "reddit"),
    Tool(openai_ads.connection_status, READ_PROVIDER, "openai_ads_auth_status", "report", "openai"),
    Tool(openai_ads.list_inventory, READ_PROVIDER, "openai_ads_list_inventory", "report", "openai"),
    Tool(openai_ads.get_performance, READ_PROVIDER, "openai_ads_get_performance", "report", "openai"),
    Tool(summary.ads_summary, READ_PROVIDER, access="report"),
    Tool(sample_ads.sample_ads_summary, READ_LOCAL, access="demo"),
    Tool(ad_preview_image, READ_LOCAL, access="draft"),
    Tool(drafts.list_ad_drafts, READ_LOCAL, access="draft"),
    Tool(drafts.get_preview, READ_LOCAL, "ad_preview_status", "draft"),
    Tool(drafts.upload_ad_image, ToolAnnotations(destructiveHint=False, idempotentHint=True, openWorldHint=False),
         access="draft"),
    Tool(
        designs.get_brand_design, START_CAMPAIGN, access="managed",
        description=f"{getdoc(designs.get_brand_design)}\n\n{LANDING_PAGE_GUIDANCE}",
    ),
    Tool(designs.save_brand_design, SAVE_STATE, access="managed"),
    Tool(designs.save_example_landing_page, SAVE_STATE, access="managed"),
    Tool(designs.load_landing_page_skill, SAVE_RESEARCH, access="managed"),
    Tool(drafts.prepare_ad, SAVE_STATE, "prepare_ad", "draft",
         description=f"{getdoc(drafts.prepare_ad)}\n\n{AD_CREATIVE_CHECK}"),
    Tool(ad_creation.create_approved_ad, CONNECT, access="write"),
    Tool(reddit.create_paused_copy, SAVE_RESEARCH, "reddit_ads_create_paused_copy",
         description=f"{getdoc(reddit.create_paused_copy)}\n\n{AD_CREATIVE_CHECK}"),
    Tool(google.create_paused_ad, SAVE_RESEARCH, "google_ads_create_paused_ad",
         description=f"{getdoc(google.create_paused_ad)}\n\n{AD_CREATIVE_CHECK}"),
    Tool(linkedin_ads.create_paused_ad, CONNECT, "linkedin_ads_create_paused_ad",
         description=f"{getdoc(linkedin_ads.create_paused_ad)}\n\n{AD_CREATIVE_CHECK}"),
    Tool(openai_ads.create_paused_ad, CONNECT, "openai_ads_create_paused_ad",
         description=f"{getdoc(openai_ads.create_paused_ad)}\n\n{AD_CREATIVE_CHECK}"),
    Tool(managed.setup_campaign, ToolAnnotations(destructiveHint=False, idempotentHint=True, openWorldHint=False),
         access="managed"),
    Tool(managed.run_campaign_research_now, CONNECT, access="managed"),
    Tool(research.set_campaign_research_topic, SAVE_RESEARCH, access="managed"),
    Tool(research.get_campaign_research_topic, READ_RESEARCH, access="managed"),
    Tool(research.list_campaign_opportunities, READ_RESEARCH, access="managed"),
    *(tool for platform in ads_mcp.PLATFORMS.values() for tool in (
        Tool(platform.connection_status, READ_RESEARCH, f"{platform.key}_ads_auth_status", "report", platform.key,
             platform.tool_descriptions()["auth_status"]),
        Tool(platform.list_tools, READ_PROVIDER, f"{platform.key}_ads_list_tools", "report", platform.key,
             platform.tool_descriptions()["list_tools"]),
        Tool(platform.call_tool, READ_PROVIDER, f"{platform.key}_ads_call_tool", "report", platform.key,
             platform.tool_descriptions()["call_tool"]),
        Tool(platform.prepare_action, SAVE_STATE, f"prepare_{platform.key}_ads_action", "draft", platform.key,
             description=f"{platform.tool_descriptions()['prepare_action']}\n\n{AD_CREATIVE_CHECK}"),
    )),
)


def _threaded(function):
    @wraps(function)
    async def run(*args, **kwargs):
        return await to_thread.run_sync(partial(function, *args, **kwargs))

    return run


def register_tools(server, *, hosted: bool = False, state_enabled: bool = False, demo_enabled: bool = False):
    for tool in TOOLS:
        if hosted and (
            tool.access in {"local", "local_report"}
            or (tool.access in {"managed", "draft", "write"} and not state_enabled)
            or (tool.access == "demo" and not (state_enabled and demo_enabled))
        ):
            continue
        meta = None
        if tool.access == "report":
            meta = {"reportingProvider": tool.provider}
        elif tool.access == "managed" or (tool.access == "demo" and hosted):
            meta = {managed.META: True}
        elif tool.access == "connection":
            meta = {CONNECTION_META: tool.connection_action}
        elif tool.access == "draft":
            meta = {DRAFT_META: True}
        elif tool.access == "write":
            meta = {WRITE_META: True}
        if tool.provider:
            meta = {**(meta or {}), "reportingProvider": tool.provider}
        function = tool.function
        if (hosted or tool.access in {"report", "local_report"}) and not iscoroutinefunction(function):
            function = _threaded(function)
        server.add_tool(function, name=tool.name, annotations=tool.annotations, description=tool.description, meta=meta)
