"""Bounded, evidence-only checks. Never publish, change accounts or edit approved drafts."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from functools import cached_property
from hashlib import sha256
import logging
import os
import re
from urllib.parse import urlsplit

from . import (ad_results, article_analysis, backlinks, boards, collectors, comparison, editorial, editorial_pages,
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
        self.domains = {}
        self.automatic = config.get("automatic", False) and not managed_file()
        self.client = config["source"] if self.automatic and config["source"] in ("codex", "claude") else None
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

    def audit(self, page, owner=None):
        if not self.automatic or not 240 <= len(page["html"]) <= 1_000_000:
            return
        try:
            vis.audit_answer_pages(self.site, [dict(url=page["source"], content=page["html"],
                                                    format="html", competitor=owner)])
        except ValueError:
            logging.getLogger(__name__).warning("Skipping invalid page audit")

    def competitors(self):
        urls = [p["url"] for p in self.saved_pages if p["competitor"]]
        for name in self.profile["competitors"]:
            if "." in name and "/" not in name and " " not in name:
                urls.append("https://" + name)
        fresh = self.matches("competitors")
        owners = {p["url"]: p["competitor"] for p in self.saved_pages if p["competitor"]}
        for name in self.profile["competitors"]:
            if "." in name and "/" not in name and " " not in name:
                owners["https://" + name] = name
        if self.automatic:
            for lead in fresh:
                host = urlsplit(lead["url"]).hostname or ""
                for name in self.profile["competitors"]:
                    if name.lower().replace(" ", "") == host.removeprefix("www.").split(".")[0]:
                        owners[lead["url"]] = name
                        urls.append(lead["url"])
        pages = {}
        evidence = {}
        urls = list(dict.fromkeys(urls))
        for row in self.read(urls[:6]):
            if row["html"]:
                owner = owners.get(row["source"])
                if owner:
                    self.domains[owner] = backlinks._host(row["source"])
                    self.audit(row, owner)
                doc = editorial_pages.parse(row["source"], row["html"])
                pages[row["source"]] = sha256(doc["text"].encode()).hexdigest()
                if owner and doc["text"]:
                    evidence[row["source"]] = dict(owner=owner, text=doc["text"], title=doc["title"],
                                                   digest=pages[row["source"]])
                fresh.append(link(row["source"], doc["title"] or row["source"]))
        if self.automatic:
            from .competitor_intelligence import observe
            observe(self.site, self.profile, self.client, evidence, self.now.isoformat())
        error = self.web_errors.get("competitors")
        return result(f"Competitor pages read · {len(pages)}. Web leads · {len(fresh)-len(pages)}. " +
                      (error or "Review page edits before inferring a pricing change."),
                      "checked" if fresh and not error and len(pages) == len(set(urls[:6])) else "partial",
                      fresh, snapshots=pages)

    def competitor_ads(self):
        gap = ""
        if self.automatic:
            from .automation import competitor_reviews
            try:
                competitor_reviews(self.site, self.profile, self.client, self.domains)
            except Exception as error:
                logging.getLogger(__name__).warning("Competitor assessment unavailable (%s)", type(error).__name__)
                gap = " Ad assessments incomplete."
        rows = [b for b in boards.list_campaigns() if b["competitor_of"].lower() == self.site]
        count = sum(b["items"] for b in rows)
        latest = max((b["latest_signal"] for b in rows), default="")
        return result(f"{count} saved ads across {len(rows)} competitors. " +
                      (f"Latest public signal {latest}." if latest else "No public signals yet.") + gap,
                      "saved" if count else "unavailable",
                      action="" if count else "Add verified competitor ads to start tracking.",
                      ads={b["name"]: b["items"] for b in rows}, latest=latest,
                      signals={b["name"]: b["creative_counts"] for b in rows})

    def visibility(self):
        import asyncio
        if self.client:
            from .automation import score_questions, local_answer
            try:
                score_questions(self.site, self.profile, self.client)
            except (ValueError, RuntimeError, OSError):
                self.web_errors["intent"] = "Buyer scoring unavailable."
            try:
                local_answer(self.site, self.client)
            except (ValueError, RuntimeError, OSError):
                self.web_errors["local"] = "Local trial unavailable."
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
            reason = message or status.get("deferred") or status.get("stopped") or status.get("error")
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
        if "local" in self.web_errors:
            summary += " " + self.web_errors["local"]
        if "intent" in self.web_errors:
            summary += " " + self.web_errors["intent"]
        archived = sum(h["answers"] for h in report["history"] if not h["active"])
        if archived:
            summary += f" {archived} earlier-profile answers retained separately."
        if not runs:
            summary += " Telos AI checks cost up to US$0.02 per cited answer. Connect Wallet, then opt in under Monitoring."
        if self.client:
            local = vis.answer_visibility_report(self.site, origin="local")["current"]["answers"]
            summary += f" Local trials in 30 days: {local}."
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
            action = "Check Wallet and the last receipt before resuming paid checks in AEO/GEO."
        return result(summary, state,
                      [link(s["url"], "Cited source") for s in report["citation_sources"][:4]],
                      action,
                      engines=runs, captured=captured, historical=archived, by_engine=report["by_engine"],
                      neutral=total, mentions=m["mentions"], recommendations=m["recommendation_rate"],
                      gaps={g["competitor"]: g["exclusive_vs_brand"] for g in report["competitor_gaps"]})

    @cached_property
    def publisher_pages(self):
        # Automatic scans share inspected public pages with the editorial and backlink ledgers.
        ledger = backlinks.backlink_report(self.site, limit=100)
        dismissed = {p["source"] for p in ledger["items"] if p["review"] == "dismissed"}
        candidates, previous = [], []
        if "articles" in self.due:
            candidates.extend(x["url"] for x in self.matches("articles"))
            candidates.extend(x["url"] for x in self.comparison_report["citation_sources"][:4])
            previous = comparison.snapshot(self.site).get("targets", [])

        saved = [p["source"] for p in ledger["items"] if p["source"] not in dismissed and _public(p["source"])]
        if saved:
            i = (self.now.date().toordinal() * 12) % len(saved)
            saved = saved[i:] + saved[:i]
        targets = []
        for url in dict.fromkeys(candidates[:8] + saved[:4] + previous + candidates[8:] + saved[4:]):
            if url in dismissed or not _public(url):
                continue
            try:
                if not backlinks._belongs(backlinks._host(url), self.site):
                    targets.append(url)
            except ValueError:
                continue
        targets = targets[:12]
        self.comparison_pages = []
        checked = []
        publish_checks = self.automatic and self.can_read and "articles" in self.due
        reading = editorial_scan.collect(targets, policies=True) if publish_checks else self.read(targets)
        domains = {n: d for n, d in self.domains.items() if n in self.profile["competitors"]}
        for p in self.saved_pages:
            if p["competitor"] in self.profile["competitors"]:
                domains.setdefault(p["competitor"], backlinks._host(p["url"]))
        for page in reading:
            if self.automatic:
                try:
                    if publish_checks:
                        editorial.record_editorial_research(self.site, [page], settings=dict(domains=domains))
                    else:
                        doc = editorial_pages.parse(page["source"], page["html"])
                        target = next((url for url, _ in doc["links"]
                                       if backlinks._belongs(backlinks._host(url), self.site)), None)
                        if target:
                            backlinks.record_backlink_observations(self.site, [dict(source=page["source"],
                                target=target, check="found", channel="mention", evidence="Direct public link.")])
                except ValueError:
                    logging.getLogger(__name__).warning("Skipped unavailable publisher")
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
            if "articles" in self.due:
                gap = comparison.inspect_page(self.profile, self.site, page["source"], doc, found)
                if gap:
                    self.comparison_pages.append(gap)
            mention = re.search(r"(?<!\w)" + re.escape(self.profile["brand"]) + r"(?!\w)", doc["text"], re.I)
            detail = "Direct link observed" if found else (
                "Brand text found without a direct link. Verify the match." if mention else
                "No brand text or direct link seen in static HTML")
            checked.append((link(page["source"], doc["title"] or page["source"],
                                 detail), found))
        if self.automatic and checked:
            ledger = backlinks.backlink_report(self.site, limit=100)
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

    @cached_property
    def comparison_report(self):
        return vis.answer_visibility_report(self.site, engines=self.config.get("engines"))

    def comparison_scan(self):
        _, targets, checked = self.publisher_pages
        scan = dict(checked=self.now.isoformat(), targets=targets, readable=len(checked),
                    pages=self.comparison_pages, error=self.web_errors.get("articles", ""),
                    source=self.config["source"])
        if self.can_read and (checked or not scan["error"]):
            comparison.snapshot(self.site, scan, self.profile)
            article_analysis.resume_reviews(self.site, new_scan=True)
        return scan

    def articles(self):
        _, targets, checked = self.publisher_pages
        scan = self.comparison_scan()
        reviews = article_analysis.saved_reviews(self.site, scan["pages"])
        fit = self.site == "telosplatforms.com" or any("fit_score" in r for r in reviews.values())
        ranked = comparison.rank(self.profile["brand"], self.comparison_report, scan, reviews if fit else None)
        packets = editorial.editorial_report(self.site)
        leads = self.matches("articles")
        mentions = [l for l, found in checked if not found and l["detail"].startswith("Brand text")]
        links = [l for l, found in checked if not found]
        known = {l["url"] for l in links}
        links.extend(item for item in leads if item["url"] not in known)
        error = self.web_errors.get("articles", "")
        return result(f"Saved publishers · {packets['publishers']}. Web leads · {len(leads)}. "
                      f"{len(checked)} of {len(targets)} pages inspected. Possible unlinked mentions · {len(mentions)}. Comparison gaps · {len(ranked)}. " + error,
                      "checked" if checked and len(checked) == len(targets) and not error else "partial",
                      list({item["url"]: item for item in links}.values()),
                      ranked[0]["title"] + " · " + ranked[0]["action"] if ranked else
                      "Verify the unlinked brand mention before proposing a link." if mentions else
                      "Check editorial fit and prepare a private pitch for one comparison." if links else "",
                      publishers=packets["publishers"], stages=packets["stages"], opportunities=ranked[:5])

    @cached_property
    def pages(self):
        urls = ["https://" + self.site + "/"] + [p["url"] for p in self.saved_pages if not p["competitor"]]
        pages = list(self.read(list(dict.fromkeys(urls))[:8]))
        if self.automatic and pages and len(pages) < 8:
            seen = {p["source"].rstrip("/") for p in pages}
            extra = []
            for url, _ in editorial_pages.parse(pages[0]["source"], pages[0]["html"])["links"]:
                if (url.rstrip("/") not in seen and _public(url)
                        and backlinks._belongs(urlsplit(url).hostname, self.site)
                        and re.search(r"/(products?|pricing|docs|features|blog|solutions|compare|guides)(/|$)", url, re.I)):
                    extra.append(url)
                    seen.add(url.rstrip("/"))
            pages.extend(self.read(extra[:8-len(pages)]))
        return pages

    def content(self):
        audits = []
        for page in self.pages:
            if not 0 < len(page["html"]) <= 1_000_000:
                continue
            try:
                item = vis.Page(url=page["source"], content=page["html"], format="html")
                if self.automatic:
                    audits.extend(vis.audit_answer_pages(self.site, [item])["pages"])
                else:
                    audits.append(vis.inspect(item, self.profile))
            except ValueError:
                continue
        data = vis.answer_visibility_report(self.site, engines=self.config.get("engines"))
        briefs = vis._briefs(self.profile, audits or self.saved_pages, data["recent_answers"], data["questions"])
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
        if self.client:
            from .automation import prepare_comments
            try:
                prepare_comments(self.site, self.client)
            except (ValueError, KeyError, RuntimeError, OSError):
                logging.getLogger(__name__).warning("Response suggestions unavailable")
        with local_research._db() as db:
            mode = db.execute("SELECT haro FROM distribution_sites WHERE site=?", (self.site,)).fetchone()[0]
            if mode == "galileo" and managed_file():
                row = db.execute("""SELECT h.status,d.due FROM haro_settings h
                    JOIN distribution_sites d USING(site) WHERE site=?""", (self.site,)).fetchone()
                if not row or row[1] is None:
                    return result("Daily HARO checks are paused.", "off")
                return result(row[0], "checked" if row[0].startswith("Sent ") else "unavailable")
        if mode != "self_managed" or managed_file():
            return result("Use your own HARO account and connected local feed. No mailbox accessed.", "off")
        counts = board_inbox.feed_counts(self.profile["topics"], self.now)
        if counts is None:
            return result("The HARO feed is unavailable.", "unavailable",
                          action="Reconnect the HARO feed in the running board or review a digest manually.")
        return result(f"{counts[0]} matching open requests, {counts[1]} due within 24 hours.",
                      action="Review urgent requests and respond yourself." if counts[1] else "",
                      matches=counts[0], urgent=counts[1])

    def advertising(self):
        from . import provider_ad_reporting, scheduled_reviews as reviews, summary, telos_sign_in
        platforms = self.config["platforms"]
        connected_only = bool(self.config.get("connected_reports") and not platforms)
        actions = {}
        if (platforms or connected_only) and not managed_file():
            import anyio
            from . import connections, distribution
            data = None
            if telos_sign_in.grant() or distribution.setup_approach(self.site) == "telos":
                connector = "telos"
                if connected_only:
                    actions = anyio.run(reviews.telos_actions, None, True)
                    platforms = [p for p in actions if p != "telos"]
                else:
                    actions = anyio.run(reviews.telos_actions, platforms)
                readable = [p for p in platforms if actions.get(p) in ("continue", "renew")
                            and p in summary.REPORTING_PLATFORMS]
                if readable:
                    data = anyio.run(reviews.telos_summary, readable)
                    if data is None:
                        for platform in readable:
                            if actions[platform] == "continue":
                                actions[platform] = "retry"
            else:
                connector = "open_source"
                local_platforms = [p for p in platforms if p in connections.ADS]
                saved = connections.ad_connections(None if connected_only else local_platforms)["connections"]
                if connected_only:
                    saved = [c for c in saved if c["status"] in ("connected", "expiring")]
                    platforms = [c["platform"] for c in saved]
                readable = [p for p in platforms if p in summary.REPORTING_PLATFORMS]
                if readable:
                    data = summary.ads_summary(days=1, platforms=readable)
                    if any(reviews.recovery(issue["status"]) == "retry"
                           for report in data["platforms"].values() for issue in report.get("issues", [])):
                        data = summary.ads_summary(days=1, platforms=readable)
                for row in saved:
                    platform = row["platform"]
                    report = data["platforms"].get(platform, {}) if data else {}
                    issues = report.get("issues", [])
                    action = reviews.recovery(row["status"])
                    if issues:
                        states = {reviews.recovery(issue["status"]) for issue in issues}
                        if "reconnect" in states:
                            action = "reconnect"
                        elif action == "continue":
                            action = "retry" if states == {"retry"} else "check_access"
                    elif report and action != "renew":
                        action = "continue"
                    actions[platform] = action
            day = data["end_date"] if data else str(date.today() - timedelta(days=1))
            extra = {}
            for platform in platforms:
                if platform in provider_ad_reporting.PLATFORMS and actions.get(platform) in ("continue", "renew"):
                    extra[platform] = anyio.run(reviews.provider_summary, platform, connector, day)
                elif platform not in (*summary.REPORTING_PLATFORMS, *provider_ad_reporting.PLATFORMS):
                    extra[platform] = {"status": "reporting_not_available"}
            if extra:
                data = provider_ad_reporting.merge(data or dict(
                    start_date=day, end_date=day, partial=False, platforms={}), extra)
            if data is not None:
                totals = data["by_currency"]
                amounts = ", ".join(f"{c} {v['spend']}" for c, v in totals.items() if v["spend"] is not None)
                coverage = {p: data["platforms"].get(p, {}).get("status", "unavailable") for p in platforms}
                partial = data["partial"] or any(coverage.get(p) != "ok" for p in platforms)
                gaps = [p for p in platforms if coverage[p] != "ok"]
                label = "Connected accounts" if connected_only else "Selected accounts"
                return result(f"{label} · {data['end_date']} · {amounts or 'No spend data available'}. "
                              + ("Incomplete coverage: " + ", ".join(gaps) + ". " if gaps else "") +
                              "Verify conversion tracking separately.", "checked" if amounts and not partial else "partial",
                              action=reviews.access_message(actions), connector=connector, urgent="reconnect" in actions.values(),
                              totals=totals, coverage=coverage, start_date=data.get("start_date"), end_date=data["end_date"])
        data = ad_results.compare_ad_results(self.profile["brand"])
        return result(f"{data['ads']} saved ads for this site. Sales status {data['sales_status']}. "
                      "No live account read.", "saved" if data["ads"] else "unavailable",
                      action=reviews.access_message(actions) if actions else "",
                      connector="telos" if actions else None, urgent="reconnect" in actions.values(),
                      ads=data["ads"], sales=data["sales_status"])

