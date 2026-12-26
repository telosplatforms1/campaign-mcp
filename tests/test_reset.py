import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from campaign_mcp import connector_store, distribution, oauth, telos, test_profiles


class ResetTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.home / "normal"),
            "GOOGLE_APPLICATION_CREDENTIALS": "real", "CAMPAIGN_MCP_TELOS_API_KEY": "real",
            "CAMPAIGN_MCP_REPORTING_ONLY": "1", "OPENAI_ADS_API_KEY": "real"}, clear=True))

    def test_reset_repeat_restore(self):
        site = "example.com"
        distribution.setup_approach(site, "telos")
        normal = connector_store._service("google")
        oauth.credential_path("telos").write_text("original")
        test_profiles.reset(status=True)
        self.assertIsNone(test_profiles.selected())
        test_profiles.reset()
        first = test_profiles.selected()
        with patch.dict(os.environ):
            test_profiles.activate()
            self.assertNotEqual(normal, connector_store._service("google"))
            self.assertIsNone(distribution.setup_approach(site))
            self.assertFalse(oauth.credential_path("telos").exists())
            for key in ("GOOGLE_APPLICATION_CREDENTIALS", "CAMPAIGN_MCP_TELOS_API_KEY", "OPENAI_ADS_API_KEY"):
                self.assertNotIn(key, os.environ)
            self.assertEqual(os.environ["CAMPAIGN_MCP_REPORTING_ONLY"], "1")
            with patch.object(telos, "_cli_root", side_effect=AssertionError):
                self.assertIsNone(telos._cli_headers(ValueError, "read"))
            distribution.setup_approach(site, "open_source")
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.home / "other")}):
            test_profiles.activate()
            self.assertEqual(distribution.setup_approach(site), "open_source")
        test_profiles.reset()
        with patch.dict(os.environ):
            test_profiles.activate()
            self.assertNotEqual(first, test_profiles.selected())
            self.assertIsNone(distribution.setup_approach(site))
        test_profiles.reset(restore=True)
        test_profiles.activate()
        self.assertTrue(first.exists())
        self.assertEqual(distribution.setup_approach(site), "telos")
        self.assertEqual(oauth.credential_path("telos").read_text(), "original")
        self.assertEqual(os.environ["OPENAI_ADS_API_KEY"], "real")

    def test_invalid_selection_does_not_fall_back_to_normal(self):
        test_profiles.reset()
        (test_profiles.selected().parent / "active.json").write_text('"../normal"')
        with self.assertRaises(ValueError):
            test_profiles.activate()
        test_profiles.reset(restore=True)
        self.assertIsNone(test_profiles.selected())


def test_two_connected_clients_follow_reset_and_restore(tmp_path, monkeypatch):
    import asyncio
    import sys
    from contextlib import AsyncExitStack
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "normal"))
    params = StdioServerParameters(command=sys.executable, env=dict(os.environ),
        args=["-c", "from campaign_mcp.cli import main; main()", "serve"])

    async def check():
        async with AsyncExitStack() as stack:
            async def connect():
                streams = await stack.enter_async_context(stdio_client(params))
                client = await stack.enter_async_context(ClientSession(*streams))
                await client.initialize()
                return client

            first, second = await connect(), await connect()
            async def save(site):
                result = await first.call_tool("save_brand_profile", {
                    "brand": site, "document": "PROGRESS.md", "content": "Older work"})
                assert not result.isError, result

            async def brands(client):
                result = await client.call_tool("get_brand_profile", {})
                assert not result.isError, result
                return result.content[0].text

            await save("normal.example")
            assert "normal.example" in await brands(second)
            for site in ("first.example", "second.example"):
                if site == "first.example":
                    test_profiles.reset()
                else:
                    result = await second.call_tool("reset_distribution_factory", {})
                    assert not result.isError
                for client in (first, second):
                    assert ".example" not in await brands(client)
                await save(site)
                assert site in await brands(second)
            test_profiles.reset(restore=True)
            for client in (first, second):
                result = await brands(client)
                assert "normal.example" in result and "second.example" not in result

    asyncio.run(asyncio.wait_for(check(), 45))
