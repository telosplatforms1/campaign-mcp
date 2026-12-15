"""Use the current Telos grant for older servers' native reports."""

import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from mcp.types import CallToolResult, TextContent
from tests_support import campaign_profile

from campaign_mcp import cli, history_sources, telos_sign_in


def result(**data):
    return CallToolResult(content=[], structuredContent=data)


class HistoryBridge(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        campaign_profile(self)
        grant = SimpleNamespace(scopes=("campaign:read",), access_token="test-only")
        self.enterContext(patch.object(telos_sign_in, "grant", return_value=grant))
        self.delegate = self.enterContext(patch.object(telos_sign_in, "call_tool", new_callable=AsyncMock))
        self.delegate.return_value = CallToolResult(
            content=[TextContent(type="text", text='{"error_code":"unknown_tool"}')],
            isError=True,
        )
        self.calls = []
        self.replies = {}

        @asynccontextmanager
        async def session(endpoint, token):
            self.assertEqual(token, grant.access_token)

            async def call(name, arguments):
                self.calls.append((name, arguments))
                return self.replies[name]

            yield SimpleNamespace(call_tool=call)

        self.enterContext(patch.object(telos_sign_in, "mcp_session", session))
        self.args = {"account": "1234567890", "start": "2026-12-09", "end": "2026-12-13"}

    async def test_older_server_all_four_providers(self):
        self.replies = {
            "google_ads_search": result(results=[]),
            "google_ads_get_performance": result(data=[]),
            "reddit_ads_list_ads": result(data=[]),
            "reddit_ads_get_performance": result(data=[]),
            "linkedin_ads_list_inventory": result(data=[]),
            "linkedin_ads_get_performance": result(
                currency="CAD",
                data=[
                    {"pivotValues": ["urn:li:sponsoredCreative:99"], "costInLocalCurrency": "7.123456789123"}
                ],
            ),
            "openai_ads_auth_status": result(
                status="connected", account={"id": "1234567890", "currency_code": "CAD", "timezone": "UTC"}
            ),
            "openai_ads_list_inventory": result(data=[]),
            "openai_ads_get_performance": result(account_id="1234567890", data=[]),
        }
        for p in ("google", "linkedin", "reddit", "openai"):
            kwargs = dict(self.args, currency="CAD") if p == "reddit" else self.args
            report = (await cli.server.call_tool(p + "_ad_history", kwargs))[1]
            self.assertEqual(len(report["observations"]), int(p == "linkedin"))
            if p == "linkedin":
                self.assertEqual(report["observations"][0]["spend"], "7.12345679")
            self.assertIsNone(history_sources._session.get())
        self.assertCountEqual([name for name, _ in self.calls], self.replies.keys())
        self.assertEqual(self.calls[0][1]["customer_id"], self.args["account"])

    async def test_no_retry_for_denied_or_native_results(self):
        for response in (result(error_code="insufficient_scope"), result(observations=[])):
            self.delegate.return_value = response
            self.assertIs(await cli.server.call_tool("google_ad_history", self.args), response)
        self.assertEqual(self.calls, [])

    async def test_missing_report_never_substitutes_personal_credentials(self):
        self.replies["google_ads_search"] = result(error_code="unauthorized")
        with patch.object(history_sources.google, "search") as local:
            with self.assertRaisesRegex(Exception, "complete google_ads_search"):
                await cli.server.call_tool("google_ad_history", self.args)
            local.assert_not_called()
        self.assertIsNone(history_sources._session.get())
