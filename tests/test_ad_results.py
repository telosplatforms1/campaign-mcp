import asyncio
import os
import unittest
from unittest.mock import patch

from mcp.server.fastmcp import FastMCP
from tests_support import campaign_profile

from campaign_mcp import ad_results, designs
from campaign_mcp.ad_results import AdResult
from campaign_mcp.catalog import campaign, get_started, register_tools


def ad(tagline, impressions=None, clicks=None, platform="reddit", **fields):
    return AdResult(platform=platform, tagline=tagline, impressions=impressions, clicks=clicks,
                    **{"source": "user", **fields})


class AdResultsTests(unittest.TestCase):
    def setUp(self):
        self.root = campaign_profile(self)

    def compare(self, *ads, **options):
        ad_results.save_ad_results("telos", list(ads))
        return ad_results.compare_ad_results("telos", **options)["platforms"]

    def verdicts(self, *ads, **options):
        [platform] = self.compare(*ads, **options)
        key = options.get("group_by", "tagline")
        return {entry[key]: entry["verdict"] for entry in platform["results"]}

    def test_an_empty_table_is_ready_on_first_use(self):
        self.assertEqual(ad_results.compare_ad_results("telos")["platforms"], [])

    def test_roas_outranks_conversion_volume_and_clicks(self):
        [platform] = self.compare(ad("A", 20000, 600, conversions=100, currency="USD", spend=5000, revenue=3000),
                                  ad("B", 20000, 200, conversions=50, currency="USD", spend=1000, revenue=1500))
        self.assertEqual(platform["ranked_by"], "roas")
        self.assertEqual([(r["tagline"], r["roas"]) for r in platform["results"]], [("B", 1.5), ("A", 0.6)])
        self.assertEqual(platform["results"][0]["cost_per_conversion"], 20)

    def test_no_fallback_even_with_many_conversions(self):
        [group] = self.compare(ad("A", 50000, 500, conversions=100, spend=100, currency="USD"),
                               ad("B", 50000, 50, conversions=10, spend=100, currency="USD"))
        self.assertEqual(group["unranked"], 2)
        self.assertTrue(all(r["roas"] is None and r["verdict"] == "results missing" for r in group["results"]))

    def test_zero_revenue_is_measured_but_zero_spend_is_not(self):
        [group] = self.compare(ad("Zero", currency="USD", spend=100, revenue=0),
                               ad("Free", currency="USD", spend=0, revenue=500),
                               ad("Missing", currency="USD", spend=100))
        self.assertEqual([r["roas"] for r in group["results"]], [0, None, None])
        self.assertEqual(group["results"][0]["verdict"], "not enough data")

    def test_weighted_returns_and_incomplete_groups(self):
        [group] = self.compare(ad("A", currency="USD", spend=10, revenue=100, ad_id="1"),
                               ad("A", currency="USD", spend=90, revenue=0, ad_id="2"),
                               ad("B", currency="USD", spend=30, revenue=30))
        self.assertEqual([r["roas"] for r in group["results"]], [1, 1])
        self.assertEqual({r["verdict"] for r in group["results"]}, {"no clear difference"})
        saved = ad_results.save_ad_results("telos", [ad(None, ad_id="2", spend=120)])
        self.assertEqual(saved["need_for_roas"][0]["missing"], ["attributed revenue"])
        [group] = ad_results.compare_ad_results("telos")["platforms"]
        self.assertEqual([r["roas"] for r in group["results"]], [1, None])

    def test_window_and_currency_changes_do_not_reuse_money(self):
        groups = self.compare(ad("A", currency="USD", spend=2, revenue=4, attribution_window="7d"),
                              ad("B", currency="USD", spend=3, revenue=6, attribution_window="1d"))
        self.assertEqual(len(groups), 2)
        groups = self.compare(ad("A", currency="CAD"), ad("B", attribution_window="7d"))
        self.assertTrue(all(g["results"][0]["roas"] is None for g in groups))

    def test_missing_currency_or_unverified_conversion_value_cannot_rank(self):
        [group] = self.compare(ad("No currency", spend=100, revenue=250))
        self.assertIsNone(group["results"][0]["roas"])
        groups = self.compare(ad("Lead", spend=100, conversion_value=800, currency="USD"))
        self.assertTrue(all(g["results"][0]["roas"] is None for g in groups))

    def test_metadata_preserves_revenue_and_explicit_null_clears_it(self):
        self.compare(ad("A", currency="USD", spend=100, revenue=50))
        [group] = self.compare(ad("A", hook="proof"))
        self.assertEqual(group["results"][0]["roas"], 0.5)
        [group] = self.compare(ad("A", revenue=None))
        self.assertIsNone(group["results"][0]["roas"])

    def test_platforms_and_currencies_stay_apart(self):
        groups = self.compare(ad("A", 100, 1, currency="USD"), ad("A", 100, 1, currency="cad", campaign="b"),
                              ad("A", 100, 1, platform="LinkedIn"))
        self.assertEqual({(group["platform"], group["currency"]) for group in groups},
                         {("reddit", "USD"), ("reddit", "CAD"), ("linkedin", None)})

    def test_clicks_that_stay_on_the_platform_are_ranked_apart(self):
        groups = {group["destination"]: group["results"] for group in self.compare(*[
            ad(str(i), destination=dest, spend=100, revenue=200, currency="USD")
            for i, dest in enumerate(["website", "website", "platform", None])])}
        self.assertEqual({key: [entry["verdict"] for entry in entries] for key, entries in groups.items()}, {
            "website": ["no clear difference"] * 2, "platform": ["not enough data"], None: ["not enough data"]})

    def test_a_missing_destination_is_listed_and_can_follow(self):
        saved = ad_results.save_ad_results("telos", [ad("A", 1000, 10, ad_id="7")])
        self.assertEqual(saved["need_a_destination"], [{"platform": "reddit", "ad_id": "7", "name": "A"}])
        self.assertEqual(ad_results.save_ad_results("telos", [ad(None, ad_id="7", destination="platform")])["need_a_destination"], [])
        [group] = ad_results.compare_ad_results("telos")["platforms"]
        self.assertEqual((group["destination"], group["results"][0]["clicks"], group["results"][0]["ad_ids"]), ("platform", 10, ["7"]))

    def test_missing_numbers_stay_missing(self):
        self.assertEqual(self.verdicts(ad("A"), ad("B", 1000, 10))["A"], "results missing")

    def test_saving_again_replaces_and_platform_rows_replace_typed_ones(self):
        ad_results.save_ad_results("telos", [ad("Spend less", 100, 1)])
        self.assertEqual(ad_results.save_ad_results("Telos", [ad(" spend  LESS ", 200, 2)])["total"], 1)
        self.assertEqual(ad_results.save_ad_results("telos", [
            ad("Spend less", 150, 2, ad_id="1", source="ad_account"),
            ad("Spend less", 150, 2, ad_id="2", source="ad_account")])["total"], 2)
        [platform] = ad_results.compare_ad_results("telos")["platforms"]
        self.assertEqual((platform["results"][0]["ads"], platform["results"][0]["impressions"]), (2, 300))

    def test_unclear_rows_are_refused_before_anything_is_saved(self):
        with self.assertRaisesRegex(ValueError, "appears twice"):
            ad_results.save_ad_results("telos", [ad("A", 10, 1), ad("a", 20, 1)])
        with self.assertRaisesRegex(ValueError, "Check which column"):
            ad_results.save_ad_results("telos", [ad("B", 10, 1), ad("A", 10, 100)])
        self.assertEqual(ad_results.compare_ad_results("telos")["ads"], 0)

    def test_hooks_combine_taglines_and_count_unlabeled_ads(self):
        ad_results.save_ad_results("telos", [
            ad("A", 20_000, 400, hook="ease"), ad("B", 20_000, 400, hook="Ease"),
            ad("C", 20_000, 200, hook="discount"), ad("D", 100, 1)])
        compared = ad_results.compare_ad_results("telos", "hook")
        self.assertEqual(compared["without_a_label"], 1)
        self.assertEqual([(e["hook"], e["ads"]) for e in compared["platforms"][0]["results"]], [("ease", 2), ("discount", 1)])

    def test_a_hook_is_not_judged_on_one_strong_ad(self):
        ads = [ad(f"D{n}", spend=100, revenue=value, currency="USD", hook="discount")
               for n, value in enumerate([800, 50, 50])]
        ads += [ad(f"T{n}", spend=100, revenue=150, currency="USD", hook="traffic") for n in range(3)]
        self.assertEqual(self.verdicts(*ads, group_by="hook")["discount"], "depends on one ad")
        self.assertEqual(self.verdicts(*ads)["D0"], "better than the rest")

    def test_a_hook_that_holds_across_ads_is_still_called(self):
        ads = [ad(f"E{n}", spend=100, revenue=200, currency="USD", hook="ease") for n in range(2)]
        ads += [ad(f"D{n}", spend=100, revenue=50, currency="USD", hook="discount") for n in range(2)]
        self.assertEqual(self.verdicts(*ads, group_by="hook"),
                         {"ease": "better than the rest", "discount": "worse than the rest"})

    def test_ads_can_be_compared_by_the_wedge_they_test(self):
        ads = [ad(f"A{n}", spend=100, revenue=200, currency="USD", wedge="Agencies") for n in range(2)]
        ads += [ad(f"S{n}", spend=100, revenue=50, currency="USD", wedge="Startups") for n in range(2)]
        self.assertEqual(self.verdicts(*ads, group_by="wedge"),
                         {"Agencies": "better than the rest", "Startups": "worse than the rest"})

    def test_an_ad_name_is_not_a_tagline_and_wording_can_follow(self):
        read = ad(None, 1000, 10, ad_id="7", name="Traffic Ad 2026-05-10", hook="ease")
        self.assertEqual(ad_results.save_ad_results("telos", [read])["need_a_tagline"],
                         [{"platform": "reddit", "ad_id": "7", "name": "Traffic Ad 2026-05-10"}])
        [entry] = ad_results.compare_ad_results("telos")["platforms"][0]["results"]
        self.assertEqual((entry["tagline"], entry["name"]), (None, "Traffic Ad 2026-05-10"))
        self.assertEqual(ad_results.save_ad_results("telos", [ad("Spend less", ad_id="7")])["need_a_tagline"], [])
        ad_results.save_ad_results("telos", [ad(None, 2000, 30, ad_id="7")])
        [entry] = ad_results.compare_ad_results("telos")["platforms"][0]["results"]
        self.assertEqual((entry["tagline"], entry["impressions"], entry["clicks"]), ("Spend less", 2000, 30))
        with self.assertRaisesRegex(ValueError, "tagline or its ad ID"):
            ad_results.save_ad_results("telos", [ad(None, 10, 1, name="Traffic Ad")])

    def test_long_lists_keep_the_best_and_worst(self):
        [platform] = self.compare(*(ad(f"T{n}", 1000, 31-n, currency="USD", spend=100, revenue=n) for n in range(1, 31)), limit=4)
        self.assertEqual([e["tagline"] for e in platform["results"]], ["T30", "T29", "T2", "T1"])
        self.assertEqual(platform["left_out_of_the_middle"], 26)

    def test_brands_are_separate_and_the_sandbox_file_holds_the_table(self):
        with patch.dict(os.environ, {"CAMPAIGN_MCP_SANDBOX_FILE": str(self.root / "one.sqlite3")}):
            ad_results.save_ad_results("telos", [ad("A", 10, 1)])
            self.assertEqual(ad_results.compare_ad_results("other")["ads"], 0)
        self.assertEqual(ad_results.compare_ad_results("telos")["ads"], 0)
        with self.assertRaises(ValueError):
            ad_results.save_ad_results("../telos", [ad("A", 10, 1)])

    def test_onboarding_takes_pasted_results_as_well_as_connected_accounts(self):
        steps = campaign(website="https://example.com")
        self.assertLess(steps.index("complete_ad_sign_in"), steps.index("pasted results"))
        from campaign_mcp import designs, onboarding
        for doc in onboarding.AUDIT[:-1]:
            designs.save_brand_profile("example.com", doc, "Saved")
        designs.save_brand_design("example.com", "Saved")
        from campaign_mcp.catalog import _campaign_plan
        research = campaign("trails")
        self.assertIn("record_campaign_research", research)
        self.assertNotIn("Generate the graphics", research)
        steps = _campaign_plan("trails")
        self.assertLess(steps.index("compare_ad_results"), steps.index("Ask the user to pick one"))
        for hosted in (False, True):
            server = FastMCP("test")
            register_tools(server, hosted=hosted, state_enabled=True)
            self.assertLessEqual({"save_ad_results", "compare_ad_results"},
                                 {tool.name for tool in asyncio.run(server.list_tools())})


if __name__ == "__main__":
    unittest.main()
