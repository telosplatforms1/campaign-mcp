"""Private board controls for Telos and this installation's own credentials."""

import os
from datetime import datetime
from importlib.metadata import entry_points
from threading import Lock
from typing import Literal
from uuid import UUID
from urllib.parse import parse_qs, urlsplit

import anyio
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import ads_mcp, board_inbox, connections, connector_guides, connector_store, google, history_sources, linkedin, oauth, reddit, shared_auth, telos_sign_in

# The local browser callbacks share a port. Keep other requests responsive while consent is pending.
_local_action = Lock()
_EXTERNAL = {"google", "openai"}
_STATES = ("not_connected", "connected", "expiring", "reconnect", "setup_required", "managed_outside")


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["telos_login", "telos_status", "telos_logout", "telos_connect", "connect", "verify", "disconnect"]
    platform: shared_auth.Provider | Literal["microsoft"] | None = None
    read_only: StrictBool = True
    add_label: str | None = Field(None, min_length=1, max_length=80)
    connection_id: UUID | None = None
    confirm: StrictBool = False


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["save", "remove"]
    platform: shared_auth.Provider | Literal["xai", "perplexity", "dataforseo", "x_library", "wordpress", "ad_export", "reddit_data", "exa", "parallel"]
    values: dict[str, SecretStr] | None = None
    confirm: StrictBool = False


def _ready(platform):
    if platform in _EXTERNAL:
        return False
    config = connector_store.describe(platform)
    return platform == "tiktok" or set(connector_store.FIELDS[platform]) <= set(config["saved"] + config["environment"])


def _edit(command):
    platform = command.platform
    if not _local_action.acquire(blocking=False):
        return JSONResponse({"error": "Finish the other connection request first."}, 409)
    try:
        config = connector_store.describe(platform)
        oauth_app = platform in shared_auth.PROVIDERS and platform not in _EXTERNAL
        prior_grant = oauth_app and oauth.credential_path(platform).exists()
        if (command.action == "remove" or config["saved"] or prior_grant) and not command.confirm:
            return JSONResponse({"error": "Confirm the change to saved credentials."}, 409)
        if command.action == "remove":
            if command.values is not None or not config["saved"]:
                return JSONResponse({"error": "No saved credentials to remove."}, 400)
            connector_store.remove(platform)
        else:
            if platform in ("wordpress", "ad_export", "reddit_data", "exa", "parallel") and config["environment"]:
                return JSONResponse({"error": "Manage this entire connection in the worker environment."}, 400)
            required = set(connector_store.FIELDS[platform]) - set(config["environment"])
            if not required or set(command.values or {}) != required:
                return JSONResponse({"error": "Check the required fields and try again."}, 400)
            values = {key: value.get_secret_value().strip() for key, value in command.values.items()}
            if any(not (1 <= len(v) <= 1024) or not v.isascii() or not v.isprintable()
                   or (k != "REDDIT_DATA_USER_AGENT" and any(c.isspace() for c in v)) for k, v in values.items()):
                return JSONResponse({"error": "Enter each credential without spaces or line breaks."}, 400)
            if platform == "ad_export":
                from . import routine_clicks
                try:
                    routine_clicks.accounts(values["DF_POSTHOG_SITE"], values)
                    routine_clicks.destination(values)
                except ValueError:
                    return JSONResponse({"error": "Check the account list, project region and ingestion key."}, 400)
            if platform == "google":
                values = google.authorize_desktop(values)
            connector_store.save(platform, values)
        # Never reuse a previous app's OAuth grant with new client credentials.
        if prior_grant:
            connections.disconnect_ad_account(platform)
        return JSONResponse({"status": "saved" if command.action == "save" else "removed"})
    finally:
        _local_action.release()


def _row(row):
    # Never pass through arbitrary provider messages, account details, URLs or tokens.
    access, status = row.get("access"), row.get("status")
    expires = row.get("expires_at")
    try:
        date = datetime.fromisoformat(expires).date().isoformat() if expires else None
    except (ValueError, TypeError):
        date = None
    return {
        "platform": row["platform"],
        **({"connection_id": row["connection_id"], "label": row["label"][:80]}
           if isinstance(row.get("connection_id"), str) and isinstance(row.get("label"), str) else {}),
        "status": status if status in _STATES else "unknown",
        "access": access if access in ("read", "read_and_write", "api_key") else None,
        "automatic": row.get("renews_automatically") is True,
        "expires": date,
    }


