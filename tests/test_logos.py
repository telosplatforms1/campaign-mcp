import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from campaign_mcp import designs, drafts, logos
from campaign_mcp.storage import use_campaign_file

SITE = "https://brand.example/"
SVG = b'<svg viewBox="0 0 30 10"><rect width="30" height="10" fill="currentColor"/></svg>'
PAGE = b'<header><a href="/">' + SVG + b'<span>Brand</span></a></header>'


class LogoTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root)}))

    def save(self, data):
        with drafts._database() as db:
            return drafts._save_image(db, data)["image_id"]

    def test_inline_cache_and_ad_contrast(self):
        designs.save_brand_design("brand", "existing")
        with patch.object(logos, "_fetch", return_value=(SITE, PAGE)) as fetch:
            info = logos.extract_brand_logo("brand", SITE)
            self.assertEqual(logos.extract_brand_logo("Brand"), info)
            fetch.assert_called_once_with(SITE)
        ref = designs.get_brand_design("brand")
        self.assertEqual((ref["content"], ref["logo_source"]), ("existing", SITE))
        self.assertEqual(len(list(Path(info["assets"]).glob("*.png"))), 2)
        for color, variant in [("black", "light"), ("white", "dark")]:
            original = logos._png(Image.new("RGB", (600, 400), color))
            src = self.save(original)
            result = logos.apply_brand_logo("brand", src, "bottom-right")
            self.assertEqual(result["variant"], variant)
            self.assertEqual(result["box"], [544, 368, 36, 12])
            with drafts._database() as db:
                self.assertEqual(drafts._image(db, src)[1], original)
                output = logos._open(drafts._image(db, result["image_id"])[1])
                self.assertNotEqual(output.getpixel((550, 371)), output.getpixel((0, 0)))

    def test_linked_marks_and_isolation(self):
        html = b'<nav><a href="/"><img src="/logo-light.svg"><img src="/logo-dark.svg"></a></nav>'
        def fetch(url):
            if url == SITE:
                return url, html
            return url, SVG.replace(b"currentColor", b"white" if "light" in url else b"black")
        with use_campaign_file(self.root / "one.sqlite"), patch.object(logos, "_fetch", side_effect=fetch):
            info = logos.extract_brand_logo("brand", SITE)
            self.assertEqual(info["sources"]["dark"], SITE + "logo-dark.svg")
            self.assertNotIn("assets", info)
            self.assertEqual(set(info["variants"]), {"light", "dark"})
        with use_campaign_file(self.root / "two.sqlite"):
            self.assertNotIn("logo_source", designs.get_brand_design("brand"))

    def test_fallback_to_uploaded_png(self):
        with patch.object(logos, "_fetch", return_value=(SITE, b'<main><img src="partner-logo.png"></main>')):
            with self.assertRaisesRegex(ValueError, "transparent PNG"):
                logos.extract_brand_logo("brand", SITE)
        png = Image.new("RGBA", (30, 30), "white")
        png.putpixel((0, 0), (0, 0, 0, 0))
        key = self.save(logos._png(png))
        self.assertEqual(logos.extract_brand_logo("brand", image_id=key)["variants"]["original"], key)

    def test_rejects_private_sites_and_active_svg(self):
        for url in ("http://brand.example", "https://127.0.0.1/", "https://[::1]/"):
            with self.assertRaisesRegex(ValueError, "public HTTPS"):
                logos._fetch(url)
        for data in (b'<svg><script/></svg>', b'<svg><image href="file:///fake"/></svg>', b'<html/>'):
            with self.assertRaises(ValueError):
                logos._variants(data)
