"""Telos credentials for local Distribution Factory requests."""

import hashlib
import json
import os
from pathlib import Path
import stat
import sys
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from .credential_context import uses_reporting_grants
from .storage import sandbox_file

DEFAULT_ORIGIN = "https://app.telosplatforms.com"
API_ORIGIN = "https://api.telosplatforms.com"
KEY_ENV = "CAMPAIGN_MCP_TELOS_API_KEY"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _cli_root() -> Path:
    # Match the Telos CLI's per-origin cache without running a shell or opening a browser.
    if sys.platform == "darwin":
        home = Path.home() / "Library/Application Support/Telos"
    elif sys.platform == "win32":
        home = Path(os.environ.get("LOCALAPPDATA", "")) / "Telos"
    else:
        home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "telos"
    if not home.is_absolute():
        raise ValueError
    return home / "cli" / "credentials" / _digest(API_ORIGIN + "/v1")


def _private_text(path: Path) -> str:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or (
        sys.platform != "win32" and (info.st_uid != os.getuid() or info.st_mode & 0o077)
    ):
        raise PermissionError
    return path.read_text(encoding="utf-8").strip()


def _cli_headers(error: type[Exception], scope: str) -> dict[str, str] | None:
    """Only consider grants for the active workspace. Confirm identity before any work."""
    if os.getenv("CAMPAIGN_MCP_TEST_PROFILE"):
        return None
    try:
        root = _cli_root()
        profile = json.loads(_private_text(root / "account.json"))
        workspace = str(UUID(str(profile["workspace_id"])))
        user = str(UUID(str(profile["user_id"])))
        selected = root / "workspaces" / workspace
        grants = {profile["scopes"], "account:read " + scope, scope}
        for path in selected.glob("grant-*.json"):
            grants.add(json.loads(_private_text(path))["scopes"])
        candidates = [s for s in grants if isinstance(s, str) and scope in s.split()]
        for name in sorted(candidates, key=lambda s: (len(s.split()), s)):
            for directory in (selected, root):
                try:
                    key = _private_text(directory / _digest(name))
                except FileNotFoundError:
                    continue
                if not key or not key.isascii() or not key.isprintable():
                    continue
                headers = {"Authorization": f"Bearer {key}"}
                response = httpx.get(API_ORIGIN + "/v1/me", headers=headers, timeout=10,
                                     follow_redirects=False, trust_env=False)
                if response.status_code in (401, 403):
                    continue
                response.raise_for_status()
                identity = response.json()
                if (identity["user_id"] == user and identity["workspace_id"] == workspace
                        and isinstance(identity["scopes"], list) and scope in identity["scopes"]):
                    return headers
    except PermissionError:
        raise error("The Telos CLI sign-in files must be private and owned by you. Sign in again.") from None
    except httpx.HTTPError:
        raise error("Could not verify your Telos sign-in. Try again shortly.") from None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None


def account(error: type[Exception], purpose: str, scope: str) -> tuple[str, dict[str, str]]:
    """Explicit keys override local sign-in, including for custom deployments."""
    key = os.getenv(KEY_ENV, "").strip()
    origin = os.getenv("CAMPAIGN_MCP_TELOS_URL", DEFAULT_ORIGIN).rstrip("/")
    if not key:
        if origin in (DEFAULT_ORIGIN, API_ORIGIN) and sandbox_file() is None and not uses_reporting_grants():
            if headers := _cli_headers(error, scope):
                return API_ORIGIN, headers
            raise error(f"Run `telos account login --scope {scope}` or set {KEY_ENV} to use Telos for {purpose}.")
        raise error(f"Set {KEY_ENV} in the environment that runs Distribution Factory to use Telos for {purpose}.")
    url = urlsplit(origin)
    loopback = url.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not url.hostname or url.username is not None or url.password is not None
        or url.path or url.query or url.fragment
        or not (url.scheme == "https" or (url.scheme == "http" and loopback))
    ):
        raise error("CAMPAIGN_MCP_TELOS_URL must be a Telos HTTPS address or a local one.")
    return origin, {"Authorization": f"Bearer {key}"}
