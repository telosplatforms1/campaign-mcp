import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from campaign_mcp import credential_context, drafts, openai_ads, summary


ACCOUNT = {"id": "adacct_123", "name": "Example Ads", "timezone": "America/Toronto", "currency_code": "CAD"}


def mock_api(handler):
    def dispatch(request):
        assert request.headers["authorization"] == "Bearer testing-ad-key"
        assert request.url.host == "api.ads.openai.com"
        return handler(request)

    client = httpx.Client(base_url=openai_ads.API, headers={"Authorization": "Bearer testing-ad-key"},
                          transport=httpx.MockTransport(dispatch))
    return patch.object(openai_ads, "_client", return_value=client)


class OpenAIAdsTests(unittest.TestCase):
    def test_report_uses_inclusive_account_dates_and_native_spend(self):
        def respond(request):
            if request.url.path == "/v1/ad_account":
                return httpx.Response(200, json=ACCOUNT)
            self.assertEqual(request.url.path, "/v1/ad_account/insights")
            params = request.url.params
            self.assertEqual(params["aggregation_level"], "ad_account")
            self.assertEqual(params["time_granularity"], "none")
            self.assertEqual(json.loads(params["time_ranges[]"]), {
                "type": "date_range", "since": "2026-11-01", "until": "2026-11-30", "timezone": "America/Toronto",
            })
            self.assertEqual(params.get_list("fields[]"), ["impressions", "clicks", "spend"])
            return httpx.Response(200, json={"data": [{"spend": 12.45, "impressions": 400, "clicks": 10}], "has_more": False})

        def client():
            return httpx.Client(base_url=openai_ads.API, transport=httpx.MockTransport(respond))

        with patch.object(openai_ads, "_client", side_effect=client):
            result = summary.ads_summary(start_date="2026-11-01", end_date="2026-11-30", platforms=["openai"])
        self.assertEqual(result["totals"]["spend"], 12.45)
        self.assertEqual(result["totals"]["currency"], "CAD")
        self.assertEqual(result["totals"]["ctr_pct"], 2.5)
        self.assertFalse(result["partial"])

    def test_inventory_preserves_parent_and_cursor(self):
        def respond(request):
            self.assertEqual(request.url.path, "/v1/ads")
            self.assertEqual(dict(request.url.params), {"ad_group_id": "adgrp_123", "limit": "2", "after": "ad_1"})
            return httpx.Response(200, json={"data": [{"id": "ad_2"}], "has_more": True, "last_id": "ad_2"})

        with mock_api(respond):
            page = openai_ads.list_inventory("ad", "adgrp_123", limit=2, after="ad_1")
        self.assertEqual(page["last_id"], "ad_2")

    def test_hosted_summary_cannot_use_local_advertiser_key(self):
        with patch.dict(os.environ, {"OPENAI_ADS_API_KEY": "testing-ad-key"}), credential_context.use_grants({}):
            self.assertFalse(openai_ads.is_configured())
            result = summary.ads_summary(platforms=["openai"])
        self.assertEqual(result["platforms"]["openai"]["issues"][0]["status"], "signed_out")

    def test_hosted_requests_use_the_key_telos_passes(self):
        from campaign_mcp.oauth import Grant
        with patch.dict(os.environ, {"OPENAI_ADS_API_KEY": "local-key"}), \
             credential_context.use_grants({"openai": Grant("telos-held-key", 4102444800, ())}):
            self.assertTrue(openai_ads.is_configured())
            with openai_ads._client() as client:
                self.assertEqual(client.headers["authorization"], "Bearer telos-held-key")

    def test_approved_creation_resumes_partial_write_and_verifies_placement(self):
        resources = {}
        posts = []
        idempotency = {}
        fail_ad_creation = True

        def respond(request):
            nonlocal fail_ad_creation
            resource = request.url.path.removeprefix("/v1/")
            if resource == "ad_account":
                return httpx.Response(200, json=ACCOUNT)
            if request.method == "POST":
                posts.append(resource)
                if resource == "upload":
                    self.assertIn(b"creative.png", request.content)
                    return httpx.Response(200, json={"file_id": "file_123"})
                body = json.loads(request.content)
                self.assertEqual(body["status"], "paused")
                key = request.headers["idempotency-key"]
                self.assertEqual(key, idempotency.setdefault(resource, key))
                if resource == "ads" and fail_ad_creation:
                    fail_ad_creation = False
                    raise httpx.ReadTimeout("Timed out before the ad response", request=request)
                ids = {"campaigns": "cmpn_123", "ad_groups": "adgrp_123", "ads": "ad_123"}
                resources[resource] = {"id": ids[resource], **body}
                return httpx.Response(200, json=resources[resource])
            if resource == "campaigns/cmpn_123":
                self.assertEqual(resources["campaigns"]["targeting"], {"locations": {"countries": ["CA", "US"]}})
                self.assertEqual(resources["campaigns"]["budget"], {"daily_spend_limit_micros": 50_250_000})
                return httpx.Response(200, json=resources["campaigns"])
            parent = {"ad_groups": "campaign_id", "ads": "ad_group_id"}[resource]
            row = resources[resource].copy()
            self.assertEqual(request.url.params[parent], row.pop(parent))
            return httpx.Response(200, json={"data": [row], "has_more": False})

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            "CAMPAIGN_MCP_SANDBOX_FILE": str(Path(directory) / "campaign.sqlite3"),
        }):
            image = Path(directory) / "creative.png"
            image.write_bytes(b"\x89PNG\r\n\x1a\nmock image payload")
            brief = drafts.AdBrief(image_id=drafts.import_image(image)["image_id"], headline="See our example",
                                   description="Example body.", destination_url="https://example.com/ads",
                                   countries=["US", "CA"], audience="Example audience", hook="ease")
            variant = drafts.AdVariant(account_id=ACCOUNT["id"], account_name=ACCOUNT["name"], format="chat_card",
                placement=drafts.AdPlacement(action="new_campaign", campaign_name="Example Campaign",
                                             group_name="Example Group", budget="CAD 50.25/day"),
                audience={"bidding_strategy": "maximize_clicks", "context_hints": ["Example audience"]})
            draft = drafts.prepare_ad(brief, {"openai": variant})
            draft_id, revision = draft["draft_id"], draft["revision"]
            with self.assertRaisesRegex(drafts.DraftError, "Approve"):
                openai_ads.create_paused_ad(draft_id, revision)
            drafts.approve_ad(draft_id, revision, ["openai"])
            with mock_api(respond), self.assertRaisesRegex(openai_ads.OpenAIAdsError, "same approved revision"):
                openai_ads.create_paused_ad(draft_id, revision)
            with mock_api(respond):
                result = openai_ads.create_paused_ad(draft_id, revision)
            with mock_api(respond):
                self.assertEqual(openai_ads.create_paused_ad(draft_id, revision), result)
            edited = drafts.prepare_ad(brief, {"openai": variant, "x": variant}, draft_id, revision)
            self.assertNotEqual(edited["revision"], revision)
            with mock_api(respond):
                self.assertEqual(openai_ads.create_paused_ad(draft_id, edited["revision"]), result)

        self.assertEqual(posts, ["upload", "campaigns", "ad_groups", "ads", "ads"])
        self.assertEqual(len(set(idempotency.values())), 3)
        self.assertEqual(result["ad_id"], "ad_123")
        self.assertEqual(result["status"], "paused")
