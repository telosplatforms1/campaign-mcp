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
        self.assertEqual(set(links), {"google", "reddit", "linkedin", "x", "meta", "openai"})
        self.assertIn("login --provider reddit in your terminal", links["reddit"]["message"])
        self.assertIn("LINKEDIN_CLIENT_ID", links["linkedin"]["message"])
        read_only = connections.connect_ad_accounts(["linkedin"], read_only=True)
        self.assertIn("login --provider linkedin --read-only", read_only["connections"]["linkedin"]["message"])
        self.assertIn("META_ADS_CLIENT_ID", links["meta"]["message"])
        self.assertNotIn("http", json.dumps(links))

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
