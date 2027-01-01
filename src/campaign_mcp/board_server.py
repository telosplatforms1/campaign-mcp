"""A web page on this computer that lists campaigns and shows their previews."""

import asyncio
import secrets
import socket
import threading
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

import uvicorn
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import campaign_pages, board_connectors, board_inbox, board_research, boards, connector_guides, strong_ads
from . import ad_translation, board_instagram, competitor_tracking, community
from . import targeting_options, manual_launch, board_delivery, board_archive, board_live
from .drafts import DraftError
from .welcome import Welcome

PAGE = Path(__file__).with_name("board")
COOKIE = "creative_board"
HEADERS = {
    b"content-security-policy": b"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                b"img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; font-src 'self'; "
                                b"base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    b"referrer-policy": b"no-referrer",
    b"x-content-type-options": b"nosniff",
}


class Translation(BaseModel):
    expected_revision: str
    client: str


class TargetChange(BaseModel):
    expected_revision: str
    url: str = Field(min_length=1, max_length=2048)


class ItemChange(BaseModel):
    targeting: boards.AudiencePlan | None = None
    spend: boards.SpendPlan | None = None
    expected_revision: str
    text: boards.BoardText | None = None
    media_ids: list[str] | None = None


class ItemDecision(BaseModel):
    expected_revision: str
    item_ids: list[str] = Field(min_length=1)
    status: boards.Decision
    note: str = Field(default="", max_length=2000)


class NewName(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class LocalOnly:
    """Admit only this computer's browser after it opens the private link."""

    def __init__(self, app, token: str):
        self.app, self.token = app, token

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)

        async def send_private(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message["headers"], *HEADERS.items()]
                if b"cache-control" not in dict(message["headers"]):
                    message["headers"].append((b"cache-control", b"no-store"))
            await send(message)

        response = self._refuse(request)
        return await (response or self.app)(scope, receive, send_private)

    def _refuse(self, request: Request) -> Response | None:
        host, origin = request.headers.get("host", ""), request.headers.get("origin")
        # A site that points its own domain at this computer still sends its own name here.
        if urlsplit(f"//{host}").hostname not in {"127.0.0.1", "localhost"}:
            return JSONResponse({"error": "Open this page on the computer that runs it."}, 421)
        if request.method not in {"GET", "HEAD"} and origin != f"http://{host}":
            return JSONResponse({"error": "This request came from another site."}, 403)
        if secrets.compare_digest(request.query_params.get("key", "").encode(), self.token.encode()):
            response = RedirectResponse(request.url.path, 303)
            # Cookies are shared by every port on this computer, so the name carries this one. Lax, because
            # browsers drop a strict cookie from the redirect when the link was opened from another site.
            response.set_cookie(self._cookie(request), self.token, httponly=True, samesite="lax", path="/")
            return response
        if not secrets.compare_digest(request.cookies.get(self._cookie(request), "").encode(), self.token.encode()):
            return JSONResponse({"error": "Open this page from the link in your conversation."}, 403)
        return None

    @staticmethod
    def _cookie(request: Request) -> str:
        return f"{COOKIE}_{request.url.port or 80}"


def _json(function):
    async def endpoint(request: Request) -> Response:
        try:
            return JSONResponse(await function(request))
        except boards.BoardChanged as error:
            return JSONResponse({"error": str(error)}, 409)
        except DraftError as error:
            return JSONResponse({"error": str(error)}, 400)
        except ValidationError:
            return JSONResponse({"error": "The page sent a change that cannot be read. Reload the page."}, 400)
    return endpoint


async def _list_campaigns(request: Request) -> dict[str, Any]:
    return {"campaigns": await run_in_threadpool(boards.list_campaigns)}


async def _read_board(request: Request) -> dict[str, Any]:
    if request.path_params["board_id"] == strong_ads.VIEW_ID:
        return await run_in_threadpool(strong_ads.board_view)
    data = await run_in_threadpool(boards.get_creative_board, request.path_params["board_id"])
    if data.get("board") and (launches := await run_in_threadpool(board_live.launched, data)):
        data["launches"] = launches
    return data


async def _rename(request: Request) -> dict[str, Any]:
    change = NewName.model_validate_json(await request.body())
    return await run_in_threadpool(boards.rename, request.path_params["board_id"], change.name)


