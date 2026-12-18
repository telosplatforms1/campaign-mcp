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

    def test_website_reply_does_not_authorize_research(self):
        initial = catalog.get_started()
        self.assertIn("Ask only for the marketing website URL", initial)
        self.assertNotIn("permission to read", initial)
        for tool in (catalog.get_started, catalog.campaign):
            for site in ("telosplatforms.com", "https://telosplatforms.com/pricing"):
                prompt = tool(website=site)
                self.assertIn("A domain alone is setup information", prompt)
                self.assertNotIn("Read the public marketing site immediately", prompt)
                self.assertIn("declines browsing", prompt)
                self.assertNotIn("permission to read", prompt)
                self.assertNotIn("wait for consent", prompt.lower())
                self.assertNotIn("approval at each step", prompt)
                self.assertIn("connect_ad_accounts", prompt)

    def test_partial_and_returning(self):
        self.audit("example.com")
        self.assertIn("4. Build the accompanying landing page", catalog.campaign("new launch"))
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
