"""Campaigns: each one's graphics and copy, shown in each platform's placement for review."""

import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field, field_validator

from . import campaign_research, audience_rules, competitor_signals, creative_history, drafts, landing_pages
from .drafts import DraftError

MAX_VIDEO_BYTES = 200 * 1024 * 1024
VIDEO_TYPES = {"mp4": "video/mp4", "webm": "video/webm"}
# Many assistants drop a tool call after 60 seconds, so one wait ends before that.
REVIEW_WAIT_SECONDS = 50
# HEIC and AVIF pictures use the same container as MP4.
PICTURE_BRANDS = {b"heic", b"heix", b"heim", b"heis", b"hevc", b"mif1", b"msf1", b"avif", b"avis"}

BoardText = dict[str, str | list[str]]
Decision = Literal["approved", "changes_requested", "skipped", "proposed"]


class BoardChanged(DraftError):
    """The campaign has a newer revision than the one being edited."""


COUNTRY_CODES = """
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ
CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR
GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP
KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT
MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW
SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG
UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW
""".split()


class AudiencePlan(BaseModel, extra="forbid", str_strip_whitespace=True):
    """Proposed targeting for review, never a provider authorization."""
    countries: list[str] = Field(default_factory=list, max_length=249)
    age_min: int | None = Field(default=None, strict=True, ge=18, le=65)
    language: str = Field(default="", max_length=60)
    terms: str = Field(default="", max_length=500)

    @field_validator("countries")
    @classmethod
    def validate_codes(cls, codes):
        if set(codes) - set(COUNTRY_CODES):
            raise ValueError("Choose valid country codes.")
        return list(dict.fromkeys(codes))


def _check_targeting(item):
    plan = item.get("targeting")
    if not plan or not any(plan.values()):
        item.pop("targeting", None)
    elif item.get("result") or item["placement"] == "apple_search":
        raise DraftError("Targeting requires an editable placement.")
    elif item["placement"] == "instagram_carousel" and (plan["terms"] or plan["language"]):
        raise DraftError("Use countries and minimum age for the Instagram carousel.")


class SpendPlan(BaseModel, extra="forbid"):
    """Per-placement planning only. No permission to spend or change provider budgets."""
    amount_minor: int = Field(strict=True, ge=1, le=99999999999)
    currency: Literal["USD", "CAD", "GBP", "EUR", "AUD", "NZD", "INR", "SGD", "BRL", "MXN"]
    period: Literal["daily", "total"]
    schedule: drafts.Schedule | None = Field(default=None, exclude_if=lambda v: v is None)


def _check_spend(item):
    plan = item.get("spend")
    if not plan:
        return
    if item.get("result") or item["placement"] == "apple_search":
        raise DraftError("Spend plans are only available for editable ads.")
    if item["placement"] == "instagram_carousel" and (plan["currency"], plan["period"]) != ("CAD", "total"):
        raise DraftError("Instagram carousel setup uses a total budget in CAD.")


class BoardItem(BaseModel):
    targeting: AudiencePlan | None = None
    spend: SpendPlan | None = None
    id: str | None = Field(default=None, description="Keep the ID from get_creative_board when revising an item. Omit it for a new item.")
    placement: str = Field(description="A placement key from list_placements.")
    media_ids: list[str] = Field(default_factory=list, description="Image or video IDs in display order. Slides use several. For an ad that already ran, the https link an ad platform gave for its picture or video also works and is saved as a copy.")
    hook: str = Field(description=drafts.HOOK)
    text: BoardText = Field(default_factory=dict, description="Text for this item only, by the placement's field names. Omit a field to use the board's text.")
    result: str = Field(default="", description="Only for an ad that already ran: its campaign, dates and numbers in one line. The page then shows the ad with this line, read only, with nothing to approve.")
    library_id: str = Field(default="", max_length=130, description="Stable provider ad ID, required for Apple and Bing. Other IDs can be read from individual library URLs.")
    x_user_id: str = Field(default="", pattern=r"^[0-9]{0,24}$", description="Verified numeric advertiser ID for X EU repository exports.")
    market: str = Field(default="", pattern=r"^([A-Z]{2})?$", description="Two-letter market for this ad, when known.")
    creative_family: str = Field(default="", max_length=150, description="Competitor only. Reuse a stable, specific concept label across variants of the same pitch. Defaults to the hook. Keep distinct offers separate.")
    assessment: competitor_signals.Assessment | None = Field(default=None, description="Your fresh judgment for this competitor ad. Omit for unrelated edits.")
    signals: list[competitor_signals.Evidence] = Field(default_factory=list, max_length=12, description="New dated observations only. Copy verified provider signals. Omit when revising without new evidence.")
    source_url: str = Field(default="", description="Only for a competitor's ad: its https link in the platform's public ad library.")


