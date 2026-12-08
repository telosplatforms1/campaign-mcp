import base64
import hashlib
import os
import tempfile
import unittest
from time import time
from unittest.mock import patch

from campaign_mcp import connections, oauth, x_ads


class XSignInTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": home}, clear=True))

    def test_standalone_uses_registered_app_and_verifier(self):
        scopes = x_ads.WRITE_SCOPES
        callback = "http://127.0.0.1:8765/x/callback"
        grant = oauth.Grant("example", time() + 300, scopes, "refresh")
        with patch.object(oauth, "await_authorization", return_value=("code", callback)) as consent, \
             patch.object(oauth, "exchange_code", return_value=grant) as exchange, \
             patch.object(x_ads, "discover_tools", return_value=["example"]):
            self.assertEqual(x_ads.login(write=True)["status"], "connected")
        params = consent.call_args.args[1]
        fields = exchange.call_args.args[1]
        self.assertEqual(params["client_id"], x_ads.PUBLIC_CLIENT_ID)
        self.assertEqual(params["scope"].split(), list(scopes))
        self.assertNotIn("client_secret", fields)
        digest = hashlib.sha256(fields["code_verifier"].encode()).digest()
        self.assertEqual(params["code_challenge"], base64.urlsafe_b64encode(digest).decode().rstrip("="))
        self.assertEqual(oauth.load_grant("x", x_ads.LOGIN), grant)

    def test_rotated_token_is_persisted(self):
        oauth.save_grant("x", oauth.Grant("old", time() - 5, x_ads.READ_SCOPES, "old-refresh"))
        new = oauth.Grant("new", time() + 300, x_ads.READ_SCOPES, "rotated")
        with patch.object(oauth, "exchange_code", return_value=new) as exchange:
            self.assertEqual(oauth.load_grant("x", x_ads.LOGIN), new)
            self.assertEqual(oauth.load_grant("x", x_ads.LOGIN), new)
            exchange.assert_called_once()
        self.assertEqual(exchange.call_args.args[1]["refresh_token"], "old-refresh")

    def test_standalone_connection_instructions(self):
        result = connections.connect_ad_accounts(["x"], write=True)
        self.assertIn("login --provider x --write", result["connections"]["x"]["message"])
