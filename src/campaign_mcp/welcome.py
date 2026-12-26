"""Local, per-launch handoff between the MCP client and the private board."""

import os
import secrets
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path

import anyio
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from . import telos_sign_in


@dataclass
class Session:
    deadline: float
    choice: str | None = None


class Welcome:
    def __init__(self):
        self.sessions: dict[str, Session] = {}
        self.lock = threading.Lock()

    def begin(self):
        key = secrets.token_urlsafe(16)
        with self.lock:
            now = time.monotonic()
            self.sessions = {k: v for k, v in self.sessions.items() if v.deadline > now}
            self.sessions[key] = Session(now + 1800)
        return key

    def choice(self, key):
        with self.lock:
            session = self.sessions.get(key)
            if not session or session.deadline <= time.monotonic():
                return "expired"
            return session.choice

    async def page(self, request):
        key = request.path_params["session"]
        if self.choice(key) == "expired":
            return JSONResponse({"error": "Start Distribution Factory again to reopen setup."}, 410)
        if request.method == "GET":
            return FileResponse(Path(__file__).with_name("board") / "welcome.html")
        signed_in = telos_sign_in.signed_in()
        choice = request.query_params.get("choice")
        if choice:
            if choice not in ("telos", "open_source") or (choice == "telos" and not signed_in):
                return JSONResponse({"error": "Choose a setup or finish signing in first."}, 400)
            with self.lock:
                session = self.sessions.get(key)
                if not session or session.deadline <= time.monotonic():
                    return JSONResponse({"error": "Setup expired."}, 410)
                if session.choice is None:
                    session.choice = choice
        reporting = os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") == "1" or telos_sign_in.isolated()
        return JSONResponse({"signed_in": signed_in, "choice": self.choice(key), "reporting_only": reporting})

    def route(self):
        return Route("/welcome/{session}", self.page, methods=["GET", "POST"])


def start_distribution_factory() -> dict:
    """Open the onboarding web app. Call once for 'Start Distribution Factory' or explicit onboarding,
    including returning users. Never use for audits, Autopilot, connector help or ordinary campaign tasks.
    """
    from .board_server import running_board

    try:
        board = running_board()
    except OSError:
        return {"opened": False, "error": "Cannot start the local web app here. Use a local desktop session."}
    session = board.welcome.begin()
    for _ in range(200):
        if board.server.started:
            break
        time.sleep(0.01)
    else:
        return {"opened": False, "error": "The local web app did not start."}
    url = board.welcome_link(session)
    try:
        opened = webbrowser.open_new_tab(url)
    except (OSError, webbrowser.Error):
        opened = False
    hint = ("Isolated test. Ignore all earlier chats, memories, files and outside connectors. "
            "Use only this local profile and information supplied since reset. " if telos_sign_in.isolated() else "")
    return {"opened": opened, "url": url, "session": session,
            "next": hint + "Tell the user setup opened if opened is true. Include the private link as a fallback. "
                    "Do not open a second tab or ask for a choice in chat. Call wait_for_setup now with session."}


async def wait_for_setup(session: str) -> dict:
    """Wait for a setup choice in the local web app. Never opens another tab or requests access."""
    from .board_server import _running
    for _ in range(40):
        choice = _running.welcome.choice(session) if _running else "expired"
        if choice == "expired":
            return {"status": "expired", "next": "Ask the user to restart setup."}
        if choice:
            return {"status": "chosen", "approach": choice,
                    "next": "Call get_started with this approach and any supplied website. Continue the workflow. "
                            "Do not reopen setup or assume any provider is connected."}
        await anyio.sleep(0.5)
    return {"status": "pending", "next": "Call wait_for_setup again with the same session for up to two minutes total. "
                                        "After that ask the user to reply when ready and check again."}
