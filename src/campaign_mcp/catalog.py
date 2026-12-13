"""Canonical Distribution Factory tool definitions for local and hosted clients."""

import json
from dataclasses import dataclass
from functools import partial, wraps
from inspect import getdoc, iscoroutinefunction
from typing import Callable, Literal

from anyio import to_thread
from mcp.server.fastmcp import Image
from mcp.types import ToolAnnotations

from . import ad_creation, ad_results, ads_mcp, board_server, boards, connections, conversion_tracking, designs, drafts, google, linkedin, linkedin_ads, managed, media, openai_ads, reddit, research, sample_ads, summary

CONNECTION_META = "campaignConnection"
DRAFT_META = "campaignDraft"
WRITE_META = "campaignWrite"
APPROVE_TOOL = "approve_ad_revision"

REPLY_STYLE = (
    "Keep replies short. Lead with the result in one sentence. Do not narrate tool calls or repeat tool "
    "output. Summarize each saved document in at most three bullets and give its path instead of pasting it. "
    "Show a full table or document only when the user asks. Ask one question at a time, with each option "
    "on one short line. Keep a warm, positive tone: frame gaps and competitor strengths as opportunities and "
    "never criticize the user's site or product, while staying accurate."
)

EXISTING_CONNECTORS = (
    "Before asking to connect ad accounts, check which ad platforms already have tools from other connectors "
    "in this client. Say in one line which are already connected and use those for reports and account "
    "details. Offer to connect only the missing platforms, plus any platform where the user wants to create "
    "ads or change budgets, because those changes go through Distribution Factory's approval flow. If every "
    "platform they use is connected and they only want reports, skip the connect step."
)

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

