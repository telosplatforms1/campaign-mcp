import asyncio
import base64
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from time import time
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx

from campaign_mcp import designs, google, local_research, managed, oauth, reporting_http, research_batch, summary
from campaign_mcp.cli import server as local_server
from campaign_mcp.reporting_http import create_app

KEY = "test-key-" * 4
BASE_HEADERS = {
    "authorization": f"Bearer {KEY}",
    "accept": "application/json, text/event-stream",
    "mcp-protocol-version": "2025-06-18",
}


class ReportingHttpTests(IsolatedAsyncioTestCase):
    async def test_competitor_library_skips_advertiser_grants_and_keeps_preview(self):
        from campaign_mcp import competitor_ads, google_library
        self.enterContext(patch.dict(os.environ, {competitor_ads.REDDIT_TOKEN: "", competitor_ads.META_TOKEN: ""}))
        from tests_support import PNG
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        app = create_app(KEY, state_root=root)
        grant = {"meta": {"access_token": "fixture", "expires_at": time() + 60, "scopes": ["ads_read"]}}
        header = base64.urlsafe_b64encode(json.dumps(grant).encode()).decode()
        preview = {"google_ads": [{"preview_number": 1}]}
        response = httpx.Response(200, json={"data": [{"id": "42", "ad_snapshot_url": "fixture"}]},
                                  request=httpx.Request("GET", competitor_ads.META))
        self.enterContext(patch.object(google_library, "search", side_effect=lambda site: (preview.copy(), [PNG])))
        self.enterContext(patch.object(competitor_ads.sources, "apple_search", return_value=[]))
        self.enterContext(patch.object(competitor_ads, "_bing_ads", return_value=[]))
        get = self.enterContext(patch.object(competitor_ads.httpx, "get", return_value=response))
        async with app.app.router.lifespan_context(app.app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                for connected in (True, False):
                    headers = {**BASE_HEADERS, "x-campaign-owner": str(uuid4())}
                    if connected:
                        headers["x-campaign-grants"] = header
                    result = (await client.post("/mcp", headers=headers, json={
                        "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                            "name": "find_competitor_ads", "arguments": {"name": "Rival", "website": "rival.com"}}})).json()["result"]
                    data = result["structuredContent"]
                    self.assertEqual(data["coverage"]["meta"], "browser_pending")
                    self.assertEqual(data["open_in_browser"][0]["browser"], "harness_native")
                    self.assertEqual(base64.b64decode(result["content"][1]["data"]), PNG)
                    self.assertNotIn("fixture", str(result))
        get.assert_not_called()

    async def test_hosted_catalog_reuses_local_definitions_and_keeps_local_only_tools_private(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        app = create_app(KEY, state_root=root)
        owner = uuid4()
        # Compare the bundled definitions even on machines signed in to production.
        with patch("campaign_mcp.telos_sign_in.grant", return_value=None):
            local = {tool.name: tool for tool in await local_server.list_tools()}
        self.assertIn("sample_ads_summary", local)
        async with app.app.router.lifespan_context(app.app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                async def rpc(method, params=None, headers=BASE_HEADERS):
                    response = await client.post("/mcp", headers=headers, json={
                        "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {},
                    })
                    return response.json()["result"]

                tools = (await rpc("tools/list"))["tools"]
                hosted = {item["name"]: item for item in tools}
                self.assertNotIn("sample_ads_summary", hosted)
                for operation in ("launch_approved_delivery", "prepare_feed_launch"):
                    self.assertTrue(hosted[operation]["_meta"]["campaignWrite"])
                callback = hosted.pop("df_haro_thread")
                self.assertFalse(callback.get("_meta"))
                internal = hosted.pop(designs.BUILD_DESIGN_TOOL)
                self.assertFalse(internal.get("_meta"))
                approval = hosted.pop("approve_ad_revision")
                self.assertFalse(approval.get("_meta"))
                self.assertTrue({"google_ads_search", "reddit_ads_list_ads", "get_brand_design",
                                 "run_campaign_research_now"} <= hosted.keys())
                self.assertTrue({"connect_ad_accounts", "complete_ad_sign_in", "prepare_ad",
                                 "upload_ad_image", "load_landing_page_skill", "find_competitor_ads"} <= hosted.keys())
                self.assertNotIn("google_ads_create_paused_ad", hosted)
                for name, remote in hosted.items():
                    self.assertEqual(remote["inputSchema"], local[name].inputSchema)
                    self.assertEqual(remote.get("description"), local[name].description)
                self.assertTrue(hosted["connector_setup_guide"]["_meta"][managed.META])
                guide = await rpc("tools/call", {"name": "connector_setup_guide",
                    "arguments": {"provider": "microsoft", "approach": "telos"}},
                    headers={**BASE_HEADERS, "x-campaign-owner": str(owner)})
                self.assertEqual(guide["structuredContent"]["guides"][0]["name"], "Microsoft Advertising")
                args = {"name": "save_brand_design", "arguments": {"brand": "telos", "content": "# Telos"}}
                self.assertTrue((await rpc("tools/call", args))["isError"])
                first = await rpc("tools/call", args, headers={**BASE_HEADERS, "x-campaign-owner": str(owner)})
                first = first.get("structuredContent") or json.loads(first["content"][0]["text"])
                self.assertEqual(first["path"], "campaign://brands/telos/DESIGN.md")
                other = await rpc("tools/call", {"name": "get_brand_design", "arguments": {"brand": "telos"}},
                                  headers={**BASE_HEADERS, "x-campaign-owner": str(uuid4())})
                other = other.get("structuredContent") or json.loads(other["content"][0]["text"])
                self.assertFalse(other["exists"])
                build = {"name": designs.BUILD_DESIGN_TOOL, "arguments": {}}
                self.assertTrue((await rpc("tools/call", build))["isError"])
                with patch.object(designs, "_hosted_skill", return_value={"SKILL.md": "Pinned guide"}):
                    owned = await rpc("tools/call", build, headers={**BASE_HEADERS, "x-campaign-owner": str(owner)})
                    unowned = await rpc("tools/call", build, headers={**BASE_HEADERS, "x-campaign-owner": str(uuid4())})
                self.assertEqual(owned["structuredContent"]["design"], "# Telos")
                self.assertEqual(owned["structuredContent"]["brand"], "telos")
                self.assertIsNone(unowned["structuredContent"]["design"])

                grant = {"google": {"access_token": "fixture", "expires_at": time() + 60, "scopes": ["ads"]}}
                headers = {**BASE_HEADERS, "x-campaign-grants": base64.urlsafe_b64encode(json.dumps(grant).encode()).decode()}
                with patch.object(google, "_request", return_value={"results": []}) as query:
                    async def google_search(gaql):
                        return await rpc("tools/call", {"name": "google_ads_search", "arguments": {
                            "customer_id": "1234567890", "query": gaql,
                        }}, headers=headers)

                    self.assertFalse((await google_search("SELECT campaign.id FROM campaign LIMIT 1")).get("isError"))
                    self.assertTrue((await google_search("SELECT billing_setup.id FROM billing_setup"))["isError"])
                    self.assertEqual(query.call_count, 1)

                connection = await rpc("tools/call", {"name": "connect_ad_accounts", "arguments": {}},
                                       headers={**BASE_HEADERS, "x-campaign-owner": str(owner)})
                self.assertTrue(connection["isError"])

                actor = {**BASE_HEADERS, "x-campaign-owner": str(owner)}
                png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR6YAAAAASUVORK5CYII=")

                async def call(name, arguments, headers=actor):
                    result = await rpc("tools/call", {"name": name, "arguments": arguments}, headers=headers)
                    if result.get("isError"):
                        return result
                    return result.get("structuredContent") or (
                        json.loads(result["content"][0]["text"]) if result["content"][0]["type"] == "text" else result)

                chunk = {"upload_id": "creative", "content_base64": base64.b64encode(png[:20]).decode(), "final": False}
                self.assertEqual((await call("upload_ad_image", chunk))["next_offset"], 20)
                end = {"upload_id": "creative", "content_base64": base64.b64encode(png[20:]).decode(), "offset": 20}
                image = await call("upload_ad_image", end)
                self.assertEqual(image, await call("upload_ad_image", end))
                prepare = {
                    "brief": {"image_id": image["image_id"], "headline": "Example headline", "description": "Example copy",
                              "destination_url": "https://example.com/", "countries": ["CA"], "audience": "Developers", "hook": "ease"},
                    "platforms": {"reddit": {"account_id": "example", "account_name": "Example",
                                             "format": "image", "audience": {},
                                             "placement": {"action": "new_campaign", "campaign_name": "Example"}}},
                }
                preview = await call("prepare_ad", prepare)
                self.assertEqual(preview["approved_platforms"], [])
                draft = {"draft_id": preview["draft_id"]}
                self.assertEqual((await call("ad_preview_status", draft))["revision"], preview["revision"])
                image_result = await call("ad_preview_image", {**draft, "image_id": image["image_id"]})
                self.assertEqual(image_result["content"][0]["data"], base64.b64encode(png).decode())
                self.assertTrue((await call("ad_preview_status", draft,
                                            {**BASE_HEADERS, "x-campaign-owner": str(uuid4())}))["isError"])

    async def test_staging_demo_returns_synthetic_ads_and_research_without_grants(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        app = create_app(KEY, state_root=root, enable_demo=True)
        async with app.app.router.lifespan_context(app.app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                headers = {**BASE_HEADERS, "x-campaign-owner": str(uuid4())}
                discovery = await client.post("/mcp", headers=headers, json={
                    "jsonrpc": "2.0", "id": 1, "method": "tools/list",
                })
                tools = {tool["name"]: tool for tool in discovery.json()["result"]["tools"]}
                demo_tool = tools["sample_ads_summary"]
                self.assertTrue(demo_tool["_meta"][managed.META])
                self.assertIn("start a demo", demo_tool["description"])
                response = await client.post("/mcp", headers=headers, json={
                    "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "sample_ads_summary", "arguments": {}},
                })
                report = response.json()["result"]["structuredContent"]
                self.assertEqual(report["source"], "synthetic")
                self.assertEqual(len(report["campaigns"]), 6)
                topics = report["research"]["saved_topics"]
                self.assertEqual(len(topics), 8)
                self.assertEqual(sum(len(topic["search_history"]) for topic in topics), 24)
                self.assertEqual(list(root.iterdir()), [])

    async def test_managed_setup_is_idempotent_and_due_research_is_private(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        app = create_app(KEY, state_root=root)
        owner, second_owner = uuid4(), uuid4()
        toronto = ZoneInfo("America/Toronto")
        morning = datetime(2026, 12, 7, 11, tzinfo=toronto)
        instant = patch.object(local_research, "_now", return_value=morning.replace(hour=10))
        with instant as now:
            async with app.app.router.lifespan_context(app.app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    async def call(name, who=None, args=None, headers=BASE_HEADERS):
                        owner_header = {"x-campaign-owner": str(who)} if who is not None else {}
                        response = await client.post("/mcp", headers={**headers, **owner_header}, json={
                            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": name, "arguments": args or {}},
                        })
                        if response.status_code != 200:
                            return response.status_code
                        result = response.json()["result"]
                        if result.get("isError"):
                            return result
                        return result.get("structuredContent") or json.loads(result["content"][0]["text"])

                    self.assertEqual(await call("setup_campaign", owner, headers={}), 401)
                    self.assertEqual(await call("setup_campaign", "../../escape"), 400)
                    self.assertTrue((await call("setup_campaign"))["isError"])
                    setup = await call("setup_campaign", owner)
                    self.assertEqual(setup["status"], "ready")
                    self.assertEqual(await call("setup_campaign", owner), setup)
                    self.assertEqual([p.name for p in root.iterdir()], [managed.owner_file(root, owner).name])
                    site = {"website": "https://example.org"}
                    self.assertTrue((await call("distribution_setup", args=site))["isError"])
                    saved = await call("distribution_setup", owner, {
                        **site, "brand": "Example", "topics": ["APIs"], "competitors": [], "haro": "self_managed",
                    })
                    self.assertTrue(saved["plan"]["queries"]["roundup"])
                    self.assertEqual((await call("distribution_setup", second_owner, site))["haro"], "off")
                    self.assertEqual((await call("distribution_setup", owner, site))["haro"], "self_managed")
                    topic = await call("set_campaign_research_topic", owner, {"topic": "Public Python releases"})
                    self.assertEqual(datetime.fromisoformat(topic["next_run_at"]), morning)
                    self.assertNotIn("database_path", await call("get_campaign_research_topic", owner))
                    self.assertIsNone((await call("get_campaign_research_topic", second_owner))["topic"])
                    self.assertTrue((await call("run_campaign_research_now", second_owner))["isError"])
                    request = await call("run_campaign_research_now", owner)
                    self.assertEqual(request["status"], "queued")
                    self.assertEqual(await call("run_campaign_research_now", owner), request)
                    self.assertEqual((await call("get_campaign_research_topic", owner))["manual_run"]["status"], "queued")
                    self.assertNotIn("manual_run", await call("get_campaign_research_topic", second_owner))

                    evidence = [{"source": "news", "url": "https://example.org/release", "excerpt": "release"}]
                    candidates = [{"kind": "confirmed_event", "title": "Release", "summary": "Launch", "evidence_ids": [0]}]
                    with (
                        patch.object(research_batch, "collect", return_value=(evidence, ["news"], [])) as search,
                        patch.object(research_batch, "analyze", return_value=candidates),
                    ):
                        path = managed.owner_file(root, owner)
                        self.assertIsNotNone(managed.run_due(path))
                        self.assertIsNone(managed.run_due(path))
                        status = await call("get_campaign_research_topic", owner)
                        self.assertEqual(status["manual_run"]["status"], "completed")
                        self.assertEqual(status["manual_run"]["saved"], 1)
                        self.assertEqual(datetime.fromisoformat(status["next_run_at"]), morning)
                        for time in (morning, morning.replace(hour=16)):
                            now.return_value = time
                            self.assertIsNotNone(managed.run_due(path))
                            self.assertIsNone(managed.run_due(path))
                        self.assertEqual(search.call_count, 3)
                    self.assertEqual((await call("list_campaign_opportunities", owner))["opportunities"][0]["title"], "Release")
                    self.assertEqual((await call("list_campaign_opportunities", second_owner))["opportunities"], [])
                    self.assertEqual(len(list(root.glob("*.sqlite3"))), 2)
                    added = await call("set_campaign_research_topic", owner, {"topic": "Inference pricing"})
                    self.assertEqual([item["topic"] for item in added["topics"]], ["Inference pricing", "Public Python releases"])
                    manual = await call("run_campaign_research_now", owner, {"topic": "Inference pricing"})
                    self.assertEqual(manual["status"], "queued")
                    status = await call("get_campaign_research_topic", owner)
                    self.assertEqual([item["manual_run"]["status"] for item in status["topics"]], ["queued", "completed"])
                    filtered = await call("list_campaign_opportunities", owner, {"topic": "Inference pricing"})
                    self.assertEqual(filtered["opportunities"], [])
                    self.assertEqual((await call("setup_campaign", second_owner))["topics"], [])

    async def test_authenticated_stateless_research(self):
        app = create_app(KEY, enable_research=True)
        batch = {"topic": "AI model releases", "now": "2026-12-07T16:00:00+00:00"}
        response = {"evidence": [], "candidates": [], "successful_sources": ["x"], "source_errors": []}
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "run_campaign_research_batch", "arguments": {"batch": batch},
        }}
        async with app.app.router.lifespan_context(app.app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                denied = await client.post("/mcp", json=request)
                self.assertEqual(denied.status_code, 401)
                with patch.object(reporting_http, "run_campaign_research_batch", return_value=response) as run:
                    result = await client.post("/mcp", headers=BASE_HEADERS, json=request)
        self.assertEqual(result.json()["result"]["structuredContent"], response)
        self.assertEqual(run.call_args.args[0].topic, batch["topic"])

    async def test_catalog_and_concurrent_summary_credentials(self):
        app = create_app(KEY)

        def accounts():
            return {"account": oauth.load_grant("reddit", "login").access_token}

        def report(account, start, end):
            return "CAD", (summary.Decimal(account), 100, 5)

        with patch.object(summary, "_reddit_accounts", accounts), patch.object(summary, "_reddit_report", report):
            async with app.app.router.lifespan_context(app.app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    async def rpc(method, params=None, headers=BASE_HEADERS):
                        return await client.post("/mcp", headers=headers, json={
                            "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {},
                        })

                    denied = await rpc("tools/list", headers={})
                    self.assertEqual(denied.status_code, 401)
                    catalog = (await rpc("tools/list")).json()["result"]["tools"]
                    self.assertIn("ads_summary", {tool["name"] for tool in catalog})
                    self.assertTrue(all(
                        tool["annotations"].get("readOnlyHint")
                        for tool in catalog if "reportingProvider" in tool.get("_meta", {})
                    ))
                    args = {"name": "ads_summary", "arguments": {
                        "start_date": "2026-11-01", "end_date": "2026-11-03", "platforms": ["reddit"],
                    }}

                    async def call(spend):
                        grants = {"reddit": {"access_token": str(spend), "expires_at": time() + 60, "scopes": ["adsread"]}}
                        token = base64.urlsafe_b64encode(json.dumps(grants).encode()).decode()
                        response = await rpc("tools/call", args, {**BASE_HEADERS, "x-campaign-grants": token})
                        return response.json()["result"]["structuredContent"]["totals"]["spend"]

                    self.assertEqual(await asyncio.gather(call(7), call(12)), [7, 12])
                    missing = (await rpc("tools/call", args)).json()["result"]["structuredContent"]
                    self.assertTrue(missing["partial"])
                    self.assertEqual(missing["platforms"]["reddit"]["issues"][0]["status"], "signed_out")

    async def test_missing_grant_returns_a_typed_tool_error(self):
        app = create_app(KEY)
        async with app.app.router.lifespan_context(app.app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post("/mcp", headers=BASE_HEADERS, json={
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "reddit_ads_list_businesses", "arguments": {}},
                })
        result = response.json()["result"]
        self.assertTrue(result["isError"])
        self.assertEqual(result["structuredContent"]["error_code"], "signed_out")
