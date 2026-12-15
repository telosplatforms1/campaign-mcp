import json
import unittest
from unittest.mock import patch

from campaign_mcp import cli, competitor_ads, google_library, library_browser


class PublicBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_dispatch_checks_real_queries_and_preserves_previews(self):
        source = competitor_ads._result("Rival & Co", "rival.com", {
            "google_ads": [{"preview_number": 1}], "bing_ads": [{"id": 123}],
            "meta_error": "API unavailable"}, [b"preview"])
        source.structuredContent["open_in_browser"][0]["url"] = "https://example.invalid/"
        async def run(tasks, checks):
            urls = {task["platform"]: task["url"] for task in tasks}
            self.assertIn("accountOwner=Rival+%26+Co", urls["LinkedIn"])
            self.assertNotIn("Meta", urls)
            self.assertNotIn("Google", urls)
            checks["LinkedIn"] = {"status": "needs_review", "excerpts": ["Rival"]}
            raise TimeoutError

        with patch.object(cli.server, "_dispatch", return_value=source), patch.object(library_browser, "_run", run):
            result = await cli.server.call_tool("find_competitor_ads", {"name":"Rival & Co", "website":"rival.com"})
        found = result.structuredContent
        self.assertEqual(json.loads(result.content[0].text), found)
        self.assertEqual(result.content[1], source.content[1])
        self.assertEqual(found["coverage"]["linkedin"], "needs_review")
        self.assertEqual(found["coverage"]["meta"], "browser_pending")
        self.assertEqual(found["coverage"]["bing"], "found")
        self.assertEqual(found["coverage"]["google"], "found")
        self.assertEqual(found["coverage"]["openai"], "unavailable")
        self.assertEqual(found["open_in_browser"], [competitor_ads._meta_browser_task("Rival & Co", "rival.com")])
        self.assertNotIn("example.invalid", str(result))
        self.assertEqual({t["platform"] for t in found["user_opens"]}, {"Reddit","ChatGPT Ads","TikTok","X"})

    async def test_google_challenge_is_never_retried_and_setup_failure_is_not_no_matches(self):
        source = competitor_ads._result("Rival", "rival.com", {
            "google_blocked": True, "google_error": "captcha",
            "google_library_url": google_library.library_url("rival.com"),
            "bing_error": "unavailable", "meta_ads": [{"id": 1}]}, [])
        with patch.object(library_browser, "_run", side_effect=google_library.BrowserUnavailable("No browser")) as run:
            result = await library_browser.complete(source, "Rival", "rival.com")
        self.assertNotIn("Google", [t["platform"] for t in run.await_args.args[0]])
        self.assertEqual(result.structuredContent["api_coverage"]["meta"], "found")
        self.assertEqual(result.structuredContent["coverage"]["bing"], "unavailable")
        self.assertEqual(result.structuredContent["user_opens"][0]["platform"], "Google")

    async def test_native_meta_survives_older_hosted_result_without_headless_or_manual_retry(self):
        source = competitor_ads._result("Vercel", "vercel.com", {"meta_ads": [{"id": "1"}]}, [])
        data = source.structuredContent
        data["open_in_browser"] = []
        data["coverage"]["meta"] = "found"
        data["user_opens"] = [{"platform": "Meta", "url": "https://example.invalid"}]
        with patch.object(library_browser, "_run") as run:
            result = await library_browser.complete(source, "Vercel", "https://www.vercel.com/pricing")
        run.assert_not_awaited()
        found = result.structuredContent
        self.assertEqual(found["coverage"]["meta"], "browser_pending")
        self.assertEqual(found["api_coverage"]["meta"], "found")
        self.assertEqual(found["user_opens"], [])
        self.assertEqual(found["open_in_browser"], [competitor_ads._meta_browser_task("Vercel", "vercel.com")])

    def test_challenge_and_explicit_empty_search_are_distinct(self):
        self.assertTrue(library_browser._BLOCK.search("Total ads: 0\nSelect 2 objects that are the same shape"))
        self.assertTrue(library_browser._EMPTY.search("No matching ads found"))
        self.assertFalse(library_browser._EMPTY.search("Total ads: 0"))
