"""Local, read-only adapter for a separately approved Reddit Data API app."""

import re
import time
from datetime import UTC, datetime
from threading import Lock

import httpx

from . import community as c
from . import connector_store
from .drafts import DraftError
from .reddit_discovery import inspect, names, sub

_gate = Lock()
_next = 0.0


def _rows(listing):
    if not isinstance(listing, dict):
        raise DraftError("Unexpected Reddit listing.")
    return [
        n["data"]
        for n in listing.get("data", {}).get("children", [])
        if isinstance(n, dict) and n.get("kind") in {"t1", "t3", "t5"} and isinstance(n.get("data"), dict)
    ]


def _date(item):
    try:
        # All date-only cutoffs in Community Answers use the worker's local calendar.
        return datetime.fromtimestamp(float(item["created_utc"]), UTC).astimezone().date().isoformat()
    except (TypeError, KeyError, ValueError, OverflowError, OSError):
        return ""


def _removed(item):
    return bool(
        item.get("removed_by_category")
        or item.get("over_18")
        or item.get("body", item.get("selftext")) in ("[removed]", "[deleted]")
    )


def _comments(listing, limit=80):
    stack = _rows(listing)[::-1]
    found = {}
    while stack and len(found) < limit:
        item = stack.pop()
        if isinstance(item.get("replies"), dict):
            stack.extend(reversed(_rows(item["replies"])))
        if _removed(item) or not item.get("id"):
            continue
        found[item["id"]] = {
            "posted": _date(item),
            "op": bool(item.get("is_submitter")),
            "body": str(item.get("body", ""))[:600],
            "url": "https://www.reddit.com" + str(item.get("permalink", "")),
            "locked": bool(item.get("locked") or item.get("archived")),
        }
    return found