def _reporting_only():
    return os.getenv("CAMPAIGN_MCP_REPORTING_ONLY") == "1"


def _origin(address):
    url = urlsplit(address)
    if not url.hostname or url.username or url.password or "\\" in address:
        return None
    if url.scheme == "https" or (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1")):
        return f"{url.scheme}://{url.netloc}"
    return None


def _snapshot():
    grant = telos_sign_in.connector_grant()
    manage_url = telos_sign_in.connections_page()
    origin = _origin(manage_url)
    rows = []
    for record in connections.ad_connections()["connections"]:
        platform = record["platform"]
        row = _row(record)
        if platform == "openai":
            row["status"] = "configured" if record["status"] == "connected" else "not_connected"
        rows.append({**row, "ready": _ready(platform), "external": platform in _EXTERNAL,
                     **connector_store.describe(platform)})
    return {
        "preferences": {s["site"]: s["approach"] for s in board_inbox.site_profiles()},
        "guides": {mode: connector_guides.catalog(mode) for mode in ("open_source", "telos")},
        "store": connector_store.STORE_NAME, "local": rows, "reporting_only": _reporting_only(),
        "telos": {"signed_in": telos_sign_in.signed_in(), "isolated": telos_sign_in.isolated(), "manage_url": manage_url if origin else None, "origin": origin,
                  "can_write": bool(grant and telos_sign_in.WRITE_SCOPE in grant.scopes)},
        "connectively": any(entry.name == "connectively" for entry in entry_points(group="campaign_mcp.request_sources")),
        "research": {
            "hosted": os.getenv("CAMPAIGN_MCP_RESEARCH_BACKEND", "").strip().lower() == "telos",
            "keys": {name: connector_store.describe(name) for name in ("xai", "perplexity", "dataforseo", "x_library", "wordpress", "ad_export", "reddit_data", "exa", "parallel")},
        },
    }


def _local(command):
    platform = command.platform
    if platform not in shared_auth.PROVIDERS or (platform in _EXTERNAL and command.action != "verify"):
        return JSONResponse({"error": "Choose a supported platform and action."}, 400)
    if not _local_action.acquire(blocking=False):
        return JSONResponse({"error": "Finish the other connection request first."}, 409)
    try:
        if command.action == "disconnect":
            connections.disconnect_ad_account(platform)
            return JSONResponse({"status": "removed"})
        if command.action == "verify":
            result = connections.complete_ad_sign_in([platform])["connections"][platform]
        elif not _ready(platform):
            return JSONResponse({"error": "Enter the required credentials in Setup first."}, 409)
        elif platform == "reddit":
            result = reddit.login(connector_store.get("REDDIT_ADS_CLIENT_ID"), connector_store.get("REDDIT_ADS_CLIENT_SECRET"),
                                  write=not command.read_only)
        elif platform == "linkedin":
            result = linkedin.login(connector_store.get("LINKEDIN_CLIENT_ID"), read_only=command.read_only)
        else:
            result = ads_mcp.PLATFORMS[platform].login(write=not command.read_only)
        status = result.get("status")
        if status not in ("connected", "no_ad_accounts", "signed_out", "expired", "unauthorized", "access_denied"):
            status = "unverified"
        return JSONResponse({"status": status})
    finally:
        _local_action.release()


def _consent_link(link, platform, target):
    # The hosted connector can link to its own consent route only.
    if not isinstance(link, str) or not (origin := _origin(link)):
        return False
    url = urlsplit(link)
    if platform == "openai":
        return (origin == _origin(telos_sign_in.connections_page())
                and url.path == "/distribution-factory/connect" and parse_qs(url.query, keep_blank_values=True) ==
                {"connect_key": ["openai"], **{key: [value] for key, value in target.items()}})
    query = parse_qs(url.query)
    return (origin == _origin(telos_sign_in.mcp_url()) and url.path == f"/api/campaign-mcp/browser/{platform}"
            and set(query) == {"state"} and len(query["state"]) == 1)


async def _telos(command):
    platform = command.platform
    if command.action == "telos_connect" and not platform:
        return JSONResponse({"error": "Choose a platform."}, 400)
    saved = telos_sign_in.connector_grant()
    if not saved:
        return JSONResponse({"error": "Sign in to Telos first."}, 409)
    if command.action == "telos_connect":
        if not command.read_only and telos_sign_in.WRITE_SCOPE not in saved.scopes:
            return JSONResponse({"error": "Change your Telos access first."}, 403)
        if command.add_label and command.connection_id:
            return JSONResponse({"error": "Choose one sign-in."}, 400)
        target = command.model_dump(mode="json", include={"connection_id", "add_label"}, exclude_none=True)
        args = {"platforms": [platform], "read_only": command.read_only, **target}
        with anyio.fail_after(20):
            result = await telos_sign_in.call_tool(saved, "connect_ad_accounts", args)
        rows = history_sources.payload(result).get("connections")
        entry = rows.get(platform, {}) if isinstance(rows, dict) else {}
        if not result.isError and entry.get("status") == "connected":
            return JSONResponse({"status": "connected"})
        link = entry.get("sign_in_url")
        if not result.isError and _consent_link(link, platform, target):
            return JSONResponse({"url": link})
        return JSONResponse({"error": "Could not start sign-in. Manage this platform in Telos."}, 502)
    with anyio.fail_after(20):
        result = await telos_sign_in.call_tool(saved, "ad_connections", {})
    rows = history_sources.payload(result).get("connections")
    if result.isError or not isinstance(rows, list):
        return JSONResponse({"error": "Could not check account status. Open Telos to review connections."}, 502)
    return JSONResponse({"connections": [_row(r) for r in rows if isinstance(r, dict)
                                          and r.get("platform") in (*shared_auth.PROVIDERS, "microsoft")]})


async def _endpoint(request):
    try:
        if request.method in ("GET", "HEAD"):
            return JSONResponse(await run_in_threadpool(_snapshot))
        editing = request.url.path == "/api/connectors/credentials"
        if editing and request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            return JSONResponse({"error": "Expected JSON."}, 415)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > (8192 if editing else 1024):
                return JSONResponse({"error": "Connection request too large."}, 413)
            body.extend(chunk)
        if editing:
            command = Credentials.model_validate_json(body)
            body.clear()
            return await run_in_threadpool(_edit, command)
        command = Action.model_validate_json(body)
        if command.action in ("telos_login", "telos_status", "telos_logout") and command.platform is not None:
            return JSONResponse({"error": "Manage hosted accounts in Telos."}, 400)
        if command.action in ("disconnect", "telos_logout") and not command.confirm:
            return JSONResponse({"error": "Confirm before removing a sign-in."}, 400)
        if not command.read_only and _reporting_only():
            return JSONResponse({"error": "Only reporting access is enabled."}, 403)
        if command.action == "telos_login":
            return JSONResponse({"url": telos_sign_in.link(read_only=command.read_only)})
        if command.action in ("telos_status", "telos_connect"):
            return await _telos(command)
        if command.action == "telos_logout":
            await run_in_threadpool(telos_sign_in.sign_out)
            return JSONResponse({"status": "removed"})
        return await run_in_threadpool(_local, command)
    except connector_store.Unavailable as error:
        return JSONResponse({"error": str(error)}, 503)
    except oauth.SignInError:
        return JSONResponse({"error": "Sign-in did not complete. Check the app credentials and browser consent."}, 409)
    except ValidationError:
        return JSONResponse({"error": "Invalid connection request."}, 400)
    except Exception:
        # A provider exception can include secrets. Do not echo it in the response or server logs.
        return JSONResponse({"error": "Could not finish the request. Check your setup and try again."}, 502)


def routes(page):
    return [Route("/connectors", page), Route("/api/connectors", _endpoint, methods=["GET", "POST"]),
            Route("/api/connectors/credentials", _endpoint, methods=["POST"])]