class Board(BaseModel):
    brand: str = Field(description="Name shown as the account on every mockup.")
    name: str = Field(description="Campaign name. Choose one yourself: two to five words on who it is for or what it offers. The user can rename it on the page, so when revising keep the name get_creative_board returns.")
    competitor_domain: str = Field(default="", max_length=253, description="Verified public domain for weekly Meta and Reddit lookups, without scheme or path.")
    competitor_of: str = Field(default="", description="Only for ads a competitor ran: the user's own brand. The brand and name are then the competitor's, and every item is shown read only under Competitor ads.")
    landing_page: landing_pages.LandingInputs | None = Field(default=None, description="Provide site, signup_url and page copy for an automatic build. Use destination_url to reuse an existing matching page.")
    destination_url: str = Field(default="", description="Where the ads lead. Leave it out until it is known.")
    handle: str = ""
    avatar_id: str | None = Field(default=None, description="Image ID of the logo or profile picture.")
    text: BoardText = Field(default_factory=dict, description="Text shared by every placement, by field name from list_placements.")
    items: list[BoardItem] = Field(default_factory=list)


@cache
def _placements() -> dict[str, dict]:
    return {item["key"]: item for item in json.loads(files(__package__).joinpath("placements.json").read_text())}


def list_placements() -> dict[str, Any]:
    """List every placement a campaign can show, with the platform's published limits.

    Use it before making graphics or writing copy. For each text field, show is how many
    characters stay visible before the platform cuts the text off, and max is the platform's
    limit. media.type is image, video, any (either) or none. safe_zone gives the percentages
    of the picture that buttons and captions cover. create names the tool that can publish
    the placement; null means preview only.
    """
    return {"placements": list(_placements().values())}


@contextmanager
def _database():
    with drafts._database() as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS boards (id TEXT PRIMARY KEY, revision TEXT NOT NULL, board TEXT NOT NULL)")
        connection.execute("""CREATE TABLE IF NOT EXISTS board_attribution(
            board TEXT, item TEXT, revision TEXT, card TEXT, report TEXT, PRIMARY KEY(board,item))""")
        competitor_signals.setup(connection)
        yield connection


def _media_folder() -> Path:
    folder = drafts.store_path().with_suffix(".media")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


def _video_format(start: bytes) -> str | None:
    if start[4:8] == b"ftyp" and start[8:12] not in PICTURE_BRANDS:
        return "mp4"  # MOV shares this container, and browsers play it as MP4.
    if start.startswith(b"\x1aE\xdf\xa3"):
        return "webm"
    return None


@contextmanager
def incoming_media():
    """Yield a private temporary file beside the saved media."""
    fd, name = tempfile.mkstemp(prefix=".incoming-", dir=_media_folder())
    path = Path(name)
    try:
        with os.fdopen(fd, "wb") as file:
            yield file, path
    finally:
        path.unlink(missing_ok=True)


def keep_media(path: Path) -> dict[str, str]:
    """Save a completed incoming file as an image or a video."""
    with path.open("rb") as file:
        start = file.read(16)
        if drafts.picture_format(start):
            image = drafts.import_image(path)
            return {"media_id": image["image_id"], "type": "image", "format": image["format"]}
        if not (video_format := _video_format(start)):
            raise DraftError("Use a PNG or JPEG image, or an MP4, MOV or WebM video.")
        if path.stat().st_size > MAX_VIDEO_BYTES:
            raise DraftError("Use a video of 200 MiB or smaller.")
        file.seek(0)
        media_id = hashlib.file_digest(file, "sha256").hexdigest()
    os.replace(path, _media_folder() / f"{media_id}.{video_format}")
    return {"media_id": media_id, "type": "video", "format": video_format}