CREATIVE_DIRECTION = (
    "Take the wedge and the ICP, for the audience and targeting, from HYPOTHESIS.md, never rely on anything it marks disproven, and take the brand type, tone, topics and themes from BRAND.md, both in get_brand_profile, "
    "and all styling from DESIGN.md. Use "
    "the DESIGN.md fonts in every ad, slide and landing page, with no other font for a campaign; if it does not "
    "confirm a font, ask for it. Follow "
    "the Direction section of BRAND.md over its defaults, and the user's request for this campaign over both. "
    "When the user sets a lasting preference, save it in that Direction section with save_brand_profile and replace."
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

KEEP_HYPOTHESES_CURRENT = (
    "HYPOTHESIS.md is the brand's living list of what it assumes and what it has learned. Whenever ad results, research or "
    "the user bring evidence about one of its hypotheses, update it in the same reply with save_brand_profile and replace. When the "
    "evidence meets the result agreed for it in advance, mark it proven or disproven with the numbers and date, and tell "
    "the user in one line so they can correct it. When there is no agreed result, the evidence is mixed, or you cannot tell whether it counts, "
    "add the evidence, keep the status and ask. Then carry the change through: revise the ICP and the hypotheses that depend on it, and update the lines of "
    "CLIENTS.md, BRAND.md and RESEARCH.md it contradicts, keeping the Direction section."
)

KEEP_PROGRESS = (
    "Keep PROGRESS.md current with save_brand_profile and replace: update it as soon as the user makes a choice, declines something or a step finishes, so "
    "a later chat can continue from there. Do not announce it. A saved approval covers only the exact version "
    "it names, and publishing, creating ads or spending money always needs a fresh yes in the current chat."
)

WEDGE_CONVERSATION = (
    "A wedge is one buyer, problem and offer to win first, before selling everything else. Treat each one as a hypothesis: a "
    "guess to prove or drop, not a decision. Work it out by talking, one short question at a time. "
    "Let the user think out loud, follow what they say rather than a script, and say back what you heard in their words. "
    "Start from what is known: HYPOTHESIS.md, the audit, past ad results. When these point to a wedge, "
    "open with it in two or three short lines (who, the problem they have now, what to lead with, why they would pick it over the "
    "closest competitor) and ask what rings true and what does not. When they support several about equally, or none, "
    "say so in one line and ask which buyer to explore, with up to three options. "
    "Then ask only what is still unclear, such as who bought fastest and why, what they used before, what made "
    "them look now, who decides and pays, and who was a poor fit. Fill in the ICP from the answers and leave the rest open rather than asking about every line. Ask for a real customer or conversation behind a claim, and "
    "say plainly when something is still a guess. If the user already has a clear wedge, or wants to stop talking, skip to the test. "
    "Once the user has said something worth keeping, save the wedge in HYPOTHESIS.md as an idea and update it as it takes shape, and say once that it is kept. "
    "When the wedge is clear, propose the smallest test of it: where to reach that buyer, the message, the one "
    "number to watch, the result that would prove or disprove it, and when to decide or how much to spend first. Use the user's own "
    "numbers for the target; if there are none, suggest one and say it is a guess. Read the whole test back in a few short lines "
    "and ask the user to accept or change it. Mark it testing in HYPOTHESIS.md as save_brand_profile describes only after they agree, together with the other assumptions it and the audit rest on. "
    "Offer to keep other wedges that came up as ideas."
)


def find_wedge(idea: str = "") -> str:
    """Talk through who to win first and keep the brand's hypotheses current. Use it when the user wants to find, change or review a wedge, or asks what is assumed, proven or disproven."""
    idea = idea.strip()
    start = f"Start from the user's idea: {json.dumps(idea, ensure_ascii=False)}. " if idea else ""
    return (
        f"{REPLY_STYLE}\n\n"
        "1. Identify the brand from the request, the project or the saved brands that get_brand_profile lists without a brand, and ask only if it is still unclear. Call get_brand_profile with its website's domain. "
        "Without an audit, offer to read their website for one, but carry on from what the user tells you if they decline.\n"
        "2. If HYPOTHESIS.md exists, add its ICP section if it has none, call compare_ad_results by wedge and check what else is new since it was last updated. "
        f"{KEEP_HYPOTHESES_CURRENT} Show in one line each what is testing, with its number so far against its target, "
        "and what was newly proven or disproven. If the user only wanted a review, stop there and suggest the "
        "untested assumption that would hurt most if it were wrong as the next test.\n"
        f"3. {start}If HYPOTHESIS.md has an idea still being discussed, continue from what is open. {WEDGE_CONVERSATION}\n"
        "4. Give the path, then offer to start a campaign for the test with the campaign tool, or to explore another wedge. "
        f"{KEEP_PROGRESS} "
        "Saving a test never creates an ad or spends money."
    )


def get_started(website: str = "") -> str:
    """Start Distribution Factory, or continue a returning user's saved work. Call it first in a chat, before asking the user anything."""
    website = website.strip()
    ask = (
        f"use the website supplied by the user: {json.dumps(website, ensure_ascii=False)}. "
        "Ask for permission to read it and wait for their answer."
        if website else
        "ask for their marketing website and, in the same question, for permission to read it. Wait for their answer."
    )
    return (
        f"{REPLY_STYLE}\n\n"
        "1. Before asking anything, call get_brand_profile without a brand to look for saved work. When there is some for "
        "the website or brand the user named, or they named none, welcome them back. With several brands and none named, ask which one. "
        "Then read that brand's get_brand_profile and get_brand_design, say in at most three short lines what is done and what is "
        "unfinished, and offer to continue with the next step in PROGRESS.md, or without one the first unfinished step below. "
        "If they asked for something specific, do that instead. Do not ask for the website, or to read it, unless part of the audit is "
        "missing or they want a refresh; never repeat a question they answered or something they declined.\n"
        "2. With no saved work, welcome the user in one sentence: Distribution Factory audits their website, then plans campaigns, "
        f"ad graphics, landing pages and paused ads, with their approval at each step. Then {ask} "
        "Use the site's domain name as the brand identifier.\n"
        "3. Audit the site and save whichever of PRODUCT.md, CLIENTS.md, COMPETITION.md and BRAND.md are "
        "missing, separately, plus any missing DESIGN.md, as save_brand_profile describes. Summarize each in at "
        "most three bullets, including where the brand stands against competitors, and give the paths. Offer "
        "the full comparison table.\n"
        f"4. Agree the wedge. If HYPOTHESIS.md already has one marked testing or proven, use it. Otherwise: {WEDGE_CONVERSATION}\n"
        "5. If RESEARCH.md is missing or its topics do not fit the wedges marked testing or proven, save it now. "
        "Show the topics it still marks suggested as a short numbered list and ask which to track. Call "
        "set_campaign_research_topic once for each topic the user picks, then save RESEARCH.md again with "
        "replace, marking those topics tracking. Say in one line that tracked topics are searched daily at "
        "11 AM and 4 PM Eastern. On a local install, also say that fetching results needs XAI_API_KEY and "
        "PERPLEXITY_API_KEY in its environment; the hosted Distribution Factory needs neither. If they pick "
        "none, go on.\n"
        "6. Call ad_connections and look for other connectors in this client that read ads. If any ad account can "
        "already be read, name the platforms and offer to read their past ads. Otherwise ask whether they have run ads "
        "before. Either way, say they can paste results or share an export from any ad platform, with each ad's "
        "headline, views, clicks, spend and signups or sales where they have them; this needs no connected account. "
        "Save them with save_ad_results, call compare_ad_results by tagline and by hook, and show a short "
        "table of the best and worst taglines with their numbers and verdicts. Update the "
        "What worked section of BRAND.md, then ask the user to correct any label and give any wording "
        "save_ad_results listed as missing. If they have no past ads, go on.\n"
        f"7. Ask the user to connect their ad accounts so campaigns and reports use real data. {EXISTING_CONNECTORS} "
        "For platforms still to connect, call connect_ad_accounts and follow what it returns. When it returns "
        "steps for the user's own platform apps, lead with them: everything runs and stays on the user's "
        "machine, with no Telos account. Then mention its telos_option in one line as an optional shortcut "
        "that skips registering developer apps. When it returns browser sign-in links, show them. Wait for "
        "the user. Once an account is readable, save its previous ads and results per ad with "
        "save_ad_results, compare them again, and update BRAND.md. Call check_conversion_tracking and say in one "
        "line per platform whether signups or sales are being counted and what is missing. Then, or if they decline, "
        "offer to start a campaign with the campaign tool.\n\n"
        f"{KEEP_PROGRESS}"
    )


def campaign(topic: str = "") -> str:
    """Start a guided campaign. Pass the topic if the user has already provided it."""
    topic = topic.strip()
    kickoff = (
        f"Use the topic supplied by the user. {json.dumps(topic, ensure_ascii=False)}"
        if topic else "Unless they are continuing a campaign, ask the user what topic it should cover and wait for their answer."
    )
    return (
        "First call get_brand_profile, without a brand if the user has not named one. If PROGRESS.md has an unfinished campaign that fits the request, "
        "say in one line where it stands and offer to continue from its next step or start a new one. "
        "When continuing, reopen what it names, such as the board, page or files, and redo only what cannot be found.\n"
        f"{kickoff}\n"
        f"{KEEP_PROGRESS}\n\n"
        "Follow these steps in order. Reuse details the user has already supplied and keep each question concise.\n"
        f"1. Identify the advertiser from the request or the project. Ask if it is unclear. {CREATIVE_REFERENCE_CHECK} "
        "Read the advertiser's audit with get_brand_profile and use it for the hook, the audience and the "
        "landing page. If there is no audit, offer to audit their marketing website with save_brand_profile "
        "in the same question as any missing references. If HYPOTHESIS.md has one wedge marked testing or proven, say in one line that the "
        "campaign tests or builds on it; if several, ask which one; if none, offer to find one with find_wedge, and go on if they decline. "
        f"{CREATIVE_DIRECTION} Then agree the tagline before any picture. Offer three to five short "
        "taglines, each with a different hook rather than a rewording, and the past ad, page or document it builds "
        "on. First call compare_ad_results by hook and by tagline when it is available. Recommend and put first a tagline "
        "that builds on a hook or past tagline marked better than the rest, giving its numbers, and never recommend one "
        "marked worse. Without such a verdict, recommend the one closest to the brand's defaults. Make at least one tagline try a hook the "
        "brand has not used. Show words only and do not "
        "describe pictures yet. Use only claims and prices the sources support, and none that a document lists "
        "under Uncertainties until the user confirms it. Ask the user to pick one, edit it or write their own, and "
        "wait. If the user already gave the tagline, use it as written.\n"
        "2. Ask which ad platform or platforms the campaign should target. Use their selection for "
        "the graphics. Ask about an ad format only when the choice affects the creative.\n"
        "3. For slides, first show a storyboard: the chosen tagline on the first slide, one point on each slide "
        "after it, and a close with the call to action. Give each slide's exact words and one line on its picture, "
        "keep the number of slides within the placement's limits, and wait for approval before making any slide. "
        "Generate the graphics from the verified brand references and the chosen tagline. Choose the picture from the "
        "tagline alone: one subject that acts out what it says, so someone could guess the message without the words. "
        "If the same picture would suit a different tagline, choose another. A scene DESIGN.md describes from past ads "
        "is not a subject to reuse unless the user asks for it; take only its colors, light and type. Say in one line "
        "what the picture shows and how it fits the tagline. Make one picture first, show it with the "
        "tagline in place, and wait for the user to accept it before making other sizes or slides. Make images with the "
        "host's own image tool. When it has none, make them with Telos through create_media, and make every "
        "generated video with create_media, after the user agrees to the estimated cost. Without a Telos key, "
        "ask for image files or clips, or use a still image for a video and say it is a still. When list_placements is available, call it first and agree on the placements for the "
        "selected platforms. A campaign rarely needs every platform or every format, so make only the ones the "
        "user plans to launch. Size each graphic and its copy to their limits. Import each "
        "file that create_media did not already save, save them all with save_creative_board, and give the link from "
        "open_creative_board so the user can see every placement, edit it and approve it. The page does "
        "not say which placements are preview only, so name those and say they are for the user to post. Then call "
        "wait_for_board_review, and call it again while the review is unfinished, so the work continues by itself "
        "when the user is done. When items are marked changes_requested, revise them, keep the user's own edits, "
        "save the board and wait again. When every launching item is approved, go straight to step 4. Items marked skipped are not "
        "launching: do not revise, replace or wait for them, and leave them out of later ads. When those tools or a "
        "browser are unavailable, show the actual graphics in the conversation, labeled by platform. Either way, "
        "wait for explicit approval of the displayed graphics, on the board or in the conversation, before "
        "building the campaign landing page. This approval never authorizes creating an ad.\n"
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
    connection_action: Literal["begin", "status", "list", "disconnect"] | None = None


READ_PROVIDER = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=True)
READ_LOCAL = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
READ_RESEARCH = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
SAVE_STATE = ToolAnnotations(destructiveHint=False, openWorldHint=False)
SAVE_RESEARCH = ToolAnnotations(destructiveHint=False, idempotentHint=True, openWorldHint=True)
START_CAMPAIGN = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False)
CONNECT = ToolAnnotations(destructiveHint=False, openWorldHint=True)
DISCONNECT = ToolAnnotations(destructiveHint=True, idempotentHint=True, openWorldHint=False)

