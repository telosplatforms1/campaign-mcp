"""The user's own Telos account, which a local install may use but never needs."""

import os
from urllib.parse import urlsplit

DEFAULT_ORIGIN = "https://app.telosplatforms.com"
KEY_ENV = "CAMPAIGN_MCP_TELOS_API_KEY"


def account(error: type[Exception], purpose: str) -> tuple[str, dict[str, str]]:
    """Return the Telos origin and sign-in header, or raise the caller's error."""
    key = os.getenv(KEY_ENV, "").strip()
    if not key:
        raise error(f"Set {KEY_ENV} in the environment that runs Distribution Factory to use Telos for {purpose}.")
    origin = os.getenv("CAMPAIGN_MCP_TELOS_URL", DEFAULT_ORIGIN).rstrip("/")
    url = urlsplit(origin)
    loopback = url.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not url.hostname or url.username is not None or url.password is not None
        or url.path or url.query or url.fragment
        or not (url.scheme == "https" or (url.scheme == "http" and loopback))
    ):
        raise error("CAMPAIGN_MCP_TELOS_URL must be a Telos HTTPS address or a local one.")
    return origin, {"Authorization": f"Bearer {key}"}
