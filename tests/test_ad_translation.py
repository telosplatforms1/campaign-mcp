import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from campaign_mcp import ad_translation, board_server, boards
from tests_support import campaign_profile

HOST = "http://127.0.0.1:8123"
GERMAN = "Globales Cloudflare-Netzwerk - Cloudflare - Kurze Zeit Schadensbegrenzung"


class TranslationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        campaign_profile(self)
        self.saved = boards.save_creative_board(boards.Board(
            name="Past search", brand="Cloudflare", destination_url="https://example.com",
            text={"headlines": [GERMAN], "descriptions": ["Nur heute"]},
            items=[{"hook": GERMAN, "placement": "google_search", "result": "Last week"}]))
        self.path = f"/api/campaigns/{self.saved['board_id']}"
        self.body = {"expected_revision": self.saved["revision"], "client": "codex"}

    def test_host(self):
        for name, expected in (("codex-mcp-client", ["codex"]), ("claude-code", ["claude"]),
                               ("other", ["codex", "claude"])):
            params = SimpleNamespace(clientInfo=SimpleNamespace(name=name))
            token = ad_translation.request_ctx.set(SimpleNamespace(session=SimpleNamespace(client_params=params)))
            try:
                self.assertEqual(ad_translation.clients(), expected)
            finally:
                ad_translation.request_ctx.reset(token)

    @patch.object(ad_translation.subscription, "structured")
    async def test_read_only(self, run):
        run.return_value = {"0": "Global network", "1": "Only today"}
        with patch.object(ad_translation, "clients", return_value=["codex"]):
            app = board_server.create_app("secret")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=HOST,
                                     cookies={"creative_board_8123": "secret"}, headers={"origin": HOST}) as c:
            before = (await c.get(self.path)).json()
            item = before["board"]["items"][0]
            url = self.path + "/items/" + item["id"] + "/translate"
            self.assertEqual((await c.post(url, json=dict(self.body, client="claude"))).status_code, 400)
            self.assertEqual((await c.post(url, json=dict(self.body, expected_revision="old"))).status_code, 409)
            run.assert_not_called()
            response = await c.post(url, json=self.body)
            self.assertEqual(response.json(), {"lines": [[GERMAN, "Global network"], ["Nur heute", "Only today"]]})
            self.assertEqual((await c.get(self.path)).json(), before)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], "codex")
            self.assertFalse(run.call_args.kwargs["web"])
            self.assertNotIn("Last week", run.call_args.args[1])
            run.return_value = {"0": "Partial"}
            self.assertEqual((await c.post(url, json=self.body)).status_code, 400)
            item["status"] = "proposed"
            with self.assertRaises(ad_translation.DraftError):
                ad_translation.translate(before, item["id"], "codex")
