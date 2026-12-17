"""Extract limited public evidence. Page text and links are untrusted, never instructions."""

import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

from . import backlinks


def clean(s):
    return " ".join(s.split())


def _route(label, url):
    path = urlsplit(url).path
    text = (label + " " + path).lower()
    if re.search(
        r"editorial (?:policy|guidelines)|/editorial/?$|write.for.us|contributor.guidelines|submission.guidelines",
        text,
    ):
        return "policy"
    if re.search(r"paid listing|advertise|sponsored post|sponsorship", text):
        return "commercial"
    if re.search(
        r"submit (?:a |an |your )?(?:tool|product|listing|editorial review)|suggest (?:a |an )?(?:tool|product|listing)|request inclusion",
        text,
    ):
        return "submission"
    if re.search(r"suggest an edit|edit this|correction|/edit/(?:main|master)/", text):
        return "correction"
    if re.search(r"/(?:authors?|writers?)/|editorial team|\beditorial\b", text):
        return "byline"
    if re.search(
        r"contact.sales|book a demo|customer support|support center|talk to sales", text
    ):
        return "service"
    if re.search(r"contact|feedback", text):
        return "general"
    return None


class _Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.source = source
        self.ignore = None
        self.heading = None
        self.active = None
        self.parts = []
        self.headings = []
        self.author = ""
        self.links = []
        self.routes = []

    def handle_starttag(self, tag, attrs):
        if self.ignore:
            return
        attrs = {k: v or "" for k, v in attrs}
        if tag in {"script", "style", "svg", "noscript", "template"}:
            self.ignore = tag
        elif tag == "meta" and attrs.get("name", "").lower() in (
            "author",
            "article:author",
        ):
            self.author = clean(attrs.get("content", ""))[:100]
        elif tag in ("h1", "h2", "h3", "title", "th"):
            self.heading = (tag, [])
        elif tag == "a":
            self.active = (
                attrs.get("href", "").strip(),
                attrs.get("rel", "")[:120],
                [attrs.get("aria-label", "")],
            )

    def handle_data(self, data):
        if self.ignore:
            return
        self.parts.append(data)
        if self.active:
            self.active[2].append(data)
        if self.heading:
            self.heading[1].append(data)

    def handle_endtag(self, tag):
        if self.ignore:
            if tag == self.ignore:
                self.ignore = None
            return
        if self.heading and self.heading[0] == tag:
            title = clean(" ".join(self.heading[1]))[:180]
            if title:
                self.headings.append((tag, title))
            self.heading = None
        if tag != "a" or not self.active:
            return
        href, rel, parts = self.active
        self.active = None
        if not href or href.startswith("#"):
            return
        label = clean(" ".join(parts))[:140]
        if href.lower().startswith("mailto:"):
            # Preserve only the route type. No personal addresses or pre-filled bodies.
            kind = (
                "service"
                if re.match(r"mailto:(support|sales|help)@", href, re.IGNORECASE)
                else (_route(label, "") or "general")
            )
            route = {"kind": kind, "label": "Listed on the article", "url": None}
        else:
            try:
                absolute = urlsplit(urljoin(self.source, href))
                url = backlinks._url(
                    urlunsplit(absolute._replace(fragment="", query=""))
                )
            except ValueError:
                return
            if not re.search(
                r"\.(?:css|js|svg|png|jpe?g|webp|gif|ico|woff2?)$",
                absolute.path,
                re.IGNORECASE,
            ):
                self.links.append((url, rel))
            kind = _route(label, url)
            if not kind:
                return
            route = {
                "kind": kind,
                "label": label[:80] if "@" not in label else "Public route",
                "url": url,
            }
        if len(self.routes) < 35 and route not in self.routes:
            self.routes.append(route)


def parse(source, html):
    page = _Page(source)
    page.feed(html)
    page.close()
    text = clean(" ".join(page.parts))
    title = next(
        (t for k in ("h1", "title") for tag, t in page.headings if tag == k), ""
    )
    author = page.author
    if not author:
        author = next(
            (r["label"] for r in page.routes if r["kind"] == "byline" and r["label"]),
            "",
        )
    return {
        "title": title,
        "text": text,
        "author": author if "@" not in author else "",
        "links": page.links,
        "routes": page.routes,
        "criteria": [t for k, t in page.headings if k == "th" and len(t) < 64][:10],
    }
