import asyncio
import os
import unittest
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import httpx
from tests_support import campaign_profile

from campaign_mcp import ad_results
from campaign_mcp import discovery as d
from campaign_mcp import discovery_history as h
from campaign_mcp import experiment_planning as ep
from campaign_mcp import history_sources as providers
from campaign_mcp import hook_text as ht
from campaign_mcp.cli import server
from campaign_mcp.reporting_http import create_app


def history(n=20, platform="google"):
    for i in range(n):
        for arm in (0, 1):
            text = ("Save on inference" if arm else "Faster inference") + f" option {i}"
            day = date(2024, 1, 1) + timedelta(days=i)
            yield h.Observation(
                platform=platform,
                account="123",
                campaign=f"c{i}",
                ad_id=f"a{i}-{arm}",
                start=day,
                end=day,
                currency="USD",
                timezone="UTC",
                source="export",
                spend=100,
                revenue=400 if arm else 300,
                paid_source="billing",
                window="7d click",
                mature_days=30,
                audience="developers",
                offer="trial",
                acquisition="prospecting",
                destination="website",
                variants=[h.Message(asset_id="a", text=text)],
                complete=True,
            )


ECON = d.Economics(
    currency="USD", expected_spend=2000, margin="0.75", switching_cost=300, payback_days=30, target_roas="3.1"
)


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = campaign_profile(self)
        self.enterContext(patch.dict(os.environ, {"CAMPAIGN_DISCOVERY_SCALING": "1"}))

    def test_import_is_scoped_idempotent_and_revisions_preserve_history(self):
        ad_results.save_ad_results(
            "brand", [ad_results.AdResult(platform="google", tagline="Earlier", source="user")]
        )
        self.assertEqual(d.discovery_report("brand")["action"], "reconcile_history")
        row = next(history())
        rows = [row, row.model_copy(update={"account": "456"})]
        self.assertEqual(h.save_discovery_history("brand", rows)["saved"], 2)
        self.assertEqual(h.save_discovery_history("brand", rows)["saved"], 0)
        self.assertEqual(d.discovery_report("other")["action"], "explore")
        change = row.model_copy(update={"revenue": Decimal(0), "variants": [h.Message(asset_id="a", text="New")]})
        with self.assertRaises(ValueError):
            h.save_discovery_history("brand", [change])
        h.save_discovery_history("brand", [change], True)
        with h.database() as db:
            self.assertEqual(len(h.current(db, "brand")), 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM discovery_history_v1").fetchone()[0], 3)
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            h.save_discovery_history("brand", [row.model_copy(update={"end": row.end + timedelta(days=1)})])

    def test_shared_attributes_no_leak_or_duplicate_credit(self):
        row = next(history())
        row.variants = [
            h.Message(asset_id=str(i), text=s)
            for i, s in enumerate(["Cut costs by 40%", "Stop overpaying", "Same models, half the price"])
        ]
        h.save_discovery_history("b", [row])
        report = d.discovery_report("b")
        self.assertEqual(report["comparisons"][0]["traits"], {"promise:savings": 1})
        self.assertEqual(report["comparisons"][0]["observed"]["spend"], "100")
        before = ht.review_hook_text("b")
        self.assertNotIn("revenue", str(before))
        row.revenue = Decimal(9999)
        h.save_discovery_history("b", [row], True)
        self.assertEqual(before, ht.review_hook_text("b"))
        row.complete = False
        h.save_discovery_history("b", [row], True)
        self.assertFalse(d.discovery_report("b")["comparisons"])

    def test_semantic_corrections_are_grounded(self):
        h.save_discovery_history("b", [next(history())])
        item = ht.review_hook_text("b")["items"][0]
        annotation = ht.Annotation(
            text_id=item["text_id"], labels=[ht.Label(dimension="theme", value="speed", quote="fake")]
        )
        with self.assertRaisesRegex(ValueError, "quote"):
            ht.save_hook_labels("b", [annotation], "host")
        annotation.labels[0].quote = "Faster"
        annotation.founder_correction = True
        ht.save_hook_labels("b", [annotation], "user")
        annotation.founder_correction = False
        with self.assertRaisesRegex(ValueError, "correction"):
            ht.save_hook_labels("b", [annotation], "host")
        self.assertEqual(d.discovery_report("b")["comparisons"][0]["traits"], {"theme:speed": 1})

    def test_validation_and_correction(self):
        rows = list(history())
        h.save_discovery_history("b", rows)
        self.assertEqual(d.discovery_report("b")["action"], "supply_economics")
        report = d.discovery_report("b", ECON)
        self.assertEqual(report, d.discovery_report("b"))
        self.assertEqual(report["action"], "scale_limited")
        finding = report["comparisons"][0]["findings"][0]
        self.assertEqual(finding["confidence"], "reduced")
        self.assertEqual(finding["required_gain"], 0.2)
        self.assertTrue(set(finding["discovery_campaigns"]).isdisjoint(finding["validation_campaigns"]))
        with patch.dict(os.environ, {"CAMPAIGN_DISCOVERY_SCALING": "0"}):
            self.assertEqual(d.discovery_report("b")["action"], "review_only")
        rows[-1].revenue = Decimal(0)
        h.save_discovery_history("b", [rows[-1]], True)
        self.assertIsNone(d.discovery_report("b")["leader"])
        d.reserve_new_validation("b", "google", "123")
        self.assertFalse(d.discovery_report("b")["comparisons"][0]["findings"][0]["validation_campaigns"])

    def test_reversal_or_duplicate_never_scales(self):
        for brand in ("reverse", "repeat", "small", "discovery"):
            rows = list(history(4 if brand == "discovery" else 20))
            for i, row in enumerate(rows):
                if i >= 20:
                    if brand == "repeat":
                        row.variants = rows[i - 20].variants
                    if brand == "reverse":
                        row.revenue = Decimal(300 if i % 2 else 400)
                    if brand == "small" and i % 2:
                        row.revenue = Decimal(305)
            h.save_discovery_history(brand, rows)
            report = d.discovery_report(brand, ECON)
            self.assertIsNone(report["leader"], brand)
            if brand == "reverse":
                self.assertEqual(report["action"], "maintain")

    def test_zero_unknown_and_duplicates(self):
        row = next(history())
        row.revenue = row.paid_source = None
        h.save_discovery_history("b", [row])
        self.assertEqual(d.discovery_report("b")["action"], "verify_paid_revenue")
        row.revenue = Decimal(0)
        row.paid_source = "billing"
        h.save_discovery_history("b", [row], True)
        self.assertEqual(d.discovery_report("b")["comparisons"][0]["observed"]["roas"], 0)
        row.payments = [h.Payment(transaction="txn", amount=0)]
        with self.assertRaisesRegex(ValueError, "Duplicate transaction"):
            h.save_discovery_history("b", [row, row.model_copy(update={"account": "other"})], True)

    def test_spike_cannot_scale(self):
        rows = list(history())
        for i, row in enumerate(rows):
            row.payments = [h.Payment(transaction=str(i), buyer=str(i), amount=row.revenue)]
        rows[-1].revenue = Decimal(10000)
        rows[-1].payments[0].amount = rows[-1].revenue
        # Eight smaller gains suffice for the sign test but dropping the largest buyer erases pooled lift.
        for row in rows[21:-1:2]:
            row.revenue = Decimal(330)
            row.payments[0].amount = row.revenue
        h.save_discovery_history("b", rows)
        report = d.discovery_report("b", ECON)
        self.assertIsNone(report["leader"])
        self.assertIn("depends on one buyer", report["comparisons"][0]["findings"][0]["limitations"])

    def test_cross_platform_reversal(self):
        rows = list(history(20, "reddit"))
        for i, r in enumerate(rows):
            r.revenue = Decimal(300 if i % 2 else 400)
        h.save_discovery_history("b", list(history()) + rows)
        report = d.discovery_report("b", ECON)
        self.assertEqual(
            {x["scope"]["platform"]: x["findings"][0]["trait"] for x in report["comparisons"]},
            {"google": "promise:savings", "reddit": "promise:speed"},
        )

    def test_ad_plan_routing_uses_evidence_without_assuming_a_budget(self):
        result = d.discovery_report("empty")
        step = result["ad_next_step"]
        self.assertEqual(step["tool"], "propose_hook_experiment")
        self.assertEqual(step["hooks"], 2)
        self.assertEqual(step["metric"], "paid_roas")
        self.assertIn("budget and currency", step["if_budget_unknown"])
        self.assertNotIn("budget", step)
        self.assertEqual(result["saved_plans"], [])
        self.assertTrue(d._ad_next_step("verify_paid_revenue")["attribution_warning"])
        self.assertEqual(d._ad_next_step("select_context")["type"], "choose_comparable_segment")
        self.assertEqual(d._ad_next_step("scale_limited")["type"], "review_limited_increase")
        self.assertEqual(d._ad_next_step("review_only")["type"], "plan_paid_ads")

    def test_budget_adapts_and_does_not_mutate(self):
        arms = [
            ep.Scenario(
                platform=p,
                buyer_fit="buyer",
                cpa=10,
                baseline=3,
                value_cv=0.4,
                plausible_gain=2,
                minimum_per_arm=10,
            )
            for p in ("reddit", "google")
        ]
        for cap, mode in [(10000, "parallel"), (2500, "one_platform"), (500, "pilot"), (5, "review_constraints")]:
            r = ep.TestRequest(
                budget=cap,
                currency="USD",
                platforms=arms,
                control="speed",
                challenger="savings",
                audience="developers",
                offer="trial",
                window="7d click",
                start=date.today(),
                delivery_days=14,
                payback_days=30,
            )
            result = ep.propose_hook_experiment("b", r, ECON)
            self.assertEqual(result["mode"], mode, result)
            self.assertLessEqual(Decimal(result["total"]), cap)
            self.assertEqual(result["plan_id"], ep.propose_hook_experiment("b", r, ECON)["plan_id"])
            self.assertEqual(ep.read_hook_experiment("b", result["plan_id"])["status"], "planned")
            with self.assertRaises(ValueError):
                ep.read_hook_experiment("other", result["plan_id"])

    def test_google_pages_and_proxy(self):
        pages = [
            {
                "results": [
                    {
                        "campaign": {"id": "3"},
                        "adGroupAd": {
                            "ad": {"id": "7", "responsiveSearchAd": {"headlines": [{"text": "Save more"}]}}
                        },
                    }
                ],
                "nextPageToken": "next",
            },
            {"results": []},
        ]
        data = {
            "data": [
                {
                    "adGroupAd": {"ad": {"id": "7"}},
                    "customer": {"currencyCode": "USD", "timeZone": "UTC"},
                    "campaign": {"id": "3"},
                    "metrics": {"costMicros": "1200000", "conversionsValue": 100},
                }
            ]
        }
        with (
            patch.object(providers.google, "search", side_effect=pages) as search,
            patch.object(providers.google, "get_performance", return_value=data),
        ):
            [r] = providers.google_ad_history("1234567890", date.today(), date.today())["observations"]
            self.assertEqual(search.call_count, 2)
            self.assertEqual(r["spend"], "1.2")
            self.assertNotIn("revenue", r)
            self.assertFalse(r["complete"])

    def test_more_sources(self):
        ad = {"id": "7", "campaign_id": "3", "creative": {"headline": "Faster"}, "configured_status": "PAUSED"}
        with (
            patch.object(providers.reddit, "list_ads", return_value={"data": [ad]}),
            patch.object(
                providers.reddit, "get_performance", return_value={"data": [{"ad_id": "7", "spend": 1234000}]}
            ),
        ):
            [r] = providers.reddit_ad_history("account", date.today(), date.today(), "USD", True)["observations"]
            self.assertTrue(r["complete"])
            self.assertEqual(r["spend"], "1.234")
        with (
            patch.object(
                providers.linkedin_ads, "list_inventory", return_value={"data": [dict(ad, name="Do not infer")]}
            ),
            patch.object(
                providers.linkedin_ads,
                "get_performance",
                return_value={
                    "data": [
                        {
                            "pivotValues": ["urn:li:sponsoredCreative:7"],
                            "costInLocalCurrency": "1",
                            "conversionValueInLocalCurrency": "200",
                        }
                    ],
                    "currency": "USD",
                },
            ),
        ):
            [r] = providers.linkedin_ad_history("123", date.today(), date.today())["observations"]
            self.assertFalse(r["variants"])
            self.assertNotIn("revenue", r)
        with (
            patch.object(
                providers.openai_ads,
                "get_account",
                return_value={"id": "account", "currency_code": "USD", "timezone": "UTC"},
            ),
            patch.object(providers.openai_ads, "list_inventory", return_value={"data": [ad]}),
            patch.object(
                providers.openai_ads,
                "get_performance",
                return_value={"account_id": "account", "data": [{"ad.id": "7", "spend": 2}]},
            ),
        ):
            [r] = providers.openai_ad_history("account", date.today(), date.today())["observations"]
            self.assertNotIn("revenue", r)
            with self.assertRaises(ValueError):
                providers.openai_ad_history("wrong", date.today(), date.today())

    def test_hosted_and_local_isolation(self):
        async def check():
            args = {"brand": "b", "observations": [o.model_dump(mode="json") for o in history(1)]}
            await server.call_tool("save_discovery_history", args)
            local = (await server.call_tool("discovery_report", {"brand": "b"}))[1]
            app = create_app("test" * 10, state_root=self.root)
            async with (
                app.app.router.lifespan_context(app.app),
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
            ):

                async def call(owner, name, arguments):
                    headers = {
                        "authorization": "Bearer " + "test" * 10,
                        "accept": "application/json, text/event-stream",
                        "mcp-protocol-version": "2025-06-18",
                        "x-campaign-owner": owner,
                    }
                    return (
                        await client.post(
                            "/mcp",
                            headers=headers,
                            json={
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "tools/call",
                                "params": {"name": name, "arguments": arguments},
                            },
                        )
                    ).json()["result"]["structuredContent"]

                owner = str(uuid4())
                await call(owner, "save_discovery_history", args)
                self.assertEqual(local, await call(owner, "discovery_report", {"brand": "b"}))
                self.assertEqual(
                    (await call(str(uuid4()), "discovery_report", {"brand": "b"}))["action"], "explore"
                )

        asyncio.run(check())

    def test_readout_locked_before_results_and_incomplete_coverage(self):
        request = ep.TestRequest(
            budget=1000,
            currency="USD",
            platforms=[ep.Scenario(platform="google", buyer_fit="developer", cpa=100)],
            control="speed",
            challenger="savings",
            audience="developers",
            offer="trial",
            window="7d click",
            start=date(2024, 1, 1),
            delivery_days=2,
            payback_days=30,
        )
        plan = ep.propose_hook_experiment("b", request, ECON)
        ref = ep.ArmReference(
            platform="google", account="123", campaign="c0", control_ids=["a0-0"], challenger_ids=["a0-1"]
        )
        with patch.object(ep, "date", wraps=date) as clock:
            clock.today.return_value = request.start
            self.assertEqual(ep.read_hook_experiment("b", plan["plan_id"], [ref])["status"], "await_maturity")
        rows = list(history(1))
        h.save_discovery_history("b", rows)
        self.assertEqual(ep.read_hook_experiment("b", plan["plan_id"])["status"], "incomplete")
        for row in rows:
            row.start = row.end = date(2024, 1, 2)
        h.save_discovery_history("b", rows)
        result = ep.read_hook_experiment("b", plan["plan_id"])
        self.assertEqual(result["status"], "pilot_only")
        self.assertEqual(result["results"][0]["observed_gain"], 1)
        ref.control_ids = ["x"]
        with self.assertRaisesRegex(ValueError, "locked"):
            ep.read_hook_experiment("b", plan["plan_id"], [ref])
        self.assertEqual(d.discovery_report("b")["saved_plans"][0]["plan_id"], plan["plan_id"])

    def test_unknown_sizing_uses_billing_and_redacts_transactions(self):
        rows = list(history(1))
        for o in rows:
            o.payments = [h.Payment(transaction="secret-" + o.ad_id, amount=o.revenue)]
        h.save_discovery_history("b", rows)
        request = ep.TestRequest(
            budget=2000,
            currency="USD",
            platforms=[ep.Scenario(platform="google", buyer_fit="developer", plausible_gain=2)],
            control="speed",
            challenger="savings",
            audience="developers",
            offer="trial",
            window="7d click",
            start=date.today(),
            delivery_days=2,
            payback_days=30,
        )
        plan = ep.propose_hook_experiment("b", request, ECON)
        self.assertNotIn("secret-", str(plan))
        self.assertEqual(plan["inputs"]["platforms"][0]["baseline"], 3.5)
        self.assertEqual(len(plan["arms"][0]["planning"]["sensitivity"]), 3)

    def test_historical_costs_and_unequal_margin(self):
        self.assertEqual(ECON.thresholds(Decimal(3))[0], Decimal(".2"))
        lower = ECON.model_copy(update={"challenger_margin": Decimal(".5")})
        self.assertGreater(lower.thresholds(Decimal(3))[0], 1)
        override = ECON.model_copy(update={"override_gain": Decimal(".65")})
        self.assertEqual(override.thresholds(Decimal(3))[0], Decimal(".65"))

    def test_separate_campaigns_with_same_dates_can_match(self):
        rows = list(history(24))
        for o in rows:
            o.campaign = o.ad_id
        h.save_discovery_history("b", rows)
        self.assertEqual(d.discovery_report("b", ECON)["action"], "scale_limited")
        for o in rows:
            o.start = o.end = date.today()
        h.save_discovery_history("waiting", rows)
        self.assertEqual(d.discovery_report("waiting", ECON)["action"], "complete_history")

    def test_asset_and_ad_totals_cannot_mix(self):
        row = next(history())
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            h.save_discovery_history("b", [row, row.model_copy(update={"asset": "a"})])
        self.assertEqual(d.discovery_report("b")["action"], "explore")

    def test_new_themes_beyond_builtin_vocabulary(self):
        rows = list(history())
        for i, row in enumerate(rows):
            row.variants[0].text = ("Own infrastructure" if i % 2 else "Rent infrastructure") + f" {i}"
        h.save_discovery_history("b", rows)
        report = d.discovery_report("b", ECON)
        self.assertEqual(report["leader"]["trait"], "theme:own infrastructure")
        self.assertNotIn("buyer", str(report["leader"]["scope"]))

    def test_import_rejects_inaccessible_and_unknown_reports(self):
        with (
            patch.object(providers.google, "search", side_effect=PermissionError),
            self.assertRaises(PermissionError),
        ):
            providers.google_ad_history("1234567890", date.today(), date.today())
        with self.assertRaisesRegex(ValueError, "cursor"):
            providers._collect(lambda token: {"has_more": True, "last_id": "x", "data": []}, "last_id", "data")
        with self.assertRaisesRegex(ValueError, "ad-level"):
            providers._output(
                "google", "acct", date.today(), date.today(), {}, [(None, 1, None, None)], "USD", "UTC", False
            )

    def test_tracking_warning_still_permits_capped_pilot(self):
        row = next(history())
        row.revenue = row.paid_source = None
        h.save_discovery_history("b", [row])
        request = ep.TestRequest(
            budget=1000,
            currency="USD",
            platforms=[ep.Scenario(platform="google", buyer_fit="devs")],
            control="speed",
            challenger="savings",
            audience="developers",
            offer="trial",
            window="7d click",
            start=date.today(),
            delivery_days=2,
            payback_days=30,
        )
        plan = ep.propose_hook_experiment("b", request, ECON)
        self.assertTrue(plan["attribution_warning"])
        self.assertEqual(plan["mode"], "pilot")
        self.assertTrue(plan["arms"])
        self.assertLessEqual(Decimal(plan["total"]), request.budget)

    def test_decision_replay_without_payment_identifiers(self):
        row = next(history())
        row.payments = [h.Payment(transaction="secret", buyer="anonymous-id", amount=row.revenue)]
        h.save_discovery_history("b", [row])
        key = d.discovery_report("b", ECON)["decision_id"]
        row.payments = []
        row.revenue = Decimal(500)
        h.save_discovery_history("b", [row], True)
        old = d.inspect_discovery_decision("b", key)
        self.assertNotIn("secret", str(old))
        self.assertNotIn("anonymous-id", str(old))
        self.assertEqual(old["rows"][0]["record"]["revenue"], "300")
        self.assertEqual(old["rows"][0]["record"]["variants"][0]["labels"]["promise:speed"], "Faster")
        with self.assertRaises(ValueError):
            d.inspect_discovery_decision("other", key)

    def test_roll_back_to_legacy_interface_and_hidden_state(self):
        ad_results.save_ad_results(
            "b",
            [
                ad_results.AdResult(
                    platform="google", tagline="Legacy", source="user", spend=20, currency="USD", revenue=40
                )
            ],
        )
        before = ad_results.compare_ad_results("b")
        h.save_discovery_history("b", list(history(1)))
        self.assertEqual(d.discovery_report("b")["legacy_snapshots_excluded"], 1)
        self.assertEqual(before, ad_results.compare_ad_results("b"))
        from mcp.server.fastmcp import FastMCP

        from campaign_mcp.catalog import register_tools

        mcp = FastMCP("without_state")
        register_tools(mcp, hosted=True, state_enabled=False)
        tools = {t.name for t in asyncio.run(mcp.list_tools())}
        self.assertTrue(
            tools.isdisjoint(
                {
                    "discovery_report",
                    "inspect_discovery_decision",
                    "propose_hook_experiment",
                    "save_discovery_history",
                    "review_hook_text",
                    "read_hook_experiment",
                }
            )
        )
