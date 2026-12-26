import base64
import hashlib
import os
import tempfile
import unittest
from contextlib import asynccontextmanager
from time import time
from types import SimpleNamespace
from unittest.mock import patch

from mcp import types

from campaign_mcp import ad_creation, ads_mcp, connections, drafts, oauth

TIKTOK = ads_mcp.PLATFORMS["tiktok"]
X = ads_mcp.PLATFORMS["x"]
META = ads_mcp.PLATFORMS["meta"]
SERVER = {
    "authorization_endpoint": "https://example.com/authorize",
    "token_endpoint": "https://example.com/token",
}


class SignInTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": home}, clear=True))

    def test_tiktok_registers_once_and_uses_pkce_without_app_secret(self):
        callback = "http://127.0.0.1:8765/tiktok/callback"
        grant = oauth.Grant("example", time() + 300, TIKTOK.read_scopes, "refresh")
        server = {**SERVER, "registration_endpoint": "https://example.com/register"}
        with (patch.object(TIKTOK, "authorization_server", return_value=server),
              patch.object(ads_mcp.httpx, "post") as register,
              patch.object(oauth, "await_authorization", return_value=("code", callback)) as consent,
              patch.object(oauth, "exchange_code", return_value=grant) as exchange,
              patch.object(TIKTOK, "discover_tools", return_value=["example"])):
            register.return_value.json.return_value = {"client_id": "registered", "redirect_uris": [callback],
                                                       "token_endpoint_auth_method": "none"}
            for write in (False, True):
                self.assertEqual(TIKTOK.login(write=write)["status"], "connected")
                self.assertEqual(TIKTOK._grant().allow_write, write)
            register.assert_called_once()
            self.assertEqual(register.call_args.kwargs["json"]["redirect_uris"], [callback])
            fields = exchange.call_args.args[1]
            self.assertEqual(fields["client_id"], "registered")
            self.assertNotIn("client_secret", fields)
            self.assertEqual(consent.call_args.args[1]["scope"], "mcp:tt4b")
            self.assertEqual(consent.call_args.args[1]["code_challenge"], oauth.pkce_challenge(fields["code_verifier"]))
            self.assertTrue(TIKTOK.refresh(TIKTOK._grant()).allow_write)

    def test_x_needs_the_advertisers_own_app(self):
        with patch.object(X, "authorization_server") as discovery, self.assertRaises(oauth.SignInError) as error:
            X.login()
        discovery.assert_not_called()
        self.assertIn("X_ADS_CLIENT_ID", str(error.exception))

    def test_x_uses_own_app_and_verifier(self):
        os.environ["X_ADS_CLIENT_ID"] = "own-x-app"
        callback = "http://127.0.0.1:8765/x/callback"
        grant = oauth.Grant("example", time() + 300, X.write_scopes, "refresh")
        with patch.object(oauth, "await_authorization", return_value=("code", callback)) as consent, \
             patch.object(oauth, "exchange_code", return_value=grant) as exchange, \
             patch.object(X, "authorization_server", return_value=SERVER), \
             patch.object(X, "discover_tools", return_value=["example"]):
            self.assertEqual(X.login(write=True)["status"], "connected")
        params = consent.call_args.args[1]
        fields = exchange.call_args.args[1]
        self.assertEqual(consent.call_args.args[0], SERVER["authorization_endpoint"])
        self.assertEqual(params["client_id"], "own-x-app")
        self.assertEqual(params["scope"].split(), list(X.write_scopes))
        self.assertNotIn("client_secret", fields)
        digest = hashlib.sha256(fields["code_verifier"].encode()).digest()
        self.assertEqual(params["code_challenge"], base64.urlsafe_b64encode(digest).decode().rstrip("="))
        self.assertEqual(oauth.load_grant("x", X.login_command), grant)

    def test_meta_uses_own_public_app_without_a_secret(self):
        with patch.object(META, "authorization_server") as discovery, self.assertRaises(oauth.SignInError):
            META.login(write=True)
        discovery.assert_not_called()
        os.environ["META_ADS_CLIENT_ID"] = "own-meta-app"
        callback = "http://127.0.0.1:8765/meta/callback"
        grant = oauth.Grant("example", time() + 3600, META.write_scopes)
        with patch.object(oauth, "await_authorization", return_value=("code", callback)) as consent, \
             patch.object(oauth, "exchange_code", return_value=grant) as exchange, \
             patch.object(META, "authorization_server", return_value=SERVER), \
             patch.object(META, "discover_tools", return_value=["example"]):
            self.assertEqual(META.login(write=True)["status"], "connected")
        self.assertEqual(consent.call_args.args[1]["client_id"], "own-meta-app")
        self.assertEqual(consent.call_args.kwargs["path"], "/meta/callback")
        self.assertNotIn("client_secret", exchange.call_args.args[1])

    def test_rotated_token_is_persisted(self):
        os.environ["X_ADS_CLIENT_ID"] = "own-x-app"
        oauth.save_grant("x", oauth.Grant("old", time() - 5, X.read_scopes, "old-refresh"))
        new = oauth.Grant("new", time() + 300, X.read_scopes, "rotated")
        with patch.object(oauth, "exchange_code", return_value=new) as exchange, \
             patch.object(X, "authorization_server", return_value=SERVER):
            self.assertEqual(oauth.load_grant("x", X.login_command), new)
            self.assertEqual(oauth.load_grant("x", X.login_command), new)
            exchange.assert_called_once()
        self.assertEqual(exchange.call_args.args[1]["refresh_token"], "old-refresh")

    def test_expired_meta_sign_in_asks_for_a_new_login(self):
        oauth.save_grant("meta", oauth.Grant("old", time() - 5, META.read_scopes))
        self.assertEqual(META.connection_status()["status"], "expired")

    def test_device_sign_in_instructions_for_x(self):
        result = connections.connect_ad_accounts(["x"])["connections"]
        self.assertIn("Connectors → Open source → X Ads", result["x"]["message"])
        self.assertIn("X_ADS_CLIENT_ID", result["x"]["guide"]["fields"])
        self.assertEqual(result["x"]["guide"]["callback"], "http://127.0.0.1:8765/x/callback")


