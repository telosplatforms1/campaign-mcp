import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from campaign_mcp import catalog, designs, onboarding
from campaign_mcp.storage import use_campaign_file


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME":str(self.folder)}))

    def audit(self, key):
        for doc in onboarding.AUDIT[:-1]:
            designs.save_brand_profile(key, doc, "Example")
        designs.save_brand_design(key, "Example")

    def test_campaign_first_runs_onboarding(self):
        for site in ("telosplatforms.com", "https://www.TelosPlatforms.com/products?ref=1"):
            result = catalog.campaign(f"I own a business called {site} lets get this marketing starte")
            self.assertIn("Brand key: telosplatforms.com", result)
            self.assertIn(onboarding.PUBLIC_SITE, result)
            self.assertNotIn("4. Build the accompanying landing page", result)
        self.assertTrue(catalog.campaign().startswith("Welcome"))
        self.assertTrue(catalog.get_started().startswith("Welcome"))

    def test_website_reply_starts_free_audit(self):
        initial = catalog.get_started()
        self.assertIn("Ask only for the marketing website URL", initial)
        self.assertNotIn("permission to read", initial)
        for tool in (catalog.get_started, catalog.campaign):
            for site in ("telosplatforms.com", "https://telosplatforms.com/pricing"):
                prompt = tool(website=site)
                self.assertIn("call audit_website immediately", prompt)
                self.assertIn("without asking for confirmation", prompt)
                self.assertNotIn("offer a one-time", prompt.lower())
                self.assertNotIn("Only when the user requests an audit", prompt)
                self.assertIn("never enable monitoring", prompt)
                self.assertIn("declines browsing", prompt)
                self.assertNotIn("permission to read", prompt)
                self.assertNotIn("wait for consent", prompt.lower())
                self.assertNotIn("approval at each step", prompt)
                self.assertIn("connect_ad_accounts", prompt)

    def test_ad_reviews_default_only_for_unfinished_sites(self):
        self.assertNotIn(onboarding.AD_HISTORY, catalog.get_started())
        for choice in ("telos", "open_source"):
            site = choice.replace("_", "-") + ".example"
            for partial in (False, True):
                if partial:
                    designs.save_brand_profile(site, "PRODUCT.md", "Saved")
                for prompt in (catalog.get_started(site, approach=choice), catalog.campaign(website=site)):
                    self.assertIn("complete both ad reviews in this turn", prompt)
                    self.assertIn("call open_creative_board() with no arguments", prompt)
                    self.assertIn("Open Distribution Factory dashboard", prompt)
                    self.assertIn("same final reply as the report", prompt)
                    self.assertIn("discovery_report and compare_ad_results", prompt)
                    self.assertIn("accounts already selected for this brand", prompt)
                    self.assertIn("without sign-in", prompt)
                    self.assertIn("three closest competitors", prompt)
                    self.assertLess(prompt.index("search_competitor_history"), prompt.index("find_competitor_ads"))
                    self.assertNotIn("Only for requested competitor ad research", prompt)
            for doc in onboarding.AUDIT[1:-1]:
                designs.save_brand_profile(site, doc, "Saved")
            designs.save_brand_design(site, "Saved")
            self.assertNotIn(onboarding.AD_HISTORY, catalog.get_started(site, approach=choice))

    def test_setup_choice_then_domain(self):
        for choice in ("telos", "open_source"):
            initial = catalog.get_started(approach=choice)
            self.assertIn("Ask only for the marketing website URL", initial)
            prompt = catalog.get_started("example.com", approach=choice)
            self.assertIn("Setup preference: " + choice, prompt)
            self.assertIn(onboarding.PUBLIC_SITE, prompt.splitlines()[0])
            self.assertNotIn("Website setup does not start research", prompt)
            self.assertIn("No paid checks until approved", prompt)
        self.audit("example.com")
        resume = catalog.get_started("example.com")
        self.assertTrue(resume.startswith("Resume example.com"))
        self.assertNotIn(onboarding.PUBLIC_SITE, resume)

    def test_partial_and_returning(self):
        self.audit("example.com")
        research = catalog.campaign("new launch")
        self.assertIn("record_campaign_research", research)
        self.assertNotIn("4. Build the accompanying landing page", research)
        self.assertIn("4. Build the accompanying landing page", catalog._campaign_plan("new launch"))
        self.assertTrue(catalog.campaign(website="https://www.example.com/").startswith("Resume example.com"))
        self.assertTrue(catalog.campaign("for other.com").startswith("Welcome"))
        designs.save_brand_profile("other.com", "PRODUCT.md", "Test")
        self.assertTrue(catalog.campaign().startswith("Ask which"))
        partial = catalog.campaign(website="other.com").splitlines()[0]
        self.assertIn("partial audit", partial)
        self.assertIn(onboarding.PUBLIC_SITE, partial)
        self.assertIn("CLIENTS.md", partial)
        self.assertNotIn("PRODUCT.md", partial)
        self.assertNotIn("example.com", partial)

    def test_two_hosted_owners(self):
        with use_campaign_file(self.folder / "one.sqlite"):
            self.audit("example.com")
            self.assertEqual(onboarding.current().action,"resume")
        with use_campaign_file(self.folder / "two.sqlite"):
            self.assertEqual(onboarding.current().action,"new")
            self.assertTrue(catalog.campaign().startswith("Welcome"))

    def test_keys(self):
        for invalid in ("../example", "/etc/passwd", "https://a@b", ".hidden", "..", "a..b"):
            with self.assertRaises(ValueError):
                designs.get_brand_profile(invalid)
        self.assertEqual(designs.get_brand_profile("https://Example.com/p")["brand"],"example.com")
