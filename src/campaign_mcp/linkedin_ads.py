"""Read LinkedIn Ads and create an approved direct-sponsored image ad."""

from decimal import Decimal, InvalidOperation
from http.client import HTTPException, HTTPSConnection
from time import sleep, time
from typing import Any, Literal
from urllib.parse import quote, urlsplit

import httpx

from . import credential_context, drafts, linkedin, oauth, reporting, shared_auth

LOCATIONS = "urn:li:adTargetingFacet:locations"
LOCALES = "urn:li:adTargetingFacet:interfaceLocales"
GEO = {"CA": "urn:li:geo:101174742", "US": "urn:li:geo:103644278"}
STAFF_RANGES = (("1","1"), ("2","10"), ("11","50"), ("51","200"), ("201","500"),
                                ("501","1000"), ("1001","5000"), ("5001","10000"), ("10001","2147483647"))
FORMAT = "Single Image Ad"
AUDIENCE = {"locale": "en_US", "audience_expansion": False, "offsite_delivery": False}


class LinkedInAdsError(ValueError):
    """A LinkedIn Ads error safe to report to the MCP client."""


def _headers(grant):
    return {
        "Authorization": f"Bearer {grant.access_token}",
        "LinkedIn-Version": linkedin.API_VERSION,
        "X-Restli-Protocol-Version": "2.0.0",
    }


def _request(client, method, path, **kwargs):
    try:
        response = client.request(method, f"{linkedin.API}/{path}", **kwargs)
    except httpx.RequestError:
        if method == "GET":
            raise LinkedInAdsError("LinkedIn did not respond to the read request.") from None
        raise LinkedInAdsError("LinkedIn did not respond. Check the existing campaign before retrying.") from None
    credential_context.check_provider_access(response)
    if not response.is_success:
        try:
            problem = response.json()
            detail = problem.get("message", "")
            code = problem.get("code", "")
        except (ValueError, AttributeError):
            detail, code = "", ""
        raise LinkedInAdsError(f"LinkedIn {path} returned HTTP {response.status_code} {code}. {detail}")
    return response


def _find(client, path, query):
    headers = {"X-Restli-Method": "FINDER"}
    page_query = query
    while True:
        page = _request(client, "GET", f"{path}?{page_query}", headers=headers).json()
        yield from page["elements"]
        token = page.get("metadata", {}).get("nextPageToken")
        if not token:
            return
        page_query = f"{query}&pageToken={quote(token, safe='')}"


def _numeric_id(value: str) -> str:
    if not value.isascii() or not value.isdecimal():
        raise LinkedInAdsError("Use the numeric LinkedIn Ads account or campaign ID.")
    return value


def list_inventory(
    account_id: str | None = None,
    level: Literal["account", "campaign_group", "campaign", "ad"] = "account",
    campaign_id: str | None = None,
) -> dict[str, Any]:
    """List LinkedIn ad accounts, campaign groups, campaigns, or ads.

    Provide account_id for levels other than account. For ads, optionally
    filter by campaign_id. Inspect isServing, review and servingHoldReasons
    for ads and servingStatuses for campaigns. Inventory includes objects
    with no recent impressions.
    """
    grant = oauth.load_grant("linkedin", "connect_ad_accounts")
    with httpx.Client(headers=_headers(grant), timeout=30) as client:
        if level == "account":
            rows = list(_find(client, "adAccounts", "q=search"))
        else:
            root = f"adAccounts/{_numeric_id(account_id or '')}"
            if level == "ad":
                query = "q=criteria&fields=id,name,campaign,intendedStatus,isServing,review,servingHoldReasons,metadata"
                if campaign_id is not None:
                    urn = f"urn:li:sponsoredCampaign:{_numeric_id(campaign_id)}"
                    query += f"&campaigns=List({quote(urn, safe='')})"
                rows = list(_find(client, f"{root}/creatives", query))
            else:
                path = "adCampaignGroups" if level == "campaign_group" else "adCampaigns"
                rows = list(_find(client, f"{root}/{path}", "q=search"))
    return {"data": rows, "count": len(rows), "level": level, "account_id": account_id}