class FakeSession:
    def __init__(self):
        self.calls = []
        self.write_tool = "create_campaign"

    async def list_tools(self, cursor=None):
        return SimpleNamespace(nextCursor=None, tools=[
            types.Tool(name="list_campaigns", inputSchema={"type": "object"},
                       annotations=types.ToolAnnotations(readOnlyHint=True)),
            types.Tool(name=self.write_tool, inputSchema={"type": "object"}),
        ])

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return types.CallToolResult(content=[types.TextContent(type="text", text=name)])


class PlatformToolTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": home}, clear=True))
        self.session = FakeSession()

    def connect(self, platform):
        oauth.save_grant(platform.key, oauth.Grant("token", time() + 600, platform.write_scopes, "refresh"))

        @asynccontextmanager
        async def session(grant):
            self.assertEqual(grant.access_token, "token")
            yield self.session

        self.enterContext(patch.object(platform, "_session", session))

    def test_tools_without_a_read_only_annotation_need_approval(self):
        for platform in ads_mcp.PLATFORMS.values():
            with self.subTest(platform.key):
                self.session.calls.clear()
                self.connect(platform)
                tools = {tool["name"]: tool["read_only"] for tool in platform.list_tools()["tools"]}
                self.assertEqual(tools, {"list_campaigns": True, "create_campaign": False})
                result = platform.call_tool("list_campaigns", {"account_id": "a"})
                self.assertEqual(result["content"][0]["text"], "list_campaigns")
                with self.assertRaises(ads_mcp.AdsMCPError):
                    platform.call_tool("create_campaign", {})
                self.assertEqual(self.session.calls, [("list_campaigns", {"account_id": "a"})])

    def test_tiktok_read_only_cannot_execute_even_an_approved_change(self):
        self.connect(TIKTOK)
        draft = TIKTOK.prepare_action("create_campaign", {"status": "PAUSED"})
        ident, revision = draft["draft_id"], draft["revision"]
        drafts.approve_ad(ident, revision, ["tiktok"])
        with self.assertRaises(ads_mcp.AdsMCPError):
            ad_creation.create_approved_ad(ident, revision, "tiktok")
        self.assertEqual(self.session.calls, [])
        oauth.save_grant("tiktok", oauth.Grant("token", time() + 600, TIKTOK.write_scopes, allow_write=True))
        ad_creation.create_approved_ad(ident, revision, "tiktok")
        with self.assertRaises(drafts.DraftError):
            ad_creation.create_approved_ad(ident, revision, "tiktok")
        self.assertEqual(self.session.calls, [("create_campaign", {"status": "PAUSED"})])

    def test_meta_paused_only_tools_require_exact_one_time_approval(self):
        self.connect(META)
        for tool, fields in (
            ("ads_create_campaign", {"campaign_name": "DF", "objective": "OUTCOME_TRAFFIC",
                                     "buying_type": "AUCTION", "campaign_lifetime_budget": 7000}),
            ("ads_create_ad_set", {"campaign_id": "10", "ad_set_name": "Feed", "billing_event": "IMPRESSIONS",
                                   "optimization_goal": "LANDING_PAGE_VIEWS", "targeting": "{}"}),
            ("ads_create_creative", {"page_id": "12", "cards": [{"image_hash": "a"}, {"image_hash": "b"}]}),
            ("ads_creative_upload_media", {"upload_source": "LOCAL"}),
            ("ads_create_ad", {"ad_set_id": "11", "ad_name": "Carousel", "creative": '{"creative_id":"12"}'}),
        ):
            with self.subTest(tool=tool):
                self.session.calls.clear()
                self.session.write_tool = tool
                args = {"ad_account_id": "123", **fields}
                draft = drafts.save_proposal("meta", {"tool": tool, "arguments": args})
                ident, rev = draft["draft_id"], draft["revision"]
                with self.assertRaises(drafts.DraftError):
                    ad_creation.create_approved_ad(ident, rev, "meta")
                drafts.approve_ad(ident, rev, ["meta"])
                with self.assertRaises(drafts.DraftError):
                    ad_creation.create_approved_ad(ident, "outdated", "meta")
                self.assertEqual(self.session.calls, [])
                ad_creation.create_approved_ad(ident, rev, "meta")
                with self.assertRaises(drafts.DraftError):
                    ad_creation.create_approved_ad(ident, rev, "meta")
                self.assertEqual(self.session.calls, [(tool, args)])

    def test_meta_paused_adapter_rejects_activation_and_other_providers(self):
        for platform, tool, extra in (
            ("meta", "ads_activate_entity", {}),
            ("meta", "ads_create_ad", {"status": "ACTIVE"}),
            ("meta", "ads_create_campaign", {"activate": True}),
            ("meta", "ads_create_ad_set", {"campaign_spec": {"status": "ACTIVE"}}),
            ("x", "ads_create_campaign", {}),
        ):
            proposal = {"tool": tool, "arguments": {"ad_account_id": "123", **extra}}
            draft = drafts.save_proposal(platform, proposal)
            ident, rev = draft["draft_id"], draft["revision"]
            drafts.approve_ad(ident, rev, [platform])
            with self.assertRaises(drafts.DraftError):
                ad_creation.create_approved_ad(ident, rev, platform)
            self.assertEqual(drafts.get_preview(ident)["approved_platforms"], [platform])

    def test_an_approved_change_runs_once_with_the_saved_arguments(self):
        self.connect(META)
        arguments = {"account_id": "a", "name": "Launch", "status": "PAUSED"}
        draft = META.prepare_action("create_campaign", arguments, "proof")
        self.assertEqual(self.session.calls, [])
        with self.assertRaises(ads_mcp.AdsMCPError):
            META.prepare_action("list_campaigns", {})
        with self.assertRaises(drafts.DraftError):
            ad_creation.create_approved_ad(draft["draft_id"], draft["revision"], "meta")

        drafts.approve_ad(draft["draft_id"], draft["revision"], ["meta"])
        with self.assertRaises(drafts.DraftError):
            ad_creation.create_approved_ad(draft["draft_id"], draft["revision"], "x")
        ad_creation.create_approved_ad(draft["draft_id"], draft["revision"], "meta")
        self.assertEqual(self.session.calls, [("create_campaign", arguments)])
        with self.assertRaises(drafts.DraftError):
            ad_creation.create_approved_ad(draft["draft_id"], draft["revision"], "meta")
        listed = drafts.list_ad_drafts()["drafts"][0]
        self.assertEqual((listed["headline"], listed["hook"]), ("create_campaign", "proof"))

    def test_an_approved_x_name_edit_does_not_touch_delivery(self):
        self.connect(X)
        self.session.write_tool = "update_campaign"
        edit = {"account_id": "a", "campaign_id": "c", "name": "Savings"}
        draft = X.prepare_action("update_campaign", edit)
        ident, revision = draft["draft_id"], draft["revision"]
        with self.assertRaises(drafts.DraftError):
            ad_creation.create_approved_ad(ident, revision, "x")

        drafts.approve_ad(ident, revision, ["x"])
        ad_creation.create_approved_ad(ident, revision, "x")
        self.assertEqual(self.session.calls, [("update_campaign", edit)])

        for field, value in {"entity_status": "PAUSED", "funding_instrument_id": "other"}.items():
            draft = X.prepare_action("update_campaign", {**edit, field: value})
            ident, revision = draft["draft_id"], draft["revision"]
            drafts.approve_ad(ident, revision, ["x"])
            with self.assertRaisesRegex(drafts.DraftError, "reviewed campaign"):
                ad_creation.create_approved_ad(ident, revision, "x")
        self.assertEqual(self.session.calls, [("update_campaign", edit)])
