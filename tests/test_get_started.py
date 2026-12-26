import asyncio
import unittest
from unittest.mock import patch

from campaign_mcp.cli import server


class GetStartedTests(unittest.TestCase):
    def setUp(self):
        from tests_support import campaign_profile
        self.profile = campaign_profile(self)

    def test_start_routes_only_local_sessions_to_the_web_app(self):
        from campaign_mcp import catalog, telos_sign_in
        from campaign_mcp.storage import use_campaign_file
        with patch.object(telos_sign_in, "link") as link:
            tools = {t.name for t in asyncio.run(server.list_tools())}
            self.assertTrue({"start_distribution_factory", "wait_for_setup"} <= tools)
            self.assertIn("start_distribution_factory", catalog.get_started())
            self.assertNotIn("start_distribution_factory", catalog.get_started(approach="open_source"))
            with use_campaign_file(self.profile / "hosted.sqlite"):
                self.assertNotIn("start_distribution_factory", catalog.get_started())
            link.assert_not_called()

    def test_launch_falls_back_to_private_url_and_isolates_sessions(self):
        from campaign_mcp import board_server, welcome
        with patch.object(board_server, "_running") as board, patch.object(
            welcome.webbrowser, "open_new_tab", side_effect=OSError
        ) as launch:
            board.welcome_link.side_effect = lambda key: f"http://127.0.0.1:1234/welcome/{key}?key=private"
            board.welcome = welcome.Welcome()
            result = welcome.start_distribution_factory()
            launch.assert_called_once_with(result["url"])
            self.assertFalse(result["opened"])
            self.assertIn("/welcome/" + result["session"] + "?key=", result["url"])
            self.assertIsNone(board.welcome.choice(result["session"]))
            self.assertEqual(asyncio.run(welcome.wait_for_setup("unknown"))["status"], "expired")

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
        self.assertLess(given.index("find_competitor_ads"), given.index("4. For a new user"))
        self.assertIn("Never infer no ads from a failed lookup", given)
        self.assertIn("Use your browser for each open_in_browser task", given)
        self.assertIn("BRAND.md", given)
        for area in ("Website setup", "AEO/GEO", "Content", "Competitor research", "Research signals",
                     "Backlinks", "Article inclusion", "HARO inbox", "Campaigns", "Ad drafts",
                     "Ad performance", "Connectors"):
            self.assertIn(area, given)
        self.assertIn("Do not call ad_connections", given)
        self.assertIn("No configured engine", given)
        self.assertIn("one evidence-based organic next step", given)
        self.assertNotIn("Get them signed in", given)
        self.assertNotIn("Default to paid ads", given)

    def test_explicit_campaign_keeps_paid_workflow(self):
        from campaign_mcp import catalog
        paid = catalog.campaign("plan a paid test", website="example.com")
        self.assertNotIn("Agree the wedge", paid)
        self.assertIn("record_campaign_research", paid)
        paid += catalog._campaign_plan("plan a paid test")
        self.assertLess(paid.index("Past campaigns"), paid.index("Agree the wedge"))
        self.assertLess(paid.index("Agree the wedge"), paid.index("set_campaign_research_topic"))
        for term in ("RESEARCH.md", "HYPOTHESIS.md", "connect_ad_accounts", "already have tools from other connectors",
                     "only that platform's steps", "sign in through Telos", "currently unavailable on Telos",
                     "separately from sign-in options", "after consent only"):
            self.assertIn(term, paid)

    def test_find_wedge_is_a_prompt_and_tool_that_takes_an_idea(self):
        self.assertIn("find_wedge", {tool.name for tool in asyncio.run(server.list_tools())})
        steps = asyncio.run(server.get_prompt("find_wedge", {"idea": "agencies"})).messages[0].content.text
        self.assertIn('"agencies"', steps)
        self.assertIn("only after they agree", steps)

    def test_only_paid_requests_enter_ad_planning(self):
        from campaign_mcp import catalog, designs, onboarding
        site = "example.com"
        new = catalog.get_started(site)
        incomplete = catalog.campaign("initial test", website=site)
        for doc in onboarding.AUDIT[:-1]:
            designs.save_brand_profile(site, doc, "Saved")
        designs.save_brand_design(site, "Saved")
        resume = catalog.campaign(website=site)
        self.assertNotIn("call propose_hook_experiment", new)
        for research in (incomplete, resume):
            self.assertNotIn("call propose_hook_experiment", research)
            self.assertIn("record_campaign_research", research)
        plan = catalog._campaign_plan("initial test")
        for steps in (plan, catalog.find_wedge("AI startup founders reducing cost")):
            self.assertIn("explicitly requested paid campaign", steps)
            self.assertIn("Never initiate outreach", steps)
            self.assertNotIn("propose the smallest test", steps)
            self.assertIn("Never treat historical spend as a budget", steps)
            self.assertLess(steps.index("Refresh discovery_report for this brand"), steps.index("call propose_hook_experiment"))
            self.assertLess(steps.index("total ad budget and currency"), steps.index("call propose_hook_experiment"))
            self.assertIn("two distinct hook ideas", steps)
            self.assertIn("never authorizes ad creation", steps)
        self.assertLess(plan.index("call propose_hook_experiment"), plan.index("set_campaign_research_topic"))
        self.assertIn("reuse the chosen platforms", plan)
