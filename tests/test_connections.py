import json
import os
import tempfile
import unittest
from time import time
from unittest.mock import patch

from campaign_mcp import connections, oauth, reddit


class SelfHostedSignInTests(unittest.TestCase):
    def setUp(self):
        config = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": config}, clear=True))

    def test_every_platform_gets_own_app_steps_or_the_hosted_route(self):
        links = connections.connect_ad_accounts()["connections"]
        self.assertEqual(set(links), {"google", "reddit", "linkedin", "x", "meta", "openai", "tiktok"})
        for key, item in links.items():
            self.assertIn("Connectors → Open source", item["message"])
            self.assertEqual(item["guide"]["provider"], key)
            self.assertTrue(item["guide"]["links"][0]["url"].startswith("https://"))
        read_only = connections.connect_ad_accounts(["linkedin"], read_only=True)
        self.assertTrue(read_only["connections"]["linkedin"]["read_only"])
        self.assertIn("LINKEDIN_CLIENT_ID", links["linkedin"]["guide"]["fields"])
        self.assertIn("META_ADS_CLIENT_ID", links["meta"]["guide"]["fields"])
        self.assertIn("automatically", links["tiktok"]["guide"]["steps"][0])
        self.assertNotIn("login --provider", json.dumps(links))
        self.assertTrue(read_only["telos_option"]["sign_in_url"].endswith("/read-only"))
        self.assertTrue(connections.connect_ad_accounts()["telos_option"]["sign_in_url"].endswith("/read-only"))
        option = connections.connect_ad_accounts(read_only=False)["telos_option"]
        self.assertRegex(option["sign_in_url"], r"^http://127\.0\.0\.1:\d+/sign-in$")
        self.assertEqual(option, connections.connect_ad_accounts(read_only=False)["telos_option"])

    def test_saved_sign_ins_are_listed_and_disconnected(self):
        oauth.save_private_json(oauth.credential_path("reddit"), {
            "access_token": "secret", "expires_at": time() - 60, "scopes": ["adsread"], "refresh_token": "r"})
        oauth.save_private_json(oauth.credential_path("linkedin"), {
            "access_token": "secret", "expires_at": time() + 3600, "scopes": ["r_ads"]})
        listed = {row["platform"]: row for row in connections.ad_connections()["connections"]}
        self.assertEqual(listed["reddit"]["status"], "connected")
        self.assertTrue(listed["reddit"]["renews_automatically"])
        self.assertEqual(listed["linkedin"]["status"], "expiring")
        self.assertEqual(listed["x"]["status"], "not_connected")
        self.assertEqual(listed["google"]["status"], "managed_outside")
        self.assertNotIn("secret", json.dumps(listed))
        self.assertEqual(connections.disconnect_ad_account("reddit")["status"], "disconnected")
        self.assertFalse(oauth.credential_path("reddit").exists())
        self.assertEqual(connections.disconnect_ad_account("reddit")["status"], "not_connected")

    def test_grants_issued_by_telos_are_not_used_locally(self):
        path = oauth.credential_path("reddit")
        oauth.save_private_json(path, {"access_token": "telos-token", "expires_at": time() + 900,
                                       "scopes": ["adsread"], "issuer": "https://api.example.com/api/campaign-mcp"})
        with self.assertRaises(oauth.GrantUnavailable) as error:
            oauth.load_grant("reddit", reddit.LOGIN_COMMAND)
        self.assertEqual(error.exception.status, "signed_out")
        self.assertEqual(connections.complete_ad_sign_in(["reddit"])["connections"]["reddit"]["status"], "signed_out")

    def test_own_app_grant_is_used(self):
        grant = oauth.Grant("own-token", time() + 900, ("adsread",))
        oauth.save_grant("reddit", grant)
        self.assertEqual(oauth.load_grant("reddit", reddit.LOGIN_COMMAND), grant)