def conversion_setup(account_id: str) -> dict[str, list[dict]]:
    """Read an account's conversion rules and the domains where its Insight Tag loads."""
    account = quote(f"urn:li:sponsoredAccount:{_numeric_id(account_id)}", safe="")
    headers = {"X-Restli-Method": "FINDER"}
    grant = oauth.load_grant("linkedin", "connect_ad_accounts")
    with httpx.Client(headers=_headers(grant), timeout=30) as client:
        def find(path, extra=""):
            # These finders page by offset, unlike the cursor finders _find reads.
            rows = []
            while True:
                query = f"q=account&account={account}&start={len(rows)}&count=100{extra}"
                page = _request(client, "GET", f"{path}?{query}", headers=headers).json()["elements"]
                rows.extend(page)
                if len(page) < 100:
                    return rows

        return {"conversions": find("conversions", "&conversionOwnershipTypes=List(OWNED,SHARED)"),
                "domains": find("insightTagDomains")}


def get_performance(
    account_id: str, start_date: str, end_date: str, pivot: str = "CAMPAIGN",
    daily: bool = False, campaign_id: str | None = None, fields: list[str] | None = None,
) -> dict[str, Any]:
    """Report LinkedIn spend, impressions, clicks, CTR (%), eCPM, CPC and conversions.

    Use inclusive YYYY-MM-DD dates in UTC. Choose ACCOUNT, CAMPAIGN_GROUP,
    CAMPAIGN, CREATIVE or another documented LinkedIn Analytics Finder pivot.
    Campaign Manager's ad sets are API campaigns, so pass an ad set's ID as
    campaign_id. For professional demographics use a member pivot such as
    MEMBER_JOB_FUNCTION, MEMBER_SENIORITY, MEMBER_INDUSTRY,
    MEMBER_COMPANY_SIZE, MEMBER_JOB_TITLE, MEMBER_COMPANY or MEMBER_COUNTRY_V2.
    pivotValues are URNs; report their names, not the raw URNs. LinkedIn omits
    member values below its privacy minimum and can take 24 to 48 hours to
    report them, so a missing row is unreported, not zero.
    Pass fields to override the default selection, for example impressions,
    videoViews, or landingPageClicks. LinkedIn requires r_ads_reporting.
    Empty results may mean no activity or insufficient reporting access.
    """
    account = _numeric_id(account_id)
    start, end = reporting.date_range(start_date, end_date)
    grant = oauth.load_grant("linkedin", "connect_ad_accounts")
    if shared_auth.LINKEDIN_REPORTING_SCOPE not in grant.scopes:
        raise LinkedInAdsError("Reconnect LinkedIn using connect_ad_accounts and approve reporting access.")

    selected = fields if fields is not None else [
        "costInLocalCurrency", "impressions", "clicks", "landingPageClicks", "externalWebsiteConversions",
    ]
    if fields is None and not pivot.startswith("MEMBER_"):
        selected.append("conversionValueInLocalCurrency")
    granularity = "DAILY" if daily else "ALL"
    projection = ",".join(quote(field, safe="") for field in dict.fromkeys(["dateRange", "pivotValues", *selected]))
    account_urn = quote(f"urn:li:sponsoredAccount:{account}", safe="")
    query = (
        f"q=analytics&pivot={quote(pivot, safe='')}&timeGranularity={granularity}"
        f"&dateRange=(start:(year:{start.year},month:{start.month},day:{start.day}),"
        f"end:(year:{end.year},month:{end.month},day:{end.day}))"
        f"&accounts=List({account_urn})&fields={projection}"
    )
    if campaign_id is not None:
        campaign_urn = quote(f"urn:li:sponsoredCampaign:{_numeric_id(campaign_id)}", safe="")
        query += f"&campaigns=List({campaign_urn})"
    with httpx.Client(headers=_headers(grant), timeout=30) as client:
        metadata = _request(client, "GET", f"adAccounts/{account}").json()
        rows = _request(client, "GET", f"adAnalytics?{query}",
                        headers={"X-Restli-Method": "FINDER"}).json()["elements"]
    for row in rows:
        row["performance"] = reporting.metrics(
            row.get("costInLocalCurrency"), row.get("impressions"), row.get("clicks"),
            row.get("externalWebsiteConversions"), row.get("conversionValueInLocalCurrency"),
        )
    result = {"data": rows, "count": len(rows), "currency": metadata["currency"], "pivot": pivot,
              "start_date": str(start), "end_date": str(end), "time_zone": "UTC"}
    if len(rows) >= 15_000:
        result["warning"] = "The result reached LinkedIn's 15,000-row limit. Narrow the dates or filter by campaign."
    elif not rows:
        result["warning"] = "LinkedIn returned no rows. Check activity and reporting access before assuming zero spend."
    return result