TOOLS = (
    Tool(get_started, START_CAMPAIGN, access="managed"),
    Tool(find_wedge, START_CAMPAIGN, access="managed"),
    Tool(campaign, START_CAMPAIGN, access="managed"),
    Tool(connections.connect_ad_accounts, CONNECT, access="connection", connection_action="begin"),
    Tool(complete_ad_sign_in, CONNECT, access="connection", connection_action="status"),
    Tool(connections.ad_connections, READ_LOCAL, access="connection", connection_action="list"),
    Tool(connections.disconnect_ad_account, DISCONNECT, access="connection", connection_action="disconnect"),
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
    Tool(conversion_tracking.check_conversion_tracking, READ_PROVIDER, access="report"),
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
    Tool(designs.get_brand_profile, START_CAMPAIGN, access="managed"),
    Tool(designs.save_brand_profile, SAVE_STATE, access="managed"),
    Tool(ad_results.save_ad_results, SAVE_STATE, access="managed"),
    Tool(ad_results.compare_ad_results, START_CAMPAIGN, access="managed"),
    Tool(designs.load_landing_page_skill, SAVE_RESEARCH, access="managed"),
    Tool(drafts.prepare_ad, SAVE_STATE, "prepare_ad", "draft",
         description=f"{getdoc(drafts.prepare_ad)}\n\n{AD_CREATIVE_CHECK}"),
    Tool(boards.list_placements, READ_LOCAL),
    Tool(media.list_media_models, READ_PROVIDER),
    Tool(media.create_media, CONNECT, description=f"{getdoc(media.create_media)}\n\n{AD_CREATIVE_CHECK}"),
    Tool(media.wait_for_media, CONNECT),
    Tool(boards.save_creative_board, SAVE_STATE, description=f"{getdoc(boards.save_creative_board)}\n\n{AD_CREATIVE_CHECK}"),
    Tool(boards.get_creative_board, READ_LOCAL),
    Tool(boards.wait_for_board_review, READ_LOCAL),
    Tool(board_server.open_creative_board, ToolAnnotations(destructiveHint=False, idempotentHint=True, openWorldHint=False)),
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