async def _target(request: Request) -> dict[str, Any]:
    change = TargetChange.model_validate_json(await request.body())
    return await run_in_threadpool(boards.set_target, request.path_params["board_id"], change.expected_revision, change.url)


async def _edit_item(request: Request) -> dict[str, Any]:
    change = ItemChange.model_validate_json(await request.body())
    return await run_in_threadpool(boards.edit_item, request.path_params["board_id"], request.path_params["item_id"],
                                   change.expected_revision, targeting=change.targeting, text=change.text, media_ids=change.media_ids, spend=change.spend,
                                   clear_spend="spend" in change.model_fields_set and change.spend is None)


async def _decide(request: Request) -> dict[str, Any]:
    decision = ItemDecision.model_validate_json(await request.body())
    return await run_in_threadpool(boards.decide, request.path_params["board_id"], decision.expected_revision,
                                   decision.item_ids, decision.status, decision.note)


async def _add_media(request: Request) -> dict[str, str]:
    size = 0
    with boards.incoming_media() as (file, path):
        async for chunk in request.stream():
            size += len(chunk)
            if size > boards.MAX_VIDEO_BYTES:
                raise DraftError("Use a file of 200 MiB or smaller.")
            await run_in_threadpool(file.write, chunk)
        file.flush()
        return await run_in_threadpool(boards.keep_media, path)


async def _read_media(request: Request) -> Response:
    try:
        content_type, media = await run_in_threadpool(boards.read_media, request.path_params["media_id"])
    except DraftError as error:
        return JSONResponse({"error": str(error)}, 404)
    headers = {"cache-control": "private, max-age=31536000, immutable"}  # The ID is the file's own hash.
    if isinstance(media, Path):
        return FileResponse(media, media_type=content_type, headers=headers)
    return Response(media, media_type=content_type, headers=headers)


async def _page(request: Request) -> Response:
    return FileResponse(PAGE / "index.html")


async def _refresh_competitors() -> dict[str, Any]:
    try:
        results = await competitor_tracking.due(force=True)
    except Exception:
        return {"status": "failed"}
    checks = [check for board in results for check in board.get("checks", [])]
    return {"status": "complete", "checked": len(checks),
            "observations": sum(check["observations"] for check in checks),
            "failed_boards": sum("gap" in board for board in results)}


def create_app(token: str, *, haro_topics=(), welcome=None) -> LocalOnly:
    refresh_task: asyncio.Task | None = None

    clients = ad_translation.clients()
    translating = asyncio.Lock()

    async def placements(request: Request):
        return dict(boards.list_placements(), translation_clients=clients, spend_plans=True, spend_schedules=True, immediate_start=True, provider_drafts=await run_in_threadpool(board_delivery.capabilities), country_codes=boards.COUNTRY_CODES,
                    targeting_defaults={"linkedin": {"staffCountRanges": targeting_options.linkedin_sizes()}})

    async def translate(request: Request):
        change = Translation.model_validate_json(await request.body())
        if change.client not in clients:
            raise DraftError("Choose a supported local agent.")
        if translating.locked():
            raise DraftError("Another ad is being translated. Try again shortly.")
        async with translating:
            data = await _read_board(request)
            if data.get("revision") != change.expected_revision:
                raise boards.BoardChanged("The ad changed. Reload before translating.")
            return await run_in_threadpool(ad_translation.translate, data, request.path_params["item_id"], change.client)

    async def competitor_refresh(request: Request) -> Response:
        nonlocal refresh_task
        if request.method == "POST" and (refresh_task is None or refresh_task.done()):
            refresh_task = asyncio.create_task(_refresh_competitors())
        if refresh_task is None:
            return JSONResponse({"status": "idle"})
        if not refresh_task.done():
            return JSONResponse({"status": "running"}, status_code=202 if request.method == "POST" else 200)
        return JSONResponse(refresh_task.result())

    return LocalOnly(Starlette(lifespan=board_archive.lifespan, routes=[
        Route("/", _page),
        (welcome or Welcome()).route(),
        Route("/campaigns", _page),
        Route("/autopilot", lambda request: RedirectResponse("/campaigns", 303)),
        Route("/haro/", _page),
        Route("/community", _page),
        Route("/api/community", _json(community.handle), methods=["GET", "POST"]),
        board_inbox.routes(haro_topics),
        *board_research.routes(_page),
        *board_connectors.routes(_page),
        Route("/campaigns/{board_id}", _page),
        Route("/campaigns/{board_id}/landing", campaign_pages.serve),
        Route("/campaigns/{board_id}/landing.zip", campaign_pages.serve),
        Route("/api/targeting", _json(targeting_options.handle), methods=["POST"]),
        Route("/api/placements", _json(placements)),
        Route("/api/competitor-refresh", competitor_refresh, methods=["GET", "POST"]),
        Route("/api/campaigns", _json(_list_campaigns)),
        Route("/api/campaigns/{board_id}", _json(_read_board)),
        Route("/api/campaigns/{board_id}", _json(_rename), methods=["PATCH"]),
        Route("/api/campaigns/{board_id}/target", _json(_target), methods=["PATCH"]),
        Route("/api/campaigns/{board_id}/manual-review", _json(manual_launch.handle), methods=["POST"]),
        Route("/api/campaigns/{board_id}/delivery", _json(board_live.handle), methods=["POST"]),
        Route("/api/campaigns/{board_id}/provider-draft", _json(board_delivery.handle), methods=["POST"]),
        Route("/api/campaigns/{board_id}/instagram", _json(board_instagram.handle), methods=["POST"]),
        Route("/api/campaigns/{board_id}/decision", _json(_decide), methods=["POST"]),
        Route("/api/campaigns/{board_id}/items/{item_id}/translate", _json(translate), methods=["POST"]),
        Route("/api/campaigns/{board_id}/items/{item_id}", _json(_edit_item), methods=["PATCH"]),
        Route("/api/media", _json(_add_media), methods=["POST"]),
        Route("/api/media/{media_id}", _read_media),
        Mount("/assets", StaticFiles(directory=PAGE)),
    ]), token)