def _budget(value, currency):
    try:
        account_currency, amount_text = (value or "").split(maxsplit=1)
        suffix = " total" if amount_text.endswith(" total") else "/day"
        amount = Decimal(amount_text.removesuffix(suffix))
        if account_currency != currency or not amount_text.endswith(suffix) or not amount.is_finite() or amount <= 0:
            raise ValueError
    except (ValueError, InvalidOperation):
        raise LinkedInAdsError("Approve an explicit daily or total budget in the account currency.") from None
    return {"amount": str(amount), "currencyCode": currency}


def _delivery(placement, currency, group, *, existing=False):
    window = placement.get("schedule")
    budget = placement["budget"] or ""
    total = budget.endswith(" total")
    if total and not (window and window.get("end")):
        raise LinkedInAdsError("Set start and end times for a lifetime budget.")
    now = int(time() * 1000)
    run = {"start": max(now, group["start"])}
    if window:
        dates = drafts.Schedule.model_validate(window)
        if dates.start != "now":
            run = {"start": int(dates.start.timestamp() * 1000)}
        if dates.end:
            run["end"] = int(dates.end.timestamp() * 1000)
        if run.get("end", run["start"] + 1) <= run["start"]:
            raise LinkedInAdsError("Choose an end after the earliest available start.")
        if (not existing and dates.start != "now" and run["start"] <= now) or run["start"] < group["start"] or (
            group.get("end") and (not run.get("end") or run["end"] > group["end"])
        ):
            raise LinkedInAdsError("Choose future dates inside the campaign group schedule.")
    key = "totalBudget" if total else "dailyBudget"
    return {key: _budget(budget, currency), "runSchedule": run}


def _create_campaign(client, path, fields):
    response = _request(client, "POST", path, json=fields)
    identifier = response.headers.get("x-restli-id")
    if not identifier or not identifier.isdecimal():
        raise LinkedInAdsError("LinkedIn did not return the campaign ID. Search for the campaign before retrying.")
    return _request(client, "GET", f"{path}/{identifier}").json()


def _library_image(client, name, account, owner):
    params = {"q": "associatedAccount", "associatedAccount": account, "start": 0, "count": 100}
    owners = {owner, owner.replace("urn:li:organization:", "urn:li:company:")}
    matches = []
    while True:
        page = _request(client, "GET", "images", params=params, headers={"X-Restli-Method": "FINDER"}).json()
        for image in page["elements"]:
            metadata = image.get("mediaLibraryMetadata", {})
            if (
                image.get("owner") in owners
                and metadata.get("associatedAccount") == account
                and metadata.get("assetName") == name
                and metadata.get("mediaLibraryStatus") == "ACTIVE"
            ):
                matches.append(image)
        if not any(link.get("rel") == "next" for link in page.get("paging", {}).get("links", [])):
            break
        params["start"] += params["count"]
    if len(matches) > 1:
        raise LinkedInAdsError("Multiple LinkedIn media assets match this approved preview.")
    return matches[0] if matches else None