def import_media(path: Path) -> dict[str, str]:
    """Copy an advertiser-selected image or video into the private local store."""
    try:
        with path.open("rb") as source, incoming_media() as (file, incoming):
            if os.fstat(source.fileno()).st_size > MAX_VIDEO_BYTES:
                raise DraftError("Use a video of 200 MiB or smaller.")
            shutil.copyfileobj(source, file)
            file.flush()
            return keep_media(incoming)
    except OSError:
        raise DraftError("Could not open the selected file.") from None


def _copy_media(url: str) -> str:
    """Save a copy of the picture or video an ad platform links to."""
    try:
        with incoming_media() as (file, path), httpx.stream("GET", url, timeout=30) as response:
            response.raise_for_status()
            size = 0
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > MAX_VIDEO_BYTES:
                    raise DraftError("Use a file of 200 MiB or smaller.")
                file.write(chunk)
            file.flush()
            return keep_media(path)["media_id"]
    except (httpx.HTTPError, httpx.InvalidURL, DraftError) as error:
        raise DraftError(f"Could not copy {url}: {error} Leave it out to show the ad without its picture.") from None


def _find_media(connection: sqlite3.Connection, media_id: str) -> dict[str, Any] | None:
    if row := connection.execute("SELECT format FROM images WHERE id = ?", (media_id,)).fetchone():
        return {"type": "image", "format": row[0]}
    if len(media_id) == 64 and media_id.isascii() and media_id.isalnum():
        for video_format in VIDEO_TYPES:
            if (_media_folder() / f"{media_id}.{video_format}").is_file():
                return {"type": "video", "format": video_format}
    return None


def read_media(media_id: str) -> tuple[str, bytes | Path]:
    """Return the content type with image data or the path of a video."""
    with _database() as connection:
        found = _find_media(connection, media_id)
        if found is None:
            raise DraftError("Media not found.")
        if found["type"] == "image":
            image_format, data = drafts._image(connection, media_id)
            return f"image/{image_format}", data
    return VIDEO_TYPES[found["format"]], _media_folder() / f"{media_id}.{found['format']}"


def _shown(board: dict, item: dict) -> list:
    """Everything the user sees for one item. A decision lasts while this stays the same."""
    text = {**board["text"], **item["text"]}
    fields = _placements()[item["placement"]]["text"]
    return [item["placement"], item.get("spend"), item.get("targeting"), item["media_ids"], {field: text[field] for field in fields if field in text},
            board["brand"], board["handle"], board["avatar_id"], board["destination_url"], board.get("landing_page"), item.get("result", "")]


def _media_ids(board: dict) -> list[str]:
    used = {media_id for item in board["items"] for media_id in item["media_ids"]}
    return sorted(used | ({board["avatar_id"]} if board["avatar_id"] else set()))


def _provider_campaign_names(connection: sqlite3.Connection, board_id: str, board: dict) -> dict[str, str]:
    carousel_ids = {item["id"] for item in board["items"] if item["placement"] == "instagram_carousel"}
    if not carousel_ids or not connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'instagram_steps'"
    ).fetchone():
        return {}
    rows = connection.execute("""
        SELECT steps.item, json_extract(draft.preview, '$.platforms.meta.placement.campaign_name')
        FROM instagram_steps AS steps
        JOIN drafts AS draft ON draft.id = json_extract(steps.state, '$.key[0]')
            AND draft.revision = json_extract(steps.state, '$.key[1]')
        WHERE steps.board = ? AND json_extract(steps.state, '$.campaign_id') IS NOT NULL
            AND json_extract(draft.preview, '$.platforms.meta.extra_creative.board_id') = steps.board
            AND json_extract(draft.preview, '$.platforms.meta.format') = 'instagram_carousel'
    """, (board_id,))
    return {item: name for item, name in rows if item in carousel_ids and isinstance(name, str) and name.strip()}


