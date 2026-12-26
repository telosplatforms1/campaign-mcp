"""Reversible, per-installation profile selection for local onboarding tests."""

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from uuid import uuid4

from .connector_store import FIELDS
from .oauth import save_private_json


def _root():
    # Claude and Codex can supply different XDG_CONFIG_HOME values.
    install = hashlib.sha256(str(Path(sys.prefix).resolve()).encode()).hexdigest()[:16]
    return Path.home() / ".campaign-mcp" / "test-profiles" / install


def selected():
    root = _root()
    try:
        name = json.loads((root / "active.json").read_text())
    except FileNotFoundError:
        return None
    if not isinstance(name, str) or not re.fullmatch("[a-f0-9]{32}", name):
        raise ValueError("Invalid test profile. Run campaign-mcp reset --restore.")
    path = root / name
    if path.is_symlink() or not path.is_dir():
        raise ValueError("Missing test profile. Run campaign-mcp reset --restore.")
    return path


def select_profile(*, restore=False, status=False):
    root = _root()
    marker = root / "active.json"
    if restore:
        marker.unlink(missing_ok=True)
    elif not status:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = uuid4().hex
        (root / name).mkdir(mode=0o700)
        save_private_json(marker, name)
    return selected()


def reset(*, restore=False, status=False):
    path = select_profile(restore=restore, status=status)
    print(f"Test profile: {path}" if path else "Normal client profiles selected.")
    if not status:
        print("Local MCP connections switch automatically. Use a new chat to exclude previous messages.")
        if path:
            print("Clients share this test profile. Telos supports connector setup without importing campaign history. Local live actions remain real.")
            print("Run campaign-mcp reset --restore to return to normal. No profiles were deleted.")


def activate():
    activate_profile(selected())


def activate_profile(path):
    if path is None:
        return
    # Scope to this process before starting any workers. Never drop access restrictions.
    keys = {key for fields in FIELDS.values() for key in fields}
    keys.update({"GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_ADS_DEVELOPER_TOKEN",
                 "TELOS_VISIBILITY_SERVICE_TOKEN", "CAMPAIGN_MCP_SANDBOX_FILE",
                 "CAMPAIGN_MCP_COLLECTORS_FILE", "CAMPAIGN_MCP_INSTINCT_TOKEN_FILE"})
    for key in list(os.environ):
        if key in keys or key.startswith(("DF_IMAP_", "DF_JOURNALIST_")) or (key.startswith("CAMPAIGN_") and key.endswith(("_TOKEN", "_KEY"))):
            del os.environ[key]
    os.environ.update(CAMPAIGN_MCP_RESEARCH_BACKEND="local", XDG_CONFIG_HOME=str(path), CLOUDSDK_CONFIG=str(path / "gcloud"),
                      CAMPAIGN_MCP_TEST_PROFILE=str(path))
    print(f"Distribution Factory test profile: {path}", file=sys.stderr)
