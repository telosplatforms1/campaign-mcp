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

    def test_a_clear_difference_is_called(self):
        self.assertEqual(self.verdicts(ad("Ease", 20_000, 400), ad("Discount", 20_000, 200)),
                         {"Ease": "better than the rest", "Discount": "worse than the rest"})

    def test_small_samples_never_name_a_winner(self):
        self.assertEqual(set(self.verdicts(ad("Ease", 300, 6), ad("Discount", 300, 3)).values()), {"not enough data"})

    def test_a_lucky_ad_with_few_views_does_not_top_the_list(self):
        [platform] = self.compare(ad("Lucky", 10, 1), ad("Ease", 20_000, 400), ad("Discount", 20_000, 200))
        self.assertEqual([entry["tagline"] for entry in platform["results"]], ["Ease", "Lucky", "Discount"])

    def test_similar_results_with_plenty_of_views_are_not_a_difference(self):
        self.assertEqual(set(self.verdicts(ad("A", 50_000, 500), ad("B", 50_000, 505)).values()), {"no clear difference"})

    def test_more_comparisons_need_stronger_evidence(self):
        pair = [ad("A", 10_000, 130), ad("B", 10_000, 100)]
        self.assertEqual(self.verdicts(*pair)["A"], "no clear difference")

    def test_conversions_outrank_clicks_only_when_every_ad_reports_them(self):
        ads = [ad("Discount", 20_000, 600, conversions=10, spend=100, currency="USD"),
               ad("Ease", 20_000, 200, conversions=40, spend=100, currency="USD")]
        [platform] = self.compare(*ads)
        self.assertEqual((platform["ranked_by"], platform["results"][0]["tagline"]), ("conversions_per_1000_views", "Ease"))
        self.assertEqual(platform["results"][0]["cost_per_conversion"], 2.5)
        [platform] = self.compare(ad("Proof", 20_000, 300, currency="USD"))
        self.assertEqual((platform["ranked_by"], platform["results"][0]["tagline"]), ("ctr_pct", "Discount"))

    def test_platforms_and_currencies_stay_apart(self):
        groups = self.compare(ad("A", 100, 1, currency="USD"), ad("A", 100, 1, currency="cad", campaign="b"),
                              ad("A", 100, 1, platform="LinkedIn"))
        self.assertEqual({(group["platform"], group["currency"]) for group in groups},
                         {("reddit", "USD"), ("reddit", "CAD"), ("linkedin", None)})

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
        # Reddit click results from one account: one discount ad had most of the hook's clicks.
        discount = [(7339, 180), (7609, 37), (1687, 9), (536, 4)]
        traffic = [(12510, 60), (24934, 87), (20181, 83)]
        ads = [ad(f"D{n}", *pair, hook="discount") for n, pair in enumerate(discount)]
        ads += [ad(f"T{n}", *pair, hook="traffic") for n, pair in enumerate(traffic)]
        self.assertEqual(self.verdicts(*ads, group_by="hook")["discount"], "depends on one ad")
        self.assertEqual(self.verdicts(*ads)["D0"], "better than the rest")

    def test_a_hook_that_holds_across_ads_is_still_called(self):
        ads = [ad(f"E{n}", 20_000, 400, hook="ease") for n in range(2)]
        ads += [ad(f"D{n}", 20_000, 200, hook="discount") for n in range(2)]
        self.assertEqual(self.verdicts(*ads, group_by="hook"),
                         {"ease": "better than the rest", "discount": "worse than the rest"})

    def test_ads_can_be_compared_by_the_wedge_they_test(self):
        ads = [ad(f"A{n}", 20_000, 400, wedge="Agencies") for n in range(2)]
        ads += [ad(f"S{n}", 20_000, 200, wedge="Startups") for n in range(2)]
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
        [platform] = self.compare(*(ad(f"T{n}", 1000, n) for n in range(1, 31)), limit=4)
        self.assertEqual([e["tagline"] for e in platform["results"]], ["T30", "T29", "T2", "T1"])
        self.assertEqual(platform["left_out_of_the_middle"], 26)

    def test_brands_are_separate_and_the_sandbox_file_holds_the_table(self):
        with patch.dict(os.environ, {"CAMPAIGN_MCP_SANDBOX_FILE": str(self.root / "one.sqlite3")}):
            ad_results.save_ad_results("telos", [ad("A", 10, 1)])
            self.assertEqual(ad_results.compare_ad_results("other")["ads"], 0)
        self.assertEqual(ad_results.compare_ad_results("telos")["ads"], 0)
        with self.assertRaises(ValueError):
            ad_results.save_ad_results("../telos", [ad("A", 10, 1)])

    def test_onboarding_asks_for_past_ads_before_connecting_accounts(self):
        steps = get_started("https://example.com")
        self.assertLess(steps.index("save_ad_results"), steps.index("connect_ad_accounts"))
        self.assertLess(steps.index("Call ad_connections"), steps.index("paste results"))
        steps = campaign("trails")
        self.assertLess(steps.index("compare_ad_results"), steps.index("Ask the user to pick one"))
        for hosted in (False, True):
            server = FastMCP("test")
            register_tools(server, hosted=hosted, state_enabled=True)
            self.assertLessEqual({"save_ad_results", "compare_ad_results"},
                                 {tool.name for tool in asyncio.run(server.list_tools())})


if __name__ == "__main__":
    unittest.main()