def _read(connection: sqlite3.Connection, board_id: str) -> dict[str, Any]:
    row = connection.execute("SELECT revision, board FROM boards WHERE id = ?", (board_id,)).fetchone()
    if row is None:
        raise DraftError("Campaign not found.")
    board = json.loads(row[1])
    extra = {}
    if board.get("competitor_of"):
        extra = {"performance": competitor_signals.report(connection, board_id, board),
                 "auction_context": competitor_signals.auction_history(connection, board_id, board)}
        extra["creative_changes"] = creative_history.summary(extra["performance"])
        pending = [key for key, signal in extra["performance"].items()
                   if not signal.get("assessment") or signal["assessment"]["needs_review"]]
        if pending:
            extra["assessment_needed"] = pending
    elif names := _provider_campaign_names(connection, board_id, board):
        extra["provider_campaign_names"] = names
    issues = {item["id"]: message for item in board["items"]
              if not board.get("competitor_of") and item["status"] != "ran"
              and (message := audience_rules.issue(item))}
    if not board.get("competitor_of") and (issue := campaign_research.board_issue(connection, board_id)):
        extra["research_issue"] = issue
    if issues:
        extra["targeting_issues"] = issues
    from .campaign_pages import describe, results
    if landing := describe(board_id, board):
        extra["landing"] = dict(landing, tracking=results(connection, board_id, row[0]))
    return {"board_id": board_id, "revision": row[0], "board": board, **extra,
            "media": {media_id: _find_media(connection, media_id) for media_id in _media_ids(board)}}


def _write(connection: sqlite3.Connection, board_id: str, board: dict) -> dict[str, Any]:
    for media_id in _media_ids(board):
        if _find_media(connection, media_id) is None:
            raise DraftError(f"Import the image or video before adding it to the campaign: {media_id}")
    competitor_signals.save(connection, board_id, board)
    board["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    connection.execute(
        "INSERT INTO boards VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET revision = excluded.revision, board = excluded.board",
        (board_id, uuid4().hex, json.dumps(board, ensure_ascii=False)),
    )
    return _read(connection, board_id)


def _current(connection: sqlite3.Connection, board_id: str, expected_revision: str | None) -> dict:
    connection.execute("BEGIN IMMEDIATE")
    current = _read(connection, board_id)
    if current["revision"] != expected_revision:
        raise BoardChanged("The campaign changed. Read its current revision before editing.")
    return current["board"]


