import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import httpx

from campaign_mcp import conversion_tracking, credential_context, google, linkedin_ads, oauth, openai_ads, reddit, summary

NOW = datetime.now(timezone.utc)
RECENT, OLD = (NOW - timedelta(days=1)).isoformat(), (NOW - timedelta(days=40)).isoformat()
GRANT = oauth.Grant("token", NOW.timestamp() + 3600, ("r_ads",))


def ms(value):
    return int(datetime.fromisoformat(value).timestamp() * 1000)


class ConversionTrackingTests(unittest.TestCase):
    def mock_http(self, routes):
        """Serve each URL path from routes and record the requests."""
        self.requests = []

        def handler(request):
            self.requests.append(request)
            body = routes[request.url.path]
            return body if isinstance(body, httpx.Response) else httpx.Response(200, json=body)

        client = httpx.Client
        self.enterContext(patch.object(httpx, "Client", lambda **options: client(
            **options, transport=httpx.MockTransport(handler))))
        self.enterContext(credential_context.use_grants({"reddit": GRANT, "linkedin": GRANT, "openai": GRANT}))

    def check(self, platform, **options):
        return conversion_tracking.check_conversion_tracking([platform], **options)["platforms"][platform]

    def reddit(self, fired):
        self.mock_http({
            "/api/v3/me/businesses": {"data": [{"id": "b"}], "pagination": {"next_url": None}},
            "/api/v3/businesses/b/ad_accounts": {"data": [{"id": "a", "name": "Acme"}], "pagination": {"next_url": None}},
            "/api/v3/ad_accounts/a/pixels": {"data": [{"id": "a", "name": "Site"}] if fired is not None else [],
                                             "pagination": {"next_url": None}},
            "/api/v3/pixels/a/last_fired_at": {"data": fired},
        })
        return self.check("reddit")["accounts"][0]

    def test_reddit_page_visits_are_not_conversions(self):
        account = self.reddit({"page_visit": RECENT, "sign_up": None, "custom_events": None, "breakdown": None})
        self.assertEqual((account["status"], account["conversion_events"]), ("tag_only", []))
        self.assertEqual(account["tags"][0]["last_received_at"], RECENT)

    def test_reddit_lists_custom_events_once(self):
        account = self.reddit({"page_visit": RECENT, "sign_up": OLD, "custom": RECENT,
                               "custom_events": [{"name": "Demo", "last_fired_at": RECENT}], "breakdown": {"Demo": RECENT}})
        self.assertEqual(account["status"], "receiving")
        self.assertEqual([event["name"] for event in account["conversion_events"]], ["sign_up", "Demo"])

    def test_reddit_without_recent_events_or_pixel(self):
        self.assertEqual(self.reddit({"page_visit": RECENT, "sign_up": OLD})["status"], "no_recent_events")

    def test_reddit_without_pixel(self):
        self.assertEqual(self.reddit(None)["status"], "not_set_up")

    def google(self, customer, *rows):
        self.enterContext(patch.object(google, "connection_status", return_value={
            "status": "connected", "accounts": ["customers/1234567890"]}))
        self.enterContext(patch.object(google, "search", side_effect=[
            {"results": [{"customer": customer}]}, {"results": list(rows)} if rows else {}]))
        return self.check("google")

    def test_google_uses_the_latest_tag_or_conversion_time(self):
        action = {"id": "1", "name": "Signup", "type": "WEBPAGE", "category": "SIGNUP", "primaryForGoal": True}
        account = self.google({"descriptiveName": "Acme"}, {"conversionAction": action, "metrics": {
            "conversionLastReceivedRequestDateTime": (NOW - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
            "conversionLastConversionDate": OLD[:10]}})["accounts"][0]
        self.assertEqual((account["account_id"], account["status"]), ("1234567890", "receiving"))
        self.assertTrue(account["conversion_events"][0]["primary"])

    def test_google_without_conversion_actions(self):
        self.assertEqual(self.google({"descriptiveName": "Acme"})["accounts"][0]["status"], "not_set_up")

    def test_google_manager_account_is_an_issue(self):
        result = self.google({"manager": True})
        self.assertEqual((result["status"], result["issues"][0]["account_id"]), ("unavailable", "1234567890"))

    def linkedin(self, rules, domains=()):
        self.mock_http({
            "/rest/adAccounts": {"elements": [{"id": 123, "name": "Acme"}]},
            "/rest/conversions": {"elements": rules},
            "/rest/insightTagDomains": {"elements": list(domains)},
        })
        return self.check("linkedin")

    def test_linkedin_reads_rules_and_domains(self):
        account = self.linkedin(
            [{"id": 1, "name": "Signup", "type": "SIGN_UP", "lastCallbackAt": ms(RECENT), "campaigns": ["c"]},
             {"id": 2, "name": "Off", "enabled": False, "lastCallbackAt": ms(RECENT)}],
            [{"insightTag": "t", "domainName": "acme.com", "lastCallbackAt": ms(RECENT)},
             {"insightTag": "t", "domainName": "spam.com", "blocked": True}],
        )["accounts"][0]
        self.assertEqual(account["status"], "receiving")
        self.assertEqual([event["name"] for event in account["conversion_events"]], ["Signup"])
        self.assertEqual([tag["name"] for tag in account["tags"]], ["acme.com"])
        sent = next(request for request in self.requests if request.url.path == "/rest/conversions")
        self.assertIn("account=urn%3Ali%3AsponsoredAccount%3A123&start=0&count=100", str(sent.url))

    def test_linkedin_server_events_are_unverified(self):
        account = self.linkedin([{"id": 1, "name": "Deal", "conversionMethod": "CONVERSIONS_API"}])["accounts"][0]
        self.assertEqual(account["status"], "unverified")
        self.assertNotIn("unverified", account)

    def test_denied_account_is_an_issue(self):
        result = self.linkedin(None)
        self.assertEqual((result["status"], result["issues"][0]["status"]), ("unavailable", "invalid_response"))

    def openai(self, *, events, settings=True, conversions=0):
        def page(*rows):
            return {"data": list(rows), "has_more": False, "last_id": None}

        self.mock_http({
            "/v1/ad_account": {"id": "o", "name": "Acme", "currency_code": "USD", "timezone": "UTC"},
            "/v1/conversions/pixels": page({"id": "cds", "pixel_id": "p", "name": "Site"}),
            "/v1/conversions/event_settings": page(*[
                {"id": "ces", "name": "Signup", "event_type": "lead_created", "campaigns": []}] * settings),
            "/v1/conversions/events": events,
            "/v1/ad_account/insights": page({"conversions": conversions}),
        })
        return self.check("openai")["accounts"][0]

    def test_openai_sampled_event_is_received(self):
        account = self.openai(events={"data": [{"event_type": "lead_created", "received_at_ms": ms(RECENT)}]})
        self.assertEqual(account["status"], "receiving")

    def test_openai_silence_is_unverified_even_without_the_event_stream(self):
        self.assertEqual(self.openai(events=httpx.Response(404))["status"], "unverified")

    def test_openai_attributed_conversions_confirm_tracking(self):
        self.assertEqual(self.openai(events={"data": []}, conversions=3)["status"], "receiving")

    def test_openai_pixel_without_event_setting(self):
        self.assertEqual(self.openai(events={"data": []}, settings=False)["status"], "tag_only")

    def test_one_signed_out_platform_does_not_block_another(self):
        with credential_context.use_grants({}):
            result = conversion_tracking.check_conversion_tracking(["reddit", "linkedin"])["platforms"]
        self.assertEqual({row["issues"][0]["status"] for row in result.values()}, {"signed_out"})
        json.dumps(result)

    def test_default_platforms_include_openai_only_when_configured(self):
        with patch.object(openai_ads, "is_configured", return_value=False):
            self.assertEqual(summary.default_platforms(), ["reddit", "linkedin", "google"])


if __name__ == "__main__":
    unittest.main()
