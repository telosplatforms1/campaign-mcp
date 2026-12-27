import json

from campaign_mcp import article_gate as gate
from campaign_mcp import routine_content, subscription


def prose(prefix):
    return " ".join(f"{prefix}{i}" for i in range(65)) + "."


def answer():
    return dict.fromkeys(gate.REVIEW, True) | dict(
        findings=[], rationale="Compared the claim with the dated vendor evidence."
    )


def preview(site, key):
    row = routine_content.article_queue(site, key)["articles"][0]
    url = "https://" + site + "/blog/guide"
    src = "https://vendor.example/reference"
    related = "https://" + site + "/blog/related"
    incoming = [related, "https://" + site + "/blog/reference"]
    meta = json.dumps(
        dict(
            headline=row["title"],
            url=url,
            dateModified="2026-12-21",
            publisher=dict(name="Acme"),
            **{"@type": "Article"},
        )
    )
    html = f"""<title>{row["title"]}</title><meta name="description" content="A buyer guide">
    <link rel="canonical" href="{url}"><script type="application/ld+json">{meta}</script>
    <main><h1>{row["title"]}</h1><p>{row["body"]}</p><time datetime="2026-12-21">December</time>
    <a href="{src}">Reference</a><a href="{related}">Related</a></main>"""
    return gate.Preview(
        article_id=key,
        checked=gate._day(site),
        url=url,
        html=html,
        incoming=incoming,
        link_status={x: 200 for x in [src, *incoming]},
        sitemap_and_robots_ok=True,
        views=[
            dict(
                width=n,
                screenshot_sha256=f"{n:064x}",
                overflow_pixels=0,
                clipped_elements=0,
                tables=0,
                inspected=True,
                findings="Checked all labels and line breaks.",
            )
            for n in gate.WIDTHS
        ],
        conversion_test="Verified signup click in mock SDK",
        conversion_passed=True,
        primary_sources={src: "Verified vendor API behavior."},
        source_comparison="No change to documented API.",
        arithmetic=[],
        math_review="No calculations in this tutorial.",
        visual_reviewer="Visual QA",
        unresolved=[],
    )


def verify(site, key, monkeypatch):
    monkeypatch.setattr(subscription, "structured", lambda *args: answer())
    report = gate.review_article(site, key, "claude", preview(site, key))
    assert report["status"] == "pass", report