class BoardServer:
    """Serve the page on a free local port."""

    def __init__(self, *, haro_topics=()):
        self.token = secrets.token_urlsafe(32)
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.welcome = Welcome()
        app = create_app(self.token, haro_topics=haro_topics, welcome=self.welcome)
        self.server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_config=None, log_level="warning"))

    def link(self, board_id: str | None = None, *, approach: connector_guides.Approach | None = None) -> str:
        if approach is not None and (board_id or approach not in ("telos", "open_source")):
            raise ValueError("Choose a campaign or one supported Connectors tab.")
        if approach:
            return f"http://127.0.0.1:{self.socket.getsockname()[1]}/connectors?key={self.token}#{approach}"
        path = f"/campaigns/{board_id}" if board_id else "/"
        return f"http://127.0.0.1:{self.socket.getsockname()[1]}{path}?key={self.token}"

    def welcome_link(self, session: str) -> str:
        return f"http://127.0.0.1:{self.socket.getsockname()[1]}/welcome/{session}?key={self.token}"

    def run(self) -> None:
        self.server.run(sockets=[self.socket])


_running: BoardServer | None = None
_starting = threading.Lock()


def open_creative_board(board_id: str | None = None,
                        approach: connector_guides.Approach | None = None) -> dict[str, str]:
    """Get a private link on this computer. For Connectors supply approach=telos or open_source
    without a board_id to open that setup tab. A board_id always opens the requested campaign.
    Only an explicit user action starts consent.
    Omit both arguments for the Distribution Factory dashboard, which opens on the Ad performance overview.
    Share this private URL in chat when the onboarding report is complete.

    Use board_id="likely-strong" for the read-only gallery across all competitors.
    Give the user the link. From the sidebar, choose Campaigns to open or rename a campaign
    or HARO inbox to review journalist requests privately.
    A campaign's page shows each graphic as its platform would, including
    text that is cut off and pictures that are cropped. The user can edit copy, swap media,
    approve each item and skip platforms or formats they are not launching. Then call
    wait_for_board_review to continue when they finish. Ads that already ran are shown with
    their results and need no review. The link works while this server is running.
    """
    if board_id:
        approach = None
    name = "Ad performance"
    if board_id:
        name = "Strong ads" if board_id == strong_ads.VIEW_ID else boards.get_creative_board(board_id)["board"]["name"]
    if approach:
        name = "Connectors → " + ("Telos" if approach == "telos" else "Open source")
    return {"url": running_board().link(board_id, approach=approach), "name": name}


def running_board() -> BoardServer:
    global _running
    with _starting:
        if _running is None:
            from .worker_lifecycle import pin
            pin()
            _running = BoardServer()
            threading.Thread(target=_running.run, name="creative-board", daemon=True).start()
    return _running