def save_creative_board(board: Board, board_id: str | None = None, expected_revision: str | None = None,
                        research_run_id: str | None = None) -> dict[str, Any]:
    """Save a campaign: its name, graphics and copy, with each graphic shown in its placement.

    For a new board outside the original session, supply its research_run_id and website
    as landing_page.site. Edits retain the existing research automatically.
    Create the campaign as soon as its topic is known, with a name and no items, so it appears
    in the user's list of campaigns. That needs no creative references. Keep one board ID for
    the whole campaign and add to it. Save the first picture here too, and give the link from
    open_creative_board instead of opening or showing only the file.

    Import images with upload_ad_image or campaign-mcp import-ad-image, and videos with
    campaign-mcp import-ad-video. The same image ID works in prepare_ad. To revise a campaign,
    supply its ID, its current revision and the item IDs from get_creative_board. Items the
    change leaves as shown keep the user's decision; changed items return to proposed.
    Include only the platforms and formats the user plans to launch. A skipped item stays
    skipped, even when left out here, until the user adds it back on the page.
    Approving an item approves the creative only. It never creates an ad.

    To show ads that already ran, save them as a campaign of their own and give each item its
    result. Use the words and pictures that ran, unchanged. These need no creative references
    and no review, so do not call wait_for_board_review. The same goes for a competitor's ads,
    saved on one board per competitor with competitor_of and competitor_domain. Preserve
    library_id, source_url and market. Copy the verified signals list from each lookup.
    For every competitor ad you analyze, include your assessment alongside its signals.
    Existing assessments are in performance[item_id].assessment. Reassess from current
    observations. Omit assessment on unrelated edits to preserve its original date.
    For competitor discovery, pass verified batches through review_competitor_sample before saving.
    Save new creative variations with the same creative_family and distinct verified library IDs.
    Existing competitor ads omitted from a refresh are retained. Missing results never mean dropped.
    Review creative_changes and performance[item_id].creative after saving.
    Weekly monitoring tracks saved competitor items. For new observations on an existing
    board use record_competitor_signals. Exclude competitor evidence from sales decisions.
    """
    if (board_id is None) != (expected_revision is None):
        raise DraftError("Supply both the board ID and expected revision when editing a campaign.")
    proposed = board.model_dump(mode="json")
    bound = None
    if research_run_id and (board_id or proposed["competitor_of"]):
        raise DraftError("Only specify research_run_id when creating a new campaign.")
    if not proposed["competitor_of"]:
        bound = campaign_research._bound()
        if research_run_id:
            site = (proposed["landing_page"] or {}).get("site") or proposed["brand"]
            bound = (campaign_research._domain(site), research_run_id)
        if not board_id and bound and bound[0] and not (proposed["landing_page"] or {}).get("site"):
            proposed["landing_page"] = {**(proposed["landing_page"] or {}), "site": bound[0]}
    if unknown := {item["placement"] for item in proposed["items"]} - _placements().keys():
        raise DraftError(f"Use placement keys from list_placements. Unknown: {', '.join(sorted(unknown))}")
    for item in proposed["items"]:
        item["media_ids"] = [_copy_media(media) if media.startswith("https://") else media for media in item["media_ids"]]
    with _database() as connection:
        previous, earlier = {}, None
        if board_id is not None:
            earlier = _current(connection, board_id, expected_revision)
            previous = {item["id"]: item for item in earlier["items"]}
            if "landing_page" not in board.model_fields_set and earlier.get("landing_page"):
                proposed["landing_page"] = earlier["landing_page"]
            if earlier.get("competitor_of") and "competitor_domain" not in board.model_fields_set:
                proposed["competitor_domain"] = earlier.get("competitor_domain", "")
        refreshing = bool(earlier and proposed["competitor_of"] and all(
            proposed[k] == earlier.get(k) for k in ("competitor_of", "brand")
        ))
        # Retain ads omitted by a partial search, matching repeated library IDs.
        known = {}
        if refreshing:
            for old in previous.values():
                identity, _, key = competitor_signals.identify(earlier, old)
                if key:
                    known[identity] = old["id"]
        for original, item in zip(board.items, proposed["items"]):
            if refreshing and not item["id"]:
                identity, _, _ = competitor_signals.identify(proposed, item)
                item["id"] = known.get(identity)
            before = previous.pop(item["id"], None)
            # The account is selected through the authenticated board, never imported from copy.
            if before and before.get("x_account") and before["placement"] == item["placement"] == "x_post" and not proposed["competitor_of"]:
                item["x_account"] = before["x_account"]
            for key in ("spend", "targeting"):
                if before and before["placement"] == item["placement"] and key not in original.model_fields_set and not item["result"]:
                    item[key] = before.get(key)
                if not item.get(key):
                    item.pop(key, None)
                elif proposed["competitor_of"]:
                    raise DraftError("Competitor ads are read only.")
            _check_targeting(item)
            _check_spend(item)
            if before is None:
                item["id"] = uuid4().hex[:12]
            if proposed["competitor_of"]:
                if before and before.get("source_url") == item.get("source_url") and before["placement"] == item["placement"]:
                    for field in ("market", "library_id", "x_user_id"):
                        if field not in original.model_fields_set:
                            item[field] = before.get(field, "")
                if before and refreshing and competitor_signals.identify(earlier, before)[0] == competitor_signals.identify(proposed, item)[0]:
                    for field in ("creative_family", "media_ids", "text", "result", "source_url"):
                        if field not in original.model_fields_set and field in before:
                            item[field] = before[field]
                item.update(status="ran", note="", user_edited=[])
            elif before and (before["status"] == "skipped" or _shown(earlier, before) == _shown(proposed, item)):
                item.update({key: before[key] for key in ("status", "note", "user_edited")})
                if before.get("performance_report") and before["status"] == "ran":
                    item["performance_report"] = before["performance_report"]
            else:
                item.update(status="ran" if item["result"] or proposed["competitor_of"] else "proposed", note="", user_edited=[])
        proposed["items"] += [item for item in previous.values() if refreshing or item["status"] == "skipped"]
        key = board_id or uuid4().hex
        if not board_id and not proposed["competitor_of"] and bound and bound[0]:
            connection.execute("BEGIN IMMEDIATE")
            campaign_research.attach(connection, key, proposed, campaign_research._load(connection, *bound))
        return _write(connection, key, proposed)


