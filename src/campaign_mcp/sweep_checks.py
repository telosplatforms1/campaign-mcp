"""Bounded, evidence-only checks. Never publish, change accounts or edit approved drafts."""
from collections import Counter
from datetime import datetime, timezone
from functools import cached_property
from hashlib import sha256
import os
import re
from urllib.parse import urlsplit

from . import (ad_results, backlinks, boards, collectors, editorial, editorial_pages,
               editorial_scan, local_research, research_sources, subscription, visibility as vis)
from .storage import managed_file


def result(summary, state="checked", links=None, action="", **metrics):
    return dict(summary=summary, state=state, links=links or [], action=action, metrics=metrics)


def link(url, title, detail=""):
    return {"url": url, "title": title, "detail": detail}


def _public(url):
    try:
        u = urlsplit(url)
        return u.scheme == "https" and u.hostname and not (u.query or u.fragment or u.username or u.password) and u.port in (443, None)
    except (TypeError, ValueError):
        return False


def _managed_search(public):
    """Use the existing Telos research credentials, never a client session on the server."""
    rows = []
    category = public["categories"][0]
    terms = {"research": "news updates", "sentiment": "independent user feedback and reviews",
             "competitors": "pricing features updates", "articles": "best alternatives comparison"}[category]
    names = public["competitors"][:3] if category in ("competitors", "articles") else [public["site"]]
    query = " ".join(names + public["topics"][:2] + [terms])
    response = research_sources._post("https://api.perplexity.ai/search", "PERPLEXITY_API_KEY",
                                      {"query": query, "max_results": 3})
    for item in response["results"]:
        if _public(item.get("url", "")):
            rows.append(dict(category=category, url=item["url"], title=str(item.get("title", ""))[:180],
                             detail=str(item.get("snippet", ""))[:300], tone=""))
    return rows


