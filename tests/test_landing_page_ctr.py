import asyncio
import unittest
from datetime import date
from unittest.mock import patch

from tests_support import campaign_profile
from campaign_mcp import ad_results, discovery, discovery_history as history, history_sources, sales_sources
from campaign_mcp.cli import server


def observation(ad_id="a", **changes):
    fields = dict(platform="google", account="1", campaign="one", ad_id=ad_id, start="2026-01-01",
                  end="2026-01-07", currency="CAD", source="analytics export", destination="website",
                  spend=50, impressions=1000, clicks=100, landing_page_views=20, completed_sales=0,
                  complete=True, variants=[dict(asset_id="a", text="Save time on reports")])
    return history.Observation(**(fields | changes))


class LandingPageCTRTests(unittest.TestCase):
    def setUp(self):
        campaign_profile(self)

    def report(self, *rows):
        history.save_discovery_history("example", list(rows), replace=True)
        return discovery.discovery_report("example")

    def test_clicks_with_loads_reverse_raw_ctr_and_never_allow_scaling(self):
        report = self.report(observation(), observation("b", clicks=60, landing_page_views=45))
        self.assertEqual(report["action"], "guide_creative_test")
        self.assertIsNone(report["leader"])
        guidance = report["traffic_guidance"]
        self.assertFalse(guidance["provisional"])
        first, second = guidance["groups"][0]["ads"]
        self.assertEqual((first["ad_id"], first["landing_page_ctr_pct"], first["ctr_pct"],
                          first["click_to_load_pct"]), ("b", 4.5, 6, 75))
        self.assertEqual((second["landing_page_ctr_pct"], second["ctr_pct"]), (2, 10))
        self.assertFalse(sales_sources._missing("discovery_report", report))

    def test_missing_tracking_is_not_zero_and_platform_clicks_do_not_count(self):
        result = self.report(observation(landing_page_views=None),
                             observation("b", destination="platform", landing_page_views=None))
        self.assertEqual(result["action"], "measure_landing_pages")
        self.assertEqual(result["traffic_guidance"]["missing_measurement_rows"], 1)
        self.assertFalse(result["traffic_guidance"]["groups"])
        result = self.report(observation(landing_page_views=0, clicks=0))
        entry = result["traffic_guidance"]["groups"][0]["ads"][0]
        self.assertEqual(entry["landing_page_ctr_pct"], 0)
        self.assertIsNone(entry["click_to_load_pct"])

    def test_missing_sales_remain_unknown_and_sales_end_fallback(self):
        result = self.report(observation(completed_sales=None))
        self.assertEqual(result["action"], "verify_paid_revenue")
        self.assertTrue(result["traffic_guidance"]["provisional"])
        self.assertTrue(sales_sources._missing("discovery_report", result))
        for fields in (dict(completed_sales=1), dict(completed_sales=None, revenue=12, paid_source="billing"),
                       dict(completed_sales=None, payments=[dict(transaction="refund", amount=0)], paid_source="billing")):
            self.assertIsNone(self.report(observation(**fields))["traffic_guidance"])

    def test_confirmed_zero_revenue_does_not_require_a_second_confirmation(self):
        result = self.report(observation(completed_sales=None, revenue=0, paid_source="founder"))
        self.assertEqual(result["action"], "guide_creative_test")
        self.assertFalse(result["traffic_guidance"]["provisional"])

    def test_separate_dates_audiences_and_unknown_text(self):
        result = self.report(observation(), observation("b", audience="students"),
                             observation("c", end="2026-01-08", complete=False))
        groups = result["traffic_guidance"]["groups"]
        self.assertEqual(len(groups), 3)
        last = next(group["ads"][0] for group in groups if group["end"] == "2026-01-08")
        self.assertIsNone(last["copy"])
        self.assertFalse(last["shared_traits"])

    def test_inconsistent_counts(self):
        for change in (dict(landing_page_views=101), dict(landing_page_views=-1), dict(impressions=None),
                       dict(impressions=10), dict(destination="platform"), dict(revenue=2, paid_source="billing")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                observation(**change)

    def test_weighted_legacy_groups_and_stale_counts(self):
        def ad(i, hook, views, loads):
            return ad_results.AdResult(ad_id=i, hook=hook, source="user", platform="meta",
                completed_sales=0, impressions=views, landing_page_views=loads, clicks=loads)
        ad_results.save_ad_results("example", [ad("1", "speed", 10, 9), ad("2", "speed", 990, 1),
                                                ad("3", "ease", 1000, 25)])
        group = ad_results.compare_ad_results("example", "hook")["platforms"][0]
        self.assertEqual(group["ranked_by"], "landing_page_ctr_pct")
        self.assertEqual([(r["hook"],r["landing_page_ctr_pct"]) for r in group["results"]],
                         [("ease", 2.5), ("speed", 1)])
        ad_results.save_ad_results("example", [ad_results.AdResult(
            platform="meta", ad_id="3", source="user", clicks=35)])
        self.assertEqual(ad_results.compare_ad_results("example","hook")["platforms"][0]["unranked"], 1)

    def test_provider_clicks_are_never_counted_as_page_loads(self):
        now = date.today()
        with patch.object(history_sources.linkedin_ads, "list_inventory", return_value={"data":[]}), \
             patch.object(history_sources.linkedin_ads, "get_performance", return_value={"currency":"CAD",
                 "data":[{"pivotValues":["urn:creative:42"], "impressions":200, "clicks":25, "landingPageClicks":16}]}):
            row = history_sources.linkedin_ad_history("1", now, now)["observations"][0]
        self.assertEqual((row["impressions"],row["clicks"]), (200,25))
        self.assertNotIn("landing_page_views", row)

    def test_registered_connector_accepts_traffic_and_returns_guidance(self):
        async def check():
            data = observation(revenue=0, paid_source="founder").model_dump(mode="json")
            await server.call_tool("save_discovery_history", {"brand":"b", "observations":[data]})
            result = (await server.call_tool("discovery_report", {"brand":"b"}))[1]
            self.assertEqual(result["action"], "guide_creative_test")
            self.assertIn("landing-page CTR", server.instructions)
        asyncio.run(check())
