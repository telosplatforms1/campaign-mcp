import asyncio
import base64
import json
import os
import unittest
from contextlib import nullcontext
from unittest.mock import patch

import httpx

from campaign_mcp import competitor_ads, google_library
from campaign_mcp.credential_context import use_grants
from campaign_mcp.oauth import Grant, SignInError

ADS = [
    {"AdId": 1, "Title": "One API", "Description": "Every model.", "DisplayUrl": "rival.com", "DestinationUrl": "https://www.rival.com/a"},
    {"AdId": 2, "Title": "One API", "Description": "Every model.", "DisplayUrl": "rival.com", "DestinationUrl": "https://rival.com/b"},
    {"AdId": 3, "Title": "Other", "Description": "Same name.", "DisplayUrl": "notrival.com", "DestinationUrl": "https://notrival.com"},
]


class CompetitorAdsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {competitor_ads.REDDIT_TOKEN: "", competitor_ads.META_TOKEN: ""}))
        self.enterContext(patch.object(competitor_ads.sources, "apple_search", return_value=[]))
        self.google = self.enterContext(patch.object(google_library, "search", return_value=(
            {"google_library_url": google_library.library_url("rival.com"), "google_ads": []}, [])))

    def find(self, *ads, hosted=False):
        ads = list(ads)
        def respond(request):
            if request.url.path.endswith("/Advertisers"):
                return httpx.Response(200, json={"value": [{"AdvertiserId": 7}]})
            if "/Ads/" in request.url.path:
                return httpx.Response(200, json={"AdId": 1, "AdDetails": {"TotalImpressionsRange": "1K–5K"}})
            self.assertEqual(request.url.params["advertiserId"], "7")
            return ads.pop(0) if len(ads) > 1 else ads[0]

        client = httpx.Client
        with use_grants({}) if hosted else nullcontext(), patch.object(
                competitor_ads, "_meta_ads", side_effect=SignInError("signed out")), patch.object(competitor_ads.httpx, "Client", lambda **options: client(transport=httpx.MockTransport(respond), **options)):
            self.result = asyncio.run(competitor_ads.find_competitor_ads("Rival & Co", "https://www.rival.com/pricing"))
            return self.result.structuredContent

    def test_bing_ads_are_distinct_and_belong_to_the_competitor(self):
        found = self.find(httpx.Response(200, json={"value": ADS}))
        self.assertEqual([ad["destination_url"] for ad in found["bing_ads"]], ["https://www.rival.com/a"])
        self.assertEqual(found["bing_ads"][0]["signals"][0]["metrics"]["impressions"], "1K–5K")
        links = {link["platform"]: link["url"] for link in found["open_in_browser"]}
        self.assertIn("accountOwner=Rival+%26+Co", links["LinkedIn"])
        self.assertNotIn("q=", links["Meta"])
        self.google.assert_awaited_once_with("rival.com")
        self.assertIn("domain=rival.com", found["google_library_url"])
        self.assertEqual(found["coverage"]["google"], "no_matches")

    def test_a_short_burst_limit_is_waited_out(self):
        with patch.object(competitor_ads.time, "sleep") as sleep:
            found = self.find(httpx.Response(429), httpx.Response(200, json={"value": ADS}))
        sleep.assert_called_once()
        self.assertEqual(len(found["bing_ads"]), 1)

    def test_the_other_libraries_are_still_offered_when_bing_fails(self):
        found = self.find(httpx.Response(500))
        self.assertIn("Microsoft", {t["platform"] for t in found["open_in_browser"]})
        self.assertIn("bing_error", found)
        self.assertNotIn("bing_ads", found)
        self.assertNotIn("meta_error", found)
        self.assertEqual(found["api_coverage"]["meta"], "not_configured")

    def test_hosted_and_local_send_the_same_browser_tasks(self):
        for hosted in (True, False):
            found = self.find(httpx.Response(200, json={"value": ADS}), hosted=hosted)
            tasks = {t["platform"]: t for t in found["open_in_browser"]}
            self.assertEqual(set(tasks), {"LinkedIn", "Meta", "X", "TikTok", "Reddit", "ChatGPT Ads"})
            self.assertEqual(tasks["Meta"]["browser"], "harness_native")
            self.assertEqual(tasks["Meta"]["search"], "Rival & Co")
            self.assertEqual(tasks["Meta"]["domain"], "rival.com")
            self.assertIn("third-party", tasks["ChatGPT Ads"]["scope"])
            self.assertNotIn("user_opens", found)
            self.assertEqual(found["coverage"]["x"], "browser_pending")

    def test_google_challenge_is_not_retried_by_the_agent(self):
        self.google.return_value = ({"google_library_url": google_library.library_url("rival.com"),
                                     "google_blocked": True, "google_error": "Verification"}, [])
        found = self.find(httpx.Response(200, json={"value": []}), hosted=True)
        self.assertEqual(found["user_opens"][0]["platform"], "Google")
        self.assertNotIn("Google", {t["platform"] for t in found["open_in_browser"]})

    def test_partial_results_include_numbered_images_and_browser_link(self):
        from tests_support import PNG
        self.google.return_value = ({"google_library_url": google_library.library_url("rival.com"),
            "google_ads": [{"preview_number": 1, "ocr_text": "One key."}],
            "google_error": "Second preview timed out."}, [PNG])
        found = self.find(httpx.Response(200, json={"value": []}), hosted=True)
        self.assertEqual(found["coverage"], {"google": "partial", "bing": "no_matches", "apple": "no_matches",
                                            "meta": "browser_pending", "reddit": "unavailable", **dict.fromkeys(
                                                ("linkedin", "x", "tiktok", "openai"), "browser_pending")})
        self.assertEqual(found["open_in_browser"][-1]["platform"], "Google")
        self.assertEqual(json.loads(self.result.content[0].text), found)
        self.assertEqual(base64.b64decode(self.result.content[1].data), PNG)

    def test_browser_failure_is_not_an_empty_search_and_does_not_lose_bing(self):
        self.google.side_effect = RuntimeError("private details")
        found = self.find(httpx.Response(200, json={"value": ADS}))
        self.assertEqual(found["coverage"]["google"], "unavailable")
        self.assertNotIn("google_ads", found)
        self.assertNotIn("private details", str(found))
        self.assertEqual(found["coverage"]["bing"], "found")
        self.assertIn("domain=rival.com", found["open_in_browser"][-1]["url"])

    def test_meta_error_reveals_only_status_and_numeric_code(self):
        os.environ[competitor_ads.META_TOKEN] = "research"
        response = httpx.Response(400, json={"error": {"code": 10, "message": "private details"}},
                                  request=httpx.Request("GET", competitor_ads.META))
        with patch.object(competitor_ads, "_meta_ads", side_effect=httpx.HTTPStatusError(
                "private details", request=response.request, response=response)), patch.object(
                competitor_ads, "_bing_ads", return_value=[]):
            result = asyncio.run(competitor_ads.find_competitor_ads("Rival", "rival.com"))
        self.assertIn("code 10", result.structuredContent["meta_error"])
        self.assertNotIn("private details", str(result))

    def test_meta_ads_use_only_the_research_token_and_never_return_it(self):
        os.environ[competitor_ads.META_TOKEN] = "meta-secret"
        grant = Grant(access_token="unrelated", expires_at=9e9, scopes=("ads_read",))
        ad = {"id": "42", "page_name": "Rival", "ad_creative_bodies": ["One key."], "ad_delivery_start_time": "2026-09-21"}
        response = httpx.Response(200, json={"data": [{**ad, "ad_snapshot_url": "meta-secret"}]}, request=httpx.Request("GET", competitor_ads.META))
        with use_grants({"meta": grant}), patch.object(competitor_ads.httpx, "get", return_value=response) as get:
            ads = competitor_ads._meta_ads("rival.com")
        self.assertEqual(ads, [{**ad, "source_url": "https://www.facebook.com/ads/library/?id=42"}])
        self.assertEqual(get.call_args.kwargs["headers"], {"Authorization": "Bearer meta-secret"})
        # ad_snapshot_url would carry the token.
        self.assertNotIn("ad_snapshot_url", get.call_args.kwargs["params"]["fields"])
        self.assertNotIn("meta-secret", str(get.call_args.kwargs["params"]))

    def test_telos_before_advertiser_login(self):
        os.environ.update({competitor_ads.REDDIT_TOKEN: "reddit-research", competitor_ads.META_TOKEN: "meta-research"})
        reddit = {"id": "t3_abc123", "domain": "api.openrouter.ai", "title": "One API",
                  "outbound_url": "https://api.openrouter.ai/test?secret=hidden", "last_seen_at": "2026-10-10",
                  "subreddits": ["python"], "permalink": "https://example.org/not-safe", "advertiser": "OpenRouter"}
        def get(url, **args):
            params = args["params"]
            self.assertFalse(args["follow_redirects"])
            if url == competitor_ads.META:
                self.assertEqual(args["headers"], {"Authorization": "Bearer meta-research"})
                self.assertEqual(params["ad_type"], "ALL")
                self.assertEqual(params["search_terms"], "openrouter.ai")
                data = {"data": [{"id": "52", "page_name": "OpenRouter", "ad_snapshot_url": "hidden"}]}
            else:
                self.assertEqual(url, competitor_ads.REDDIT_LIBRARY)
                self.assertEqual(args["headers"], {"Authorization": "Bearer reddit-research"})
                self.assertEqual(params["domain"], "openrouter.ai")
                data = {"ads": [reddit, reddit, {**reddit, "id":"t3_1", "domain":"notopenrouter.ai"},
                                {**reddit, "id":"t3_2", "outbound_url":"https://openrouter.ai.attacker.org"}]}
            return httpx.Response(200, json=data, request=httpx.Request("GET", url))
        with use_grants({}), patch.object(competitor_ads.oauth, "load_grant") as load, patch.object(
                competitor_ads, "_bing_ads", return_value=[]), patch.object(competitor_ads.httpx, "get", side_effect=get) as api:
            result = asyncio.run(competitor_ads.find_competitor_ads("OpenRouter", "https://openrouter.ai"))
        load.assert_not_called()
        self.assertEqual(api.call_count, 2)
        found = result.structuredContent
        self.assertEqual(found["coverage"]["reddit"], "found")
        self.assertEqual(found["api_coverage"]["meta"], "found")
        self.assertEqual(found["coverage"]["meta"], "browser_pending")
        self.assertEqual(len(found["reddit_ads"]), 1)
        self.assertEqual(found["reddit_ads"][0]["source_url"], "https://www.reddit.com/comments/abc123")
        self.assertEqual({"Reddit", "Meta"} & {t["platform"] for t in found["open_in_browser"]}, {"Meta"})
        for secret in ("hidden", "meta-research", "reddit-research", "attacker.org", "not-safe"):
            self.assertNotIn(secret, str(result))
        self.assertEqual(found, json.loads(result.content[0].text))

    def test_name_fallback_is_scoped_and_never_assumes_same_name_means_same_business(self):
        os.environ.update({competitor_ads.REDDIT_TOKEN: "test", competitor_ads.META_TOKEN: "test"})
        def get(url, **args):
            params = args["params"]
            if url == competitor_ads.META:
                data = {"data": [] if params["search_terms"] == "e2b.dev" else [{"id":"97","page_name":"E2B"}]}
            elif "domain" in params:
                data = {"ads":[]}
            else:
                self.assertEqual(params["q"], "E2B")
                data = {"ads":[{"id":"t3_44","domain":"e2b.example","title":"E2B"}]}
            return httpx.Response(200, json=data, request=httpx.Request("GET",url))
        with use_grants({}), patch.object(competitor_ads, "_bing_ads", return_value=[]), patch.object(
                competitor_ads.httpx, "get", side_effect=get) as api:
            found = asyncio.run(competitor_ads.find_competitor_ads("E2B", "e2b.dev")).structuredContent
        self.assertEqual(api.call_count, 4)
        self.assertEqual(found["api_coverage"]["meta"], "needs_review")
        self.assertEqual(found["coverage"]["reddit"], "no_matches")
        self.assertEqual(found["reddit_ads"], [])

    def test_no_reddit_oauth_fallback_and_no_provider_errors_in_output(self):
        with use_grants({"reddit": Grant("ads-oauth", 9e9, ("adsread",))}), patch.object(
                competitor_ads.httpx, "get") as get:
            with self.assertRaises(SignInError):
                competitor_ads._reddit_ads("vercel.com", "Vercel")
            get.assert_not_called()
        os.environ[competitor_ads.REDDIT_TOKEN] = "private"
        for code, payload in [(401,{"error":"private"}), (429,{}), (200,{"error":"private"}),
                              (200,{"ads":None}), (200,{"ads":[{"id":"bad"}]})]:
            found = {}
            response = httpx.Response(code, json=payload, request=httpx.Request("GET",competitor_ads.REDDIT_LIBRARY))
            with patch.object(competitor_ads.httpx, "get", return_value=response) as get:
                asyncio.run(competitor_ads._library(found, "reddit", "Vercel", "vercel.com"))
            get.assert_called_once()
            self.assertNotIn("private", str(found))
            self.assertIn("reddit_error", found)
            self.assertNotIn("reddit_ads", found)

    def test_local_keys_fill_missing_hosted_access_preserving_google_and_preventing_duplicates(self):
        os.environ.update({competitor_ads.REDDIT_TOKEN:"test", competitor_ads.META_TOKEN:"test"})
        source = competitor_ads._result("Rival","rival.com",{"google_ads":[{"preview_number":1}],
            "meta_error":"Access rejected (HTTP 403).", "bing_ads":[]}, [b"image"])
        with patch.object(competitor_ads, "_meta_ads") as meta, patch.object(
                competitor_ads, "_reddit_ads", return_value=[]) as reddit:
            result = asyncio.run(competitor_ads.complete_hosted_lookup(source, "Rival", "rival.com"))
            again = asyncio.run(competitor_ads.complete_hosted_lookup(result, "Rival", "rival.com"))
        reddit.assert_called_once()
        meta.assert_not_called()
        self.assertIs(again, result)
        self.assertEqual(result.content[1], source.content[1])
        self.assertEqual(result.structuredContent["coverage"]["reddit"], "no_matches")
