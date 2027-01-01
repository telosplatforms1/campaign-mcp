"""The sidebar and private reader survive navigation within a board tab."""
import os
import threading

import pytest

from campaign_mcp import board_server


@pytest.mark.skipif(not os.getenv("DF_TEST_CHROMIUM"), reason="Set DF_TEST_CHROMIUM for the local board test")
def test_persistent_sidebar(tmp_path, monkeypatch):
    pw = pytest.importorskip("playwright.sync_api")
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "board.db"))
    board = board_server.BoardServer()
    thread = threading.Thread(target=board.run, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=os.environ["DF_TEST_CHROMIUM"])
            page = browser.new_page(viewport={"width": 1280, "height": 600})
            page.set_default_timeout(6000)
            page.goto(board.link())
            nav = page.locator(".df-nav")
            original = nav.element_handle()
            links = nav.locator("a").evaluate_all("els => els.map(a => a.href)")
            active = nav.locator('[aria-current="page"]')

            def visit(name):
                nav.get_by_role("link", name=name, exact=True).click()
                pw.expect(active).to_have_attribute("aria-label", name)
                pw.expect(page.locator(".route h1")).to_have_text(name)
                assert original.evaluate("el => el.isConnected")
                assert nav.locator("a").evaluate_all("els => els.map(a => a.href)") == links

            pw.expect(active).to_have_attribute("href", "/performance")
            pw.expect(page.locator(".route h1")).to_have_text("Ad performance")
            pw.expect(page.locator(".perf-dashboard")).to_be_visible()
            visit("Campaigns")
            page.reload()
            pw.expect(page.locator(".route h1")).to_have_text("Campaigns")
            page.go_back()
            pw.expect(active).to_have_attribute("href", "/performance")
            original = nav.element_handle()
            nav.evaluate("el => { el.scrollTop = 40 }")
            before = nav.evaluate("el => el.scrollTop")
            assert before > 0
            visit("Ad drafts")
            assert nav.evaluate("el => el.scrollTop") == before
            research = nav.get_by_role("button", name="Research", exact=True)
            research.click()
            visit("Competitor ads")
            pw.expect(page.locator(".none")).to_contain_text("No competitor ads")
            visit("Past ads")
            page.go_back()
            pw.expect(active).to_have_attribute("href", "/#competitors")
            page.go_forward()
            pw.expect(active).to_have_attribute("href", "/#past")
            pw.expect(research).to_have_attribute("aria-expanded", "false")
            page.get_by_role("button", name="Collapse sidebar").click()
            visit("Ad drafts")
            pw.expect(page.get_by_role("button", name="Expand sidebar")).to_be_visible()
            page.get_by_role("button", name="Expand sidebar").click()
            visit("HARO inbox")
            page.locator("#demo").click()
            page.locator("#draft").fill("Local draft")
            visit("Website setup")
            page.go_back()
            pw.expect(page.locator("#draft")).to_have_text("Local draft")
            page.locator("#draft").fill("")
            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_role("button", name="Open navigation").click()
            visit("Campaigns")
            pw.expect(page.locator(".df-drawer")).not_to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            browser.close()
    finally:
        board.server.should_exit = True
        thread.join(5)