class RedditAPI:
    def __init__(self, change):
        self.change = change
        try:
            config = connector_store.bundle("reddit_data")
        except connector_store.Unavailable as exc:
            raise DraftError(str(exc)) from None
        if not all(config.get(k, "").strip() for k in connector_store.FIELDS["reddit_data"]):
            raise DraftError(
                "Reddit Data API requires separate written approval, a read token and a registered user agent. Check Connectors."
            )
        self.headers = {
            "Authorization": "Bearer " + config["REDDIT_DATA_TOKEN"],
            "User-Agent": config["REDDIT_DATA_USER_AGENT"],
        }
        self.rules = {}
        self.forums = []
        self.stopped = False

    def get(self, path, **params):
        global _next
        if self.stopped:
            raise DraftError("Reddit data collection stopped. Check access and quota.")
        with _gate:
            if _next - time.monotonic() > 5:
                raise DraftError("Reddit rate limit reached. Retry after the reset.")
            time.sleep(max(0, _next - time.monotonic()))
            _next = time.monotonic() + 1
            try:
                response = httpx.get(
                    "https://oauth.reddit.com" + path,
                    headers=self.headers,
                    params={"raw_json": 1, **params},
                    timeout=15,
                    follow_redirects=False,
                )
                if (
                    float(response.headers.get("x-ratelimit-remaining", 100)) <= 1
                    or response.status_code == 429
                ):
                    _next = time.monotonic() + max(1, float(response.headers.get("x-ratelimit-reset", 60)))
                    self.stopped = True
                if response.status_code in (401, 403, 429):
                    self.stopped = True
                response.raise_for_status()
                return response.json()
            except httpx.HTTPStatusError as exc:
                raise DraftError(f"Reddit Data API returned HTTP {exc.response.status_code}.") from None
            except (httpx.HTTPError, ValueError, UnicodeError):
                raise DraftError("Could not read the Reddit Data API response.") from None

    def find(self, batch, report, seen):
        config = self.change.discovery
        filters = self.change.filters
        cutoff = datetime.now(UTC).timestamp() - filters.max_age_days * 86400
        t = (
            "day"
            if filters.max_age_days == 1
            else "week"
            if filters.max_age_days <= 7
            else "month"
            if filters.max_age_days <= 30
            else "year"
        )
        forum_names = names(batch.communities)
        if config.auto_discover_subreddits and batch.queries:
            discovered = self.get("/subreddits/search", q=batch.queries[0], limit=15)
            forum_names = names(
                [str(i.get("display_name", "")) for i in _rows(discovered) if not i.get("over18")]
                + forum_names
            )
        for n in forum_names:
            if len(self.forums) >= config.max_subreddits:
                break
            if n not in self.forums and n not in report["avoid"]:
                self.forums.append(n)
        active = [n for n in self.forums if n not in report["avoid"]]
        active.sort(key=lambda n: n not in forum_names)
        if not active:
            return [], [], "No eligible subreddits."
        # Bound the path length. Additional batches rotate to newly discovered forums.
        path = "/r/" + "+".join(active[:30])
        requests = [
            ("/search", {"restrict_sr": "true", "q": q, "sort": "new", "t": t, "type": "link"})
            for q in batch.queries[:6]
        ]
        requests.append(("/new", {}))
        words = set(re.findall(r"\w{3,}", " ".join(batch.queries).casefold()))
        hits = {}
        for endpoint, params in requests:
            for _ in range(2):
                listing = self.get(path + endpoint, limit=100, **params)
                for item in _rows(listing):
                    if _removed(item) or item.get("locked") or item.get("archived") or not _date(item):
                        continue
                    if float(item["created_utc"]) < cutoff and not config.analyze_comments:
                        continue
                    count = item.get("num_comments")
                    if filters.max_comments is not None and (
                        not isinstance(count, int) or count > filters.max_comments
                    ):
                        continue
                    link = c.source("https://www.reddit.com" + str(item.get("permalink", "")))
                    if not link or link[1] in seen or sub(link[2]) not in active or not item.get("title"):
                        continue
                    content = (item["title"] + " " + str(item.get("selftext", ""))).casefold()
                    overlap = len(words.intersection(re.findall(r"\w+", content)))
                    if (
                        endpoint == "/new"
                        and not overlap
                        and not (config.analyze_comments and item.get("stickied"))
                    ):
                        continue
                    hits[link[1]] = {
                        "question": item["title"],
                        "url": link[2],
                        "overlap": overlap,
                        "timestamp": float(item["created_utc"]),
                    }
                after = listing["data"].get("after")
                if not after or len(hits) >= 80:
                    break
                params["after"] = after
        ordered = sorted(hits.values(), key=lambda x: (-x["overlap"], -x["timestamp"], x["url"]))
        return (
            ordered[:100],
            batch.queries[:6],
            f"Scoped search and new posts in {len(active[:30])} subreddits. Up to two pages per query.",
        )

    def inspect(self, group):
        items = []
        for hit in group:
            forum = sub(hit["url"])
            if forum not in self.rules:
                body = self.get(f"/r/{forum}/about/rules")
                self.rules[forum] = [
                    str(v.get("short_name", "")) + " " + str(v.get("description", ""))[:600]
                    for v in body.get("rules", [])[:20]
                ]
            cid = hit["key"].split("/")[1]
            include = self.change.discovery.analyze_comments
            listing = self.get(f"/comments/{cid}", sort="new", limit=80 if include else 0, depth=6)
            if not isinstance(listing, list) or len(listing) < 2:
                continue
            posts = _rows(listing[0])
            if not posts or posts[0].get("id") != cid or _removed(posts[0]):
                continue
            post = posts[0]
            if post.get("locked") or post.get("archived") or not _date(post):
                continue
            comments = _comments(listing[1]) if include else {}
            hit["metadata"] = {
                "comments": comments,
                "posted": _date(post),
                "archived": False,
                "locked": False,
                "count": post.get("num_comments"),
            }
            items.append(
                {
                    "url": hit["url"],
                    "question": hit["question"],
                    "body": str(post.get("selftext", ""))[:3000],
                    "rules": self.rules[forum],
                    **hit["metadata"],
                }
            )
        return inspect(self.change, items, web=False) if items else None
