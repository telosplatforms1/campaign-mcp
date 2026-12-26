import copy
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from campaign_mcp import drafts, meta_launch, meta_paused as flow


class Meta:
    def __init__(self, ad):
        self.ad = ad
        self.status = {"11": "ACTIVE", "22": "ACTIVE"}
        self.needs_validation = set()
        self.calls = []
        self.publish = False

    @staticmethod
    def _run(awaitable):
        import asyncio
        return asyncio.run(awaitable)

    async def _call(self, tool, args, *, read_only):
        self.calls.append((tool, args.copy(), read_only))
        if tool == "ads_get_ad_entities":
            if args.get("object_state") == "draft":
                x, p = self.ad["extra_creative"], self.ad["placement"]
                target = self.ad["audience"]
                objects = [
                    ("11", "campaign", None, {"name":p["campaign_name"], "objective":"LINK_CLICKS",
                        "lifetime_budget":x["campaign_lifetime_budget"]}),
                    ("22", "adset", "11", {"name":p["group_name"], "start_time":x["start"], "end_time":x["end"],
                        "targeting":target, "destination_type":"WEBSITE", "optimization_goal":"LANDING_PAGE_VIEWS"}),
                ]
                if "44" in self.status:
                    objects.append(("44", "ad", "22", {"name":self.ad["headline"], "creative":{"creative_id":"33"}}))
                return {"ad_drafts": [
                    {"ad_object_id":i,"ad_object_type":t,"parent_ad_object_id":par,
                     "action":"add","validation_status":"NEEDS_VALIDATION" if i in self.needs_validation else "VALIDATED","values":{
                        k:{"new":v} for k,v in {**value, "status":self.status[i]}.items()}}
                    for i,t,par,value in objects]}
            return {"ad_entities":[{"id":args["object_ids"][0],"status":"PAUSED","effective_status":"PAUSED"}]} if self.publish else {"ad_entities":[]}
        if tool == "ads_create_creative":
            assert len(args["cards"]) == 5
            assert all(set(card) == {"image_hash","link"} for card in args["cards"])
            self.cards = args["cards"]
            return {"creative_id":"33"}
        if tool == "ads_get_creatives":
            return {"ad_creatives":[{"id":"33","account_id":"99","object_story_spec":{"page_id":"77",
                "instagram_user_id":"88","link_data":{"child_attachments":[{"image_hash":c["image_hash"],
                    "link":c["link"]} for c in self.cards]}}}]}
        if tool == "ads_create_ad":
            self.status["44"] = "ACTIVE"
            return {"ad_id":"44","status":"DRAFT"}
        if tool == "ads_update_entity":
            assert json.loads(args["fields"]) == {"status":"PAUSED"}
            ident = args["entity_id"]
            self.status[ident] = "PAUSED"
            self.needs_validation.discard(ident)
            if ident == "11":
                self.needs_validation.update(("22", "44"))
            if ident == "22":
                self.needs_validation.add("44")
            return {"status":"PAUSED"}
        assert tool == "ads_activate_entity"
        assert args["object_ids"] == ["11", "22", "44"] and args["publish_as_active"] is False
        assert all(s == "PAUSED" for s in self.status.values())
        self.publish = True
        return {"status":"PUBLISHING"}


