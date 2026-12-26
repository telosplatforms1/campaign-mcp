import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

from campaign_mcp import catalog, media
from campaign_mcp.cli import server
from campaign_mcp.reporting_http import create_app
from tests_support import campaign_profile


STAGES = {"video-director", "cinematography", "video-prompt-engineering",
          "motion-design", "video-editing", "video-qa"}


class VideoSkills(unittest.IsolatedAsyncioTestCase):
    async def test_every_stage_is_bundled_and_available_without_generation(self):
        campaign_profile(self)
        self.assertEqual(set(catalog.VIDEO_STAGES), STAGES)
        guide = catalog.load_writing_skill("video-ad-creative/SKILL.md")
        with patch.object(media, "_client", side_effect=AssertionError("paid API during planning")):
            for stage in STAGES:
                path = f"{stage}/SKILL.md"
                self.assertIn(path, guide)
                self.assertIn(path, server.instructions)
                local = await server.call_tool("load_writing_skill", {"document": path})
                self.assertIn(f"name: {stage}\n", local[0][0].text)
        for path in ("video-editing/../video-qa/SKILL.md", "video-qa/notes.md"):
            with self.assertRaises(ValueError):
                catalog.load_writing_skill(path)

    async def test_hosted_owners_get_same_guides_without_server_credentials(self):
        root = campaign_profile(self)
        key = "test-service-key" * 3
        app = create_app(key, state_root=root)
        headers = {"authorization": f"Bearer {key}", "accept": "application/json, text/event-stream",
                   "mcp-protocol-version": "2025-06-18"}
        async with app.app.router.lifespan_context(app.app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                         headers=headers) as client:
                async def rpc(method, params, extra=None):
                    response = await client.post("/mcp", headers=extra or {}, json={
                        "jsonrpc": "2.0", "id": 1, "method": method, "params": params})
                    return response.json()["result"]

                tools = {t["name"]: t for t in (await rpc("tools/list", {}))["tools"]}
                self.assertNotIn("create_media", tools)
                for stage in STAGES:
                    path = f"{stage}/SKILL.md"
                    self.assertIn(path, tools["load_writing_skill"]["description"])
                    args = {"name": "load_writing_skill", "arguments": {"document": path}}
                    self.assertTrue((await rpc("tools/call", args))["isError"])
                    result = await rpc("tools/call", args, {"x-campaign-owner": str(uuid4())})
                    self.assertEqual(result["content"][0]["text"], catalog.load_writing_skill(path))