def get_creative_board(board_id: str | None = None) -> dict[str, Any]:
    """Read a campaign with the user's decision, note and edits for each item.

    Generated campaigns have kind=proposal. Read campaign for copy, landing page, evidence and
    status. Approval of copy does not authorize launch. For regular creative campaigns,
    each item's status is proposed, approved, changes_requested, skipped or ran, and user_edited
    lists the fields the user changed on the page. Skipped means the user is not launching that
    placement. Ran means the item shows a past ad. Omit the ID to list the latest campaigns
    and, apart from them, the boards of competitors' ads. When doing competition
    analysis, weigh creative.durations alongside versions, reuse_counts, reuse and
    weekly changes. Read creative.peer_comparisons for impressions, longevity and
    frequency versus the same advertiser’s other ads. Check peer_gap if absent.
    Distinguish provider dates from sample sightings. Review
    performance and finish assessment_needed items with
    record_competitor_signals. A simple request to view a board needs no writes.
    """
    if board_id is not None:
        with _database() as connection:
            if connection.execute("SELECT 1 FROM boards WHERE id=?", (board_id,)).fetchone():
                return _read(connection, board_id)
        from . import autopilot
        return autopilot.campaign_detail(board_id)
    campaigns = list_campaigns()
    return {"boards": [one for one in campaigns if not one["competitor_of"]][:20],
            "competitor_boards": [one for one in campaigns if one["competitor_of"]]}


def list_campaigns() -> list[dict[str, Any]]:
    """Summarize every campaign, the newest first."""
    campaigns = []
    with _database() as connection:
        for found, board in connection.execute("SELECT id, board FROM boards ORDER BY rowid DESC"):
            board = json.loads(board)
            launching = [item for item in board["items"] if item["status"] != "skipped"]
            count = {status: sum(item["status"] == status for item in launching)
                     for status in ("proposed", "changes_requested", "approved", "ran")}
            media = dict.fromkeys(media_id for item in launching for media_id in item["media_ids"])
            extra = {}
            if board.get("competitor_of"):
                performance = competitor_signals.report(connection, found, board)
                evidence = performance.values()
                changes = creative_history.summary(performance)
                extra["creative_counts"] = {k: len(v) for k, v in changes.items()}
                extra["with_signals"] = sum(bool(r["history"]) for r in evidence)
                extra["latest_signal"] = max((r["history"][0]["date"] for r in evidence if r["history"]), default="")
            status = ("draft" if not launching else "past" if count["ran"] == len(launching)
                      else "changes" if count["changes_requested"] else "review" if count["proposed"] else "approved")
            if status == "past" and not board.get("competitor_of"):
                extra["results"] = [item["result"] for item in launching if item.get("result")]
            campaigns.append({"board_id": found, "status": status, **extra, "brand": board["brand"], "name": board["name"],
                              "competitor_of": board.get("competitor_of", ""), "items": len(launching), **count,
                              "hooks": sorted({item["hook"] for item in board["items"] if item.get("hook")}),
                              "platforms": list(dict.fromkeys(_placements()[item["placement"]]["platform"] for item in launching)),
                              "media": [{"id": media_id, **(_find_media(connection, media_id) or {})} for media_id in [*media][:3]],
                              "updated_at": board.get("updated_at", "")})
    from . import autopilot
    proposals = list(autopilot.campaign_rows())
    if proposals:
        campaigns.extend(proposals)
        campaigns.sort(key=lambda c: c["updated_at"], reverse=True)
    return campaigns


def rename(board_id: str, name: str) -> dict[str, Any]:
    """Save the user's own name for a campaign."""
    with _database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute("SELECT 1 FROM boards WHERE id=?", (board_id,)).fetchone():
            board = _read(connection, board_id)["board"]
            return _write(connection, board_id, {**board, "name": name})
    from . import autopilot
    return autopilot.campaign_detail(board_id, rename=name)


async def wait_for_board_review(board_id: str) -> dict[str, Any]:
    """Wait while the user reviews a campaign, so the work continues without a message from them.

    Call this right after giving the user the link. finished is true once every placement they are
    launching is approved or has changes requested, and the board comes with it. One call waits under
    a minute: while finished is false, call again without writing to the user. After about 30 calls,
    stop and ask them to say when they are done. A finished review is not always an approval, so read
    each item's status.
    """
    until = time.monotonic() + REVIEW_WAIT_SECONDS
    while True:
        found = await asyncio.to_thread(get_creative_board, board_id)
        launching = [item for item in found["board"]["items"] if item["status"] != "skipped"]
        if found.get("kind") == "proposal":
            launching = [found["campaign"]]
        waiting = sum(item["status"] in ("proposed", "review", "ready") for item in launching)
        if launching and not waiting:
            return {"finished": True, **found}
        if time.monotonic() >= until:
            return {"finished": False, "to_review": waiting}
        await asyncio.sleep(1)


