"""Authenticated service entry point for hosted read-only reporting."""

import base64
import hmac
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from time import time
from uuid import UUID

import anyio
import uvicorn
from anyio import to_thread
from mcp import types
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.responses import Response

from . import campaign_research, managed, shared_auth
from .ads_mcp import AdsMCPError
from . import connector_guides
from .catalog import APPROVE_TOOL, ONBOARDING, ROAS_POLICY, VIDEO_DIRECTION, CONNECTION_META, DRAFT_META, WRITE_META, register_tools
from .credential_context import ReportingAccessDenied, use_grants
from .designs import BUILD_DESIGN_TOOL, BuildDesign, DesignSkillError, get_campaign_build_design
from .drafts import DraftError, Platform, approve_ad, change_hosted_draft
from .google import GoogleAdsError
from .linkedin_ads import LinkedInAdsError
from .oauth import Grant, GrantUnavailable
from .openai_ads import OpenAIAdsError
from .reddit import RedditAdsError
from .research_batch import TOOL, ResearchBatch, ResearchResult, run_campaign_research_batch
from .research_sources import CampaignResearchError
from .storage import managed_file, use_campaign_file


class ReportingServer(FastMCP):
    async def call_tool(self, name, arguments):
        policy = {}
        for item in await self.list_tools():
            if item.name != name:
                continue
            policy = item.meta or {}
            needs_owner = name == APPROVE_TOOL or any(policy.get(key) for key in (managed.META, DRAFT_META, WRITE_META))
            if policy.get(CONNECTION_META) or (needs_owner and not managed_file()):
                return types.CallToolResult(
                    content=[types.TextContent(type="text", text="Use this tool through the authorized Telos gateway.")],
                    isError=True,
                )
            break
        try:
            if managed_file():
                campaign_research.before_tool(name, arguments or {})
            started = campaign_research.check_start(name, arguments or {}) if managed_file() else None
            result = await super().call_tool(name, arguments)
            if started:
                campaign_research.checked(name, arguments, result, started)
            return result
        except campaign_research.ResearchRequired as error:
            return types.CallToolResult(content=[types.TextContent(type="text", text=str(error))], isError=True)
        except ToolError as error:
            cause = error.__cause__
            if name in campaign_research.REVIEW_TOOLS and isinstance(cause, ValueError):
                payload = {"error_code": "research_incomplete", "error": str(cause)}
            elif isinstance(cause, GrantUnavailable):
                payload = {"error_code": cause.status, "error": "Reconnect this ad platform to continue."}
            elif isinstance(cause, ReportingAccessDenied):
                payload = {"error_code": cause.status, "error": str(cause)}
            elif isinstance(cause, CampaignResearchError):
                payload = {"error_code": "research_unavailable", "error": str(cause)}
            elif isinstance(cause, DraftError):
                payload = {"error_code": "campaign_draft_error", "error": str(cause)}
            elif isinstance(cause, (RedditAdsError, AdsMCPError, OpenAIAdsError)):
                payload = {"error_code": cause.status, "error": str(cause)}
            elif isinstance(cause, (GoogleAdsError, LinkedInAdsError)) and policy.get(WRITE_META):
                payload = {"error_code": "ad_creation_failed", "error": str(cause)}
            elif isinstance(cause, DesignSkillError):
                payload = {"error_code": "campaign_skill_unavailable", "error": str(cause)}
            else:
                payload = {"error_code": "report_failed", "error": "The provider could not return this report. Check the arguments and account access."}
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=json.dumps(payload))],
                structuredContent=payload, isError=True,
            )


class ReportingCredentials:
    def __init__(self, app, key: str, state_root: Path | None):
        self.app = app
        self.authorization = f"Bearer {key}".encode()
        self.state_root = state_root

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        if not hmac.compare_digest(headers.get("authorization", "").encode(), self.authorization):
            await Response(status_code=401)(scope, receive, send)
            return
        try:
            owner = headers.get("x-campaign-owner")
            owner_path = managed.owner_file(self.state_root, UUID(owner)) if owner and self.state_root else None
            raw = headers.get("x-campaign-grants", "e30=")
            payload = json.loads(base64.urlsafe_b64decode(raw))
            grants = {
                provider: Grant(access_token=grant["access_token"], expires_at=grant["expires_at"],
                                scopes=tuple(grant["scopes"]), allow_write=grant.get("allow_write") is True)
                for provider, grant in payload.items()
                if provider in (*shared_auth.PROVIDERS, "microsoft") and grant["expires_at"] > time()
            }
        except (AttributeError, ValueError, KeyError, TypeError):
            await Response(status_code=400)(scope, receive, send)
            return
        with use_grants(grants), use_campaign_file(owner_path):
            await self.app(scope, receive, send)


def create_app(key: str, *, enable_research: bool = False, enable_demo: bool = False, state_root: Path | None = None):
    if len(key) < 32:
        raise ValueError("CAMPAIGN_REPORTING_SERVICE_KEY must contain at least 32 characters.")
    server = ReportingServer(
        "Campaign Reporting",
        instructions=campaign_research.ROUTING + ONBOARDING + ROAS_POLICY + " " + connector_guides.INSTRUCTIONS
        + (" " + VIDEO_DIRECTION if state_root is not None else ""),
        stateless_http=True,
        json_response=True,
        # The HTTP interface is server-to-server and requires a service credential.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    register_tools(server, hosted=True, state_enabled=state_root is not None, demo_enabled=enable_demo)

    if state_root is not None:
        # Private handoff from verified Galileo DM events. No public catalog metadata.
        from .haro_slack import handle_thread
        async def df_haro_thread(thread: str, action: str, replacement: str = "") -> dict:
            return await to_thread.run_sync(handle_thread, thread, action, replacement)

        server.add_tool(df_haro_thread)

        async def build_design(brand: str | None = None) -> BuildDesign:
            return await to_thread.run_sync(get_campaign_build_design, brand)

        # Internal handoff. No public catalog metadata.
        server.add_tool(build_design, name=BUILD_DESIGN_TOOL, annotations=types.ToolAnnotations(readOnlyHint=True))

        async def approve(draft_id: str, revision: str, platforms: list[Platform], approve_paid_launch: bool = False) -> dict:
            def commit():
                with change_hosted_draft():
                    return approve_ad(draft_id, revision, platforms, approve_paid_launch=approve_paid_launch)
            return await to_thread.run_sync(commit)

        # Only the signed-in Telos browser review invokes this private tool.
        server.add_tool(approve, name=APPROVE_TOOL)

    async def run_research(batch: ResearchBatch) -> ResearchResult:
        return ResearchResult.model_validate(await to_thread.run_sync(run_campaign_research_batch, batch))

    if enable_research:
        server.add_tool(run_research, name=TOOL, annotations=types.ToolAnnotations(readOnlyHint=False))

    app = server.streamable_http_app()
    if state_root:
        state_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        base_lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def lifespan(application):
            async with base_lifespan(application), anyio.create_task_group() as tasks:
                tasks.start_soon(managed.scheduler, state_root)
                try:
                    yield
                finally:
                    tasks.cancel_scope.cancel()

        app.router.lifespan_context = lifespan

    return ReportingCredentials(app, key, state_root)


def serve():
    mount = os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
    app = create_app(
        os.environ.get("CAMPAIGN_REPORTING_SERVICE_KEY", ""),
        enable_research=os.getenv("CAMPAIGN_INSTINCT_RESEARCH_ENABLED") == "1",
        enable_demo=os.getenv("RAILWAY_ENVIRONMENT_NAME") == "staging",
        state_root=Path(mount) / "campaign" if mount else None,
    )
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), access_log=False)
