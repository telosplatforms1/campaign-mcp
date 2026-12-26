import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from campaign_mcp import google_library as library

URL = library.library_url("rival.com")
AD = library.ORIGIN + "/advertiser/AR123/creative/CR456?region=anywhere"


class GoogleLibraryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        driver = self.enterContext(patch.object(library, "async_playwright")).return_value.__aenter__.return_value
        self.launch = driver.chromium.launch
        self.browser = self.launch.return_value
        self.page = self.browser.new_page.return_value
        def navigate(url, **kwargs):
            self.page.url = url
            return MagicMock(ok=True)

        self.page.goto.side_effect = navigate
        self.page.locator = MagicMock()
        self.page.locator.return_value.evaluate_all = AsyncMock(return_value=[[AD, "Rival"]])
        self.page.wait_for_function.return_value.json_value.return_value = True
        self.page.get_by_text = MagicMock()
        self.page.get_by_text.return_value.first.is_visible = AsyncMock(return_value=False)

    async def test_success_deduplicates_and_retains_date_and_advertiser(self):
        self.page.locator.return_value.evaluate_all.return_value = [[AD, "Rival"], [AD, "Rival"]]
        image = self.page.locator.return_value.first
        image.wait_for = AsyncMock()
        image.screenshot = AsyncMock(return_value=b"creative")
        self.page.locator.return_value.inner_text = AsyncMock(return_value="Last shown: Jun 9, 2026\nFormat: Text")
        with patch.object(library, "_recognize", return_value="One key."):
            result, images = await library.search("rival.com")
        self.assertEqual(result["google_ads"], [{"source_url": AD, "advertiser": "Rival", "format": "Text",
                          "last_shown": "Jun 9, 2026", "preview_number": 1, "ocr_text": "One key."}])
        self.assertEqual(images, [b"creative"])
        self.assertEqual(self.page.goto.await_count, 2)
        self.browser.close.assert_awaited_once()

    async def test_only_explicit_empty_state_counts_as_no_matches(self):
        self.page.locator.return_value.evaluate_all.return_value = []
        result, _ = await library.search("rival.com")
        self.assertNotIn("google_ads", result)
        self.assertIn("google_error", result)
        self.page.get_by_text.return_value.first.is_visible.return_value = True
        result, _ = await library.search("rival.com")
        self.assertEqual(result["google_ads"], [])
        self.assertNotIn("google_error", result)

    async def test_challenge_stops_before_ad_navigation(self):
        self.page.wait_for_function.return_value.json_value.return_value = "blocked"
        result, _ = await library.search("rival.com")
        self.assertIn("verification", result["google_error"])
        self.page.goto.assert_awaited_once()
        self.browser.close.assert_awaited_once()

    async def test_untrusted_links_are_not_followed(self):
        self.page.locator.return_value.evaluate_all.return_value = [
            [AD.replace("google.com", "google.com.invalid"), "Rival"],
            ["https://invalid.example/advertiser/AR123/creative/CR456", "Rival"]]
        result, _ = await library.search("rival.com")
        self.page.goto.assert_awaited_once()
        self.assertNotIn("google_ads", result)

    async def test_redirect_to_another_domain_query_is_not_a_match(self):
        self.page.goto.side_effect = None
        self.page.url = library.library_url("other.com")
        result, _ = await library.search("rival.com")
        self.assertIn("redirected", result["google_error"])
        self.assertNotIn("google_ads", result)

    async def test_http_block_stops_at_listing(self):
        self.page.goto.side_effect = None
        self.page.goto.return_value = MagicMock(ok=False, status=429)
        result, _ = await library.search("rival.com")
        self.assertIn("429", result["google_error"])
        self.page.goto.assert_awaited_once()

    async def test_missing_browser_returns_manual_link(self):
        self.launch.side_effect = library.Error("private system path")
        result, _ = await library.search("rival.com")
        self.assertIn("playwright install chromium", result["google_error"])
        self.assertNotIn("private system path", str(result))
        self.assertEqual(result["google_library_url"], URL)

    async def test_timeout_preserves_already_read_ads(self):
        self.page.locator.return_value.evaluate_all.return_value = [
            [AD, "Rival"], [AD.replace("CR456", "CR789"), "Rival"]]
        with patch.object(library, "_preview", side_effect=[
                ({"source_url": AD}, b"ok"), library.BrowserTimeout("timeout")]):
            result, images = await library.search("rival.com")
        self.assertEqual(len(result["google_ads"]), 1)
        self.assertIn("google_error", result)
        self.assertEqual(images, [b"ok"])

    async def test_history_needs_same_creative_and_confirmed_window(self):
        from urllib.parse import urlsplit
        async def links(script):
            return [AD.split("?")[0] + "?" + urlsplit(self.page.url).query, AD.replace("456", "789")]
        self.page.locator.return_value.evaluate_all = links
        rows = [{"source_url": AD}, {"source_url": AD.replace("456", "789")}]
        await library._history(self.page, "rival.com", rows)
        self.assertIn("prior_window", rows[0])
        self.assertNotIn("prior_window", rows[1])
