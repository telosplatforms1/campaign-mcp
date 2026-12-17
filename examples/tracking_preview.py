#!/usr/bin/env python3
"""Diagnostic for a local preview only. Run with the project's Python environment on PATH."""

import json
import os
import sys

from campaign_mcp.tracking_browser import preview_signup

if __name__ == "__main__":
    request = json.load(sys.stdin)
    _, events = preview_signup(
        request,
        trusted_page=os.environ["CAMPAIGN_MCP_PREVIEW_PAGE"],
        cta=os.environ["CAMPAIGN_MCP_SIGNUP_SELECTOR"],
        browser_channel=os.environ.get("CAMPAIGN_MCP_BROWSER_CHANNEL"),
    )
    json.dump(
        dict(mode="simulation", challenge=request["challenge"], revision=request["revision"],
             destination=request["url"], events=events),
        sys.stdout,
    )
