import base64
from contextlib import asynccontextmanager
from types import SimpleNamespace
from time import time
import json
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest

from campaign_mcp import google, oauth
from campaign_mcp import instinct
from campaign_mcp.reporting_http import create_app
from mcp import types
from mcp.shared.memory import create_connected_server_and_client_session


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_only_the_owner_can_create_the_current_browser_approved_ad(tmp_path):
    key = "test-key-" * 4
    app = create_app(key, state_root=tmp_path)
    owner, other = str(uuid4()), str(uuid4())
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR6YAAAAASUVORK5CYII="
    headers = {
        "Authorization": f"Bearer {key}",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-06-18",
        "X-Campaign-Owner": owner,
    }
    grant = {"google": {"access_token": "fixture", "expires_at": time() + 600, "scopes": ["ads"]}}
    headers["X-Campaign-Grants"] = base64.urlsafe_b64encode(json.dumps(grant).encode()).decode()

    def create(draft_id, revision, *, validate_only):
        assert oauth.load_grant("google", "test").access_token == "fixture"
        assert not validate_only
        return {"ad_status": "PAUSED"}

    async with app.app.router.lifespan_context(app.app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
    ) as client:
        async def call(name, arguments, actor=owner):
            response = await client.post("/mcp", headers={**headers, "X-Campaign-Owner": actor}, json={
                "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments},
            })
            result = response.json()["result"]
            if not result.get("isError") and "structuredContent" not in result:
                result["structuredContent"] = json.loads(result["content"][0]["text"])
            return result

        image = (await call("upload_ad_image", {"upload_id": "test", "content_base64": png}))["structuredContent"]["image_id"]
        proposal = {
            "brief": {"image_id": image, "headline": "Test offer", "description": "Ad copy",
                      "destination_url": "https://example.com", "countries": ["CA"], "audience": "Developers", "hook": "ease"},
            "platforms": {"google": {"account_id": "123", "account_name": "Example", "format": "display",
                         "placement": {"action": "new_campaign", "campaign_name": "Example"}, "audience": {}}},
        }
        draft = (await call("prepare_ad", proposal))["structuredContent"]
        exact = {"draft_id": draft["draft_id"], "revision": draft["revision"]}
        write = {**exact, "provider": "google"}
        approval = {**exact, "platforms": ["google"]}
        with patch.object(google, "create_paused_ad", side_effect=create) as provider:
            assert (await call("create_approved_ad", write))["isError"]
            assert (await call("approve_ad_revision", approval, other))["isError"]
            assert (await call("list_ad_drafts", {}, other))["structuredContent"]["drafts"] == []
            provider.assert_not_called()

            approved = (await call("approve_ad_revision", approval))["structuredContent"]
            assert approved["approved_platforms"] == ["google"]
            assert (await call("create_approved_ad", write))["structuredContent"] == {"ad_status": "PAUSED"}
            provider.assert_called_once_with(draft["draft_id"], draft["revision"], validate_only=False)

            proposal["brief"]["headline"] = "New offer"
            revised = (await call("prepare_ad", {**proposal, "draft_id": draft["draft_id"],
                                                 "expected_revision": draft["revision"]}))["structuredContent"]
            assert revised["approved_platforms"] == []
            assert (await call("approve_ad_revision", approval))["isError"]
            assert (await call("create_approved_ad", write))["isError"]
            assert provider.call_count == 1


@pytest.mark.anyio
async def test_instinct_discovers_and_calls_the_hosts_tools(monkeypatch):
    arguments = {"draft_id": "test", "revision": "approved", "provider": "reddit"}
    tool = types.Tool(name="create_approved_ad", inputSchema={"type": "object"})

    class Endpoint:
        async def list_tools(self, cursor=None):
            if cursor is None:
                return SimpleNamespace(tools=[], nextCursor="next")
            assert cursor == "next"
            return SimpleNamespace(tools=[tool], nextCursor=None)

        async def call_tool(self, name, payload):
            assert name == tool.name and payload == arguments
            return types.CallToolResult(content=[], structuredContent={"status": "PAUSED"})

    @asynccontextmanager
    async def upstream():
        yield Endpoint()

    monkeypatch.setattr(instinct, "gateway_session", upstream)
    async with create_connected_server_and_client_session(instinct.gateway_server()) as client:
        assert (await client.list_tools()).tools == [tool]
        result = await client.call_tool(tool.name, arguments)
        assert result.structuredContent == {"status": "PAUSED"}
