import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

from campaign_mcp import credential_context, storage, telos


class TelosAccountTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            telos.KEY_ENV: "", "CAMPAIGN_MCP_TELOS_URL": telos.DEFAULT_ORIGIN,
            "CAMPAIGN_MCP_SANDBOX_FILE": "",
        }))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.lookup = self.enterContext(patch.object(telos, "_cli_root", return_value=self.root))
        self.get = self.enterContext(patch.object(httpx, "get"))
        self.identity = {"user_id": str(uuid4()), "workspace_id": str(uuid4()), "scopes": ["inference:write"]}
        self.select("first")
        self.answer()

    def select(self, token):
        profile = {**self.identity, "scopes": "account:read inference:write"}
        account = self.root / "account.json"
        account.write_text(json.dumps(profile))
        account.chmod(0o600)
        directory = self.root / "workspaces" / profile["workspace_id"]
        directory.mkdir(parents=True)
        self.file = directory / hashlib.sha256(profile["scopes"].encode()).hexdigest()
        self.file.write_text(token)
        self.file.chmod(0o600)

    def answer(self, status=200):
        self.get.return_value = httpx.Response(status, json=self.identity,
                                               request=httpx.Request("GET", telos.API_ORIGIN + "/v1/me"))

    def account(self):
        return telos.account(RuntimeError, "media", "inference:write")

    def test_switch_and_logout_are_immediate(self):
        self.assertEqual(self.account(), (telos.API_ORIGIN, {"Authorization": "Bearer first"}))
        self.get.assert_called_once_with(telos.API_ORIGIN + "/v1/me", headers={"Authorization": "Bearer first"},
                                         timeout=10, follow_redirects=False, trust_env=False)
        self.identity["workspace_id"] = str(uuid4())
        self.select("second")
        self.answer()
        self.assertEqual(self.account()[1]["Authorization"], "Bearer second")
        (self.root / "account.json").unlink()
        with self.assertRaisesRegex(RuntimeError, "telos account login"):
            self.account()

    def test_wrong_user_workspace_scope_or_revoked(self):
        for field in ("user_id", "workspace_id", "scopes"):
            with patch.dict(self.identity, {field: [] if field == "scopes" else str(uuid4())}):
                self.answer()
                with self.assertRaisesRegex(RuntimeError, "login --scope inference:write"):
                    self.account()
        self.answer(401)
        with self.assertRaisesRegex(RuntimeError, "login"):
            self.account()

    def test_explicit_key_wins(self):
        os.environ[telos.KEY_ENV] = "explicit"
        self.assertEqual(self.account(), (telos.DEFAULT_ORIGIN, {"Authorization": "Bearer explicit"}))
        self.lookup.assert_not_called()

    def test_no_local_credentials_for_custom_urls_sandboxes_or_hosted_requests(self):
        for context in (patch.dict(os.environ, {"CAMPAIGN_MCP_TELOS_URL": "https://other.example"}),
                        storage.use_campaign_file(self.root / "sandbox.db"), credential_context.use_grants({})):
            with context, self.assertRaises(RuntimeError):
                self.account()
        self.lookup.assert_not_called()
        self.get.assert_not_called()

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_unsafe_file(self):
        self.file.chmod(0o644)
        with self.assertRaisesRegex(RuntimeError, "private"):
            self.account()
        self.get.assert_not_called()

    def test_insufficient_research_grant_does_not_use_inference_token(self):
        with self.assertRaisesRegex(RuntimeError, "automations:read"):
            telos.account(RuntimeError, "research", "automations:read")
        self.get.assert_not_called()
