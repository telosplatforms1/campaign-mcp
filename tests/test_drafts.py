import base64
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from campaign_mcp import drafts

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/rq0AAAAASUVORK5CYII="
)


class AdPreviewTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": str(directory)}))
        source = directory / "source.png"
        source.write_bytes(PNG)
        self.image_id = drafts.import_image(source)["image_id"]
        source.unlink()
        self.brief = drafts.AdBrief(
            image_id=self.image_id,
            headline="17.5% off MiniMax M4",
            description="Save up to 80% on your AI infrastructure with Telos",
            destination_url="https://telosplatforms.com/products/minimax-m4",
            countries=["US", "CA"],
            audience="AI developers",
            hook="discount",
        )
        self.variant = drafts.AdVariant(
            account_id="test-account",
            account_name="Test account",
            format="Image ad",
            placement=drafts.AdPlacement(action="new_campaign", campaign_name="Test campaign"),
            audience={"expand_targeting": False},
        )

    def test_each_ad_link_is_tagged_so_a_signup_can_be_traced(self):
        self.brief.destination_url = drafts.HttpUrl("https://example.com/offer?ref=a%20b&utm_medium=social#plans")
        variants = {"reddit": self.variant, "linkedin": self.variant}
        first, second = drafts.prepare_ad(self.brief, variants), drafts.prepare_ad(self.brief, variants)
        tag = f"discount-{first['draft_id'][:8]}"
        self.assertEqual(
            first["preview"]["platforms"]["reddit"]["destination_url"],
            f"https://example.com/offer?ref=a%20b&utm_medium=social&utm_source=reddit&utm_campaign=test-campaign&utm_content={tag}#plans")
        self.assertIn("utm_source=linkedin", first["preview"]["platforms"]["linkedin"]["destination_url"])
        self.assertNotIn(tag, second["preview"]["platforms"]["reddit"]["destination_url"])
        listed = {draft["draft_id"]: draft for draft in drafts.list_ad_drafts()["drafts"]}
        self.assertIn(tag, listed[first["draft_id"]]["links"]["reddit"])
        again = drafts.prepare_ad(self.brief, variants, first["draft_id"], first["revision"])
        self.assertEqual(again["revision"], first["revision"])

    def test_draft_page_selects_by_id_even_outside_latest_fifty(self):
        from campaign_mcp.board_research import _report

        first = drafts.prepare_ad(self.brief, {"reddit": self.variant})
        for _ in range(50):
            drafts.prepare_ad(self.brief, {"reddit": self.variant})
        selected = _report("ad-drafts", {"draft": first["draft_id"]})
        self.assertEqual([d["draft_id"] for d in selected["drafts"]], [first["draft_id"]])
        self.assertEqual(_report("ad-drafts", {"draft": "missing"})["drafts"], [])

    def test_approval_follows_the_exact_proposal(self):
        variants = {"reddit": self.variant, "meta": self.variant}
        original = drafts.prepare_ad(self.brief, variants)
        draft_id, original_revision = original["draft_id"], original["revision"]
        self.assertEqual(drafts.preview_image(draft_id, self.image_id), ("png", PNG))
        drafts.approve_ad(draft_id, original_revision, ["reddit", "meta"])
        self.assertEqual(drafts.prepare_ad(self.brief, variants, draft_id, original_revision)["revision"], original_revision)

        variants["meta"] = self.variant.model_copy(update={"headline": "Alternative headline"})
        changed = drafts.prepare_ad(self.brief, variants, draft_id, original_revision)
        self.assertEqual(changed["approved_platforms"], ["reddit"])
        self.assertEqual(drafts.list_ad_drafts()["drafts"][0]["hook"], "discount")
        with self.assertRaises(drafts.DraftError):
            drafts.approve_ad(draft_id, original_revision, ["meta"])
        with self.assertRaises(drafts.DraftError):
            drafts.prepare_ad(self.brief, variants, draft_id, original_revision)

        self.brief.destination_url = drafts.HttpUrl("https://telosplatforms.com/products/minimax-m4?utm_source=ads")
        changed = drafts.prepare_ad(self.brief, variants, draft_id, changed["revision"])
        self.assertEqual(changed["approved_platforms"], [])
        for variant in changed["preview"]["platforms"].values():
            self.assertEqual(variant["countries"], ["CA", "US"])
            self.assertEqual(variant["delivery_state"], "paused")

    def test_image_must_be_imported_and_approval_must_name_a_proposed_platform(self):
        with self.assertRaises(drafts.DraftError):
            drafts.prepare_ad(self.brief, {"reddit": self.variant.model_copy(update={"image_ids": ["missing"]})})
        draft = drafts.prepare_ad(self.brief, {"reddit": self.variant})
        with self.assertRaises(drafts.DraftError):
            drafts.approve_ad(draft["draft_id"], draft["revision"], ["meta"])
        self.assertEqual(drafts.get_preview(draft["draft_id"])["approved_platforms"], [])
