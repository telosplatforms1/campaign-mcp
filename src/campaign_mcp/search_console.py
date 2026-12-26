"""Google Search Console for local Distribution Factory profiles."""
import json
import re
from datetime import date, datetime, timedelta
from functools import wraps
from urllib.parse import quote, urlencode, urlsplit
from zoneinfo import ZoneInfo

import httpx

from . import connector_store, credential_context, oauth, storage

PROVIDER = "search_console"
WRITE = "https://www.googleapis.com/auth/webmasters"
READ = WRITE + ".readonly"
TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/webmasters/v3/sites"
INSPECT = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
PACIFIC = ZoneInfo("America/Los_Angeles")


class Problem(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def endpoint(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            if storage.managed_file() is not None or credential_context.uses_reporting_grants():
                raise Problem("unavailable", "Use the local Search Console connector.")
            return fn(*args, **kwargs)
        except Problem as error:
            return {"status": error.status, "message": str(error)}
        except connector_store.Unavailable:
            return {"status": "locked", "message": "Unlock the device credential store."}
        except (httpx.HTTPError, oauth.TemporarySignInError, OSError):
            return {"status": "unavailable", "message": "Check connectivity and the local profile."}
        except oauth.SignInError:
            return {"status": "reconnect", "message": "Complete Google Search Console consent again."}
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            return {"status": "invalid_data", "message": "Check the supplied values or Google response."}
    return call


def _site(site):
    if site.startswith("sc-domain:"):
        host = site.removeprefix("sc-domain:")
        if re.fullmatch(r"[a-z0-9][a-z0-9.-]*[a-z0-9]", host) and "." in host:
            return host
    elif site.startswith("https://") and site.endswith("/"):
        parts = urlsplit(site)
        if parts.hostname == parts.netloc and parts.hostname and not parts.query and not parts.fragment:
            return parts.hostname
    raise Problem("invalid_property", "Use a verified sc-domain:example.com or HTTPS URL-prefix property.")


def _url(site, url):
    host = _site(site)
    p = urlsplit(url)
    domain = site.startswith("sc-domain:")
    if (p.scheme != "https" or not p.hostname or p.netloc != p.hostname or p.fragment
            or (domain and p.hostname != host and not p.hostname.endswith("." + host))
            or (not domain and not url.startswith(site)) or "\\" in url
            or re.search(r"(?i)%2e|%2f|%5c|/\.\.?(/|$)|\s", url)):
        raise Problem("invalid_url", "Use a canonical HTTPS URL inside the selected property.")
    return url


def _request(token, method, url, **kwargs):
    response = httpx.request(method, url, headers={"Authorization": "Bearer " + token},
                             timeout=20, follow_redirects=False, **kwargs)
    if response.status_code == 401:
        raise Problem("reconnect", "Reconnect Search Console.")
    if response.status_code == 403:
        if "SERVICE_DISABLED" in response.text or "accessNotConfigured" in response.text:
            raise Problem("api_disabled", "Enable the Google Search Console API for the OAuth project.")
        if "LimitExceeded" in response.text or "quotaExceeded" in response.text:
            raise Problem("rate_limited", "Google quota reached. Defer until later.")
        raise Problem("access_denied", "Check property permissions and Search Console scope.")
    if response.status_code == 429:
        raise Problem("rate_limited", "Google quota reached. Defer until later.")
    if not response.is_success:
        raise Problem("unavailable" if response.status_code >= 500 else "api_error",
                      f"Search Console returned HTTP {response.status_code}.")
    if method == "PUT":
        return {}
    result = response.json()
    if not isinstance(result, dict) or "error" in result:
        raise ValueError
    return result


def _client():
    # Accept a downloaded Desktop app definition or the existing profile's
    # desktop client identity. Never use the Google Ads access or refresh token.
    path = oauth.credential_path("search-console-client")
    if not path.exists():
        path = oauth.credential_path("google-ads-adc")
    if not path.exists():
        raise Problem("setup_required", "See connector_setup_guide for search_console.")
    config = json.loads(path.read_text())
    app = config.get("installed", config if config.get("type") == "authorized_user" else {})
    if not app.get("client_id", "").endswith(".apps.googleusercontent.com") or not app.get("client_secret"):
        raise Problem("setup_required", "Provide Google Desktop OAuth client configuration.")
    return {k: app[k] for k in ("client_id", "client_secret")}


def _token(site=None, write=False):
    record = connector_store.read(PROVIDER)
    if not record:
        raise Problem("not_connected", "Run search_console_connect with authorize=true interactively.")
    if site and site != record["site"]:
        raise Problem("wrong_property", "Reconnect for the selected Search Console property.")
    if write and record["scope"] != WRITE:
        raise Problem("read_only", "Sitemap submission requires separate webmasters consent.")
    fields = {k: record[k] for k in ("client_id", "client_secret", "refresh_token")}
    grant = oauth.exchange_code(TOKEN, dict(fields, grant_type="refresh_token"),
                                platform="Search Console", requested_scopes=(record["scope"],))
    if not {READ, WRITE}.intersection(grant.scopes) or (write and WRITE not in grant.scopes):
        raise Problem("reconnect", "Required Search Console scope missing.")
    return grant.access_token, record


@endpoint
def search_console_connect(site: str = "", authorize: bool = False, allow_sitemaps: bool = False) -> dict:
    """Check local access or start interactive Google consent. Choose a property to pin it.
    Omit site on first consent to list verified properties, then select one on a subsequent call.
    Request allow_sitemaps only for explicit sitemap management. Never pass secrets."""
    if site:
        _site(site)
    if authorize:
        app = _client()
        scope = WRITE if allow_sitemaps else READ
        verifier, challenge = oauth.pkce_pair()
        code, redirect = oauth.await_authorization("https://accounts.google.com/o/oauth2/v2/auth", {
            "client_id": app["client_id"], "scope": scope, "access_type": "offline", "prompt": "consent",
            "code_challenge": challenge, "code_challenge_method": "S256",
        }, require_browser=True)
        grant = oauth.exchange_code(TOKEN, dict(app, grant_type="authorization_code", code=code,
                                    redirect_uri=redirect, code_verifier=verifier),
                                    platform="Search Console", requested_scopes=(scope,))
        if scope not in grant.scopes or not grant.refresh_token:
            raise oauth.SignInError("Consent incomplete.")
        token = grant.access_token
        record = dict(app, scope=scope, refresh_token=grant.refresh_token, site=site)
    else:
        token, record = _token()
        if record["site"] and site and site != record["site"]:
            raise Problem("wrong_property", "Reconnect to change the pinned property.")
    properties = {row["siteUrl"]: row["permissionLevel"] for row in _request(token, "GET", API).get("siteEntry", [])
                  if row["permissionLevel"] in {"siteOwner", "siteFullUser", "siteRestrictedUser"}}
    selected = site or record["site"]
    if selected and selected not in properties:
        raise Problem("access_denied", "The connected account lacks access to this property.")
    if authorize or (site and not record["site"]):
        connector_store.save(PROVIDER, dict(record, site=selected))
    return {"status": "connected" if selected else "select_property", "site": selected,
            "properties": properties, "sitemap_scope": record["scope"] == WRITE}


def _base(site):
    _site(site)
    return API + "/" + quote(site, safe="")


def _inspect(token, site, url):
    payload = _request(token, "POST", INSPECT, json={"siteUrl": site, "inspectionUrl": _url(site, url),
                                                     "languageCode": "en-US"})
    index = payload["inspectionResult"]["indexStatusResult"]
    verdict = index.get("verdict")
    canonical = index.get("googleCanonical")
    indexed = True if verdict == "PASS" else False if verdict in ("FAIL", "NEUTRAL") else None
    if canonical and canonical != url and indexed:
        indexed = None
    return dict(status="ok", url=url, indexed=indexed, **{k: index.get(k) for k in (
        "verdict", "coverageState", "lastCrawlTime", "googleCanonical", "userCanonical",
        "pageFetchState", "robotsTxtState", "indexingState")})


@endpoint
def search_console_inspect_url(site: str, url: str) -> dict:
    """Read Google's stored index verdict, canonical and crawl status. Does not request indexing."""
    return _inspect(_token(site)[0], site, url)


@endpoint
def search_console_submit_sitemap(site: str, sitemap: str, confirm: bool = False) -> dict:
    """Submit an approved sitemap.xml once per changed batch. Do not retry uncertain writes."""
    if not confirm:
        raise Problem("confirmation_required", "Confirm sitemap submission.")
    target = _url(site, sitemap)
    if urlsplit(target).query or not target.endswith(".xml"):
        raise Problem("invalid_url", "Expected an XML sitemap URL.")
    token, _ = _token(site, write=True)
    try:
        _request(token, "PUT", _base(site) + "/sitemaps/" + quote(target, safe=""))
    except (httpx.HTTPError, Problem) as error:
        if isinstance(error, Problem) and error.status != "unavailable":
            raise
        raise Problem("uncertain", "Check sitemap history before another submission.") from None
    return {"status": "submitted", "sitemap": target}


def _query(token, site, start, end, prefix=None, dimension=None, limit=100):
    body = {"startDate": start.isoformat(), "endDate": end.isoformat(), "type": "web",
            "dataState": "final", "aggregationType": "byPage" if prefix else "auto", "rowLimit": limit}
    if dimension:
        body["dimensions"] = [dimension]
    if prefix:
        body["dimensionFilterGroups"] = [{"filters": [{"dimension": "page", "operator": "includingRegex",
                                                       "expression": "^" + re.escape(_url(site, prefix))}]}]
    rows = _request(token, "POST", _base(site) + "/searchAnalytics/query", json=body).get("rows", [])
    if not isinstance(rows, list):
        raise ValueError
    return rows


def _metrics(row):
    if not row:
        return dict(clicks=None, impressions=None, ctr_pct=None, position=None)
    return dict(clicks=int(row["clicks"]), impressions=int(row["impressions"]),
                ctr_pct=round(row["ctr"] * 100, 3) if row["impressions"] else None,
                position=round(row["position"], 2) if row["impressions"] else None)


def _change(current, prior):
    return {k: round(v - prior[k], 3) if v is not None and prior[k] is not None else None
            for k, v in current.items()}


def _weeks(token, site, end_date):
    today = datetime.now(PACIFIC).date()
    dates = _query(token, site, today - timedelta(days=28), today, dimension="date")
    if not dates:
        raise Problem("no_data", "No finalized site data in the last 28 days.")
    latest = max(date.fromisoformat(row["keys"][0]) for row in dates)
    end = date.fromisoformat(end_date) if end_date else latest
    if end > latest or end >= today:
        raise Problem("not_final", "Choose a completed, finalized reporting day.")
    return [(end - timedelta(days=i+6), end - timedelta(days=i)) for i in (0, 7)]


def _breakdown(token, site, prefix, weeks, dimension, limit):
    periods = []
    for start, end in weeks:
        rows = _query(token, site, start, end, prefix, dimension, 25000)
        periods.append({r["keys"][0]: _metrics(r) for r in rows})
    now, old = periods
    values = []
    for key in now.keys() | old.keys():
        current, prior = now.get(key, _metrics(None)), old.get(key, _metrics(None))
        values.append({dimension: key, "current": current, "prior": prior, "change": _change(current, prior)})
    by_volume = lambda row: max(row[p]["impressions"] or 0 for p in ("current", "prior"))
    return sorted(values, key=lambda row: (-by_volume(row), row[dimension]))[:limit]


def _ranges(weeks):
    return [{"start": start.isoformat(), "end": end.isoformat()} for start, end in weeks]


@endpoint
def search_console_performance(site: str, prefix: str, end_date: str = "", limit: int = 25) -> dict:
    """Compare two finalized Web Search weeks for an HTTPS page prefix. CTR deltas are percentage
    points. Negative position changes are improvements. Missing data stays null. Dates use Pacific time."""
    if not 1 <= limit <= 500:
        raise ValueError
    _url(site, prefix)
    token, _ = _token(site)
    weeks = _weeks(token, site, end_date)
    totals = []
    for start, end in weeks:
        rows = _query(token, site, start, end, prefix)
        totals.append(_metrics(rows[0] if rows else None))
    params = {"resource_id": site, "page": "*" + prefix, "breakdown": "page"}
    for (start, end), label in zip(weeks, ("", "compare_")):
        params[label+"start_date"] = start.strftime("%Y%m%d")
        params[label+"end_date"] = end.strftime("%Y%m%d")
    return {"status": "ok", "site": site, "prefix": prefix, "weeks": _ranges(weeks),
            "current": totals[0], "prior": totals[1], "change": _change(*totals),
            "pages": _breakdown(token, site, prefix, weeks, "page", limit),
            "queries": _breakdown(token, site, prefix, weeks, "query", limit),
            "report": "https://search.google.com/search-console/performance/search-analytics?" + urlencode(params)}


@endpoint
def search_console_keywords(site: str, prefix: str, end_date: str = "", limit: int = 50) -> dict:
    """Compare top queries by impressions. Google can withhold low-volume queries."""
    if not 1 <= limit <= 500:
        raise ValueError
    _url(site, prefix)
    token, _ = _token(site)
    weeks = _weeks(token, site, end_date)
    return {"status": "ok", "weeks": _ranges(weeks),
            "queries": _breakdown(token, site, prefix, weeks, "query", limit)}


@endpoint
def search_console_opportunities(site: str, prefix: str, end_date: str = "", min_impressions: int = 20) -> dict:
    """Surface near-first-page rankings, low CTR and falling clicks. Heuristics only."""
    result = search_console_performance(site, prefix, end_date, 500)
    if result["status"] != "ok":
        return result
    ideas = []
    for group in ("pages", "queries"):
        for item in result[group]:
            current = item["current"]
            if (current["impressions"] or 0) < max(1, min_impressions):
                continue
            reasons = []
            if 8 <= current["position"] <= 20:
                reasons.append("position_8_to_20")
            if current["ctr_pct"] < 1:
                reasons.append("ctr_below_1_pct")
            if (item["change"]["clicks"] or 0) < 0:
                reasons.append("clicks_down")
            if reasons:
                ideas.append(dict(item, reasons=reasons))
    return {"status": "ok", "weeks": result["weeks"], "opportunities": ideas[:50]}


@endpoint
def search_console_sitemap_status(site: str, sitemap: str) -> dict:
    """Read sitemap submission, processing, warnings and errors independently of URL indexing."""
    _url(site, sitemap)
    data = _request(_token(site)[0], "GET", _base(site) + "/sitemaps/" + quote(sitemap, safe=""))
    return {"status": "ok", **{k: data.get(k) for k in (
        "path", "lastSubmitted", "lastDownloaded", "isPending", "errors", "warnings", "contents")}}
