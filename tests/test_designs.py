import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from campaign_mcp import designs


class DesignLibraryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root)}))

    def test_save_and_reuse_without_overwriting(self):
        self.assertFalse(designs.get_brand_design("telos")["exists"])
        content = "# Telos\nSource: https://telosplatforms.com/\n"
        saved = designs.save_brand_design("Telos", content)
        self.assertEqual(Path(saved["path"]).read_text(), content)
        self.assertEqual(designs.get_brand_design("telos")["content"], content)
        with self.assertRaises(ValueError):
            designs.save_brand_design("telos", "replacement")
        self.assertEqual(designs.get_brand_design("telos")["content"], content)

    def test_audit_documents_are_saved_separately_and_replaced_on_request(self):
        self.assertEqual(designs.get_brand_profile("telos")["missing"], list(designs.PROFILE_DOCUMENTS))
        designs.save_brand_profile("Telos", "PRODUCT.md", "# Product")
        designs.save_brand_profile("telos", "COMPETITION.md", "# Competition")
        profile = designs.get_brand_profile("telos")
        self.assertEqual(profile["missing"], ["CLIENTS.md", "BRAND.md", "HYPOTHESIS.md", "RESEARCH.md", "PROGRESS.md"])
        self.assertEqual(profile["documents"]["COMPETITION.md"]["content"], "# Competition")
        with self.assertRaisesRegex(ValueError, "already has PRODUCT.md"):
            designs.save_brand_profile("telos", "PRODUCT.md", "# Other")
        designs.save_brand_profile("telos", "PRODUCT.md", "# Refreshed", replace=True)
        self.assertEqual(designs.get_brand_profile("telos")["documents"]["PRODUCT.md"]["content"], "# Refreshed")
        with self.assertRaisesRegex(ValueError, "Choose one of"):
            designs.save_brand_profile("telos", "../DESIGN.md", "# Escape")
        self.assertFalse(designs.get_brand_design("telos")["exists"])

    def test_landing_page_skill_is_verified_and_reused(self):
        archive = self.root / "fixture.zip"
        folder = ".agents/skills/impeccable"
        with ZipFile(archive, "w") as bundle:
            bundle.writestr(f"{folder}/SKILL.md", "# Impeccable")
            bundle.writestr(f"{folder}/scripts/impeccable", "#!/bin/sh")
            bundle.writestr(".agents/hooks.json", "{}")

        def download(args, **kwargs):
            destination = Path(args[args.index("--dir") + 1]) / "universal.zip"
            destination.write_bytes(archive.read_bytes())

        checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
        with patch.object(designs.subprocess, "run", side_effect=download) as fetch:
            with self.assertRaisesRegex(designs.DesignSkillError, "checksum"):
                designs.load_landing_page_skill()
            with patch.object(designs, "_IMPECCABLE_SHA256", checksum):
                skill = designs.load_landing_page_skill()
            self.assertEqual(designs.load_landing_page_skill(), skill)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(skill["content"], "# Impeccable")
        self.assertTrue(Path(skill["skill_path"]).with_name("scripts").joinpath("impeccable").is_file())
        self.assertFalse(list(self.root.rglob("hooks.json")))

    def test_saved_brands_are_listed_with_their_progress(self):
        self.assertEqual(designs.get_brand_profile(), {"brands": []})
        designs.save_brand_profile("example.com", "PRODUCT.md", "# Product")
        designs.save_brand_profile("example.com", "PROGRESS.md", "Next: agree the wedge")
        designs.save_brand_design("telos", "# Design")
        self.assertEqual(designs.get_brand_profile()["brands"], [
            {"brand": "example.com", "documents": ["PRODUCT.md", "PROGRESS.md"], "progress": "Next: agree the wedge"},
            {"brand": "telos", "documents": [], "progress": None}])

    def test_website_domain_is_a_brand(self):
        designs.save_brand_profile("Example.com", "PRODUCT.md", "# Product")
        self.assertEqual(designs.get_brand_profile("example.com")["documents"]["PRODUCT.md"]["content"], "# Product")

    def test_brand_cannot_escape_library(self):
        for brand in ("../telos", "/tmp/x", ".", "..", "example.com/..", ""):
            with self.subTest(brand=brand), self.assertRaises(ValueError):
                designs.get_brand_design(brand)

    def test_design_and_example_can_be_registered_independently(self):
        self.assertNotIn("example_landing_page", designs.get_brand_design("telos"))
        page = "https://example.com/campaign"
        designs.save_example_landing_page("Telos", page)
        self.assertEqual(
            designs.get_brand_design("telos"),
            {"brand": "telos", "exists": False, "example_landing_page": page},
        )
        designs.save_brand_design("telos", "# Telos")
        references = designs.get_brand_design("telos")
        self.assertTrue(references["exists"])
        self.assertEqual(references["example_landing_page"], page)
        self.assertNotIn("example_landing_page", designs.get_brand_design("another-brand"))
        with self.assertRaises(ValueError):
            designs.save_example_landing_page("telos", "https://example.com/replacement")
        self.assertEqual(designs.get_brand_design("telos")["example_landing_page"], page)


if __name__ == "__main__":
    unittest.main()
