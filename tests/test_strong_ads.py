import asyncio
from datetime import date, timedelta
from unittest import TestCase
from unittest.mock import patch

from campaign_mcp import boards, cli, competitor_signals, strong_ads
from tests_support import campaign_profile


class StrongAdsTests(TestCase):
    def setUp(self):
        campaign_profile(self)
        self.day = date(2026, 12, 15)
        self.enterContext(patch.object(competitor_signals, "today", side_effect=lambda: self.day))

    def save(self, brand, owner):
        def ad(i, verdict):
            return dict(placement="facebook_post", hook="Trial", library_id=str(i),
                        signals=[dict(source="meta", scope="EU", metrics={"reach": 240})],
                        assessment=dict(verdict=verdict, confidence="medium", reason="Rising reach.",
                                        takeaway="Test the offer.") if verdict else None)
        return boards.save_creative_board(boards.Board(
            name=brand, brand=brand, competitor_of=owner, text={"headline": brand},
            items=[ad(1, "likely_performing"), ad(2, "still_testing"), ad(3, None)]))

    def test_gallery_and_mcp(self):
        first = self.save("A", "Client")
        second = self.save("B", "Other")
        boards.save_creative_board(boards.Board(brand="Mine", name="Private"))
        view = strong_ads.board_view()
        self.assertEqual([i["text"]["headline"] for i in view["board"]["items"]], ["B", "A"])
        self.assertEqual(set(view["performance"]), {i["id"] for i in view["board"]["items"]})
        result = asyncio.run(cli.server.call_tool("analyze_strong_competitor_ads", {"limit": 1}))
        report = result[1] if isinstance(result, tuple) else result.structuredContent
        self.assertEqual((report["total"], report["examined"], report["next_offset"]), (2, 6, 1))
        self.assertEqual(report["repeated_hooks"], {"Trial": 2})
        self.assertEqual(report["ads"][0]["board_id"], second["board_id"])
        page = strong_ads.analyze_strong_competitor_ads(offset=1, platform="facebook")
        self.assertIsNone(page["next_offset"])
        self.assertEqual(page["ads"][0]["item_id"], first["board"]["items"][0]["id"])
        self.assertEqual(strong_ads.analyze_strong_competitor_ads(competitor_of="Client")["total"], 1)
        self.assertEqual(strong_ads.analyze_strong_competitor_ads(competitor="b")["total"], 1)
        self.assertEqual(strong_ads.analyze_strong_competitor_ads(platform="Google")["total"], 0)
        self.assertEqual(boards.get_creative_board(first["board_id"])["revision"], first["revision"])

    def test_outdated_assessments_drop_out(self):
        self.save("Rival", "Client")
        self.day += timedelta(days=14)
        self.assertEqual(strong_ads.board_view()["board"]["items"], [])
        self.assertEqual(strong_ads.analyze_strong_competitor_ads()["total"], 0)