class Checks:
    def __init__(self, site, profile, config, now, due):
        self.site, self.profile, self.config = site, profile, config
        self.now = datetime.fromtimestamp(now, timezone.utc)
        self.due = due
        self.web_errors = {}
        self.can_read = not managed_file() or os.getenv("CAMPAIGN_MCP_MANAGED_PUBLIC_READS") == "1"

    @cached_property
    def web(self):
        categories = [k for k in ("research", "competitors", "articles", "sentiment") if k in self.due]
        source = self.config["source"]
        if not categories or source == "public":
            return []
        public = dict(site=self.site, date=str(self.now.date()), categories=categories, **self.profile)
        if source == "managed" and managed_file():
            rows = []
            for category in categories:
                try:
                    rows.extend(_managed_search(dict(public, categories=[category])))
                except Exception:
                    self.web_errors[category] = "Telos search unavailable for this check."
            return rows
        try:
            return subscription.search(source, public)
        except Exception:
            message = "Web search unavailable. Check the selected client's sign-in and plan limits."
            self.web_errors = dict.fromkeys(categories, message)
            return []

    def matches(self, key):
        return [link(f["url"], f["title"], f["detail"]) for f in self.web if f["category"] == key]

    def research(self):
        fresh = self.matches("research")
        saved = []
        for topic in self.profile["topics"]:
            data = local_research.get_opportunities(None, None, 3, topic)
            for item in data["opportunities"]:
                if item["sources"]:
                    saved.append(link(item["sources"][0]["url"], item["title"], item["summary"][:240]))
        error = self.web_errors.get("research")
        if self.config["source"] == "public" or error:
            return result(f"{len(saved)} saved topic findings. " + (error or "Live AI search off."),
                          "partial" if error else "saved", saved[:6])
        return result(f"Web leads to review · {len(fresh)}. Saved findings for matching topics · {len(saved)}.",
                      links=fresh + saved[:3], leads=len(fresh))

    def sentiment(self):
        matches = [r for r in self.web if r["category"] == "sentiment" and
                   not backlinks._belongs(backlinks._host(r["url"]), self.site)]
        brand = self.profile["brand"].casefold()
        matches = [r for r in matches if any(name in (r["title"] + " " + r["detail"]).casefold()
                                             for name in (brand, self.site))]
        if not matches:
            return result(self.web_errors.get("sentiment") or ("Enable a research client for public commentary." if
                          self.config["source"] == "public" else "No attributable public commentary in this sample."),
                          "unmeasured")
        counts = Counter(r["tone"] if r["tone"] in ("positive", "negative", "neutral") else "unclassified"
                         for r in matches)
        return result("Public commentary sample · " + ", ".join(f"{n} {k}" for k, n in counts.items()),
                      links=[link(r["url"], r["title"], r["detail"]) for r in matches],
                      action="Review negative feedback in context." if counts["negative"] else "", **counts)

    @cached_property
    def saved_pages(self):
        return vis.answer_visibility_report(self.site)["pages"]

    def read(self, urls):
        return editorial_scan.collect(list(dict.fromkeys(filter(_public, urls))), policies=False) if self.can_read else []

    def competitors(self):
        urls = [p["url"] for p in self.saved_pages if p["competitor"]]
        for name in self.profile["competitors"]:
            if "." in name and "/" not in name and " " not in name:
                urls.append("https://" + name)
        fresh = self.matches("competitors")
        pages = {}
        for row in self.read(urls[:6]):
            if row["html"]:
                doc = editorial_pages.parse(row["source"], row["html"])
                pages[row["source"]] = sha256(doc["text"].encode()).hexdigest()
                fresh.append(link(row["source"], doc["title"] or row["source"]))
        error = self.web_errors.get("competitors")
        return result(f"Competitor pages read · {len(pages)}. Web leads · {len(fresh)-len(pages)}. " +
                      (error or "Review page edits before inferring a pricing change."),
                      "checked" if fresh and not error and len(pages) == len(set(urls[:6])) else "partial",
                      fresh, snapshots=pages)

    def competitor_ads(self):
        rows = [b for b in boards.list_campaigns() if b["competitor_of"].lower() == self.site]
        count = sum(b["items"] for b in rows)
        latest = max((b["latest_signal"] for b in rows), default="")
        return result(f"{count} saved ads across {len(rows)} competitors. " +
                      (f"Latest public signal {latest}." if latest else "No public signals yet."),
                      "saved" if count else "unavailable",
                      action="" if count else "Add verified competitor ads to start tracking.",
                      ads={b["name"]: b["items"] for b in rows}, latest=latest,
                      signals={b["name"]: b["creative_counts"] for b in rows})

    def visibility(self):
        import asyncio
        captured = 0
        runs = []
        try:
            engines = collectors.visibility_collection_status(self.site)["engines"]
        except ValueError:
            engines = []
            runs.append(dict(engine="Configuration", status="Check the host collector configuration.", saved=0))
        observed = [e for e in engines if e["origin"] == "observed"]
        for name in self.config.get("engines", []):
            if not any(e["engine"] == name for e in observed):
                runs.append(dict(engine=name, status="Unavailable for this website", saved=0))
        # Rotate larger operator catalogs. One paused provider must not block the rest.
        attempted = 0
        for engine in sorted(observed, key=lambda e: e.get("last_run") or ""):
            name = engine["engine"]
            status = engine
            saved = 0
            message = ""
            if engine["next"] == "collect":
                if attempted >= 2:
                    message = "Waiting for the next batch"
                else:
                    attempted += 1
                    try:
                        status = asyncio.run(collectors.collect_visibility_answers(self.site, name))
                        saved = status["saved"]
                        captured += saved
                    except Exception:
                        message = "Collection failed. Check browser availability."
            remaining = status.get("due")
            reason = message or status.get("stopped") or status.get("error")
            if not reason:
                reason = {"review": "Guided review required", "running": "Already running",
                          "current": "Up to date"}.get(status.get("next"), "Batch completed")
            review = engine.get("review") or {}
            if status.get("next") == "review" and review and not message and not status.get("stopped"):
                reason = review["reason"]
            runs.append(dict(engine=name, status=reason, saved=saved, due=remaining,
                             method=review.get("method", engine.get("mode")), policy=review.get("policy"),
                             instruction=review.get("instruction"),
                             needs_review=bool(message or status.get("stopped") or status.get("error")
                                               or status.get("next") == "review"),
                             sessions=status.get("sessions", 0), skipped=status.get("skipped", 0),
                             prospects=status.get("new_prospects", 0),
                             charged_micros=status.get("charged_micros", 0), receipts=status.get("receipts", [])))
        report = vis.answer_visibility_report(self.site, engines=self.config.get("engines"))
        m = report["current"]
        total = m["neutral_answers"]
        summary = (f"{len(report['questions'])} questions. {captured} new answers. "
                   f"{m['answers']} saved answers in 30 days. ")
        if total:
            summary += f"{total} unprompted. Brand inclusion {m['brand_inclusion']:.0%}. "
            if m["citation_answers"]:
                summary += f"Site citation rate {m['site_citation_rate']:.0%} across {m['citation_answers']} answers."
            else:
                summary += "Site citation rate unmeasured."
            if m["citation_answers"] < total:
                summary += f" {total - m['citation_answers']} answers have incomplete source URLs."
        else:
            summary += "No unprompted answers measured."
        charge = sum(r.get("charged_micros", 0) for r in runs)
        if charge:
            amount = f"{charge / 1_000_000:.6f}".rstrip("0")
            summary += f" Telos credits used: ${amount}."
        archived = sum(h["answers"] for h in report["history"] if not h["active"])
        if archived:
            summary += f" {archived} earlier-profile answers retained separately."
        if not runs:
            summary += " ChatGPT AEO needs a paid integration for API costs. Connect Wallet, then opt in under Monitoring."
        prompt = next((q["question"] for q in report["questions"]
                       if q["intent"] == "selection" and not q["engines"]), "")
        guided = ("Next buyer question · " + prompt) if prompt else "Review the next due buyer question."
        issues = [r for r in runs if r.get("needs_review", True)]
        state = "checked" if captured else "saved" if m["answers"] else "unmeasured"
        action = "" if captured or (runs and not any(e.get("due") for e in runs)) else guided
        if issues:
            issue = next((s for s in issues if not s.get("instruction")), None)
            if issue:
                summary += f" {issue['engine']} · {issue['status'].rstrip('.')}."
            manual = sum(bool(s.get("instruction")) for s in issues)
            if manual:
                summary += f" {manual} engine{'s' if manual != 1 else ''} require{'s' if manual == 1 else ''} manual review or access."
            state = "partial" if m["answers"] else "unmeasured"
            action = "Review each engine’s access limits in AEO/GEO → Engines. Record completed answers only where permitted."
        if any(run.get("method") == "telos" and run.get("needs_review") for run in runs):
            action = "Check Wallet and the last receipt before resuming ChatGPT in AEO/GEO."
        return result(summary, state,
                      [link(s["url"], "Cited source") for s in report["citation_sources"][:4]],
                      action,
                      engines=runs, captured=captured, historical=archived, by_engine=report["by_engine"],
                      neutral=total, mentions=m["mentions"], recommendations=m["recommendation_rate"],
                      gaps={g["competitor"]: g["exclusive_vs_brand"] for g in report["competitor_gaps"]})

    @cached_property
    def publisher_pages(self):
        # Read without replacing editorial evidence or invalidating an owner's approvals.
        ledger = backlinks.backlink_report(self.site, limit=100)
        targets = [p["source"] for p in ledger["items"] if p["review"] != "dismissed" and _public(p["source"])]
        if "articles" in self.due:
            targets.extend(x["url"] for x in self.matches("articles")
                           if _public(x["url"]) and not backlinks._belongs(backlinks._host(x["url"]), self.site))
        targets = list(dict.fromkeys(targets))
        if targets:
            i = (self.now.date().toordinal() * 12) % len(targets)
            targets = (targets[i:] + targets[:i])[:12]
        checked = []
        for page in self.read(targets):
            doc = editorial_pages.parse(page["source"], page["html"])
            if not page["html"] or len(doc["text"]) < 240:
                continue
            found = False
            for url, _ in doc["links"]:
                try:
                    if backlinks._belongs(backlinks._host(url), self.site):
                        found = True
                        break
                except ValueError:
                    continue
            mention = re.search(r"(?<!\w)" + re.escape(self.profile["brand"]) + r"(?!\w)", doc["text"], re.I)
            detail = "Direct link observed" if found else (
                "Brand text found without a direct link. Verify the match." if mention else
                "No brand text or direct link seen in static HTML")
            checked.append((link(page["source"], doc["title"] or page["source"],
                                 detail), found))
        return ledger, targets, checked

    def backlinks(self):
        data, targets, checked = self.publisher_pages
        seen = [l for l, found in checked if found]
        if not self.can_read or not targets:
            detail = "Public checks disabled on this host." if not self.can_read else "No eligible publisher URLs to sample."
            return result(f"{detail} Saved ledger · {data['live']} confirmed and {data['lost']} lost.",
                          "saved" if data["pages"] else "unavailable",
                          action="Save a public publisher URL for verification." if not targets else "",
                          live=data["live"], lost=data["lost"])
        return result(f"{len(checked)} of {len(targets)} sampled pages readable, {len(seen)} with a direct link. "
                      f"Saved ledger has {data['live']} confirmed and {data['lost']} lost links.",
                      "checked" if targets and len(checked) == len(targets) else "partial", seen,
                      "Review unverified pages before recording a missing link." if len(checked) < len(targets) else "",
                      live=data["live"], lost=data["lost"], observed=[l["url"] for l in seen])

    def articles(self):
        _, targets, checked = self.publisher_pages
        packets = editorial.editorial_report(self.site)
        leads = self.matches("articles")
        mentions = [l for l, found in checked if not found and l["detail"].startswith("Brand text")]
        links = [l for l, found in checked if not found]
        known = {l["url"] for l in links}
        links.extend(item for item in leads if item["url"] not in known)
        error = self.web_errors.get("articles", "")
        return result(f"Saved publishers · {packets['publishers']}. Web leads · {len(leads)}. "
                      f"{len(checked)} of {len(targets)} pages inspected. Possible unlinked mentions · {len(mentions)}. " + error,
                      "checked" if checked and len(checked) == len(targets) and not error else "partial",
                      list({item["url"]: item for item in links}.values()),
                      "Verify the unlinked brand mention before proposing a link." if mentions else
                      "Check editorial fit and prepare a private pitch for one comparison." if links else "",
                      publishers=packets["publishers"], stages=packets["stages"])

    @cached_property
    def pages(self):
        urls = ["https://" + self.site + "/"] + [p["url"] for p in self.saved_pages if not p["competitor"]]
        return list(self.read(list(dict.fromkeys(urls))[:8]))

    def content(self):
        pages = [vis.Page(url=p["source"], content=p["html"], format="html") for p in self.pages
                 if 0 < len(p["html"]) <= 1_000_000]
        audits = [vis.inspect(p, self.profile) for p in pages]
        data = vis.answer_visibility_report(self.site, engines=self.config.get("engines"))
        briefs = vis._briefs(self.profile, audits or self.saved_pages, data["recent_answers"])
        links = [link(b["target"] or "", b["topic"], b["question"]) for b in briefs]
        questions = sum(len(p["unanswered_questions"]) for p in audits)
        coverage = (f"{len(audits)} live pages analyzed. {questions} question headings need review."
                    if audits else "Live pages unavailable. Briefs use the saved profile and evidence.")
        return result(f"{coverage} {len(briefs)} content briefs.", "checked" if audits else "saved", links,
                      (briefs[0]["action"].capitalize() + " · " + briefs[0]["question"]) if briefs else "",
                      questions=questions, briefs=len(briefs))

    def website(self):
        pages = self.pages
        issues, snapshots = [], {}
        for page in pages:
            url, body = page["source"], page["html"]
            if not body:
                issues.append(link(url, page["status"]))
                continue
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(body, "html.parser")
            missing = [key for key, value in (("title", soup.title), ("H1", soup.h1),
                       ("description", soup.find("meta", attrs={"name": "description"})),
                       ("canonical", soup.find("link", rel="canonical"))) if not value]
            if missing:
                issues.append(link(url, "Missing in static HTML · " + ", ".join(missing)))
            snapshots[url] = sha256(soup.get_text(" ", strip=True).encode()).hexdigest()
        if not self.can_read:
            return result("Public page checks disabled by this host.", "unavailable")
        return result(f"{len(snapshots)} of {len(pages)} sampled URLs loaded. {len(issues)} need review.",
                      ("checked" if len(snapshots) == len(pages) else "partial") if snapshots else "unavailable",
                      issues or [link(url, url) for url in snapshots],
                      "Inspect the flagged URLs and metadata." if issues else "", snapshots=snapshots)

    def haro(self):
        from . import board_inbox
        with local_research._db() as db:
            mode = db.execute("SELECT haro FROM distribution_sites WHERE site=?", (self.site,)).fetchone()[0]
        if mode != "self_managed" or managed_file():
            return result("Use your own HARO account and connected local feed. No mailbox accessed.", "off")
        counts = board_inbox.feed_counts(self.profile["topics"], self.now)
        if counts is None:
            return result("Connect the feed in the running board or review a digest manually.", "unavailable")
        return result(f"{counts[0]} matching open requests, {counts[1]} due within 24 hours.",
                      action="Review urgent requests and respond yourself." if counts[1] else "",
                      matches=counts[0], urgent=counts[1])

    def advertising(self):
        from . import summary, telos_sign_in
        platforms = self.config["platforms"]
        if platforms and not managed_file() and not telos_sign_in.grant():
            data = summary.ads_summary(days=1, platforms=platforms)
            totals = data["by_currency"]
            amounts = ", ".join(f"{c} {v['spend']}" for c, v in totals.items() if v["spend"] is not None)
            return result(f"Selected accounts · {data['end_date']} · {amounts or 'No spend data available'}. "
                          "Verify conversion tracking separately.", "checked" if amounts and not data["partial"] else "partial",
                          totals=totals, coverage={p: r["status"] for p, r in data["platforms"].items()})
        data = ad_results.compare_ad_results(self.profile["brand"])
        return result(f"{data['ads']} saved ads for this site. Sales status {data['sales_status']}. "
                      "No live account read.", "saved" if data["ads"] else "unavailable",
                      ads=data["ads"], sales=data["sales_status"])

