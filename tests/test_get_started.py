import asyncio
import unittest

from campaign_mcp.cli import server


class GetStartedTests(unittest.TestCase):
    def setUp(self):
        from tests_support import campaign_profile
        campaign_profile(self)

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
        self.assertLess(given.index("find_competitor_ads"), given.index("4. Get them signed in"))
        self.assertIn("Never infer no ads from a failed lookup", given)
        self.assertIn("Use your browser for each open_in_browser task", given)
        self.assertIn("BRAND.md", given)
        self.assertIn("RESEARCH.md", given)
        self.assertIn("HYPOTHESIS.md", given)
        self.assertLess(given.index("Past campaigns"), given.index("Agree the wedge"))
        self.assertLess(given.index("Agree the wedge"), given.index("set_campaign_research_topic"))
        self.assertIn("connect_ad_accounts", given)
        self.assertIn("already have tools from other connectors", given)
        self.assertIn("only that platform's steps", given)
        self.assertIn("sign in through Telos", given)
        self.assertIn("currently unavailable on Telos", given)
        self.assertIn("separately from sign-in options", given)

    def test_find_wedge_is_a_prompt_and_tool_that_takes_an_idea(self):
        self.assertIn("find_wedge", {tool.name for tool in asyncio.run(server.list_tools())})
        steps = asyncio.run(server.get_prompt("find_wedge", {"idea": "agencies"})).messages[0].content.text
        self.assertIn('"agencies"', steps)
        self.assertIn("only after they agree", steps)

    def test_paid_ad_plan_is_the_default_after_positioning(self):
        from campaign_mcp import catalog, designs, onboarding
        site = "example.com"
        new = catalog.get_started(site)
        incomplete = catalog.campaign("initial test", website=site)
        for doc in onboarding.AUDIT[:-1]:
            designs.save_brand_profile(site, doc, "Saved")
        designs.save_brand_design(site, "Saved")
        resume = catalog.campaign(website=site)
        for steps in (new, incomplete, resume, catalog.find_wedge("AI startup founders reducing cost")):
            self.assertIn("Default to paid ads", steps)
            self.assertIn("Never ask the user to choose between outreach and ads", steps)
            self.assertNotIn("propose the smallest test", steps)
            self.assertIn("Never treat historical spend as a budget", steps)
            self.assertLess(steps.index("Refresh discovery_report for this brand"), steps.index("call propose_hook_experiment"))
            self.assertLess(steps.index("total ad budget and currency"), steps.index("call propose_hook_experiment"))
            self.assertIn("two distinct hook ideas", steps)
            self.assertIn("never authorizes ad creation", steps)
        self.assertLess(new.index("call propose_hook_experiment"), new.index("set_campaign_research_topic"))
        self.assertIn("reuse the chosen platforms", resume)
