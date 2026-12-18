import json
from datetime import date
from typing import get_args
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from mcp import types

from campaign_mcp import ad_library_history as library, boards, cli, competitor_ads, competitor_sampling, google_library, library_browser
from tests_support import campaign_profile


class HistoryTests(TestCase):
    def setUp(self):
        campaign_profile(self)

    def test_saved_history_all_providers_including_unrated_and_omitted_ads(self):
        items = [dict(placement=p, hook="Earlier offer", result="Seen in October")
                 for p in boards._placements()]
        saved = boards.save_creative_board(boards.Board(
            brand="Rival", name="Rival", competitor_of="Client", items=items))
        boards.save_creative_board(boards.Board(brand="Rival", name="Private", items=items[:1]))
        boards.save_creative_board(boards.Board(brand="Rival", name="Rival", competitor_of="Client"),
                                   saved["board_id"], saved["revision"])
        page = library.search_competitor_history("rival", query="OCTOBER", limit=2)
        self.assertEqual(page["total"], len(items))
        self.assertEqual(set(page["by_provider"]), set(get_args(competitor_sampling.PROVIDERS)))
        self.assertEqual(page["next_offset"], 2)
        self.assertEqual(library.search_competitor_history("Rival", competitor_of="Other")["total"], 0)
        self.assertEqual(library.search_competitor_history("Rival", query="missing")["total"], 0)
        for provider, count in page["by_provider"].items():
            rows = library.search_competitor_history("Rival", provider=provider)["ads"]
            self.assertEqual(len(rows), count)
            self.assertTrue(all(r["provider"] == provider for r in rows))

    def test_history_windows(self):
        result = competitor_ads._result("A & B", "rival.com", {"google_error": "gap"}, []).structuredContent
        self.assertEqual(set(result["library_scopes"]), set(get_args(competitor_sampling.PROVIDERS)))
        tasks = {t["platform"]: t for t in result["open_in_browser"]}
        self.assertIn("active_status=all", tasks["Meta"]["url"])
        self.assertIn("INACTIVE", tasks["Meta"]["instructions"])
        for link, start, end in [(tasks["LinkedIn"]["url"], "startDate", "endDate"),
                                 (google_library.library_url("rival.com"), "start-date", "end-date")]:
            params = parse_qs(urlsplit(link).query)
            self.assertEqual((date.fromisoformat(params[end][0]) - date.fromisoformat(params[start][0])).days, 364)


class MetaHistoryTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.lookup = self.enterContext(patch.object(library.meta_advertisers, "resolve", return_value={"state": "unverified"}))

    async def test_native_discovery_skips_all_local_resolution(self):
        with patch.object(library.telos_sign_in, "grant") as grant:
            result = await library.search_meta_library("Example")
            self.lookup.assert_not_awaited()
            grant.assert_not_called()
        self.assertEqual(result["coverage"], "browser_pending")
        task = result["open_in_browser"][0]
        self.assertEqual(task["search"], "Example")
        self.assertIn("Claude in Chrome", task["instructions"])
        self.assertNotIn("view_all_page_id=", task["url"])

    async def test_connected_samples_and_identity(self):
        with patch.object(library.telos_sign_in, "grant", return_value=None):
            tools = {t.name for t in await cli.server.list_tools()}
        self.assertTrue({"search_meta_library", "search_competitor_history"} <= tools)
        rows = [{"id": "12", "page_id": 9, "page_name": "Rival", "ad_snapshot_url": "secret"},
                {"id": "13", "page_id": 10, "page_name": "Rival"},
                {"id": "14", "page_id": 15, "page_name": "Other"}]
        wrapped = types.CallToolResult(content=[], structuredContent={"results": json.dumps({"ads": rows})})
        with patch.object(library.telos_sign_in, "grant", return_value=object()), patch.object(
                library.telos_sign_in, "call_tool", return_value=wrapped) as call:
            for status in ("ACTIVE", "INACTIVE", "ALL"):
                result = await library.search_meta_library("Rival", "9", status, "de")
                self.assertEqual(call.await_args.args[2]["arguments"]["countries"], ["DE"])
                args = call.await_args.args[2]
                self.assertEqual(args["name"], "ads_library_search")
                self.assertEqual(args["arguments"]["ad_active_status"], status)
                self.assertEqual(args["arguments"]["page_ids"], ["9"])
                self.assertEqual(result["returned_count"], 1)
                self.assertEqual([r["id"] for r in result["ads"]], ["12"])
                self.assertNotIn("secret", str(result))
            sample = await library.search_meta_library("Rival", fresh=False)
            self.assertEqual(len(sample["ads"]), 2)
            self.assertEqual(sample["coverage"], "needs_review")
            self.assertEqual((await library.search_meta_library("Unrelated", fresh=False))["coverage"], "unverified")

    async def test_local_and_blocked(self):
        with patch.object(library.telos_sign_in, "grant", return_value=None), patch.object(
                library.ads_mcp.PLATFORMS["meta"], "call_tool") as call:
            call.return_value = {"content": [{"text": '{"ads":[]}'}]}
            self.assertEqual((await library.search_meta_library("Rival", fresh=False))["coverage"], "unverified")
            call.return_value = {"isError": True, "content": [{"text": "403 secret"}]}
            result = await library.search_meta_library("Rival", fresh=False)
            self.assertEqual(result["returned_count"], 0)
            self.assertEqual(result["coverage"], "unavailable")
            self.assertNotIn("secret", str(result))

    async def test_older_hosted_samples_and_browser_limits(self):
        result = competitor_ads._result("Rival", "rival.com", {"google_ads": [], "bing_ads": [],
                                         "google_blocked": True}, [])
        result.structuredContent.pop("history_instructions")
        async def checks(tasks, results):
            results["TikTok"] = {"status": "needs_review"}
            results["X"] = {"status": "unavailable", "reason": "HTTP 403"}
        with patch.object(library_browser, "_run", checks):
            updated = await library_browser.complete(result, "Rival", "rival.com")
        pending = {t["platform"] for t in updated.structuredContent["open_in_browser"]}
        self.assertEqual(pending, {"Meta", "Microsoft", "TikTok"})
        self.assertEqual(updated.structuredContent, json.loads(updated.content[0].text))


