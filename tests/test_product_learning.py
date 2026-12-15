import os
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from test_discovery import ECON, history
from tests_support import campaign_profile

from campaign_mcp import discovery as d
from campaign_mcp import discovery_history as h
from campaign_mcp import experiment_planning as ep
from campaign_mcp import history_sources as providers
from campaign_mcp import hook_text as ht


def rule(product, *aliases):
    return h.ProductRule(product_family="AI Inference", product=product, aliases=list(aliases))


def request(product):
    return ep.TestRequest(
        product_family="AI inference",
        product=product,
        platforms=[ep.Scenario(platform="google", buyer_fit="developer")],
        control="speed",
        challenger="savings",
        audience="developers",
        offer="trial",
        window="7d click",
        currency="USD",
        budget=60,
        start=date(2027, 1, 1),
        delivery_days=5,
        payback_days=30,
    )


class ProductLearning(unittest.TestCase):
    def setUp(self):
        self.root = campaign_profile(self)
        self.enterContext(patch.dict(os.environ, {"CAMPAIGN_DISCOVERY_SCALING": "1"}))

    def test_product_numbers_prices_and_switching(self):
        def labels(text):
            return ht.automatic(h.Message(asset_id="one", text=text))

        for text in ("DeepSeek V4.1 Flash API", "Astra 6.3", "MiniMax M4"):
            self.assertNotIn("specificity:quantified", labels(text))
        for text in ("17.5% off MiniMax M4", "Up to 90% Off Flash Input", "12% off Astra 6.3"):
            self.assertIn("promise:savings", labels(text))
            self.assertIn("specificity:quantified", labels(text))
        self.assertIn("promise:compatibility", labels("Keep your OpenAI SDK."))
        self.assertIn("promise:privacy", labels("One OpenAI-compatible endpoint with ZDR"))
        self.assertNotIn("promise:savings", labels("Save time with Telos"))

    def test_catalog_mixed_copy_inventory_and_isolation(self):
        rows = list(history(2))
        for o, text in zip(rows, ("12% off Astra", "20% off Nova", "Astra vs Nova", "Fast supernova")):
            o.variants[0].text = text
        rows[1].spend = rows[1].revenue = Decimal(0)
        rows[0].complete = False
        h.save_discovery_history("b", rows, product_catalog=[rule("GPT-6.3 Astra", "Astra"), rule("Nova")])
        result = d.discovery_report("b", ECON)
        self.assertFalse(result["comparisons"])
        group = next(g for g in result["product_groups"] if g["product_family"])
        self.assertEqual(group["recurring_copy"], {"savings": ["gpt-6.3 astra", "nova"]})
        self.assertEqual(group["known_spend"], "200")
        self.assertEqual(group["test_ideas"], [])
        members = {m["product"]: m for m in group["products"]}
        self.assertEqual(members[None]["basis"], "mixed products")
        self.assertIsNone(members["nova"]["observed_roas"])
        self.assertFalse(members["gpt-6.3 astra"]["hooks_shared_within_delivered_ads"])
        self.assertEqual(len(result["product_groups"]), 2)
        h.save_discovery_history("other", rows)
        self.assertIsNone(d.discovery_report("other")["product_groups"][0]["product_family"])
        with self.assertRaisesRegex(ValueError, "catalog"):
            h.save_discovery_history("b", rows, product_catalog=[])

    def test_product_mix_cannot_manufacture_winner(self):
        rows = list(history())
        for i, row in enumerate(rows):
            row.product_family = "inference"
            row.product = ("a", "b")[i % 2]
        h.save_discovery_history("b", rows)
        report = d.discovery_report("b", ECON)
        self.assertIsNone(report["leader"])
        self.assertEqual(len(report["comparisons"]), 2)
        self.assertFalse(any(c["findings"] for c in report["comparisons"]))

    def test_regrouping_requires_fresh_validation_and_replay_keeps_prior_context(self):
        rows = list(history())
        h.save_discovery_history("b", rows)
        original = d.discovery_report("b", ECON)
        self.assertIsNotNone(original["leader"])
        for row in rows:
            row.product_family, row.product = "inference", "alpha"
        with self.assertRaisesRegex(ValueError, "reserve_new_validation"):
            h.save_discovery_history("b", rows, replace=True)
        d.reserve_new_validation("b", "google", "123")
        h.save_discovery_history("b", rows, replace=True)
        self.assertIsNone(d.discovery_report("b")["leader"])
        archive = d.inspect_discovery_decision("b", original["decision_id"])
        self.assertEqual(archive["product_groups"], original["product_groups"])

    def test_planning_only_uses_billing_for_chosen_model(self):
        rows = list(history(2))
        for i, row in enumerate(rows):
            row.product_family = "ai inference"
            row.product = "first" if i < 2 else "second"
            if i >= 2:
                row.revenue *= 4
            row.payments = [h.Payment(transaction=row.ad_id, amount=row.revenue)]
        h.save_discovery_history("b", rows)
        for name, expected in (("first", 3.5), ("second", 14), ("third", None)):
            plan = ep.propose_hook_experiment("b", request(name), ECON)
            self.assertEqual(plan["inputs"]["platforms"][0]["baseline"], expected)

    def test_validated_family_learning_is_only_a_test_idea(self):
        rows = []
        for model in ("first", "second"):
            for row in history(32):
                row.ad_id += model
                row.campaign += model
                row.product_family = "ai inference"
                row.product = model
                row.variants[0].text += " " + model
                rows.append(row)
        h.save_discovery_history("b", rows)
        result = d.discovery_report("b", ECON)
        self.assertEqual(result["action"], "select_context")
        self.assertIsNone(result["leader"])
        plan = ep.propose_hook_experiment("b", request("third"), ECON)
        self.assertEqual(plan["related_test_ideas"][0]["supported_on"], ["first", "second"])
        self.assertIsNone(plan["inputs"]["platforms"][0]["baseline"])
        self.assertFalse(ep.propose_hook_experiment("b", request("first"), ECON)["related_test_ideas"])
        with patch.dict(os.environ, {"CAMPAIGN_DISCOVERY_SCALING": "0"}):
            self.assertFalse(d.discovery_report("b")["product_groups"][0]["test_ideas"])
        with self.assertRaisesRegex(ValueError, "Select a product"):
            ep.propose_hook_experiment(
                "b", request("third").model_copy(update={"product": None, "product_family": None})
            )

    def test_google_display_copy(self):
        ad = {
            "id": "7",
            "responsiveDisplayAd": {
                "headlines": [{"text": "MiniMax M4"}],
                "longHeadline": {"text": "17.5% off MiniMax M4"},
                "descriptions": [{"text": "Save now"}],
            },
        }
        page = {"results": [{"campaign": {"id": "3"}, "adGroupAd": {"ad": ad}}]}
        metrics = {
            "data": [
                {
                    "customer": {"currencyCode": "USD"},
                    "campaign": {"id": "3"},
                    "adGroupAd": {"ad": {"id": "7"}},
                    "metrics": {"costMicros": "0"},
                }
            ]
        }
        with (
            patch.object(providers.google, "search", return_value=page),
            patch.object(providers.google, "get_performance", return_value=metrics),
        ):
            record = providers.google_ad_history("1234567890", date.today(), date.today())["observations"][0]
        self.assertEqual(len(record["variants"]), 3)
        self.assertFalse(record["complete"])
