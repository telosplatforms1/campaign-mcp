import asyncio
import os
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import httpx
from pydantic import ValidationError
from tests_support import campaign_profile

from campaign_mcp import boards, cli, competitor_ads
from campaign_mcp import competitor_signals as signals
from campaign_mcp import competitor_tracking as tracking
from campaign_mcp import signal_sources as sources


class SignalTests(unittest.TestCase):
    def setUp(self):
        campaign_profile(self)
        self.day = date(2026, 12, 15)
        self.enterContext(patch.object(signals, "today", side_effect=lambda: self.day))
        self.enterContext(
            patch.dict(os.environ, {"CAMPAIGN_MCP_WEEKLY_REDDIT": "", "CAMPAIGN_MCP_LINKEDIN_LIBRARY_BROWSER": ""})
        )

    def make(self, *items):
        data = boards.save_creative_board(
            boards.Board(
                brand="Rival",
                name="Rival",
                competitor_of="Client",
                competitor_domain="rival.example",
                items=[
                    {"placement": "facebook_post", "hook": "Trial", "library_id": str(i + 1), **row}
                    for i, row in enumerate(items or [{}])
                ],
            )
        )
        self.board = data["board_id"]
        self.rev = data["revision"]
        self.item = data["board"]["items"][0]["id"]
        return data

    def current(self):
        return boards.get_creative_board(self.board)["performance"][self.item]

    def add(self, value):
        return tracking.record_competitor_signals(
            self.board,
            self.item,
            self.rev,
            [signals.Evidence(source="meta", scope="EU / UK", metrics={"reach": value})],
        )

    def test_same_week_replaced_prior_week_compared_and_stale_labeled(self):
        self.make()
        self.add(200)
        self.add(250)
        self.assertEqual(len(self.current()["history"]), 1)
        self.day += timedelta(days=7)
        self.assertIn("+120", self.add(370)["title"])
        self.assertEqual(boards.get_creative_board(self.board)["revision"], self.rev)
        self.day += timedelta(days=15)
        self.assertEqual(self.current()["kind"], "stale")
        self.assertEqual(self.add(410)["title"], "EU reach · 410")

    def test_scope_and_identity_do_not_bleed(self):
        data = self.make()
        self.add(100)
        self.day += timedelta(days=7)
        tracking.record_competitor_signals(
            self.board,
            self.item,
            self.rev,
            [signals.Evidence(source="meta", scope="other", metrics={"reach": 200})],
        )
        self.assertNotIn("+100", self.current()["title"])
        first = data["board"]["items"][0]
        first["library_id"] = "55"
        changed = boards.save_creative_board(boards.Board(**data["board"]), self.board, self.rev)
        self.assertFalse(changed["performance"][self.item]["history"])
        self.assertRaises(boards.BoardChanged, self.add, 300)

    def test_weekly_toronto_window_and_manual_refresh(self):
        self.make()
        start = tracking._window(self.day, 11)
        with boards._database() as db:
            db.execute("CREATE TABLE competitor_schedule(site TEXT PRIMARY KEY, hour INTEGER)")
            db.execute("INSERT INTO competitor_schedule VALUES ('Client', 11)")
        state = {"manual": False, "done": set()}
        with patch.object(tracking.time, "time", return_value=start-1):
            self.assertIsNone(tracking._claim(self.board, state))
        with patch.object(tracking.time, "time", return_value=start):
            self.assertIsNotNone(tracking._claim(self.board, state))
            self.assertIsNone(tracking._claim(self.board, state))
        with boards._database() as db:
            db.execute("UPDATE competitor_checks SET lease=?", (start,))
        with patch.object(tracking.time, "time", return_value=start-180):
            state["manual"] = True
            self.assertIsNotNone(tracking._claim(self.board, state))
            self.assertIsNone(tracking._claim(self.board, state))

    def test_lease_prevents_overlap_and_recovers_on_expiry(self):
        self.make()
        state = {"done": set(), "manual": False}
        with patch.object(tracking.time, "time", return_value=1000):
            self.assertIsNotNone(tracking._claim(self.board, state))
            self.assertIsNone(tracking._claim(self.board, state))
        with patch.object(tracking.time, "time", return_value=1181):
            self.assertIsNotNone(tracking._claim(self.board, state))

    def test_weekly_without_backfill_or_zero_on_failure(self):
        self.make()
        with patch.object(
            tracking.Collector, "read", return_value=(sources.evidence("meta", "EU / UK", reach=320), "")
        ) as read:
            asyncio.run(tracking.due())
            asyncio.run(tracking.due())
            self.assertEqual(read.await_count, 1)
            self.day += timedelta(days=7)
            read.side_effect = RuntimeError("private-credential")
            asyncio.run(tracking.due())
        current = self.current()
        self.assertEqual(len(current["history"]), 1)
        self.assertEqual(current["history"][0]["metrics"]["reach"], 320)
        self.assertNotIn("private-credential", str(current))
        self.assertTrue(current["note"])
        self.assertEqual(current["due"], "2026-12-29")

        self.day += timedelta(days=1)
        current = self.add(400)
        self.assertFalse(current["note"])
        self.assertTrue(current["runs"][0]["gap"])
        self.assertEqual(current["due"], "2026-12-29")

    def test_weekly_refresh_reassesses_after_collecting_all_peers(self):
        self.make({}, {}, {}, {})

        async def read(_board, _item, _provider, key):
            return sources.evidence("meta", "EU", first="2026-12-01" if key == "1" else "2026-12-12",
                                    status="active", variants=2 if key == "1" else 1), ""

        with patch.object(tracking.Collector, "read", side_effect=read):
            result = asyncio.run(tracking.refresh_competitor_signals(self.board))
        self.assertEqual(result["assessments_updated"], 4)
        self.assertEqual(self.current()["assessment"]["verdict"], "likely_performing")
        self.assertFalse(self.current()["assessment"]["needs_review"])
        self.assertEqual(asyncio.run(tracking.refresh_competitor_signals(self.board))["assessments_updated"], 0)

        self.day += timedelta(days=7)
        with patch.object(tracking.Collector, "read", return_value=([], "Library unavailable.")):
            asyncio.run(tracking.refresh_competitor_signals(self.board))
        current = self.current()
        self.assertEqual(current["assessment"]["verdict"], "insufficient_evidence")
        self.assertIn("Library unavailable", current["assessment"]["reason"])
        self.assertFalse(current["assessment"]["needs_review"])
        self.assertEqual(len(current["history"]), 1)

    def test_domain_auctions_are_never_creative_results(self):
        self.make({"placement": "google_search"})
        with self.assertRaises(boards.DraftError):
            tracking.record_auction_insights(
                self.board, self.rev, "other.example", "US", {"impression_share": "70%"}
            )
        tracking.record_auction_insights(
            self.board, self.rev, "rival.example", "US Search · December", {"impression_share": "<10%"}
        )
        self.assertIn("<10%", str(boards.get_creative_board(self.board)["auction_context"]))
        self.assertEqual(self.current()["history"], [])

    def test_reject_wrong_platform_paid_metrics_and_age(self):
        self.make()
        with self.assertRaises(boards.DraftError):
            tracking.record_competitor_signals(
                self.board,
                self.item,
                self.rev,
                [signals.Evidence(source="top_ads", scope="US", metrics={"ctr_top": 7})],
            )
        for metrics in [{"roas": 5}, {"ctr_top": 150}, {"ctr_top": True}, {"revenue": 1}]:
            with self.assertRaises(ValidationError):
                signals.Evidence(source="top_ads", scope="US", metrics=metrics)
        with self.assertRaises(ValidationError):
            signals.Evidence(
                source="reddit", scope="Sample", metrics={"sightings": 5}, observed_on=self.day + timedelta(days=1)
            )

    def test_local_tools_and_legacy_board(self):
        tools = {tool.name for tool in asyncio.run(cli.server.list_tools())}
        self.assertTrue(
            {"record_competitor_signals", "refresh_competitor_signals", "record_auction_insights"} <= tools
        )
        self.make({"library_id": ""})
        self.assertEqual(self.current()["kind"], "unknown")
        asyncio.run(tracking.due())
        self.assertIn("library ID", self.current()["note"])

    def test_manual_reddit_and_tiktok_rank(self):
        data = self.make(
            {
                "placement": "reddit_post",
                "signals": [
                    {"source": "reddit", "scope": "Sample", "metrics": {"sightings": 12}},
                    {"source": "inspiration", "scope": "Traffic", "metrics": {"featured": True}},
                ],
            },
            {
                "placement": "tiktok_video",
                "signals": [{"source": "top_ads", "scope": "US", "metrics": {"ctr_top": 7}}],
            },
        )
        self.assertEqual(self.current()["title"], "Reddit selection")
        self.assertEqual(list(data["performance"].values())[1]["title"], "CTR · Top 7%")
        with (
            patch.object(competitor_ads, "_library") as lookup,
            patch.object(sources, "read_detail", return_value=[]),
        ):
            with patch.object(sources, "detail_url", return_value=""):
                asyncio.run(tracking.due())
            lookup.assert_not_called()
        self.assertIn("off", self.current()["note"])

    def test_meta_batch_once_match_by_id(self):
        self.make({}, {})

        async def collect(found, *args):
            found["meta_ads"] = [{"id": "2", "eu_total_reach": 102}, {"id": "1", "eu_total_reach": 51}]

        with patch.object(competitor_ads, "_library", side_effect=collect) as fetch:
            asyncio.run(tracking.due())
            self.assertEqual(fetch.await_count, 1)
        self.assertEqual(self.current()["title"], "EU reach · 51")
        self.assertEqual(self.current()["same_hook"], 2)

    def test_meta_uses_existing_connector_when_archive_token_is_missing(self):
        data = self.make({}, {})

        async def collect(found, *args):
            found["meta_error"] = "No authorized Meta Ad Library research connection."
            found["meta_missing_access"] = True

        rows = [
            {"id": "1", "page_name": "Rival", "ad_delivery_start_time": 1795564800},
            {"id": "2", "page_name": "Other advertiser", "ad_delivery_start_time": "2026-11-25"},
            {"id": "3", "page_name": "Rival", "ad_delivery_start_time": "2026-11-26"},
        ]
        with (patch.object(competitor_ads, "_library", side_effect=collect),
              patch.object(tracking.ad_library_history, "connected_meta_ads", return_value=rows) as lookup):
            asyncio.run(tracking.due())
        lookup.assert_awaited_once_with({"search_terms": "Rival"}, "ACTIVE")
        self.assertEqual(self.current()["history"][0]["metrics"], {"first": "2026-11-25", "status": "active"})
        second = boards.get_creative_board(self.board)["performance"][data["board"]["items"][1]["id"]]
        self.assertEqual(second["history"], [])
        self.assertIn("Delivery unknown", second["note"])

    def test_export_matching(self):
        self.make({"placement": "x_post", "library_id": "123"})
        report = 'Post ID,Impressions,Reach\n123,"1,200",600\n124,10,4'
        result = tracking.record_competitor_signals(
            self.board, self.item, self.rev, x_csv=report, x_scope="FR · Dec 1–7"
        )
        self.assertIn(["Frequency", "2.00×"], result["history"][0]["fields"])
        with self.assertRaises(ValueError):
            sources.x_report(report + "\n123,9,2", "123", "DE")

    def test_apple_live_shape_and_weekly_id(self):
        row = {
            "adId": "00acbcb3fa383d7fa64888218dab26a4",
            "appId": 99,
            "countryOrRegion": "FR",
            "adLocaleVariations": [{}, {}],
            "firstImpressionDate": "2026-12-10 00:00:00.0",
        }

        def handler(request):
            self.assertEqual(request.headers["accept"], "application/json")
            if request.url.path.endswith("entities"):
                return httpx.Response(200, json={"data": [{"id": 99, "name": "Rival: Go", "type": "APP"}]})
            return httpx.Response(200, json={"data": [row] if request.url.path.endswith("-ads") else row})

        client = httpx.Client
        with patch.object(httpx, "Client", lambda **opts: client(transport=httpx.MockTransport(handler), **opts)):
            item = sources.apple_search("Rival")[0]
            self.make({"placement": "apple_search", "library_id": item["library_id"]})
            asyncio.run(tracking.due())
        self.assertEqual(self.current()["title"], "Locale variants · 2")
        self.assertEqual(self.current()["history"][0]["metrics"]["first"], "2026-12-10")

    def test_x_export_never_forwards_bearer(self):
        def handler(req):
            if req.url.host == "api.twitter.com":
                self.assertEqual(req.headers["Authorization"], "Bearer test")
                result = {"exportId": "e"} if req.method == "POST" else {"downloadUrl": "https://ton.x.com/report"}
                return httpx.Response(200, json={"data": result})
            self.assertNotIn("Authorization", req.headers)
            return httpx.Response(200, text="Post ID,Reach\n33,4")

        with (
            patch.dict(os.environ, {"CAMPAIGN_MCP_X_LIBRARY_TOKEN": "test"}),
            httpx.Client(transport=httpx.MockTransport(handler)) as c,
        ):
            self.assertIn("33,4", sources.x_export(c, "1", "DE")[0])

    def test_detail_parsers_preserve_scope_ranges_and_percentiles(self):
        for provider, body, expected in [
            ("top_ads", "CTR\nTop 7%\nLikes 3M\nBudget High", {"ctr_top": 7, "likes": 3000000, "budget": "High"}),
            ("tiktok", "Unique users seen\n10K - 20K", {"reach": "10K - 20K"}),
            ("google", "Impressions: 0–1K\nYouTube: 0–1K", {"impressions": "0–1K", "youtube": "0–1K"}),
            ("linkedin", "Estimated total impressions\n10,000 - 20,000", {"impressions": "10,000 - 20,000"}),
            ("openai", "Seen 54 times in 12 questions", {"appearances": 54, "prompts": 12}),
        ]:
            with self.subTest(provider=provider):
                self.assertEqual(sources.page_observations(provider, body)[0].metrics, expected)

    def test_elada_and_host_checks(self):
        item = {"text": {"headline": "Try this", "description": "One app"}}
        body = "999 appearances\nSponsored\nTry this\nOne app\nSeen 14 times\nSponsored\nOther\nSeen 55 times"
        self.assertEqual(
            sources.page_observations("openai", sources.elada_card(body, item))[0].metrics["appearances"], 14
        )
        self.assertEqual(sources.elada_card(body + "\nSponsored\nTry this\nOne app", item), "")
        data = self.make(
            {
                "library_id": "",
                "placement": "linkedin_post",
                "source_url": "https://linkedin.com.invalid/ad-library/detail/123",
            }
        )
        self.assertEqual(data["performance"][self.item]["library_id"], "")

    def test_hidden_ad_and_missing_source_are_distinct(self):
        self.make({"signals": [{"source": "meta", "scope": "EU / UK", "metrics": {"status": "inactive"}}]})
        self.assertEqual(self.current()["title"], "Reported inactive")
        with patch.object(competitor_ads, "_meta_ads", return_value=[]):
            asyncio.run(tracking.due())
        self.assertIn("unknown", self.current()["note"])
        self.assertEqual(len(self.current()["history"]), 1)

    def test_tiktok_approved_research_token_and_matching(self):
        def handler(request):
            self.assertEqual(request.headers["Authorization"], "Bearer demo")
            self.assertEqual(request.url.host, "open.tiktokapis.com")
            return httpx.Response(200, json={"data": {"ad": {"id": 123, "reach": {"unique_users_seen": "30K"}}}})

        with (
            patch.dict(os.environ, {"CAMPAIGN_MCP_TIKTOK_LIBRARY_TOKEN": "demo"}),
            httpx.Client(transport=httpx.MockTransport(handler)) as c,
        ):
            self.assertEqual(sources.tiktok_detail(c, "123")[0].metrics["reach"], "30K")
            with self.assertRaises(ValueError):
                sources.tiktok_detail(c, "124")

    def test_advertiser_board_writes_cannot_claim_signals(self):
        with self.assertRaises(boards.DraftError):
            boards.save_creative_board(
                boards.Board(
                    brand="Us",
                    name="Campaign",
                    items=[
                        {
                            "placement": "linkedin_post",
                            "hook": "Trial",
                            "signals": [{"source": "linkedin", "scope": "EU", "metrics": {"impressions": 222}}],
                        }
                    ],
                )
            )
        self.assertEqual(boards.list_campaigns(), [])

    def test_reddit_weekly_opt_in_and_sample_delta(self):
        self.make({"placement": "reddit_post", "library_id": "t3_91"})
        with (
            patch.dict(os.environ, {"CAMPAIGN_MCP_WEEKLY_REDDIT": "1"}),
            patch.object(competitor_ads, "_reddit_ads", return_value=[{"id": "t3_91", "sightings": 7}]) as lookup,
        ):
            asyncio.run(tracking.due())
            self.day += timedelta(days=7)
            lookup.return_value = [{"id": "t3_91", "sightings": 11}]
            asyncio.run(tracking.due())
            self.assertEqual(lookup.call_count, 2)
        self.assertEqual(self.current()["title"], "Sample sightings +4 vs prior week")

    def test_tiktok_top_native_link_and_page_identity(self):
        self.make(
            {
                "placement": "tiktok_video",
                "library_id": "789",
                "source_url": "https://ads.tiktok.com/business/creativecenter/topads/789/pc/en",
            }
        )
        self.assertEqual(self.current()["library_id"], "top-789")
        self.assertRaises(
            boards.DraftError,
            self.make,
            {
                "placement": "linkedin_post",
                "library_id": "789",
                "source_url": "https://www.linkedin.com/ad-library/detail/555",
            },
        )

    def test_check_older_hosted_lookup_preserves_preview(self):
        preview = competitor_ads._result("Rival", "rival.example", {"bing_ads": []}, [b"test"])
        preview.structuredContent.pop("signal_checks")
        with patch.object(sources, "apple_search", return_value=[{"library_id": "abc"}]):
            updated = asyncio.run(competitor_ads.complete_hosted_lookup(preview, "Rival", "rival.example"))
        self.assertEqual(updated.content[1], preview.content[1])
        self.assertEqual(updated.structuredContent["coverage"]["apple"], "needs_review")

    def test_save_from_mcp_and_later_read_preserves_history(self):
        data = self.make(
            {
                "placement": "linkedin_post",
                "signals": [{"source": "linkedin", "scope": "EU", "metrics": {"impressions": "100-500"}}],
            }
        )
        result = asyncio.run(
            cli.server.call_tool(
                "record_competitor_signals",
                {
                    "board_id": self.board,
                    "item_id": self.item,
                    "expected_revision": self.rev,
                    "observations": [{"source": "linkedin", "scope": "EU", "metrics": {"impressions": "500–1K"}}],
                },
            )
        )
        self.assertIn("500–1K", result[0].text)
        saved = boards.save_creative_board(boards.Board.model_validate(data["board"]), self.board, self.rev)
        self.assertEqual(saved["performance"][self.item]["title"], "Impressions · 500–1K")
        self.assertEqual(len(self.current()["history"]), 1)

    def test_analysis_roundtrip_and_reassessment_without_creative_write(self):
        call = {
            "verdict": "likely_performing",
            "confidence": "medium",
            "reason": "EU reach rose while the advertiser kept the same promise.",
            "takeaway": "Test a short trial.",
        }
        data = self.make(
            {"signals": [{"source": "meta", "scope": "EU / UK", "metrics": {"reach": 100}}], "assessment": call}
        )
        self.assertNotIn("assessment_needed", data)
        self.assertEqual(self.current()["assessment"]["reason"], call["reason"])
        self.assertNotIn("assessment", data["board"]["items"][0])
        self.add(150)
        self.assertTrue(self.current()["assessment"]["needs_review"])
        self.assertEqual(boards.get_creative_board(self.board)["assessment_needed"], [self.item])
        call["reason"] = "EU reach is 150 in the latest snapshot."
        asyncio.run(
            cli.server.call_tool(
                "record_competitor_signals",
                {"board_id": self.board, "item_id": self.item, "expected_revision": self.rev, "assessment": call},
            )
        )
        updated = boards.get_creative_board(self.board)
        self.assertEqual(updated["revision"], self.rev)
        self.assertNotIn("assessment_needed", updated)
        self.assertEqual(self.current()["assessment"]["reason"], call["reason"])
        self.day += timedelta(days=14)
        self.assertTrue(self.current()["assessment"]["needs_review"])

    def test_missing_evidence_and_owned_ad_boundaries(self):
        call = {
            "verdict": "likely_underperforming",
            "confidence": "low",
            "reason": "Only a listing was visible.",
            "takeaway": "Wait for a comparable observation.",
        }
        with self.assertRaises(boards.DraftError):
            self.make({"assessment": call})
        call["verdict"] = "insufficient_evidence"
        self.make({"assessment": call})
        self.assertEqual(self.current()["assessment"]["verdict"], "insufficient_evidence")
        with self.assertRaises(boards.DraftError):
            boards.save_creative_board(
                boards.Board(
                    name="Our ad",
                    brand="Us",
                    items=[{"placement": "linkedin_post", "hook": "Trial", "assessment": call}],
                )
            )
        with self.assertRaises(ValidationError):
            signals.Assessment(**call, roas=10)

    def test_competition_workflows_request_judgments(self):
        from campaign_mcp import catalog

        self.assertIn(signals.ANALYSIS, catalog._workflow("example.com"))
        self.assertIn("needs_review", catalog._campaign_plan("Acquisition"))
        lookup = competitor_ads._result("Rival", "rival.example", {}, [])
        self.assertIn("insufficient_evidence", lookup.structuredContent["analysis_instructions"])
        tools = {tool.name: tool for tool in asyncio.run(cli.server.list_tools())}
        self.assertIn("likely_underperforming", tools["find_competitor_ads"].description)
        self.assertIn("assessment", tools["save_creative_board"].inputSchema["$defs"]["BoardItem"]["properties"])


def test_worker_requires_opt_in(monkeypatch):
    monkeypatch.delenv("CAMPAIGN_MCP_COMPETITOR_TRACKING", raising=False)
    monkeypatch.setattr(tracking, "_worker_thread", None)
    with patch.object(tracking.threading, "Thread") as thread:
        tracking.start()
        thread.assert_not_called()
        monkeypatch.setenv("CAMPAIGN_MCP_COMPETITOR_TRACKING", "1")
        tracking.start()
        thread.return_value.start.assert_called_once()
