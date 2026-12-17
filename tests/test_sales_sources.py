import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from mcp import types
from mcp.server.fastmcp import FastMCP
from tests_support import campaign_profile

from campaign_mcp import catalog, cli, telos_sign_in
from campaign_mcp import sales_sources as sales


class SalesLookup(IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = campaign_profile(self)
        self.app = self.folder / "My App"
        self.app.mkdir()
        (self.app / "package.json").write_text('{"dependencies":{"stripe":"1"}}')
        (self.app / "checkout.ts").write_text(
            "import Stripe from 'stripe';\n"
            "if (event.type === 'payment_intent.succeeded') save(userId, transactionId);\n"
            "posthog.capture('purchase', {gclid, utmCampaign, ad_id});\n"
            "const token = 'DO-NOT-RETURN';\n"
            "throw new Error('never execute');"
        )
        (self.app / "schema.sql").write_text(
            "create table orders (stripe_customer_id text, paid_at timestamp)"
        )
        self.brand = "store.test"
        self.enterContext(
            patch.dict(os.environ, {"CAMPAIGN_MCP_APP_ROOTS": json.dumps({self.brand: str(self.app)})})
        )
        self.row = {
            "platform": "google",
            "account": "abc",
            "ad_id": "x",
            "currency": "USD",
            "start": "2026-01-01",
            "end": "2026-01-05",
            "spend": "20",
            "source": "provider",
        }

    async def call(self, name, **kwargs):
        content, data = await cli.server.call_tool(name, {"brand": self.brand, **kwargs})
        self.assertEqual(json.loads(content[0].text), data)
        return data

    async def test_detects_leads_not_source_secrets_tests_or_symlinks(self):
        (self.app / ".env.ts").write_text("import paypal")
        (self.app / "credentials.py").write_text("import braintree")
        (self.app / "demo.test.ts").write_text("import shopify")
        (self.app / "node_modules").mkdir()
        (self.app / "node_modules/dependency.py").write_text("import paddle")
        outside = self.folder / "other"
        outside.mkdir()
        (outside / "other.py").write_text("import chargebee")
        (self.app / "linked").symlink_to(outside)
        (self.app / "linked.py").symlink_to(outside / "other.py")
        data = await self.call("discover_sales_sources")
        self.assertEqual(data["scope"], "brand_link")
        self.assertNotIn("DO-NOT-RETURN", str(data))
        self.assertNotIn(str(self.app), str(data))
        clues = data["signals"]
        self.assertEqual(set(clues["billing"]), {"stripe"})
        self.assertIn("stripe", " ".join(data["checks"]))
        self.assertEqual(clues["payments"]["payment_intent.succeeded"], {"file": "checkout.ts", "line": 2})
        self.assertIn("orders", clues["records"])
        self.assertIn("posthog", clues["analytics"])
        self.assertIn("user_id", clues["identity"])
        self.assertIn("stripe_customer_id", clues["identity"])
        self.assertEqual(set(clues["attribution"]), {"gclid", "ad_id", "utm_campaign"})

    async def test_automatic_on_import_and_return_without_changing_revenue(self):
        saved = await self.call("save_discovery_history", observations=[self.row])
        self.assertIn("stripe", saved["sales_sources"]["signals"]["billing"])
        report = await self.call("discovery_report")
        self.assertEqual(report["action"], "verify_paid_revenue")
        self.assertIsNone(report["leader"])
        self.assertEqual(report["coverage"][0]["paid_revenue_pct"], 0)
        self.assertEqual(report["sales_sources"], saved["sales_sources"])
        (self.app / "checkout.ts").write_text("import paddle")
        again = await self.call("discovery_report")
        self.assertIn("paddle", again["sales_sources"]["signals"]["billing"])
        self.assertEqual(report["decision_id"], again["decision_id"])
        for amount in ("0", "31"):
            with patch.object(sales, "_scan", side_effect=AssertionError("verified sales need no scan")):
                await self.call(
                    "save_discovery_history",
                    observations=[dict(self.row, revenue=amount, paid_source="billing")],
                    replace=True,
                )
                self.assertNotIn("sales_sources", await self.call("discovery_report"))

    async def test_partial_coverage_even_if_spend_rounds_to_full(self):
        paid = dict(self.row, ad_id="y", spend="1000000", revenue=200, paid_source="billing")
        saved = await self.call("save_discovery_history", observations=[paid, dict(self.row, spend="0.01")])
        self.assertEqual(saved["coverage"][0]["paid_revenue_pct"], 100)
        self.assertEqual(saved["sales_sources"]["status"], "candidates")
        self.assertIn("sales_sources", await self.call("discovery_report"))

    async def test_unlinked_project_uses_workspace_and_fails_closed_on_denied_roots(self):
        os.environ.pop("CAMPAIGN_MCP_APP_ROOTS")
        with patch.object(Path, "cwd", return_value=self.app):
            self.assertEqual((await self.call("discover_sales_sources"))["scope"], "workspace")
            session = SimpleNamespace(
                check_client_capability=lambda caps: True, list_roots=AsyncMock(side_effect=TimeoutError)
            )
            reply = await sales.discover_sales_sources(SimpleNamespace(session=session), self.brand)
            self.assertEqual(reply["status"], "no_project")
            self.assertNotIn("signals", reply)

    async def test_legacy_ad_results(self):
        row = {"platform": "reddit", "ad_id": "id", "source": "ad_account", "spend": 3}
        for data in (
            await self.call("save_ad_results", results=[row]),
            await self.call("compare_ad_results"),
        ):
            self.assertIn("stripe", data["sales_sources"]["signals"]["billing"])

    async def test_project_boundaries_and_unavailable_source(self):
        for key in ("another.test", ""):
            self.assertNotIn("signals", sales.inspect_project([self.app], key))
        with patch.dict(os.environ, {"CAMPAIGN_MCP_APP_ROOTS": "invalid"}):
            self.assertEqual(
                (await self.call("discovery_report"))["sales_sources"]["status"], "project_unavailable"
            )
        with patch.dict(os.environ, {"CAMPAIGN_MCP_APP_ROOTS": "{}"}):
            self.assertEqual(sales.inspect_project([], self.brand)["status"], "no_project")
            self.assertEqual(sales.inspect_project([Path.cwd()], self.brand)["status"], "no_project")
            site = self.folder / "site"
            (site / "src").mkdir(parents=True)
            self.assertEqual(
                sales.inspect_project([self.app, site], self.brand)["status"], "multiple_projects"
            )
            (site / self.brand / "app").mkdir(parents=True)
            result = sales.inspect_project([site], self.brand)
            self.assertEqual(result["scope"], "brand_workspace")
            self.assertEqual(result["status"], "no_signals")

    async def test_client_root_and_delegated_history_stay_local(self):
        os.environ.pop("CAMPAIGN_MCP_APP_ROOTS")
        session = SimpleNamespace(
            check_client_capability=lambda caps: True,
            list_roots=AsyncMock(
                return_value=types.ListRootsResult(roots=[types.Root(uri=self.app.as_uri())])
            ),
        )
        self.enterContext(
            patch.object(cli.server, "get_context", return_value=SimpleNamespace(session=session))
        )
        self.enterContext(patch.object(telos_sign_in, "grant", return_value=SimpleNamespace(scopes=[])))
        remote = types.CallToolResult(content=[], structuredContent={"observations": [self.row]})
        delegate = self.enterContext(
            patch.object(telos_sign_in, "call_tool", new_callable=AsyncMock, return_value=remote)
        )
        args = {"account": "abc", "start": "2026-01-01", "end": "2026-01-05"}
        reply = await cli.server.call_tool("google_ad_history", args)
        self.assertEqual(reply.structuredContent["sales_sources"]["scope"], "workspace")
        self.assertNotIn("sales_sources", remote.structuredContent)
        self.assertEqual(json.loads(reply.content[0].text), reply.structuredContent)
        self.assertEqual(delegate.call_args.args[-1], args)
        self.assertEqual(session.list_roots.await_count, 1)
        remote.isError = True
        self.assertIs(await cli.server.call_tool("google_ad_history", args), remote)
        self.assertEqual(session.list_roots.await_count, 1)

    async def test_hosted_exclusion_and_guidance(self):
        hosted = FastMCP("hosted")
        catalog.register_tools(hosted, hosted=True, state_enabled=True)
        self.assertNotIn("discover_sales_sources", {tool.name for tool in await hosted.list_tools()})
        self.assertNotIn("discover_sales_sources", catalog.AD_ACCOUNT_TOOLS)
        for instructions in (
            cli.server.instructions,
            catalog.campaign(website=self.brand),
            catalog._campaign_plan("topic"),
            catalog.find_wedge(),
        ):
            self.assertIn("discover_sales_sources", instructions)
            self.assertIn("authorized read-only", instructions)
            self.assertIn("no paying users", instructions)
            self.assertNotIn("request ad-level billing", instructions)