class PausedMeta(TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "drafts.sqlite"
        self.enterContext(patch.object(drafts, "store_path", return_value=path))
        self.ad = {
            "format": flow.FORMAT, "delivery_state":"paused", "account_id":"99",
            "placement":{"action":"reuse","campaign_id":"11","group_id":"22","campaign_name":"C","group_name":"S"},
            "audience":{"publisher_platforms":["instagram"],"instagram_positions":["stream"],
                        "geo_locations":{"countries":["US","CA"]},"age_min":18},
            "countries":["CA","US"],"image_ids":[str(n)*64 for n in range(1,6)],
            "headline":"Five cards","description":"Reviewed copy","destination_url":"https://example.org/",
            "extra_creative":{"status":"PAUSED","currency":"CAD","objective":"OUTCOME_TRAFFIC",
                "optimization_goal":"LANDING_PAGE_VIEWS","call_to_action":"LEARN_MORE","instagram_user_id":"88",
                "page_id":"77","campaign_lifetime_budget":7000,"flight_days":7,
                "start":"2100-01-01T00:00:00+00:00","end":"2100-01-08T00:00:00+00:00"}}
        self.view = drafts.save_proposal("meta", self.ad)
        self.meta = Meta(self.ad)

    def advance(self, staged_ids=None):
        return flow.advance(self.view["draft_id"], self.view["revision"], self.meta, staged_ids=staged_ids)

    def test_launch_requires_fresh_approval_and_verifies_each_write(self):
        parent = self.view["draft_id"], self.view["revision"]
        drafts.approve_ad(*parent, ["meta"])
        _, state = flow._claim(*parent)
        state.update(verified=True, ad_id="44", creative_id="33")
        flow._save(*parent, state)
        extra = self.ad["extra_creative"]
        live = {
            "campaign": {"id": "11", "name": "C", "status": "PAUSED",
                         "lifetime_budget": {"value": "70", "unit": "CAD"}, "objective": "OUTCOME_TRAFFIC"},
            "adset": {"id": "22", "name": "S", "status": "PAUSED", "campaign_id": "11",
                      "optimization_goal": "LANDING_PAGE_VIEWS", "start_time": extra["start"], "end_time": extra["end"],
                      "targeting": self.ad["audience"]},
            "ad": {"id": "44", "name": "Five cards", "status": "ACTIVE", "campaign_id": "11",
                   "adset_id": "22", "creative_id": "33", "delivery": {"status": "inactive"}},
        }
        writes = Mock()
        with_sibling = False

        async def call(name, args, *, read_only, grant):
            if args.get("object_state") == "draft":
                return {"ad_drafts": []}
            if name == "ads_get_ad_entities":
                row = live[args["level"]]
                return {"ad_entities": [row, {"id": "55"}] if with_sibling and row["id"] == "44" else [row]}
            assert name == "ads_activate_entity" and not read_only
            assert {"object_ids", "publish_as_active"}.isdisjoint(args)
            writes(args["entity_id"], args["entity_type"])
            return {"status": "ACTIVE"}

        meta = SimpleNamespace(_grant=lambda: SimpleNamespace(scopes=["ads_management"]),
                               write_scopes=["ads_management"], _call=call, _run=self.meta._run)
        # test_meta_launch.py covers the pixel check.
        with patch.dict(meta_launch.ads_mcp.PLATFORMS, meta=meta), patch.object(meta_launch, "_require_tracking"):
            with_sibling = True
            with self.assertRaisesRegex(drafts.DraftError, "only the approved ad"):
                meta_launch.prepare_instagram_carousel_launch(*parent, "meta")
            with_sibling = False
            review = meta_launch.prepare_instagram_carousel_launch(*parent, "meta")
            launch = review["draft_id"], review["revision"], "meta"
            self.assertEqual(meta_launch.launch_approved_instagram_carousel(*launch)["status"], "awaiting_approval")
            drafts.approve_ad(*launch[:2], ["meta"])
            live["campaign"]["lifetime_budget"]["value"] = "71"
            with self.assertRaisesRegex(drafts.DraftError, "budget differs"):
                meta_launch.launch_approved_instagram_carousel(*launch)
            live["campaign"]["lifetime_budget"]["value"] = "70"
            writes.assert_not_called()
            self.assertEqual(meta_launch.launch_approved_instagram_carousel(*launch)["status"], "verifying_activation")
            writes.assert_called_once_with("11", "campaign")
            self.assertEqual(meta_launch.launch_approved_instagram_carousel(*launch)["status"], "activation_unconfirmed")
            writes.assert_called_once_with("11", "campaign")
            live["campaign"]["status"] = "ACTIVE"
            self.assertEqual(meta_launch.launch_approved_instagram_carousel(*launch)["status"], "verifying_activation")
            writes.assert_called_with("22", "ad_set")
            live["adset"]["status"] = "ACTIVE"
            self.assertEqual(meta_launch.launch_approved_instagram_carousel(*launch)["status"], "enabled")
            live["ad"]["delivery"]["status"] = "active"
            for row in live.values():
                row["effective_status"] = "ACTIVE"
            self.assertEqual(meta_launch.launch_approved_instagram_carousel(*launch)["status"], "delivering")
            self.assertEqual(writes.call_count, 2)

    def test_claims_once_and_publishes_only_verified_paused_draft(self):
        with self.assertRaises(drafts.DraftError):
            self.advance()
        assert not self.meta.calls
        drafts.approve_ad(self.view["draft_id"], self.view["revision"], ["meta"])
        with patch.object(flow, "_upload", side_effect=lambda call, ident: ident[:32]):
            for i in range(5):
                self.assertEqual(self.advance()["cards_verified"], i+1)
        self.assertEqual(self.advance()["status"], "creative_saved")
        self.assertEqual(self.advance()["status"], "ad_staged")
        self.assertEqual(self.advance()["status"], "ad_staged")
        with self.assertRaisesRegex(drafts.DraftError, "exact IDs"):
            self.advance(["11", "22", "999"])
        ids = ["11", "22", "44"]
        for _ in range(3):
            self.assertEqual(self.advance(ids)["status"], "staging_paused")
        self.assertEqual(self.advance(ids)["status"], "verifying_publication")
        self.assertEqual(self.advance(ids)["status"], "published_paused")
        self.assertEqual(self.advance(ids)["status"], "published_paused")
        self.assertEqual(sum(tool=="ads_activate_entity" for tool, _, _ in self.meta.calls), 1)

    def test_changed_target_and_unrelated_child_block_publication(self):
        drafts.approve_ad(self.view["draft_id"], self.view["revision"], ["meta"])
        self.meta.ad = copy.deepcopy(self.ad)
        self.meta.ad["audience"]["geo_locations"] = {"countries":["US"]}
        with self.assertRaisesRegex(drafts.DraftError,"targeting"):
            self.advance()
        assert all(read for _, _, read in self.meta.calls)

    def test_media_rejects_unknown_destination(self):
        with patch.object(drafts,"_image",return_value=("png",b"image")), patch.object(flow.httpx,"Client") as http:
            with self.assertRaisesRegex(drafts.DraftError,"upload host"):
                flow._upload(lambda *args,**kw: {"upload_url":"https://unknown.example/file","upload_headers":{}}, self.ad["image_ids"][0])
        http.assert_not_called()

    def test_unvalidated_or_active_draft_cannot_be_published(self):
        fixture = Meta(self.ad)
        rows = fixture._run(fixture._call("ads_get_ad_entities", {"object_state":"draft"}, read_only=True))["ad_drafts"]
        with self.assertRaisesRegex(drafts.DraftError, "exact paused draft"):
            flow.verify_meta_draft(rows, self.ad, paused=True)
        rows.append({"ad_object_id":"unexpected"})
        with self.assertRaisesRegex(drafts.DraftError, "additional"):
            flow.verify_meta_draft(rows, self.ad)

    def test_use_second_meta_capability_when_no_bytes_were_sent(self):
        from types import SimpleNamespace
        call = Mock(side_effect=[
            flow.MetaRejected("Meta rejected URL creation."),
            {"upload_url":"https://upload.facebook.com/file","upload_headers":{"content-type":"application/octet-stream"}},
            {"hash":"a"*32},
            {"ad_images":[{"hash":"a"*32}]},
        ])
        with patch.object(drafts,"_image",return_value=("png",b"image")), patch.object(flow.httpx,"Client") as http:
            http.return_value.__enter__.return_value.post.return_value = SimpleNamespace(
                status_code=200, json=lambda:{"completion_token":"fixture"})
            self.assertEqual(flow._upload(call,self.ad["image_ids"][0]),"a"*32)
        self.assertEqual([c.args[0] for c in call.call_args_list], [
            "ads_create_upload_url","ads_creative_upload_local_image",
            "ads_finalize_local_ad_image_upload","ads_get_ad_images"])

    def test_nested_meta_upload_metadata_keeps_the_capability_private(self):
        nested = {"result":{"uploadRequest":{"uploadUrl":"https://upload.facebook.com/path",
                    "uploadHeaders":{"Authorization":"fixture-secret"}}}}
        url, headers = flow.upload_destination(nested)
        self.assertEqual(url,"https://upload.facebook.com/path")
        self.assertEqual(headers,{"Authorization":"fixture-secret"})
        with self.assertRaises(drafts.DraftError) as error:
            flow.upload_destination({"payload":{"token":"fixture-secret"}})
        self.assertNotIn("fixture-secret", str(error.exception))

    def test_separate_upload_authorization_becomes_the_meta_header(self):
        url, headers = flow.upload_destination({
            "upload_url": "https://rupload.facebook.com/path",
            "upload_authorization": "OAuth fixture-token",
        }, {"Offset":"0","X-Entity-Length":"42"})
        self.assertEqual(url, "https://rupload.facebook.com/path")
        self.assertEqual(headers["Authorization"], "OAuth fixture-token")
        self.assertEqual(headers["X-Entity-Length"], "42")

    def test_structured_provider_error_propagates_reason_without_credentials(self):
        with self.assertRaisesRegex(flow.MetaRejected, "Unsupported media") as raised:
            flow.unpack({"isError":True,"structuredContent":{"message":"Unsupported media https://example.org/token"}})
        self.assertNotIn("example.org", str(raised.exception))

    def test_ambiguous_old_creative_checked_before_retry(self):
        extra, place, target = flow.settings(self.ad)
        drafts.approve_ad(self.view["draft_id"], self.view["revision"], ["meta"])
        ad, state = flow._claim(self.view["draft_id"], self.view["revision"])
        state.update(hashes=[key[:32] for key in ad["image_ids"]], sending="creative")
        flow._save(self.view["draft_id"], self.view["revision"], state)
        original_call = self.meta._call
        async def check(tool, args, *, read_only):
            if tool == "ads_get_creatives" and "creative_ids" not in args:
                self.meta.calls.append((tool, args, read_only))
                return {"ad_creatives":[]}
            return await original_call(tool,args,read_only=read_only)
        self.meta._call = check
        assert self.advance()["status"] == "creative_saved"
        names = [name for name, _, _ in self.meta.calls]
        assert names.index("ads_get_creatives") < names.index("ads_create_creative")

    def test_resume_after_meta_app_mode_rejection_preserves_uploads(self):
        drafts.approve_ad(self.view["draft_id"], self.view["revision"], ["meta"])
        ad, state = flow._claim(self.view["draft_id"], self.view["revision"])
        state.update(hashes=[key[:32] for key in ad["image_ids"]], sending="creative",
                     creative_link_schema=True,
                     creative_error="Ads creative post was created by an app that is in development mode.")
        flow._save(self.view["draft_id"], self.view["revision"], state)
        original_call = self.meta._call
        async def account_view(tool, args, *, read_only):
            if tool == "ads_get_creatives" and "creative_ids" not in args:
                return {"ad_creatives":[]}
            return await original_call(tool,args,read_only=read_only)
        self.meta._call = account_view
        result = self.advance()
        assert result["status"] == "creative_saved" and result["cards_verified"] == 5
        assert not any(name in ("ads_create_upload_url","ads_activate_entity") for name, _, _ in self.meta.calls)

    def test_creative_uses_provider_top_level_attachments_and_effective_page(self):
        attachments = [{"image_hash":str(n)*32,"link":self.ad["destination_url"]} for n in range(1,6)]
        call=Mock(return_value={"ad_creatives":[{
            "id":"33","account_id":"99","effective_object_story_id":"77_101",
            "instagram_user_id":"88","child_attachments":attachments,
            "object_story_spec":{"link_data":{"link":self.ad["destination_url"]}},
        }]})
        flow.verify_creative(call,self.ad,"33",[card["image_hash"] for card in attachments])
        with self.assertRaises(drafts.DraftError):
            flow.verify_creative(call,self.ad,"33",[card["image_hash"] for card in attachments[::-1]])

    def test_staged_publish_cannot_begin_creating_an_ad(self):
        drafts.approve_ad(self.view["draft_id"], self.view["revision"], ["meta"])
        with self.assertRaisesRegex(drafts.DraftError, "No approved staged job"):
            self.advance(["11","22","44"])
        self.assertFalse(self.meta.calls)
        assert drafts.get_preview(self.view["draft_id"])["approved_platforms"] == ["meta"]

    def test_final_validation_never_allows_pending_descendants(self):
        fixture = Meta(self.ad)
        fixture.status = {"11":"PAUSED","22":"PAUSED"}
        fixture.needs_validation.add("22")
        rows = fixture._run(fixture._call("ads_get_ad_entities", {"object_state":"draft"}, read_only=True))["ad_drafts"]
        flow.verify_meta_draft(rows,self.ad,pending_validation=True)
        with self.assertRaises(drafts.DraftError):
            flow.verify_meta_draft(rows,self.ad,paused=True,pending_validation=True)
