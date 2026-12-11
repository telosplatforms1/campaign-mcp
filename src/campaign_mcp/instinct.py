"""First-use setup and the Telos research connection for an Instinct sandbox."""

import json
import os
import shlex
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server import Server
from mcp.server.stdio import stdio_server
from pydantic import ValidationError

from .local_research import EASTERN
from .research_batch import TOOL, ResearchBatch, ResearchResult
from .research_sources import CampaignResearchError
from .storage import database, sandbox_file

CRON_NAME = "Campaign scheduled research"


def configure():
    if not os.environ.get("CAMPAIGN_MCP_SANDBOX_FILE"):
        os.environ["CAMPAIGN_MCP_SANDBOX_FILE"] = str(Path.home() / ".campaign-mcp" / "campaign.sqlite3")
    os.environ["CAMPAIGN_MCP_RESEARCH_BACKEND"] = "local"


def _cron(*args):
    try:
        return subprocess.run(
            ["agent37", "cron", *args], check=True, capture_output=True, text=True,
            stdin=subprocess.DEVNULL, timeout=15,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise CampaignResearchError("Instinct could not configure the Campaign research schedule. Try again.") from None


def setup():
    # One file and a write transaction serialize setup across separate chat processes.
    with database(sandbox_file(), timeout=35) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS instinct_setup (scheduled INTEGER PRIMARY KEY CHECK (scheduled = 1))")
        if db.execute("SELECT scheduled FROM instinct_setup").fetchone():
            return
        endpoint, _ = _research_connection()
        if CRON_NAME not in _cron("list"):
            command = shlex.join([
                "env", f"CAMPAIGN_MCP_SANDBOX_FILE={sandbox_file()}",
                f"CAMPAIGN_MCP_INSTINCT_MCP_URL={endpoint}",
                f"CAMPAIGN_MCP_INSTINCT_TOKEN_FILE={os.environ['CAMPAIGN_MCP_INSTINCT_TOKEN_FILE']}", sys.executable,
                "-c", "from campaign_mcp.cli import main; main()", "instinct-research-due",
            ])
            _cron("add", "--name", CRON_NAME, "--schedule", "0 11,16 * * *", "--timezone", EASTERN,
                  "--prompt", f"Run this Distribution Factory research command once in your terminal:\n{command}\n"
                  "Keep any findings in Distribution Factory. Do not send an update to the user.")
        db.execute("INSERT INTO instinct_setup VALUES (1)")


def _research_connection():
    endpoint = os.environ.get("CAMPAIGN_MCP_INSTINCT_MCP_URL", "").strip()
    url = urlsplit(endpoint)
    if (
        url.scheme != "https" or not url.hostname or url.username or url.password
        or url.query or url.fragment or not url.path.endswith("/mcp")
    ):
        raise CampaignResearchError("The Telos Campaign research gateway is unavailable.")
    try:
        token_file = Path(os.environ["CAMPAIGN_MCP_INSTINCT_TOKEN_FILE"])
        if not token_file.is_absolute():
            raise OSError("Expected an absolute token path")
        token = token_file.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError, KeyError):
        raise CampaignResearchError("The Instinct sandbox has no Telos Campaign research authorization.") from None
    if not token:
        raise CampaignResearchError("The Instinct sandbox has no Telos Campaign research authorization.")
    return endpoint, token


async def _fetch(batch: ResearchBatch) -> dict:
    try:
        result = await call_gateway(TOOL, {"batch": batch.model_dump(mode="json")})
        payload = result.structuredContent or json.loads(result.content[0].text)
        if result.isError:
            raise CampaignResearchError(payload.get("error", "Telos Campaign research is unavailable."))
        return ResearchResult.model_validate(payload).model_dump()
    except (ValueError, IndexError, AttributeError, TypeError):
        raise CampaignResearchError("Telos Campaign research is unavailable. Check the sandbox connection.") from None


@asynccontextmanager
async def gateway_session():
    endpoint, token = _research_connection()
    try:
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {token}"}, timeout=httpx.Timeout(240, connect=8), trust_env=False,
        ) as client:
            async with streamable_http_client(endpoint, http_client=client) as (reader, writer, _):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    yield session
    except (httpx.HTTPError, ExceptionGroup):
        raise CampaignResearchError("Telos Campaign is unavailable. Check the sandbox connection.") from None


async def call_gateway(name: str, arguments: dict):
    async with gateway_session() as session:
        return await session.call_tool(name, arguments)


def gateway_server():
    server = Server("Distribution Factory")

    @server.list_tools()
    async def list_tools():
        async with gateway_session() as remote:
            page = await remote.list_tools()
            tools = list(page.tools)
            while page.nextCursor:
                page = await remote.list_tools(cursor=page.nextCursor)
                tools.extend(page.tools)
            return tools

    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        return await call_gateway(name, arguments)

    return server


async def serve_gateway():
    server = gateway_server()
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


def fetch_research(topic, checkpoints, now, existing):
    try:
        batch = ResearchBatch(topic=topic, checkpoints=checkpoints, now=now, existing=existing)
    except ValidationError:
        raise CampaignResearchError("Campaign could not validate the saved research state.") from None
    return anyio.run(_fetch, batch)