def _upload_image(client, draft_id, image_id, name, account, owner):
    # Direct Sponsored Content requires its image and author to use the same Page.
    name = f"{name} Image {image_id[:12]}"
    existing = _library_image(client, name, account, owner)
    if existing:
        if existing["status"] == "AVAILABLE":
            return existing["id"]
        raise LinkedInAdsError(f"LinkedIn media library image status is {existing['status']}.")

    image_format, data = drafts.preview_image(draft_id, image_id)
    response = _request(client, "POST", "images", params={"action": "initializeUpload"}, json={
        "initializeUploadRequest": {
            "owner": owner, "mediaLibraryMetadata": {"associatedAccount": account, "assetName": name},
        },
    }).json()["value"]
    image = response["image"]
    upload = urlsplit(response["uploadUrl"])
    if upload.scheme != "https" or upload.netloc != "www.linkedin.com" or not upload.path.startswith("/dms-uploads/"):
        raise LinkedInAdsError("LinkedIn returned an unexpected image upload location.")
    connection = HTTPSConnection(upload.hostname, timeout=30)
    try:
        connection.request("PUT", f"{upload.path}?{upload.query}", body=data, headers={
            "Content-Type": f"image/{image_format}",
            "Authorization": client.headers["Authorization"],
        })
        status = connection.getresponse().status
    except (OSError, HTTPException):
        raise LinkedInAdsError("LinkedIn did not complete the image upload. Check the campaign before retrying.") from None
    finally:
        connection.close()
    if not 200 <= status < 300:
        raise LinkedInAdsError(f"LinkedIn image upload returned HTTP {status}.")
    for _ in range(6):
        stored = _library_image(client, name, account, owner)
        if stored and stored["id"] == image and stored["status"] == "AVAILABLE":
            return image
        sleep(1)
    raise LinkedInAdsError("LinkedIn has not finished preparing the image. Retry this approved preview to check it.")


def _creative_fields(name, campaign, variant, owner, account, image):
    return {"creative": {
        "name": name,
        "campaign": campaign,
        "intendedStatus": "ACTIVE",
        "inlineContent": {"post": {
            "adContext": {"dscAdAccount": account, "dscStatus": "ACTIVE"},
            "author": owner,
            "commentary": variant["description"],
            "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "NONE", "targetEntities": [], "thirdPartyDistributionChannels": []},
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": True,
            "contentCallToActionLabel": variant.get("extra_creative", {}).get("call_to_action", "LEARN_MORE"),
            "contentLandingPage": variant["destination_url"],
            "content": {"media": {"title": variant["headline"], "id": image}},
        }},
    }}


def filters(text):
    """Read the labelled audience sections saved by the placement editor."""
    text = text.strip().removesuffix("Audience expansion and LinkedIn Audience Network off.").strip()
    sections = {}
    for line in text.replace(". ", "\n").splitlines():
        label, sep, values = line.strip().rstrip(".").partition(":")
        facet = {"job titles": "titles", "company sizes": "staffCountRanges",
                 "industries": "industries", "seniority": "seniorities"}.get(label.lower()) if sep else "titles"
        if not facet:
            raise LinkedInAdsError(f"Unrecognized LinkedIn filter: {label}. Edit the targeting before continuing.")
        raw = values if sep else label
        if facet == "staffCountRanges":
            raw = raw.replace(" and ", ",")
        if facet == "industries":
            # This official industry label contains three internal commas.
            raw = raw.replace("Transportation, Logistics, Supply Chain and Storage",
                              "Transportation| Logistics| Supply Chain and Storage")
        parts = [v.strip().replace("|", ",") for v in raw.split(",") if v.strip()]
        if not parts:
            raise LinkedInAdsError("Enter a value for each targeting filter.")
        sections.setdefault(facet, []).extend(parts)
    if "titles" in sections and "seniorities" in sections:
        raise LinkedInAdsError("Choose either job titles or seniority for LinkedIn.")
    return sections


def _entities(client, facet, query=""):
    params = "facet=" + quote("urn:li:adTargetingFacet:" + facet, safe="")
    if facet in ("staffCountRanges", "seniorities", "interfaceLocales"):
        params = "q=adTargetingFacet&queryVersion=QUERY_USES_URNS&" + params
    else:
        params = "q=typeahead&" + params + "&query=" + quote(query, safe="")
    return _find(client, "adTargetingEntities", params)


def targeting_options(facet: str, query: str = "") -> dict:
    """Read selectable LinkedIn audience values for the placement editor."""
    import re
    from itertools import islice

    if facet not in {"titles", "industries", "seniorities", "staffCountRanges", "locations", "interfaceLocales"}:
        raise LinkedInAdsError("Unknown LinkedIn filter.")
    if len(query) > 100 or (facet in ("titles", "industries", "locations") and len(query.strip()) < 2):
        raise LinkedInAdsError("Enter a search between 2 and 100 characters.")
    grant = oauth.load_grant("linkedin", "connect_ad_accounts")
    options = []
    with httpx.Client(headers=_headers(grant), timeout=12) as client:
        for row in islice(_entities(client, facet, query), 100):
            label, urn = row.get("name"), row.get("urn", "")
            if not label or not urn:
                continue
            value = label
            if facet == "staffCountRanges":
                match = re.fullmatch(r"urn:li:staffCountRange:\((\d+),(\d+)\)", urn)
                if not match or match.groups() not in STAFF_RANGES:
                    continue
                value = "-".join(match.groups())
            elif facet == "locations":
                value = next((k for k, v in GEO.items() if v == urn), None)
            elif facet == "interfaceLocales":
                value = "English" if urn == "urn:li:locale:en_US" else None
            if value:
                options.append(dict(label=label, value=value))
    return {"options": options}


