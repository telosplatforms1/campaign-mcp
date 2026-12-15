import asyncio
import json
import os
import unittest
from unittest.mock import patch

import httpx

from campaign_mcp import boards, media
from tests_support import MP4, PNG, campaign_profile

JOB = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.directory = campaign_profile(self)
        self.enterContext(patch.dict(os.environ, {"CAMPAIGN_MCP_TELOS_API_KEY": "key", "CAMPAIGN_MCP_TELOS_URL": "https://telos.example"}))
        self.enterContext(patch.object(media, "POLL_SECONDS", 0))
        self.requests = []

    def run_with(self, answer, call):
        def handle(request):
            request.read()
            self.requests.append(request)
            return answer(request)
        original = httpx.AsyncClient
        with patch.object(media.httpx, "AsyncClient", lambda **options: original(transport=httpx.MockTransport(handle), **options)):
            return asyncio.run(call())

    def test_nothing_is_sent_without_a_telos_key(self):
        with patch.dict(os.environ, {"CAMPAIGN_MCP_TELOS_API_KEY": ""}), self.assertRaisesRegex(media.MediaError, "Without Telos"):
            asyncio.run(media.create_media("m", "generate", {"prompt": "x"}))

    def test_models_come_from_telos_with_their_prices(self):
        def answer(request):
            return httpx.Response(200, json={
                "/v1/jobs/models": {"data": [{"id": "v", "media_type": "video"}, {"id": "i", "media_type": "image"}]},
                "/v1/jobs/operations": {"model": "v", "operations": {"generate": {}}},
                "/v1/catalog/v": {"data": {"endpoints": [{"pricing": {"status": "priced"}}]}},
            }[request.url.path])
        self.assertEqual(self.run_with(answer, lambda: media.list_media_models("video")), {"models": [{"id": "v", "media_type": "video"}]})
        self.assertEqual(self.run_with(answer, lambda: media.list_media_models("video", "v")),
                         {"model": "v", "operations": {"generate": {}}, "pricing": [{"status": "priced"}]})

    def test_video_recommendations_preserve_telos_defaults_and_image_choices(self):
        video = {"media_type": "video", "operations": ["generate"], "default": False}
        videos = [dict(video, id="veo", default=True), dict(video, id="wan3.0-video"),
                  dict(video, id="bytedance-seedance-2.5")]
        image = dict(video, id="image", media_type="image", default=True)

        def answer(request):
            return httpx.Response(200, json={"data": videos + [image]})

        result = self.run_with(answer, lambda: media.list_media_models("video"))
        self.assertEqual(result["recommendations"], {
            "text_to_video": "wan3.0-video", "image_to_video": "bytedance-seedance-2.5"})
        self.assertEqual(result["models"], videos)
        self.assertEqual(self.run_with(answer, lambda: media.list_media_models("image")), {"models": [image]})

        videos[2]["operations"] = ["edit"]
        result = self.run_with(answer, lambda: media.list_media_models("video"))
        self.assertEqual(result["recommendations"], {"text_to_video": "wan3.0-video"})

    def test_an_unanswered_job_is_repeated_under_one_key(self):
        path = self.directory / "product.png"
        path.write_bytes(PNG)
        product = boards.import_media(path)["media_id"]

        def answer(request):
            if request.url.path == "/v1/uploads":
                self.assertIn(PNG, request.content)
                return httpx.Response(201, json={"handle": "saved"})
            if sum(one.url.path == "/v1/jobs" for one in self.requests) == 1:
                raise httpx.ReadTimeout("slow")
            return httpx.Response(202, json={"id": JOB, "status": "queued"})
        started = self.run_with(answer, lambda: media.create_media("v", "generate", {"prompt": "x"}, {"/image": product}))
        self.assertEqual(started, {"job_id": JOB, "status": "queued"})
        jobs = [request for request in self.requests if request.url.path == "/v1/jobs"]
        self.assertEqual(len({request.headers["Idempotency-Key"] for request in jobs}), 1)
        self.assertEqual(json.loads(jobs[1].content)["inputs"], {"/image": "saved"})

    def test_a_refusal_is_reported_once(self):
        with self.assertRaisesRegex(media.MediaError, "Workspace access is not active"):
            self.run_with(lambda request: httpx.Response(402, json={"detail": "Workspace access is not active."}),
                          lambda: media.create_media("v", "generate", {"prompt": "x"}))
        self.assertEqual(len(self.requests), 1)

    def test_finished_files_are_saved_for_the_board(self):
        polls = []

        def answer(request):
            if request.url.path == f"/v1/jobs/{OTHER}":
                return httpx.Response(200, json={"status": "failed", "error": {"code": "provider_failed"}})
            if request.url.path.endswith("/content"):
                return httpx.Response(200, content=MP4)
            polls.append(request)
            if len(polls) == 1:
                return httpx.Response(200, json={"status": "running"})
            if len(polls) == 2:
                return httpx.Response(503)
            return httpx.Response(200, json={"status": "succeeded", "usage": {"charged_usd": "1.44"},
                                             "artifacts": [{"content_url": f"/v1/jobs/{JOB}/artifacts/a/content"}]})
        result = self.run_with(answer, lambda: media.wait_for_media([JOB, OTHER]))
        self.assertTrue(result["finished"])
        failed, made = sorted(result["jobs"], key=lambda job: job["status"])
        self.assertEqual(failed["error"], "provider_failed")
        self.assertEqual(made["charged_usd"], "1.44")
        self.assertEqual(boards.read_media(made["media"][0]["media_id"])[0], "video/mp4")

    def test_download_never_sends_authorization_to_another_origin(self):
        def answer(request):
            return httpx.Response(200, json={"status": "succeeded", "artifacts": [
                {"content_url": "https://other.example/content"}]})
        result = self.run_with(answer, lambda: media.wait_for_media([JOB]))
        self.assertIn("unexpected file origin", result["jobs"][0]["error"])
        self.assertEqual(len(self.requests), 1)

    def test_a_long_video_hands_back_control(self):
        with patch.object(boards, "REVIEW_WAIT_SECONDS", 0):
            result = self.run_with(lambda request: httpx.Response(200, json={"status": "running"}), lambda: media.wait_for_media([JOB]))
        self.assertEqual(result, {"finished": False, "jobs": [], "still_running": [JOB]})
