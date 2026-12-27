"""Capture desktop and mobile evidence from a trusted, self-contained HTML export."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

from .article_gate import WIDTHS

_MEASURE = """() => {
 const root = document.querySelector("main") || document.querySelector("article");
 if (!root || !root.offsetWidth) throw Error("Missing visible article");
 const els = [...root.querySelectorAll("h1,h2,p,li,table,th,td,a,summary")];
 const clipped = els.filter(e => {
   if (!e.offsetWidth || getComputedStyle(e).visibility === "hidden") return true;
   const box = e.getBoundingClientRect(), css = getComputedStyle(e);
   return box.right > innerWidth+1 || box.left < -1 ||
    (e.clientWidth > 0 && e.scrollWidth > e.clientWidth+2 && css.overflowX !== "visible") ||
    (e.clientHeight > 0 && e.scrollHeight > e.clientHeight+3 && css.overflowY !== "visible");
 });
 return {tables:root.querySelectorAll("table").length,clipped_elements:clipped.length,
         overflow_pixels:Math.max(0,document.documentElement.scrollWidth-innerWidth)};
}"""


def capture(html, folder, channel=None):
    doc = BeautifulSoup(html, "html.parser")
    if doc.select('link[rel~="stylesheet"],iframe,object,embed,meta[http-equiv="refresh" i]'):
        raise ValueError("Use a self-contained static export with inline CSS and no embedded documents.")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    views = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel, chromium_sandbox=True)
        try:
            page = browser.new_page(java_script_enabled=False, service_workers="block")
            blocked = []

            def block(route):
                blocked.append(route.request.resource_type)
                route.abort()

            page.route("**/*", block)
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 900})
                page.set_content(html, timeout=15000)
                metrics = page.evaluate(_MEASURE)
                shot = page.screenshot(full_page=True, timeout=15000)
                (folder / f"{width}.png").write_bytes(shot)
                views.append(
                    dict(
                        width=width,
                        screenshot_sha256=sha256(shot).hexdigest(),
                        **metrics,
                        inspected=False,
                        findings="",
                    )
                )
            if blocked:
                raise ValueError(
                    "External assets blocked. Inline the fonts, CSS and images and capture again."
                )
        finally:
            browser.close()
    return views


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--url", required=True)
    parser.add_argument("--article-id", required=True)
    parser.add_argument("--channel", choices=["chrome", "msedge"])
    args = parser.parse_args()
    html = args.html.read_text(encoding="utf-8")
    views = capture(html, args.output, args.channel)
    doc = BeautifulSoup(html, "html.parser")
    root = doc.main or doc.article
    report = dict(
        article_id=args.article_id,
        checked=None,
        url=args.url,
        html=html,
        views=views,
        link_status={urljoin(args.url, a["href"]): None for a in root.select("a[href]")},
        incoming=[],
        sitemap_and_robots_ok=False,
        conversion_passed=False,
        conversion_test="",
        calculator_passed=False,
        calculator_test=None,
        primary_sources={},
        source_comparison="",
        arithmetic=[],
        math_review="",
        visual_reviewer="",
        unresolved=["Complete manual evidence review."],
    )
    (args.output / "preview.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