def estimate_audience(countries: list[str], terms: str = "") -> dict:
    """Read LinkedIn's estimated audience for the same criteria as direct delivery."""
    if not countries or set(countries) - GEO.keys() or len(countries) > 2 or len(terms) > 500:
        raise LinkedInAdsError("Check countries and filters.")
    sections = filters(terms)
    if sum(map(len, sections.values())) > 24:
        raise LinkedInAdsError("Too many filters for an estimate.")
    grant = oauth.load_grant("linkedin", "connect_ad_accounts")
    with httpx.Client(headers=_headers(grant), timeout=12) as client:
        clauses = _resolve(client, sections)
        clauses.extend([{"or": {LOCATIONS: [GEO[c] for c in countries]}},
                        {"or": {LOCALES: ["urn:li:locale:en_US"]}}])
        groups = ["(or:(" + quote(key, safe="") + ":List(" +
                  ",".join(quote(v, safe="") for v in values) + ")))"
                  for clause in clauses for key, values in clause["or"].items()]
        params = "q=targetingCriteriaV2&targetingCriteria=(include:(and:List(" + ",".join(groups) + ")))"
        row = next(_find(client, "audienceCounts", params), {})
        return {"count": row.get("total")}


def staff_range(label):
    # Numeric bounds are stable across localized range labels.
    bounds = label.lower().removesuffix(" employees").replace("–","-").split("-")
    pair = tuple(v.strip() for v in bounds)
    if pair not in STAFF_RANGES:
        raise LinkedInAdsError(f"Unsupported LinkedIn employee range {label}.")
    return pair


def _resolve(client, sections):
    clauses = []
    aliases = {"ceo": "chief executive officer", "coo": "chief operating officer"}
    def normalized(value):
        value = value.lower().replace("–", "-").replace(" employees", "").strip()
        return aliases.get(value, value).replace("-", "").replace(" ", "")
    for facet, labels in sections.items():
        urn = "urn:li:adTargetingFacet:" + facet
        levels = list(_entities(client, facet)) if facet == "seniorities" else None
        ids = []
        for label in labels:
            if facet == "staffCountRanges":
                pair = staff_range(label)
                ids.append(f"urn:li:staffCountRange:({pair[0]},{pair[1]})")
                continue
            term = aliases.get(label.lower(), label) if facet == "titles" else label
            rows = levels if levels is not None else list(_entities(client, facet, term))
            matches = {r["urn"] for r in rows if r.get("urn") and normalized(r.get("name", "")) == normalized(label)}
            if len(matches) != 1:
                suggestions = ", ".join(r["name"] for r in rows[:5] if r.get("name"))
                message = f"LinkedIn could not uniquely match {label}."
                if suggestions:
                    message += " Available matches include " + suggestions + "."
                raise LinkedInAdsError(message)
            ids.extend(matches)
        clauses.append({"or": {urn: sorted(set(ids))}})
    return clauses


def check_launch_settings(account_id: str, group_id: str, budget: str, terms: str,
                          schedule: drafts.Schedule | None = None) -> dict:
    """Read the account, group and matching audience options without creating or editing ads."""
    account_id,group_id = _numeric_id(account_id),_numeric_id(group_id)
    grant = oauth.load_grant("linkedin","connect_ad_accounts")
    root=f"adAccounts/{account_id}"
    with httpx.Client(headers=_headers(grant),timeout=30) as client:
        try:
            account = _request(client,"GET",root).json()
            group = _request(client,"GET",f"{root}/adCampaignGroups/{group_id}").json()
            if (account.get("status")!="ACTIVE" or group.get("status")!="ACTIVE"
                    or group.get("account")!=f"urn:li:sponsoredAccount:{account_id}"):
                raise LinkedInAdsError("Check the active account and campaign group.")
            window=schedule.model_dump(mode="json") if schedule else None
            _delivery(dict(budget=budget,schedule=window),account["currency"],group["runSchedule"])
            clauses=_resolve(client,filters(terms))
            return dict(verified=True,clauses=clauses)
        except LinkedInAdsError as exc:
            return dict(verified=False,reason=str(exc))


