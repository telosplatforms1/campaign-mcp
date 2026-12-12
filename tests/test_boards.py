import asyncio
import stat
import unittest
from unittest.mock import patch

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
            "items": items or [{"placement": "linkedin_post", "media_ids": [self.image]},
                               {"placement": "instagram_reel", "media_ids": [self.image]}],
            **changes,
        })

    def test_every_placement_names_its_source_and_a_real_creation_tool(self):
        tools = {tool.name or tool.function.__name__ for tool in TOOLS}
        placements = boards.list_placements()["placements"]
        self.assertEqual(len({item["key"] for item in placements}), 16)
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

    def test_a_skipped_placement_stays_out_until_the_user_adds_it_back(self):
        saved = boards.save_creative_board(self.board())
        post, reel = saved["board"]["items"]
        approved = boards.decide(saved["board_id"], saved["revision"], [post["id"]], "approved")
        skipped = boards.decide(saved["board_id"], approved["revision"], [reel["id"]], "skipped")
        self.assertEqual(boards.get_creative_board()["boards"][0]["items"], 1)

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

    def test_board_rejects_unknown_placements_and_missing_media(self):
        with self.assertRaisesRegex(drafts.DraftError, "billboard"):
            boards.save_creative_board(self.board({"placement": "billboard"}))
        with self.assertRaisesRegex(drafts.DraftError, "Import"):
            boards.save_creative_board(self.board({"placement": "linkedin_post", "media_ids": ["../../etc/passwd"]}))
        self.assertEqual(boards.get_creative_board(), {"boards": []})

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
    async def test_only_the_local_server_offers_boards(self):
        names = {"list_placements", "save_creative_board", "get_creative_board", "open_creative_board", "wait_for_board_review"}
        local, hosted = FastMCP("local"), FastMCP("hosted")
        register_tools(local)
        register_tools(hosted, hosted=True, state_enabled=True)
        self.assertLessEqual(names, {tool.name for tool in await local.list_tools()})
        self.assertFalse(names & {tool.name for tool in await hosted.list_tools()})

    def test_campaign_workflow_shows_the_board_before_the_landing_page(self):
        steps = campaign("trails")
        self.assertLess(steps.index("open_creative_board"), steps.index("4. Build the accompanying landing page"))
        self.assertIn("When those tools or a browser are unavailable, show the actual graphics", steps)

    def test_campaign_workflow_agrees_the_tagline_before_any_picture(self):
        steps = campaign("trails")
        order = ["agree the tagline", "show a storyboard", "Generate the graphics", "Make one picture first"]
        self.assertEqual(order, sorted(order, key=steps.index))
