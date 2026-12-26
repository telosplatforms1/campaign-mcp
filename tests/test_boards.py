import asyncio
import stat
import unittest
from unittest.mock import patch

import httpx
from mcp.server.fastmcp import FastMCP

from campaign_mcp import boards, drafts
from campaign_mcp.catalog import TOOLS, campaign, register_tools
from tests_support import MP4, PNG, campaign_profile


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.directory = campaign_profile(self)
        self.image = boards.import_media(self.write("creative.png", PNG))["media_id"]
        self.other = boards.import_media(self.write("other.png", PNG + b"other"))["media_id"]

    def write(self, name, data):
        path = self.directory / name
        path.write_bytes(data)
        return path

    def board(self, *items, **changes):
        return boards.Board(**{
            "brand": "Example", "name": "Launch", "destination_url": "https://example.com",
            "text": {"headline": "Shared headline", "primary_text": "Shared caption"},
            "items": [{"hook": "discount", **item} for item in items or (
                {"placement": "linkedin_post", "media_ids": [self.image]},
                {"placement": "instagram_reel", "media_ids": [self.image]})],
            **changes,
        })

    def test_every_placement_names_its_source_and_a_real_creation_tool(self):
        tools = {tool.name or tool.function.__name__ for tool in TOOLS}
        placements = boards.list_placements()["placements"]
        self.assertEqual(len({item["key"] for item in placements}), 18)
        self.assertEqual({item["template"] for item in placements},
                         {"vertical_video", "story", "feed_card", "slides", "search_result", "display", "chat_card"})
        for item in placements:
            self.assertTrue(item["source"].startswith("https://") and item["checked"], item["key"])
            self.assertIn(item["create"], tools | {None}, item["key"])
        self.assertEqual([item["key"] for item in placements if "desktop" not in item["surfaces"]], ["facebook_story"])

    def test_a_decision_lasts_until_what_the_user_saw_changes(self):
        saved = boards.save_creative_board(self.board())
        post, reel = saved["board"]["items"]
        self.assertEqual((post["status"], reel["status"]), ("proposed", "proposed"))
        approved = boards.decide(saved["board_id"], saved["revision"], [post["id"], reel["id"]], "approved")
        with self.assertRaisesRegex(drafts.DraftError, "changed"):
            boards.decide(saved["board_id"], saved["revision"], [post["id"]], "approved")

        # The reel has no headline, so a new shared headline only reopens the post.
        board = self.board({"id": post["id"], "placement": "linkedin_post", "media_ids": [self.image]},
                           {"id": reel["id"], "placement": "instagram_reel", "media_ids": [self.image]},
                           text={"headline": "New headline", "primary_text": "Shared caption"})
        revised = boards.save_creative_board(board, saved["board_id"], approved["revision"])
        self.assertEqual([item["status"] for item in revised["board"]["items"]], ["proposed", "approved"])
        with self.assertRaisesRegex(drafts.DraftError, "changed"):
            boards.save_creative_board(board, saved["board_id"], approved["revision"])

    def test_a_past_ad_is_shown_with_its_result_and_cannot_be_decided_or_edited(self):
        ran = {"placement": "google_display", "media_ids": ["https://ads.example/picture"], "result": "Spring, 694 views"}
        stream = httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(200 if request.url.path == "/picture" else 404, content=PNG))).stream
        with patch.object(boards.httpx, "stream", stream):
            saved = boards.save_creative_board(self.board(ran))
            with self.assertRaisesRegex(drafts.DraftError, "https://ads.example/gone"):
                boards.save_creative_board(self.board({**ran, "media_ids": ["https://ads.example/gone"]}))
        item = saved["board"]["items"][0]
        self.assertEqual((item["status"], item["media_ids"]), ("ran", [self.image]))
        for change in (lambda: boards.decide(saved["board_id"], saved["revision"], [item["id"]], "approved"),
                       lambda: boards.edit_item(saved["board_id"], item["id"], saved["revision"], text={"headline": "New"})):
            with self.assertRaisesRegex(drafts.DraftError, "already ran"):
                change()
        self.assertTrue(asyncio.run(boards.wait_for_board_review(saved["board_id"]))["finished"])
        self.assertEqual(boards.get_creative_board()["boards"][0]["ran"], 1)

        # A competitor's ad needs no result to be read only, and stays apart from the brand's own campaigns.
        rival = boards.save_creative_board(self.board({"placement": "bing_search"}, brand="Rival", name="Rival", competitor_of="Example"))
        self.assertEqual(rival["board"]["items"][0]["status"], "ran")
        self.assertEqual([one["name"] for one in boards.get_creative_board()["competitor_boards"]], ["Rival"])
        self.assertEqual([one["name"] for one in boards.get_creative_board()["boards"]], ["Launch"])

        # The same ad planned again, without its result, needs a decision.
        again = boards.save_creative_board(self.board({**ran, "id": item["id"], "media_ids": [self.image], "result": ""}),
                                           saved["board_id"], saved["revision"])
        self.assertEqual(again["board"]["items"][0]["status"], "proposed")

    def test_a_skipped_placement_stays_out_until_the_user_adds_it_back(self):
        saved = boards.save_creative_board(self.board())
        post, reel = saved["board"]["items"]
        approved = boards.decide(saved["board_id"], saved["revision"], [post["id"]], "approved")
        skipped = boards.decide(saved["board_id"], approved["revision"], [reel["id"]], "skipped")
        listed = boards.get_creative_board()["boards"][0]
        self.assertEqual((listed["items"], listed["hooks"]), (1, ["discount"]))

        # New copy from the assistant reopens what is launching, and leaves the skipped reel alone.
        board = self.board({"id": post["id"], "placement": "linkedin_post", "media_ids": [self.other]},
                           {"id": reel["id"], "placement": "instagram_reel", "media_ids": [self.other]})
        revised = boards.save_creative_board(board, saved["board_id"], skipped["revision"])
        self.assertEqual([item["status"] for item in revised["board"]["items"]], ["proposed", "skipped"])
        board.items.pop()
        revised = boards.save_creative_board(board, saved["board_id"], revised["revision"])
        self.assertEqual(revised["board"]["items"][1]["id"], reel["id"])
        back = boards.decide(saved["board_id"], revised["revision"], [reel["id"]], "proposed")
        self.assertEqual([item["status"] for item in back["board"]["items"]], ["proposed", "proposed"])

    def test_the_assistant_continues_once_everything_launching_is_decided(self):
        saved = boards.save_creative_board(self.board())
        board_id, (post, reel) = saved["board_id"], saved["board"]["items"]

        async def review_while_waiting():
            waiting = asyncio.create_task(boards.wait_for_board_review(board_id))
            await asyncio.sleep(0.05)
            skipped = boards.decide(board_id, saved["revision"], [reel["id"]], "skipped")
            self.assertFalse(waiting.done())
            boards.decide(board_id, skipped["revision"], [post["id"]], "changes_requested", "Shorter")
            return await waiting

        with patch.object(boards, "REVIEW_WAIT_SECONDS", 0):
            self.assertEqual(asyncio.run(boards.wait_for_board_review(board_id)), {"finished": False, "to_review": 2})
        done = asyncio.run(review_while_waiting())
        self.assertTrue(done["finished"])
        self.assertEqual(done["board"]["items"][0]["note"], "Shorter")

        # Nothing left to launch is not an approval to carry on.
        boards.decide(board_id, done["revision"], [post["id"]], "skipped")
        with patch.object(boards, "REVIEW_WAIT_SECONDS", 0):
            self.assertEqual(asyncio.run(boards.wait_for_board_review(board_id)), {"finished": False, "to_review": 0})

    def test_user_edits_and_notes_reach_the_assistant(self):
        saved = boards.save_creative_board(self.board())
        board_id, (post, reel) = saved["board_id"], saved["board"]["items"]
        edited = boards.edit_item(board_id, post["id"], saved["revision"], text={"headline": "Mine"}, media_ids=[self.other])
        unchanged = boards.edit_item(board_id, post["id"], edited["revision"], text={"headline": "Mine"})
        self.assertEqual(unchanged["revision"], edited["revision"])
        boards.decide(board_id, edited["revision"], [reel["id"]], "changes_requested", "Use a calmer opening")
        post, reel = boards.get_creative_board(board_id)["board"]["items"]
        self.assertEqual((post["text"], post["media_ids"], post["user_edited"]), ({"headline": "Mine"}, [self.other], ["headline", "media"]))
        self.assertEqual((reel["status"], reel["note"]), ("changes_requested", "Use a calmer opening"))
        self.assertEqual(boards.get_creative_board()["boards"][0]["board_id"], board_id)

    def test_a_campaign_starts_empty_and_keeps_the_name_the_user_gives_it(self):
        started = boards.save_creative_board(boards.Board(brand="Example", name="Cheaper AI for CFOs"))
        later = boards.save_creative_board(self.board())
        with patch.object(boards, "REVIEW_WAIT_SECONDS", 0):
            self.assertFalse(asyncio.run(boards.wait_for_board_review(started["board_id"]))["finished"])
        renamed = boards.rename(started["board_id"], "Smaller AI bills")
        self.assertEqual([(one["name"], one["items"], one["proposed"], one["platforms"]) for one in boards.list_campaigns()],
                         [("Launch", 2, 2, ["LinkedIn", "Instagram"]), ("Smaller AI bills", 0, 0, [])])
        self.assertEqual(boards.list_campaigns()[0]["media"], [{"id": self.image, "type": "image", "format": "png"}])

        # The assistant has to read the new name before it can save over it, and decisions survive a rename.
        with self.assertRaisesRegex(drafts.DraftError, "changed"):
            boards.save_creative_board(self.board(), started["board_id"], started["revision"])
        approved = boards.decide(later["board_id"], later["revision"], [later["board"]["items"][0]["id"]], "approved")
        self.assertEqual(boards.rename(later["board_id"], "Mine")["board"]["items"], approved["board"]["items"])
        self.assertTrue(renamed["board"]["updated_at"])

    def test_board_rejects_unknown_placements_and_missing_media(self):
        with self.assertRaisesRegex(drafts.DraftError, "billboard"):
            boards.save_creative_board(self.board({"placement": "billboard"}))
        with self.assertRaisesRegex(drafts.DraftError, "Import"):
            boards.save_creative_board(self.board({"placement": "linkedin_post", "media_ids": ["../../etc/passwd"]}))
        self.assertEqual(boards.get_creative_board(), {"boards": [], "competitor_boards": []})

    def test_videos_are_private_files_and_images_work_in_ad_previews(self):
        video = boards.import_media(self.write("clip.mov", MP4))
        self.assertEqual((video["type"], video["format"]), ("video", "mp4"))
        content_type, path = boards.read_media(video["media_id"])
        self.assertEqual((content_type, path.read_bytes()), ("video/mp4", MP4))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertEqual([file.name for file in path.parent.iterdir()], [path.name])
        self.assertEqual(boards.read_media(self.image), ("image/png", PNG))
        with drafts._database() as connection:
            self.assertEqual(drafts._image(connection, self.image), ("png", PNG))
        self.assertEqual(boards.import_media(self.write("clip.webm", b"\x1aE\xdf\xa3 webm"))["format"], "webm")
        for data in (b"<svg></svg>", b"<html>", b"\0\0\0\x18ftypheic0000"):
            with self.assertRaisesRegex(drafts.DraftError, "PNG or JPEG"):
                boards.import_media(self.write("other", data))
        with patch.object(boards, "MAX_VIDEO_BYTES", 8), self.assertRaisesRegex(drafts.DraftError, "200 MiB"):
            boards.import_media(self.write("large.mp4", MP4))


class BoardToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        campaign_profile(self)

    async def test_only_the_local_server_offers_boards(self):
        names = {"list_placements", "save_creative_board", "get_creative_board", "open_creative_board", "wait_for_board_review"}
        local, hosted = FastMCP("local"), FastMCP("hosted")
        register_tools(local)
        register_tools(hosted, hosted=True, state_enabled=True)
        self.assertLessEqual(names, {tool.name for tool in await local.list_tools()})
        self.assertFalse(names & {tool.name for tool in await hosted.list_tools()})

    def test_campaign_workflow_shows_the_board_before_the_landing_page(self):
        from campaign_mcp import designs, onboarding
        for doc in onboarding.AUDIT[:-1]:
            designs.save_brand_profile("example.com", doc, "Saved")
        designs.save_brand_design("example.com", "Saved")
        from campaign_mcp.catalog import _campaign_plan
        research = campaign("trails")
        self.assertIn("record_campaign_research", research)
        self.assertNotIn("Generate the graphics", research)
        steps = _campaign_plan("trails")
        self.assertLess(steps.index("open_creative_board"), steps.index("4. Build the accompanying landing page"))
        self.assertIn("When those tools or a browser are unavailable, show the actual graphics", steps)

    def test_campaign_workflow_agrees_the_tagline_before_any_picture(self):
        from campaign_mcp import designs, onboarding
        for doc in onboarding.AUDIT[:-1]:
            designs.save_brand_profile("example.com", doc, "Saved")
        designs.save_brand_design("example.com", "Saved")
        from campaign_mcp.catalog import _campaign_plan
        research = campaign("trails")
        self.assertIn("record_campaign_research", research)
        self.assertNotIn("Generate the graphics", research)
        steps = _campaign_plan("trails")
        self.assertIn("If the two differ, the campaign is right", steps)
        self.assertLess(steps.index("create the campaign with it"), steps.index("agree the tagline"))
        order = ["agree the tagline", "show a storyboard", "Generate the graphics", "Make one picture first"]
        self.assertEqual(order, sorted(order, key=steps.index))