def _targeting_clauses(targeting):
    return sorted(
        tuple(sorted((facet, tuple(sorted(values))) for facet, values in clause["or"].items()))
        for clause in targeting["include"]["and"]
    )


def _verify_campaign(campaign, fields, scheduled=None):
    required = ("account", "campaignGroup", "associatedEntity", "type", "format", "objectiveType",
                "status", "audienceExpansionEnabled", "offsiteDeliveryEnabled")
    key = "totalBudget" if "totalBudget" in fields else "dailyBudget"
    expected_budget = fields[key]
    budget = campaign.get(key) or {}
    expected = fields.get("runSchedule", {})
    actual = campaign.get("runSchedule") or {}
    if scheduled and scheduled["start"] == "now" and actual.get("start", float("inf")) <= expected["start"]:
        expected = dict(expected, start=actual["start"])
    if scheduled and (actual != expected
                      or campaign.get("dailyBudget" if key == "totalBudget" else "totalBudget")):
        raise LinkedInAdsError("LinkedIn returned a different schedule or budget type.")
    if (
        any(campaign.get(key) != fields[key] for key in required)
        or campaign["targetingCriteria"].get("exclude")
        or _targeting_clauses(campaign["targetingCriteria"]) != _targeting_clauses(fields["targetingCriteria"])
        or budget.get("currencyCode") != expected_budget["currencyCode"]
        or Decimal(budget.get("amount", "0")) != Decimal(expected_budget["amount"])
    ):
        raise LinkedInAdsError("The saved LinkedIn campaign did not match the approved campaign. Review it before retrying.")


def _verify_ad(client, path, creative_id, campaign, variant):
    path = f"{path}/{quote(creative_id, safe='')}"
    read_path = f"{path}?fields=id,campaign,intendedStatus,isServing,review,metadata,servingHoldReasons"
    creative = _request(client, "GET", read_path).json()
    if creative.get("isServing") is not False or creative.get("campaign") != campaign:
        raise LinkedInAdsError(f"LinkedIn returned creative {creative_id}, but its delivery state could not be verified.")
    status = creative.get("intendedStatus")
    review = (creative.get("review") or {}).get("status")
    if status == "ACTIVE" and review == "APPROVED":
        _request(
            client, "POST", path, headers={"X-Restli-Method": "PARTIAL_UPDATE"},
            json={"patch": {"$set": {"intendedStatus": "PAUSED"}}},
        )
        creative = _request(client, "GET", read_path).json()
        status = creative.get("intendedStatus")
        if status != "PAUSED" or creative.get("isServing") is not False:
            raise LinkedInAdsError(f"LinkedIn returned creative {creative_id}, but the pause has not been verified.")
    metadata = creative.get("metadata", {})
    if metadata.get("landingPage") != variant["destination_url"]:
        raise LinkedInAdsError(f"LinkedIn API metadata for creative {creative_id} did not confirm the destination.")
    return {
        "ad": creative_id, "campaign": campaign, "ad_status": status, "campaign_status": "PAUSED",
        "review_status": review, "serving_hold_reasons": creative.get("servingHoldReasons", []),
        "is_serving": False, "countries": variant["countries"], "budget": variant["placement"]["budget"],
        "destination_url": variant["destination_url"],
    }


def validate_variant(variant):
    placement = variant["placement"]
    account_id = variant["account_id"]
    group_id = placement["group_id"] or ""
    audience = dict(variant["audience"])
    filters(audience.pop("filters", ""))
    if (
        placement["action"] != "new_campaign" or variant["format"] != FORMAT
        or audience != AUDIENCE or variant["delivery_state"] != "paused"
        or len(variant["image_ids"]) != 1 or not set(variant["countries"]).issubset(GEO)
        or not account_id.isascii() or not account_id.isdecimal()
        or not group_id.isascii() or not group_id.isdecimal()
    ):
        raise LinkedInAdsError("The approved LinkedIn proposal must specify one image, US or Canada, and a new campaign in an existing group.")
    return placement, account_id, group_id


