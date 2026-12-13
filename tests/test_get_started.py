import asyncio
import unittest

from campaign_mcp.cli import server


class GetStartedTests(unittest.TestCase):
    def test_prompt_and_tool_start_with_the_brand_audit(self):
        prompts = {prompt.name: prompt for prompt in asyncio.run(server.list_prompts())}
        self.assertEqual(prompts["get_started"].title, "Get started")
        self.assertIn("get_started", {tool.name for tool in asyncio.run(server.list_tools())})

        asked = asyncio.run(server.get_prompt("get_started", {})).messages[0].content.text
        self.assertIn("ask for their marketing website", asked)
        self.assertLess(asked.index("get_brand_profile without a brand"), asked.index("ask for their marketing website"))
        given = asyncio.run(server.get_prompt("get_started", {"website": "https://example.com"})).messages[0].content.text
        self.assertIn('"https://example.com"', given)
        self.assertIn("COMPETITION.md", given)
        self.assertIn("BRAND.md", given)
        self.assertIn("RESEARCH.md", given)
        self.assertIn("HYPOTHESIS.md", given)
        self.assertLess(given.index("Agree the wedge"), given.index("set_campaign_research_topic"))
        self.assertIn("connect_ad_accounts", given)
        self.assertIn("already have tools from other connectors", given)
        self.assertIn("lead with them", given)
        self.assertIn("optional shortcut", given)

    def test_find_wedge_is_a_prompt_and_tool_that_takes_an_idea(self):
        self.assertIn("find_wedge", {tool.name for tool in asyncio.run(server.list_tools())})
        steps = asyncio.run(server.get_prompt("find_wedge", {"idea": "agencies"})).messages[0].content.text
        self.assertIn('"agencies"', steps)
        self.assertIn("only after they agree", steps)