class AdvertiserResolutionTests(IsolatedAsyncioTestCase):
    def setUp(self):
        campaign_profile(self)
        self.picker = library.meta_advertisers
        self.enterContext(patch.object(library.telos_sign_in, "grant", return_value=None))

    async def test_cached_selection_cross_client_and_ambiguity(self):
        url = self.picker.LIBRARY + "&search_type=page&view_all_page_id="
        self.picker.remember_meta_advertiser("Rival AI", url + "123")
        with patch.object(library.ads_mcp.PLATFORMS["meta"], "call_tool",
                          return_value={"ads": []}) as call:
            result = await library.search_meta_library("rival.ai", status="INACTIVE", fresh=False)
        self.assertEqual(result["advertiser"]["source"], "saved_picker")
        self.assertEqual(call.call_args.kwargs["arguments"]["page_ids"], ["123"])
        self.assertEqual(result["coverage"], "unverified")
        self.picker.remember_meta_advertiser("Rival AI", url + "456")
        self.assertEqual((await self.picker.resolve("Rival AI"))["state"], "ambiguous")
        with patch.object(self.picker.time, "time", return_value=self.picker.time.time() + 31 * 86400):
            self.assertIsNone(self.picker._known("Rival AI"))

    def test_reject_untrusted_or_ambiguous_links(self):
        for url in ("https://evil.test/ads/library/?search_type=page&view_all_page_id=1",
                    self.picker.LIBRARY + "&id=123", self.picker.LIBRARY + "&search_type=keyword&view_all_page_id=1",
                    self.picker.LIBRARY + "&search_type=page&view_all_page_id=1&view_all_page_id=2"):
            self.assertFalse(self.picker.page_number(url))

    async def test_blocked_picker_exact_identity_from_public_api(self):
        with patch.object(self.picker, "resolve", return_value={"state": "unavailable"}), patch.object(
                library.ads_mcp.PLATFORMS["meta"], "call_tool", return_value={"ads": [
                    {"id": "17", "page_name": "Rival.AI", "page_id": "88"},
                    {"id": "18", "page_name": "Rival AI Advisors", "page_id": "99"}]}):
            result = await library.search_meta_library("Rival AI", fresh=False)
        self.assertEqual(result["advertiser"]["page_id"], "88")
        self.assertEqual(result["returned_count"], 1)

    async def test_visible_picker_selects_only_one_matching_page(self):
        from unittest.mock import AsyncMock, MagicMock
        page = MagicMock()
        page.url = self.picker.LIBRARY
        page.goto = AsyncMock(return_value=MagicMock(ok=True))
        page.locator.return_value.inner_text = AsyncMock(return_value="Search ads")
        controls = page.get_by_role.return_value
        controls.count = AsyncMock(return_value=0)
        controls.fill = AsyncMock()
        controls.wait_for = AsyncMock()
        options = controls.locator.return_value.get_by_role.return_value
        options.first.wait_for = AsyncMock()
        options.all_inner_texts = AsyncMock(return_value=["Other", "Rival AI"])
        chosen = options.nth.return_value
        chosen.inner_text = AsyncMock(return_value="Rival AI")
        def select():
            page.url = self.picker.LIBRARY + "&search_type=page&view_all_page_id=99"
        chosen.click = AsyncMock(side_effect=select)
        page.wait_for_url = AsyncMock()
        result = await self.picker._pick(page, "Rival AI")
        self.assertEqual(result["page_id"], "99")
        options.nth.assert_called_once_with(1)
        options.all_inner_texts.return_value = ["Rival AI", "Rival.AI"]
        self.assertEqual((await self.picker._pick(page, "Rival AI"))["state"], "ambiguous")
        chosen.click.assert_awaited_once()
        page.goto.return_value = MagicMock(ok=False, status=403)
        self.assertEqual((await self.picker._pick(page, "Rival AI"))["reason"], "Library HTTP 403")