def create_paused_ad(draft_id: str, revision: str, submit_for_review: bool = False) -> dict:
    """Create a paused LinkedIn Single Image Ad from the approved preview.

    Use a new Sponsored Content campaign in an existing Campaign Group. Set a
    daily budget such as CAD 10/day or CAD 70 total with a fixed schedule, English locale, and disable audience
    expansion and offsite delivery. This implementation accepts US and Canada
    and uses the approved image, headline, body, and destination URL. The image
    post is direct-sponsored content with no organic feed distribution.
    LinkedIn first needs review. Set submit_for_review only if the advertiser
    explicitly approves the creative's ACTIVE review status under a PAUSED
    campaign. The campaign prevents delivery. Call again with the same
    approved revision to verify the state and pause the creative once its
    review is approved.
    """
    draft = drafts.get_preview(draft_id)
    if draft["revision"] != revision or "linkedin" not in draft["approved_platforms"]:
        raise LinkedInAdsError("Approve this exact LinkedIn preview before creating the ad.")
    variant = draft["preview"]["platforms"]["linkedin"]
    return _campaign(variant, draft_id, revision, submit_for_review)


def enable_reviewed(variant, args, claim):
    return _campaign(variant, args["source"], args["revision"], False, args, claim)


def _campaign(variant, draft_id, revision, submit_for_review, launch=None, claim=None):
    placement, account_id, group_id = validate_variant(variant)

    grant = oauth.load_grant("linkedin", "campaign-mcp login --provider linkedin")
    if "rw_ads" not in grant.scopes:
        raise LinkedInAdsError("Authorize the LinkedIn Ads rw_ads scope before creating an ad.")
    name = f"{placement['campaign_name']} [{draft_id[:12]}]"
    root = f"adAccounts/{account_id}"
    path = f"{root}/adCampaigns"
    creatives = f"{root}/creatives"

    with httpx.Client(headers=_headers(grant), timeout=30) as client:
        account = _request(client, "GET", root).json()
        group = _request(client, "GET", f"{root}/adCampaignGroups/{group_id}").json()
        account_urn = f"urn:li:sponsoredAccount:{account_id}"
        owner = account.get("reference", "")
        if str(account["id"]) != account_id or group.get("account") != account_urn or not owner.startswith("urn:li:organization:"):
            raise LinkedInAdsError("LinkedIn did not verify the selected account, organization and campaign group.")
        fields = {
            "account": account_urn, "associatedEntity": owner,
            "campaignGroup": f"urn:li:sponsoredCampaignGroup:{group_id}",
            "name": name, "status": "PAUSED", "type": "SPONSORED_UPDATES", "format": "STANDARD_UPDATE",
            "objectiveType": "WEBSITE_VISIT", "optimizationTargetType": "MAX_CLICK", "costType": "CPM",
            "politicalIntent": "NOT_DECLARED",
            "locale": {"country": "US", "language": "en"}, "creativeSelection": "OPTIMIZED",
            "audienceExpansionEnabled": False, "offsiteDeliveryEnabled": False,
            **_delivery(placement, account["currency"], group["runSchedule"], existing=bool(launch)),
            "targetingCriteria": {"include": {"and": [
                *_resolve(client, filters(variant["audience"].get("filters", ""))),
                {"or": {LOCALES: ["urn:li:locale:en_US"]}},
                {"or": {LOCATIONS: [GEO[code] for code in variant["countries"]]}},
            ]}},
        }
        existing = [
            row for row in _find(client, path, "q=search")
            if row.get("name") == name
        ]
        if len(existing) > 1:
            raise LinkedInAdsError("Multiple LinkedIn campaigns match this approved preview. Inspect them before retrying.")
        if launch and (not existing or group.get("status") != "ACTIVE" or account.get("status") != "ACTIVE"):
            raise LinkedInAdsError("Check the paused campaign, account and campaign group before launching.")
        campaign = existing[0] if existing else _create_campaign(client, path, fields)
        _verify_campaign(campaign, fields, placement.get("schedule"))
        campaign_urn = f"urn:li:sponsoredCampaign:{campaign['id']}"
        creative_query = f"q=criteria&campaigns=List({quote(campaign_urn, safe='')})"
        all_creatives = list(_find(client, creatives, creative_query))
        matching = [item for item in all_creatives if item.get("name") == name]
        if launch:
            if (launch["campaign"] != campaign_urn or len(all_creatives) != 1 or not matching
                    or matching[0]["id"] != launch["ad"]):
                raise LinkedInAdsError("The approved campaign or its creatives changed.")
            return _enable(client, path, creatives, campaign, fields, launch, variant, claim)
        if len(matching) > 1:
            raise LinkedInAdsError("Multiple LinkedIn creatives match this approved preview. Inspect them before retrying.")
        if matching:
            return _verify_ad(client, creatives, matching[0]["id"], campaign_urn, variant)
        if not submit_for_review:
            raise LinkedInAdsError("LinkedIn requires review before pausing a new creative. Obtain explicit approval to submit it under the paused campaign.")
        if "w_organization_social" not in grant.scopes:
            raise LinkedInAdsError("Authorize the LinkedIn Page write scope to upload the Page-owned image.")
        image = _upload_image(client, draft_id, variant["image_ids"][0], name, account_urn, owner)
        if drafts.get_preview(draft_id)["revision"] != revision:
            raise LinkedInAdsError("The preview changed during setup. Review it before creating the ad.")
        _verify_campaign(_request(client, "GET", f"{path}/{campaign['id']}").json(), fields, placement.get("schedule"))
        response = _request(client, "POST", creatives, params={"action": "createInline"},
                            json=_creative_fields(name, campaign_urn, variant, owner, account_urn, image))
        creative_id = response.headers.get("x-restli-id")
        if not creative_id:
            created = [item for item in _find(client, creatives, creative_query) if item.get("name") == name]
            if len(created) != 1:
                raise LinkedInAdsError(f"LinkedIn did not return a unique creative for {campaign_urn}. Check before retrying.")
            creative_id = created[0]["id"]
        if not creative_id.startswith("urn:li:sponsoredCreative:"):
            raise LinkedInAdsError(f"LinkedIn returned an invalid creative ID for {campaign_urn}.")
        return _verify_ad(client, creatives, creative_id, campaign_urn, variant)


