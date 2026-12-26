"""One bounded X Ads Repository sample for a confirmed competitor."""
import csv
import logging
import re

import httpx

from . import boards, connector_store, signal_sources as sources
from .competitor_sampling import MAX_NEW

MARKETS = ("DE", "FR", "IE")
POST_IDS = ("postid", "tweetid", "promotedtweetid", "promotedpostid", "linkedpostid")
LOG = logging.getLogger(__name__)


def handle(page, org):
    """Only accept an account published by the company, never a guessed brand handle."""
    same = org.get("sameAs", [])
    meta = page.select_one('meta[name="twitter:site" i], meta[property="twitter:site" i]')
    handles = set()
    if meta:
        handles.add(meta.get("content", "").strip().lstrip("@").lower())
    links = [node["href"] for node in page.select('footer a[href], header a[href], a[rel~="me"]')]
    if not links and not same and not handles:
        links = [node["href"] for node in page.select('a[href]')]
    for value in (same if isinstance(same, list) else [same]) + links:
        if isinstance(value, str):
            found = re.fullmatch(r"https?://(?:www\.)?(?:twitter|x)\.com/([a-z0-9_]{1,15})/?(?:[?#].*)?",
                                 value.strip(), re.I)
            if found:
                handles.add(found[1].lower())
    handles -= {"intent", "home", "search", "share", "i", "login", "explore", "hashtag", "settings"}
    valid = [h for h in handles if re.fullmatch("[a-z0-9_]{1,15}", h)]
    return valid[0] if len(valid) == 1 else ""


def configured():
    try:
        config = connector_store.describe("x_library")
        return bool(config["saved"] or config["environment"])
    except connector_store.Unavailable:
        return False


def _rows(contents, user_id, handle):
    seen = {}
    for row in sources.x_rows(contents):
        ids = {row[k] for k in POST_IDS if row.get(k)}
        # An ad ID alone needs an exact post and author match from X.
        if not ids and row.get("adid"):
            ids.add(row["adid"])
        if len(ids) != 1:
            continue
        key = ids.pop()
        if not re.fullmatch("[1-9][0-9]{0,23}", key):
            continue
        if row.get("userid", user_id) != user_id or row.get("username", handle).lstrip("@").lower() != handle:
            continue
        # Multiple targeting rows do not represent independent totals.
        seen[key] = None if key in seen else row
    return {k: v for k, v in seen.items() if v}


def _search(client, handle, token):
    headers = {"Authorization": "Bearer " + token}
    account = client.get("https://api.x.com/2/users/by/username/" + handle,
                         headers=headers).raise_for_status().json()["data"]
    uid = account["id"]
    if account["username"].lower() != handle or not re.fullmatch("[1-9][0-9]{0,23}", uid):
        raise ValueError("X account mismatch")
    posts = {}
    incomplete = False
    for country in MARKETS:
        try:
            contents, scope = sources.x_export(client, uid, country)
            rows = _rows(contents, uid, handle)
            if not rows and len(contents.strip().splitlines()) > 1:
                incomplete = True
            for key, row in rows.items():
                if key in posts:
                    continue
                text = next((row[k] for k in ("posttext", "tweettext", "promotedtweettext", "adtext") if row.get(k)), "")
                try:
                    signals = sources.x_evidence(row, scope)
                    if not any(row.get(k) for k in POST_IDS):
                        text = ""
                except ValueError:
                    incomplete = True
                    continue
                posts[key] = dict(market=country, signals=signals, result="X Ads Repository · " + scope, copy=text)
                if len(posts) == MAX_NEW:
                    break
        except httpx.HTTPStatusError as error:
            incomplete = True
            if error.response.status_code in (401, 402, 403, 429):
                break
        except (httpx.HTTPError, KeyError, ValueError, csv.Error):
            incomplete = True
        if len(posts) == MAX_NEW:
            break

    missing = [key for key, post in posts.items() if not post["copy"]]
    if missing:
        try:
            response = client.get("https://api.x.com/2/tweets", headers=headers,
                                  params={"ids": ",".join(missing), "tweet.fields": "author_id"}).raise_for_status()
            for item in response.json().get("data", []):
                if item.get("id") in missing and item.get("author_id") == uid:
                    posts[item["id"]]["copy"] = item.get("text", "")
        except (httpx.HTTPError, ValueError):
            incomplete = True
    candidates = []
    for key, post in posts.items():
        text = post.pop("copy").strip()
        if not text:
            incomplete = True
            continue
        candidates.append(boards.BoardItem(
            placement="x_post", library_id=key, x_user_id=uid, hook=text.splitlines()[0][:150],
            text={"primary_text": text}, source_url=f"https://x.com/{handle}/status/{key}", **post))
    return candidates, incomplete


def discover(board_id, handle):
    from .automation import _save_sample
    if not handle:
        return "X skipped. No unique account was linked on the website."
    try:
        token = sources.x_token()
        if not token:
            return "X skipped. Set up X Ads Repository in Connectors."
        with httpx.Client(timeout=6, follow_redirects=False) as client:
            candidates, incomplete = _search(client, handle, token)
        if candidates:
            current = boards.get_creative_board(board_id)
            board = current["board"]
            _save_sample(board["competitor_of"], board["brand"], board["competitor_domain"], current, "x", candidates)
        if incomplete:
            return "X coverage was incomplete. Check repository access and available post data."
        if candidates:
            return "X sample checked for Germany, France and Ireland over the last 7 complete days."
        return "No X ads found in Germany, France or Ireland in the last 7 complete days."
    except Exception as exc:
        LOG.warning("X repository unavailable (%s)", type(exc).__name__)
        return "X search unavailable. Check the account, developer token and API access."
