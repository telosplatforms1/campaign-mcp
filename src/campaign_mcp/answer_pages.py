"""Deterministic page checks on supplied public snapshots. Never fetch or execute content."""

import json
import re
from html.parser import HTMLParser
from urllib.parse import urljoin

from .backlinks import _belongs, _host, _url


def contains(text, name):
    return bool(re.search(r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)", text.casefold()))


def _clean(text):
    return " ".join(text.split())


def _types(value):
    if isinstance(value, dict):
        kinds = value.get("@type", [])
        for kind in kinds if isinstance(kinds, list) else [kinds]:
            if isinstance(kind, str) and kind:
                yield kind[:80]
        yield from _types(value.get("@graph"))
    elif isinstance(value, list):
        for item in value:
            yield from _types(item)


class Snapshot(HTMLParser):
    """Collect structural signals without persisting the document."""

    def __init__(self, url):
        super().__init__()
        self.url = url
        self.blocks = []
        self.parts = []
        self.tag = ""
        self.skip = ""
        self.schema = None
        self.kinds = set()
        self.invalid_schema = 0
        self.canonical = None
        self.noindex = False
        self.references = set()
        self.tables = 0

    def flush(self):
        text = _clean("".join(self.parts))
        if text:
            self.blocks.append((self.tag, text))
        self.parts = []
        self.tag = ""

    def handle_starttag(self, tag, attrs):
        if self.skip:
            return
        a = {k: v or "" for k, v in attrs}
        if tag in ("script", "style", "template", "noscript", "svg"):
            self.skip = tag
            if tag == "script" and a.get("type", "").lower().split(";")[0] == "application/ld+json":
                self.schema = []
            return
        if tag == "meta" and a.get("name", "").lower() in {"robots", "googlebot"}:
            self.noindex |= bool(re.search(r"\b(noindex|none)\b", a.get("content", ""), re.I))
        if tag in ("a", "link") and a.get("href"):
            try:
                target = _url(urljoin(str(self.url), a["href"]))
                if tag == "link" and "canonical" in a.get("rel", "").lower().split():
                    self.canonical = target
                if tag == "a" and _host(target) != _host(self.url):
                    self.references.add(_host(target))
            except ValueError:
                pass
        if tag in ("title", "h1", "h2", "h3", "h4", "p", "li", "dt", "dd", "summary", "td", "th"):
            self.flush()
            self.tag = tag
        elif tag == "table":
            self.tables += 1
        elif tag in ("footer", "nav") or (tag == "div" and a.get("role") == "region" and "hidden" in a):
            self.flush()
            self.blocks.append(("collapsed" if tag == "div" else "break", ""))
        elif tag in ("br", "div", "section", "article"):
            self.parts.append(" ")

    def handle_data(self, data):
        if self.schema is not None:
            self.schema.append(data)
        elif not self.skip:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if self.skip:
            if self.skip == tag:
                if self.schema is not None:
                    try:
                        self.kinds.update(_types(json.loads("".join(self.schema))))
                    except (ValueError, RecursionError):
                        self.invalid_schema += 1
                    self.schema = None
                self.skip = ""
        elif tag == self.tag or tag in ("div", "section", "article", "body"):
            self.flush()


def inspect(page, profile):
    url = _url(page.url)
    parser = Snapshot(url)
    html = page.format == "html"
    if html:
        parser.feed(page.content)
        parser.close()
        parser.flush()
        blocks = parser.blocks
    else:
        blocks = [("", _clean(line)) for line in page.content.splitlines() if line.strip()]
    body = [(tag, text) for tag, text in blocks if tag != "title"]
    if not any(line for _, line in body):
        raise ValueError("Supply readable public page content. Skip empty or blocked pages.")
    headings = {"h1", "h2", "h3", "h4", "dt", "summary"}
    questions = [line for tag, line in body if (tag in headings or not html) and line.endswith("?")]
    pairs = []
    for (tag, question), (next_tag, answer) in zip(body, body[1:]):
        if (tag in headings or not html) and question.endswith("?") and next_tag not in headings:
            if 5 <= len(answer.split()) <= 90:
                pairs.append((question, answer))
    if not set(page.topics) <= set(profile["topics"]):
        raise ValueError("Only map a page to saved topics.")
    topics = [t for t in profile["topics"] if any(contains(line, t) for _, line in blocks)]
    addressed = [t for t in topics if any(contains(q + " " + a, t) for q, a in pairs)]
    first = lambda tag: next((v[:180] for k, v in blocks if k == tag), None)
    checks = {
        "title": first("title"), "h1": first("h1"), "canonical": parser.canonical,
        "noindex": parser.noindex, "schema_types": sorted(parser.kinds)[:20],
        "invalid_json_ld_blocks": parser.invalid_schema, "tables": parser.tables,
        "external_reference_hosts": sorted(parser.references)[:15],
    } if html else None
    actions = []
    if html:
        if parser.noindex:
            actions.append("Check whether excluding this page from indexing is intentional.")
        if not first("title") or not first("h1"):
            actions.append("Check the page title and main heading in the published HTML.")
        if not parser.canonical:
            actions.append("Check the canonical URL if duplicate versions exist.")
        if parser.invalid_schema:
            actions.append("Repair malformed JSON-LD and verify it matches visible content.")
    collapsed = [q[:200] for (_, q), (tag, _) in zip(body, body[1:])
                 if tag == "collapsed" and q.endswith("?") and q in questions]
    unanswered = [q[:200] for q in questions if not any(q == question for question, _ in pairs)]
    if unanswered:
        actions.append("Verify that each question has a readable answer in the snapshot, including collapsed panels.")
    elif not pairs:
        actions.append("Answer a buyer question directly below a question heading.")
    return dict(url=url, competitor=page.competitor, format=page.format, html_checks=checks,
                topics=topics, mapped_topics=page.topics, answered_topics=addressed,
                unanswered_questions=unanswered[:12], collapsed_candidates=collapsed[:12],
                questions=[q[:200] for q, _ in pairs[:12]],
                actions=actions)