def _enable(client, path, creatives, campaign, fields, launch, variant, claim):
    ad_path = f"{creatives}/{quote(launch['ad'], safe='')}"
    read = ad_path + "?fields=id,campaign,intendedStatus,isServing,review,metadata,servingHoldReasons"
    creative = _request(client, "GET", read).json()
    review = (creative.get("review") or {}).get("status")
    if (creative.get("campaign") != launch["campaign"] or creative.get("id") != launch["ad"]
            or creative.get("isServing") is not False
            or creative.get("metadata", {}).get("landingPage") != variant["destination_url"]
            or creative.get("intendedStatus") not in ("ACTIVE", "PAUSED")
            or review in ("REJECTED", "CHANGES_REQUESTED", "NEEDS_EDIT")):
        raise LinkedInAdsError("LinkedIn could not verify the reviewed ad or its destination.")
    campaign_path = f"{path}/{campaign['id']}"
    def update(resource, key):
        _request(client, "POST", resource, headers={"X-Restli-Method":"PARTIAL_UPDATE"},
                 json={"patch":{"$set":{key:"ACTIVE"}}})
    claim()
    if creative["intendedStatus"] == "PAUSED":
        update(ad_path, "intendedStatus")
        if _request(client, "GET", read).json().get("intendedStatus") != "ACTIVE":
            raise LinkedInAdsError("LinkedIn did not confirm the creative. The campaign remains paused.")
    _verify_campaign(_request(client,"GET",campaign_path).json(), fields, variant["placement"].get("schedule"))
    update(campaign_path, "status")
    _verify_campaign(_request(client,"GET",campaign_path).json(), dict(fields,status="ACTIVE"),
                     variant["placement"].get("schedule"))
    saved = _request(client, "GET", read).json()
    return dict(active=True, campaign=launch["campaign"], ad=launch["ad"],
                review_status=(saved.get("review") or {}).get("status"), serving=saved.get("isServing"))