def set_target(board_id: str, expected_revision: str, url: str) -> dict[str, Any]:
    """Change the shared landing page without reusing an earlier creative approval."""
    from .campaign_pages import describe
    from urllib.parse import urlsplit

    with _database() as connection:
        board = _current(connection, board_id, expected_revision)
        editable = [i for i in board["items"] if i["status"] not in {"skipped", "ran"}]
        if board.get("competitor_of") or not editable:
            raise DraftError("Choose an editable campaign.")
        site = (board.get("landing_page") or {}).get("site")
        try:
            clean = landing_pages.destination(url.strip(), site)
            host = urlsplit(clean).hostname
            if not host or "." not in host or host.endswith(".local"):
                raise ValueError
        except ValueError as error:
            raise DraftError("Enter an HTTPS URL for the campaign website without query parameters or fragments.") from error
        old = describe(board_id, board)
        if old and old["mode"] == "reuse":
            if old["public_url"] == clean:
                return _read(connection, board_id)
            # Keep previously reviewed per-ad tags when only the page path changes.
            query = urlsplit(board["destination_url"]).query
            if query:
                clean += "?" + query
        board["destination_url"] = clean
        if describe(board_id, board)["mode"] != "reuse":
            raise DraftError("Use a URL on the campaign website.")
        for item in editable:
            item.update(status="proposed", note="", user_edited=sorted(set(item["user_edited"]) | {"destination_url"}))
        return _write(connection, board_id, board)


def edit_item(board_id: str, item_id: str, expected_revision: str, *, text: BoardText | None = None,
              media_ids: list[str] | None = None, spend: SpendPlan | None = None, clear_spend: bool = False,
              targeting: AudiencePlan | None = None) -> dict[str, Any]:
    """Apply the user's own change from the page. The item needs a new decision afterwards."""
    with _database() as connection:
        board = _current(connection, board_id, expected_revision)
        item = _item(board, item_id)
        before = _shown(board, item)
        edited = set(item["user_edited"])
        if targeting is not None:
            item["targeting"] = targeting.model_dump()
            _check_targeting(item)
            edited.add("targeting")
        if spend or clear_spend:
            if board.get("competitor_of") or item["status"] == "ran" or (spend and clear_spend):
                raise DraftError("Choose a single budget change for an editable placement.")
            if spend:
                item["spend"] = spend.model_dump(mode="json")
                _check_spend(item)
            else:
                item.pop("spend", None)
            edited.add("spend")
        if text:
            item["text"].update(text)
            edited |= text.keys()
        if media_ids is not None and media_ids != item["media_ids"]:
            item["media_ids"] = media_ids
            edited.add("media")
        if _shown(board, item) == before:
            return _read(connection, board_id)
        item.update(status="proposed", note="", user_edited=sorted(edited))
        return _write(connection, board_id, board)


def decide(board_id: str, expected_revision: str, item_ids: list[str], status: Decision, note: str = "") -> dict[str, Any]:
    """Record the user's decision on the exact items they saw."""
    with _database() as connection:
        board = _current(connection, board_id, expected_revision)
        items = [_item(board, item_id) for item_id in item_ids]
        if status == "approved" and not board.get("competitor_of"):
            if issue := campaign_research.board_issue(connection, board_id):
                raise DraftError(issue)
            for item in items:
                if message := audience_rules.issue(item):
                    raise DraftError(f"Check targeting for {_placements()[item['placement']]['name']}. {message}")
        for item in items:
            item.update(status=status, note=note)
        return _write(connection, board_id, board)


def _item(board: dict, item_id: str) -> dict:
    for item in board["items"]:
        if item["id"] == item_id:
            if item["status"] == "ran":
                raise DraftError("This ad already ran, so it cannot be changed here.")
            return item
    raise DraftError("This item is no longer in the campaign.")
