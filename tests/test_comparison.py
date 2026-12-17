from campaign_mcp import board_research, comparison, distribution, monitoring, sweep_checks

SITE = "telosplatforms.com"
URL = "https://guide.example/compare"
PROFILE = dict(brand="Telos", topics=["Gateways"], competitors=["OpenRouter", "E2B"])
BODY = "<h1>OpenRouter alternatives</h1><th>Pricing</th>" + "Gateway options " * 40


def test_scan_and_monitoring(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPAIGN_MCP_SANDBOX_FILE", str(tmp_path / "scan.db"))
    distribution.distribution_setup(SITE, **PROFILE)
    def search(client, public):
        assert client == "codex" and public["categories"] == ["articles"]
        return [dict(category="articles", url=u, title="Lead", detail="") for u in
                [URL, URL, "https://" + SITE, URL + "/blocked", URL + "/linked", URL + "/included"]]

    def read(urls, policies):
        assert len(urls) == 4 and not policies
        return [dict(source=u, html=body) for u, body in zip(urls, [
            BODY + "E2B", "", BODY + '<a href="https://telosplatforms.com/">here</a>', BODY + "TELOS"], strict=True)]

    monkeypatch.setattr(sweep_checks.subscription, "search", search)
    monkeypatch.setattr(sweep_checks.editorial_scan, "collect", read)
    scan = board_research._save("comparison-scan", dict(site=SITE, source="codex"))
    assert scan["readable"] == 3 and len(scan["pages"]) == 1
    ranked = board_research._report("competitors", dict(site=SITE))["ranked"]
    assert ranked[0]["url"] == URL and "Pricing" in ranked[0]["action"]
    assert not monitoring.monitoring_report(SITE)["enabled"]
    monitoring.configure_monitoring(SITE, True, ["articles"], run_now=True)
    monitoring.run_due()
    sections = monitoring.monitoring_report(SITE)["reports"][0]["sections"]
    assert next(s for s in sections if s["key"] == "articles")["metrics"]["opportunities"] == ranked
    distribution.distribution_setup(SITE, "Telos", ["New topic"], ["Other"])
    assert not comparison.snapshot(SITE)


def test_priorities():
    doc = dict(title="Best tools", criteria=[], text="E2B")
    page = comparison.inspect_page(PROFILE, SITE, URL, doc, False)
    report = dict(citation_sources=[dict(url=URL, answers=3)], competitor_gaps=[
        dict(competitor="E2B", questions=["Which tool?"], exclusive_vs_brand=7),
        dict(competitor="OpenRouter", questions=[], exclusive_vs_brand=0)])
    ranked = comparison.rank("Telos", report, dict(pages=[page]))
    assert [i["score"] for i in ranked] == [79, 65]
    assert "Which tool?" in ranked[0]["action"]
    assert not comparison.inspect_page(PROFILE, SITE, URL, dict(doc, text="E2Bplus"), False)
    assert not comparison.inspect_page(PROFILE, SITE, URL, dict(doc, title="News"), False)
