import asyncio
import json

import pytest

from campaign_mcp import board_research, catalog, designs, onboarding, website_audit as audit
from campaign_mcp.cli import server
from campaign_mcp.storage import use_campaign_file

SITE = "example.org"
ROOT = "https://" + SITE + "/"


def page(label, *links):
    return (200, f"<title>{label}</title><nav>" + "".join(f'<a href="{link}">link</a>' for link in links)
            + f"</nav><main>{label} — evidence about a product from this website.</main>")


@pytest.fixture
def web(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)
    monkeypatch.setattr(audit, "sleep", lambda _: None)
    routes = {ROOT: page("Homepage")}
    seen = []

    def get(url, **kwargs):
        seen.append(url)
        return routes.get(url, (404, ""))

    monkeypatch.setattr(audit.editorial_scan, "_get", get)
    return routes, seen


def test_registered_tool_discovers_sitemap_navigation_and_deep_products(web):
    routes, seen = web
    routes.update({
        ROOT: page("Homepage", "/products?ref=abc", "/products#features", "/duplicate",
                   "https://unrelated.org/pricing", "/login", "/private", "/video.mp4"),
        ROOT + "robots.txt": (200, "User-agent: *\nDisallow: /private\nSitemap: /index.xml"),
        ROOT + "index.xml": (200, "<sitemapindex><sitemap><loc>/pages.xml</loc></sitemap></sitemapindex>"),
        ROOT + "pages.xml": (200, '<urlset xmlns="urn:test"><url><loc>/pricing</loc></url></urlset>'),
        ROOT + "pricing": page("Pricing"),
        ROOT + "products": page("Products", "/products/deep"),
        ROOT + "products/deep": page("Deep"),
        ROOT + "duplicate": page("Homepage"),
    })
    assert "audit_website" in catalog.get_started(SITE)
    result = asyncio.run(server.call_tool("audit_website", {"website": ROOT}))
    data = json.loads(result[0].text)
    assert data["read"] == 4 and data["coverage"] == "complete"
    assert data["duplicates"] == [ROOT + "duplicate"]
    assert seen.count(ROOT + "products") == 1
    assert all(u.startswith(ROOT) and not u.endswith(("private", "login", "mp4")) for u in seen)
    saved = designs.get_brand_profile(SITE)["documents"]["WEBSITE.md"]["content"]
    assert ROOT + "products/deep" in saved and "Pricing" in saved and "ref=abc" not in saved
    assert data["audited_at"] in saved


def test_gaps_prevent_resume_and_failed_refresh_keeps_previous_success(web):
    routes, _ = web
    for name in onboarding.AUDIT[:-1]:
        designs.save_brand_profile(SITE, name, "Existing work")
    designs.save_brand_design(SITE, "Saved design")
    assert "audit_website" in catalog.get_started(SITE).splitlines()[0]
    routes[ROOT] = page("Homepage", "/products")
    assert audit.audit_website(SITE)["coverage"] == "incomplete"
    assert onboarding.current(SITE).action == "partial"
    routes[ROOT + "products"] = page("Products")
    assert audit.audit_website(SITE)["coverage"] == "complete"
    assert onboarding.current(SITE).action == "resume"
    del routes[ROOT + "products"]
    assert not audit.audit_website(SITE)["saved"]
    docs = designs.get_brand_profile(SITE)["documents"]
    assert "Products" in docs["WEBSITE.md"]["content"]
    assert docs["PRODUCT.md"]["content"] == "Existing work"


def test_redirects_check_alias_robots_and_stay_in_scope(web):
    routes, seen = web
    www = "https://www.example.org/"
    routes[ROOT] = (301, www)
    routes[www] = page("Homepage", "/features", "/admin", "/pricing")
    routes[www + "robots.txt"] = (200, "User-agent: *\nDisallow: /features")
    routes[www + "pricing"] = (302, "https://foreign.org/")
    report = audit.audit_website(SITE)
    assert report["read"] == 1 and report["coverage"] == "incomplete"
    assert www + "features" not in seen and "https://foreign.org/" not in seen
    assert any("redirect outside scope" in gap for gap in report["gaps"])


def test_limit_and_topic_ranking(web):
    routes, seen = web
    links = [f"blog/news-{i}" for i in range(60)] + [f"products/item-{i}" for i in range(12)] + ["pricing"]
    routes[ROOT] = page("Homepage", *links)
    routes.update({ROOT + link: page(link) for link in links})
    result = audit.audit_website(ROOT + "blog/news-59?token=discard")
    assert result["read"] == 24 and result["discovered"] == len(links) + 1
    assert ROOT + "blog/news-59" in seen and ROOT + "pricing" in seen
    assert sum("/products/" in url for url in seen) == 12
    assert result["gaps"]


def test_board_and_hosted_isolation(web, tmp_path, monkeypatch):
    _, seen = web
    monkeypatch.delenv("CAMPAIGN_MCP_MANAGED_PUBLIC_READS", raising=False)
    with use_campaign_file(tmp_path / "one.db"):
        assert audit.audit_website(SITE)["coverage"] == "incomplete"
        assert not seen
        monkeypatch.setenv("CAMPAIGN_MCP_MANAGED_PUBLIC_READS", "1")
        data = dict(site=SITE, brand="Example", topics=["marketing"], competitors=[], audit=True)
        assert board_research._save("websites", data)["audit"]["read"] == 1
        assert "WEBSITE.md" in designs.get_brand_profile(SITE)["documents"]
    with use_campaign_file(tmp_path / "two.db"):
        assert not designs.get_brand_profile(SITE)["documents"]


@pytest.mark.parametrize("bad", ["https://user@example.org", "file:///test", "example.org:8080/", "localhost"])
def test_reject_invalid_targets(web, bad):
    with pytest.raises(ValueError):
        audit.audit_website(bad)
    assert not web[1]
