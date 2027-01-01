import asyncio
import json
import threading
import unittest
from unittest.mock import patch

import httpx

from campaign_mcp import board_server, boards
from tests_support import MP4, PNG, campaign_profile

HOST = "http://127.0.0.1:8123"


class BoardServerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = campaign_profile(self)
        for name, data in (("creative.png", PNG), ("clip.mp4", MP4)):
            (directory / name).write_bytes(data)
        self.image = boards.import_media(directory / "creative.png")["media_id"]
        self.video = boards.import_media(directory / "clip.mp4")["media_id"]
        self.board = boards.save_creative_board(boards.Board(
            brand="Example", name="Launch", destination_url="https://example.com",
            items=[{"hook": "ease", "placement": "linkedin_post", "media_ids": [self.image]}, {"hook": "ease", "placement": "instagram_reel", "media_ids": [self.video]}],
        ))
        self.path = f"/api/campaigns/{self.board['board_id']}"

    def client(self, host=HOST, signed_in=True):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(board_server.create_app("secret")), base_url=host)
        if signed_in:
            client.cookies.set("creative_board_8123", "secret")
        return client

    async def test_only_the_private_link_opens_the_board(self):
        async with self.client(signed_in=False) as client:
            self.assertEqual((await client.get(self.path)).status_code, 403)
            self.assertEqual((await client.get(self.path, params={"key": "wrong"})).status_code, 403)
            opened = await client.get(f"/campaigns/{self.board['board_id']}", params={"key": "secret"})
            self.assertEqual((opened.status_code, opened.headers["location"]), (303, f"/campaigns/{self.board['board_id']}"))
            self.assertIn("HttpOnly", opened.headers["set-cookie"])
            page = await client.get(opened.headers["location"])
            self.assertIn("<creative-board", page.text)
            self.assertIn("frame-ancestors 'none'", page.headers["content-security-policy"])
            self.assertEqual((await client.get(self.path)).json()["revision"], self.board["revision"])
            self.assertEqual(len((await client.get("/api/placements")).json()["placements"]), 18)
            self.assertEqual((await client.get("/assets/board.js")).status_code, 200)
            self.assertIn('/assets/brand/icon.svg', page.text)
            for variant in ("icon", "compact-on-dark", "horizontal-on-dark", "horizontal-on-light"):
                logo = await client.get(f"/assets/brand/{variant}.svg")
                self.assertEqual(logo.status_code, 200)
                self.assertIn("image/svg+xml", logo.headers["content-type"])
                self.assertIn("Distribution Factory by TelosPlatforms", logo.text)

    async def test_another_site_cannot_reach_the_board(self):
        async with self.client("http://attacker.example:8123") as client:
            client.cookies.set("creative_board_8123", "secret", domain="attacker.example")
            self.assertEqual((await client.get(self.path)).status_code, 421)
        async with self.client() as client:
            for origin in ({}, {"origin": "https://attacker.example"}, {"origin": "http://127.0.0.1:9999"}):
                self.assertEqual((await client.post(self.path, headers=origin)).status_code, 403)

    async def test_media_keeps_its_type_and_videos_can_seek(self):
        async with self.client() as client:
            image = await client.get(f"/api/media/{self.image}")
            self.assertEqual((image.content, image.headers["content-type"]), (PNG, "image/png"))
            self.assertEqual(image.headers["x-content-type-options"], "nosniff")
            part = await client.get(f"/api/media/{self.video}", headers={"range": "bytes=4-7"})
            self.assertEqual((part.status_code, part.content, part.headers["content-type"]), (206, b"ftyp", "video/mp4"))
            self.assertEqual((await client.get("/api/media/unknown")).status_code, 404)

    async def test_page_saves_edits_decisions_and_uploads(self):
        post, reel = self.board["board"]["items"]
        async with self.client() as client:
            client.headers["origin"] = HOST
            added = await client.post("/api/media", content=PNG + b"replacement")
            self.assertEqual((added.status_code, added.json()["type"]), (200, "image"))
            self.assertEqual((await client.post("/api/media", content=b"<svg/>")).status_code, 400)
            with patch.object(boards, "MAX_VIDEO_BYTES", 16):
                self.assertEqual((await client.post("/api/media", content=MP4)).status_code, 400)
            self.assertFalse(list(boards._media_folder().glob(".incoming-*")))

            change = {"expected_revision": self.board["revision"], "text": {"headline": "Mine"}, "media_ids": [added.json()["media_id"]]}
            edited = (await client.patch(f"{self.path}/items/{post['id']}", json=change)).json()
            self.assertEqual(edited["board"]["items"][0]["user_edited"], ["headline", "media"])
            self.assertEqual((await client.patch(f"{self.path}/items/{post['id']}", json=change)).status_code, 409)
            decision = {"expected_revision": edited["revision"], "item_ids": [reel["id"]], "status": "changes_requested", "note": "Slower"}
            decided = await client.post(f"{self.path}/decision", json=decision)
            self.assertEqual(decided.json()["board"]["items"][1]["note"], "Slower")
            self.assertEqual((await client.post(f"{self.path}/decision", json=decision)).status_code, 409)
            invalid = {**decision, "status": "published", "expected_revision": decided.json()["revision"]}
            self.assertEqual((await client.post(f"{self.path}/decision", json=invalid)).status_code, 400)

    async def test_page_lists_and_renames_campaigns(self):
        async with self.client() as client:
            client.headers["origin"] = HOST
            self.assertEqual((await client.patch(self.path, json={"name": "  Spring launch "})).json()["board"]["name"], "Spring launch")
            for name in (" ", "x" * 121):
                self.assertEqual((await client.patch(self.path, json={"name": name})).status_code, 400)
            listed = (await client.get("/api/campaigns")).json()["campaigns"]
            self.assertEqual([(one["name"], one["proposed"]) for one in listed], [("Spring launch", 2)])

    async def test_private_competitor_refresh_runs_once_and_reports_results(self):
        release = asyncio.Event()

        async def refresh(*, force):
            self.assertTrue(force)
            await release.wait()
            return [{"checks": [{"observations": 2}, {"observations": 0}]}, {"gap": "Unavailable"}]

        path = "/api/competitor-refresh"
        with patch.object(board_server.competitor_tracking, "due", side_effect=refresh) as run:
            async with self.client(signed_in=False) as client:
                self.assertEqual((await client.post(path, headers={"Origin": HOST})).status_code, 403)
            async with self.client() as client:
                self.assertEqual((await client.get(path)).json(), {"status": "idle"})
                self.assertEqual((await client.post(path)).status_code, 403)
                for _ in range(2):
                    response = await client.post(path, headers={"Origin": HOST})
                    self.assertEqual((response.status_code, response.json()), (202, {"status": "running"}))
                self.assertEqual((await client.get(path)).json(), {"status": "running"})
                release.set()
                await asyncio.sleep(0)
                self.assertEqual((await client.get(path)).json(), {
                    "status": "complete", "checked": 2, "observations": 2, "failed_boards": 1,
                })
            run.assert_awaited_once_with(force=True)

    async def test_creative_list_can_use_the_linked_meta_campaign_name(self):
        board = boards.save_creative_board(boards.Board(
            brand="Example", name="Review title", items=[
                {"hook": "AI campaigns", "placement": "instagram_carousel", "media_ids": [self.image, self.image],
                 "text": {"primary_text": "Ad caption"}},
            ],
        ))
        board_id = board["board_id"]
        item_id = board["board"]["items"][0]["id"]
        path = f"/api/campaigns/{board_id}"
        async with self.client() as client:
            self.assertNotIn("provider_campaign_names", (await client.get(path)).json())
            with boards._database() as db:
                db.execute("CREATE TABLE instagram_steps (board TEXT, item TEXT, state TEXT, PRIMARY KEY(board,item))")
                draft = {"platforms": {"meta": {
                    "format": "instagram_carousel", "extra_creative": {"board_id": board_id},
                    "placement": {"campaign_name": "df-instagram-carousel"},
                }}}
                db.execute("INSERT INTO drafts VALUES (?, ?, ?, ?)", ("draft", "revision", json.dumps(draft), "{}"))
                db.execute("INSERT INTO instagram_steps VALUES (?, ?, ?)", (board_id, item_id, json.dumps({
                    "campaign_id": "123", "key": ["draft", "revision", board["revision"]],
                })))
            loaded = (await client.get(path)).json()
            self.assertEqual(loaded["provider_campaign_names"], {item_id: "df-instagram-carousel"})
            self.assertEqual(loaded["board"]["items"][0]["text"]["primary_text"], "Ad caption")
            with boards._database() as db:
                db.execute("UPDATE drafts SET revision = 'unlinked' WHERE id = 'draft'")
            self.assertNotIn("provider_campaign_names", (await client.get(path)).json())

    async def test_open_tool_serves_one_page_beside_the_mcp_server(self):
        with patch.object(board_server, "_running", None):
            first = board_server.open_creative_board(self.board["board_id"])["url"]
            self.assertEqual(board_server.open_creative_board(self.board["board_id"])["url"], first)
            dashboard = board_server.open_creative_board()
            self.assertEqual(dashboard["name"], "Ad performance")
            async with httpx.AsyncClient(follow_redirects=True) as visitor:
                response = await visitor.get(dashboard["url"])
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.url.path, "/")
                self.assertFalse(response.url.query)
                self.assertIn("<creative-board", response.text)
                self.assertEqual((await visitor.get(response.url.join("/api/campaigns"))).status_code, 200)
            self.assertEqual(sum(thread.name == "creative-board" for thread in threading.enumerate()), 1)
            async with httpx.AsyncClient(follow_redirects=True) as client:
                self.assertIn("<creative-board", (await client.get(first)).text)
            board_server._running.server.should_exit = True
