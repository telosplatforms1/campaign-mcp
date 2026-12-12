"""Creative boards: campaign graphics shown in each platform's placement for review."""

import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from . import drafts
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
    """The board has a newer revision than the one being edited."""


class BoardItem(BaseModel):
    id: str | None = Field(default=None, description="Keep the ID from get_creative_board when revising an item. Omit it for a new item.")
    placement: str = Field(description="A placement key from list_placements.")
    media_ids: list[str] = Field(default_factory=list, description="Image or video IDs in display order. Slides use several.")
    text: BoardText = Field(default_factory=dict, description="Text for this item only, by the placement's field names. Omit a field to use the board's text.")


class Board(BaseModel):
    brand: str = Field(description="Name shown as the account on every mockup.")
    name: str = Field(description="Campaign name.")
    destination_url: str
    handle: str = ""
    avatar_id: str | None = Field(default=None, description="Image ID of the logo or profile picture.")
    text: BoardText = Field(default_factory=dict, description="Text shared by every placement, by field name from list_placements.")
    items: list[BoardItem] = Field(min_length=1)


@cache
def _placements() -> dict[str, dict]:
    return {item["key"]: item for item in json.loads(files(__package__).joinpath("placements.json").read_text())}


def list_placements() -> dict[str, Any]:
    """List every placement a creative board can show, with the platform's published limits.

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
    return [item["placement"], item["media_ids"], {field: text[field] for field in fields if field in text},
            board["brand"], board["handle"], board["avatar_id"], board["destination_url"]]


def _media_ids(board: dict) -> list[str]:
    used = {media_id for item in board["items"] for media_id in item["media_ids"]}
    return sorted(used | ({board["avatar_id"]} if board["avatar_id"] else set()))


def _read(connection: sqlite3.Connection, board_id: str) -> dict[str, Any]:
    row = connection.execute("SELECT revision, board FROM boards WHERE id = ?", (board_id,)).fetchone()
    if row is None:
        raise DraftError("Creative board not found.")
    board = json.loads(row[1])
    return {"board_id": board_id, "revision": row[0], "board": board,
            "media": {media_id: _find_media(connection, media_id) for media_id in _media_ids(board)}}


def _write(connection: sqlite3.Connection, board_id: str, board: dict) -> dict[str, Any]:
    for media_id in _media_ids(board):
        if _find_media(connection, media_id) is None:
            raise DraftError(f"Import the image or video before adding it to the board: {media_id}")
    connection.execute(
        "INSERT INTO boards VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET revision = excluded.revision, board = excluded.board",
        (board_id, uuid4().hex, json.dumps(board, ensure_ascii=False)),
    )
    return _read(connection, board_id)


def _current(connection: sqlite3.Connection, board_id: str, expected_revision: str | None) -> dict:
    connection.execute("BEGIN IMMEDIATE")
    current = _read(connection, board_id)
    if current["revision"] != expected_revision:
        raise BoardChanged("The board changed. Read its current revision before editing.")
    return current["board"]


def save_creative_board(board: Board, board_id: str | None = None, expected_revision: str | None = None) -> dict[str, Any]:
    """Save the campaign's graphics and copy as a board that shows each one in its placement.

    Import images with upload_ad_image or campaign-mcp import-ad-image, and videos with
    campaign-mcp import-ad-video. The same image ID works in prepare_ad. To revise a board,
    supply its ID, its current revision and the item IDs from get_creative_board. Items the
    change leaves as shown keep the user's decision; changed items return to proposed.
    Include only the platforms and formats the user plans to launch. A skipped item stays
    skipped, even when left out here, until the user adds it back on the page.
    Approving an item approves the creative only. It never creates an ad.
    """
    if (board_id is None) != (expected_revision is None):
        raise DraftError("Supply both the board ID and expected revision when editing a board.")
    proposed = board.model_dump(mode="json")
    if unknown := {item["placement"] for item in proposed["items"]} - _placements().keys():
        raise DraftError(f"Use placement keys from list_placements. Unknown: {', '.join(sorted(unknown))}")
    with _database() as connection:
        previous, earlier = {}, None
        if board_id is not None:
            earlier = _current(connection, board_id, expected_revision)
            previous = {item["id"]: item for item in earlier["items"]}
        for item in proposed["items"]:
            before = previous.pop(item["id"], None)
            if before is None:
                item["id"] = uuid4().hex[:12]
            if before and (before["status"] == "skipped" or _shown(earlier, before) == _shown(proposed, item)):
                item.update({key: before[key] for key in ("status", "note", "user_edited")})
            else:
                item.update(status="proposed", note="", user_edited=[])
        proposed["items"] += [item for item in previous.values() if item["status"] == "skipped"]
        return _write(connection, board_id or uuid4().hex, proposed)


def get_creative_board(board_id: str | None = None) -> dict[str, Any]:
    """Read a creative board with the user's decision, note and edits for each item.

    Each item's status is proposed, approved, changes_requested or skipped, and user_edited
    lists the fields the user changed on the page. Skipped means the user is not launching that
    placement. Omit the ID to list the latest boards.
    """
    with _database() as connection:
        if board_id is not None:
            return _read(connection, board_id)
        boards = []
        for found, board in connection.execute("SELECT id, board FROM boards ORDER BY rowid DESC LIMIT 20"):
            board = json.loads(board)
            launching = [item for item in board["items"] if item["status"] != "skipped"]
            boards.append({"board_id": found, "brand": board["brand"], "name": board["name"], "items": len(launching),
                           "approved": sum(item["status"] == "approved" for item in launching)})
        return {"boards": boards}


async def wait_for_board_review(board_id: str) -> dict[str, Any]:
    """Wait while the user reviews a creative board, so the work continues without a message from them.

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
        waiting = sum(item["status"] == "proposed" for item in launching)
        if launching and not waiting:
            return {"finished": True, **found}
        if time.monotonic() >= until:
            return {"finished": False, "to_review": waiting}
        await asyncio.sleep(1)


def edit_item(board_id: str, item_id: str, expected_revision: str, *, text: BoardText | None = None,
              media_ids: list[str] | None = None) -> dict[str, Any]:
    """Apply the user's own change from the page. The item needs a new decision afterwards."""
    with _database() as connection:
        board = _current(connection, board_id, expected_revision)
        item = _item(board, item_id)
        before = _shown(board, item)
        edited = set(item["user_edited"])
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
        for item_id in item_ids:
            _item(board, item_id).update(status=status, note=note)
        return _write(connection, board_id, board)


def _item(board: dict, item_id: str) -> dict:
    for item in board["items"]:
        if item["id"] == item_id:
            return item
    raise DraftError("This item is no longer on the board.")
