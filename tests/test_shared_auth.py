import json
import os
import tempfile
import unittest
from time import time
from unittest.mock import patch

import httpx

from campaign_mcp import connections, google, linkedin, oauth, reddit, shared_auth

ORIGIN = "https://api.example.com/api/campaign-mcp"
STATE = "a" * 43
CLAIM = STATE + "." + "b" * 43


class SharedSignInTests(unittest.TestCase):
    def setUp(self):
        config = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": config, "CAMPAIGN_MCP_AUTH_URL": ORIGIN}, clear=True))
        self.post = self.enterContext(patch.object(connections, "_post", side_effect=self.reply))
        self.claims = {}
        for module in (reddit, linkedin, google):
            self.enterContext(patch.object(module, "check_access", return_value={"status": "connected"}))

    def reply(self, origin, provider, action="", *, token="", params=None):
        self.assertEqual(origin, ORIGIN)
        if action == "/claim":
            self.assertEqual(token, CLAIM)
            return self.claims.get(provider, httpx.Response(202))
        if action == "/refresh":
            self.assertEqual(token, "first")
            return httpx.Response(200, json={"access_token": "second-access", "expires_at": time() + 900,
                                              "scopes": [], "refresh_token": "second"})
        return httpx.Response(200, json={"authorization_url": f"{origin}/browser/{provider}?state={STATE}",
                                          "claim_code": CLAIM, "expires_in": 600})

    def test_telos_links_and_local_grants(self):
        links = connections.connect_ad_accounts(write=True)["connections"]
        self.assertEqual(set(links), {"google", "reddit", "linkedin", "x"})
        self.assertEqual({entry["status"] for entry in links.values()}, {"awaiting_consent"})
        self.assertNotIn(CLAIM, json.dumps(links))
        self.assertEqual(self.post.call_args.kwargs["params"]["write"], "true")
        attempts = connections.complete_ad_sign_in()["connections"]
        self.assertEqual({entry["status"] for entry in attempts.values()}, {"awaiting_consent"})
        self.claims["reddit"] = httpx.Response(200, json={"access_token": "private-access", "expires_at": time() + 900,
                                                           "scopes": ["adsread", "adsedit"], "refresh_token": "private-refresh"})
        self.claims["linkedin"] = httpx.Response(400, json={"status": "denied"})
        completed = connections.complete_ad_sign_in()["connections"]
        self.assertEqual(completed["reddit"]["status"], "connected")
        self.assertEqual(completed["linkedin"]["status"], "denied")
        self.assertEqual(completed["google"]["status"], "awaiting_consent")
        self.assertNotIn("private-", json.dumps(completed))
        self.assertEqual(oauth.load_grant("reddit", "connect_ad_accounts").access_token, "private-access")
        self.assertEqual(oauth.credential_path("reddit").stat().st_mode & 0o777, 0o600)

    def test_rejects_links_outside_the_configured_telos_endpoint(self):
        self.post.side_effect = None
        self.post.return_value = httpx.Response(200, json={"authorization_url": f"https://another.example/browser/google?state={STATE}",
                                                           "claim_code": CLAIM, "expires_in": 600})
        result = connections.connect_ad_accounts(["google"])["connections"]["google"]
        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(connections._pending("google").exists())

    def test_linkedin_reporting_is_requested_with_existing_write_options(self):
        result = connections.connect_ad_accounts(["linkedin"], linkedin_page_write=True, linkedin_reporting=True)
        self.assertEqual(result["connections"]["linkedin"]["status"], "awaiting_consent")
        self.assertEqual(self.post.call_args.kwargs["params"]["linkedin_reporting"], "true")
        pending = json.loads(connections._pending("linkedin").read_text())
        self.assertEqual(pending["scopes"], ["rw_ads", "w_organization_social", "r_ads_reporting"])

    def test_refresh_retains_the_issuer_and_scopes(self):
        scope = (shared_auth.GOOGLE_SCOPE,)
        oauth.save_grant("google", oauth.Grant("expired", time() - 1, scope, "first", ORIGIN))
        grant = oauth.load_grant("google", "connect_ad_accounts")
        self.assertEqual(grant.scopes, scope)
        self.assertEqual(grant.refresh_token, "second")
        self.assertEqual(google._headers(), {"Authorization": "Bearer second-access"})

    def test_unconfigured_installation_requests_operator_setup(self):
        os.environ.pop("CAMPAIGN_MCP_AUTH_URL")
        self.assertEqual(connections.connect_ad_accounts()["status"], "setup_required")
