"""Local app credentials. Only a non-secret field index lives in the profile."""

import hashlib
import json
import os
import sys

from . import credential_context, oauth, storage

# Only these values can be entered from the board. Never accept an arbitrary
# environment variable, endpoint, credential path or keyring service from a client.
FIELDS = {
    "ad_export": ("DF_POSTHOG_SITE", "DF_AD_ACCOUNTS", "DF_POSTHOG_REGION", "DF_POSTHOG_PROJECT_KEY"),
    "wordpress": ("DF_WP_SITE", "DF_WP_USER", "DF_WP_APP_PASSWORD"),
    "search_console": ("client_id",),
    "reddit": ("REDDIT_ADS_CLIENT_ID", "REDDIT_ADS_CLIENT_SECRET"),
    "reddit_data": ("REDDIT_DATA_TOKEN", "REDDIT_DATA_USER_AGENT", "REDDIT_DATA_APPROVAL"),
    "linkedin": ("LINKEDIN_CLIENT_ID",),
    "x": ("X_ADS_CLIENT_ID",),
    "meta": ("META_ADS_CLIENT_ID",),
    "tiktok": ("TIKTOK_ADS_MCP_CLIENT_ID",),
    "openai": ("OPENAI_ADS_API_KEY",),
    "google": ("GOOGLE_ADS_CLIENT_ID", "GOOGLE_ADS_CLIENT_SECRET"),
    "x_library": ("CAMPAIGN_MCP_X_LIBRARY_TOKEN",),
    "xai": ("XAI_API_KEY",),
    "exa": ("EXA_API_KEY",),
    "parallel": ("PARALLEL_API_KEY",),
    "perplexity": ("PERPLEXITY_API_KEY",),
    "dataforseo": ("DATAFORSEO_LOGIN", "DATAFORSEO_PASSWORD"),
}
_PROVIDER = {name: provider for provider, fields in FIELDS.items() for name in fields}
STORE_NAME = {"darwin": "Keychain", "win32": "Windows Credential Manager"}.get(sys.platform, "Secret Service")


class Unavailable(Exception):
    def __init__(self):
        super().__init__(f"Could not access {STORE_NAME}. Unlock your device’s credential store and try again.")


def _backend():
    # Select only native stores. Never load a user-installed plaintext fallback.
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
    elif sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring as Keyring
    else:
        from keyring.backends.SecretService import Keyring
    return Keyring()


def _local():
    return not credential_context.uses_reporting_grants() and storage.managed_file() is None


def _index(provider):
    if provider not in FIELDS or not _local():
        raise Unavailable()
    return oauth.credential_path("connector-" + provider)


def _service(provider):
    profile = str(_index(provider).parent.resolve())
    return "Distribution Factory / " + provider + " / " + hashlib.sha256(profile.encode()).hexdigest()[:24]


def saved(provider):
    if not _local():
        return ()
    try:
        fields = json.loads(_index(provider).read_text())["fields"]
        return tuple(name for name in FIELDS[provider] if name in fields)
    except FileNotFoundError:
        return ()
    except (OSError, KeyError, TypeError, ValueError):
        raise Unavailable() from None


def _read_record(provider, suffix=""):
    try:
        raw = _backend().get_password(_service(provider) + suffix, provider)
        record = json.loads(raw)
        if not isinstance(record, dict):
            raise Unavailable()
        return record
    except Exception:
        raise Unavailable() from None


def read(provider):
    if not saved(provider):
        return {}
    values = _read_record(provider)
    if not all(isinstance(v, str) for v in values.values()):
        raise Unavailable()
    return values


def bundle(provider):
    """Never mix a device secret with a destination configured in another environment."""
    fields = FIELDS[provider]
    if any(os.getenv(k) for k in fields):
        return {k: os.getenv(k, "").strip() for k in fields}
    return read(provider)


def get(name):
    """Resolve at use time, including in a separately running local MCP or worker."""
    value = os.getenv(name, "").strip()
    provider = _PROVIDER.get(name)
    if value or not provider or name not in saved(provider):
        return value
    return read(provider).get(name, "")


def describe(provider):
    fields = FIELDS[provider]
    # Google desktop consent is a self-contained set, separate from external ADC.
    env = [] if provider == "google" else [key for key in fields if os.getenv(key, "").strip()]
    return {"saved": list(saved(provider)), "environment": env}


def save(provider, values):
    # Each provider's fields form one record, so an ID and its secret rotate together.
    path = _index(provider)
    keys = [k for k in FIELDS[provider] if k in values]
    if not keys:
        raise ValueError
    _write_record(provider, values, path, {"fields": keys})


def _write_record(provider, values, path, index, suffix=""):
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        backend = _backend()
        service = _service(provider) + suffix
        raw = json.dumps(values, separators=(",", ":"))
        backend.set_password(service, provider, raw)
        if backend.get_password(service, provider) != raw:
            raise Unavailable()
        oauth.save_private_json(path, index)
    except Exception:
        raise Unavailable() from None


def remove(provider):
    path = _index(provider)
    if not path.exists():
        return
    _delete_record(provider)
    path.unlink(missing_ok=True)


def _delete_record(provider, suffix=""):
    try:
        backend = _backend()
        service = _service(provider) + suffix
        if backend.get_password(service, provider) is not None:
            backend.delete_password(service, provider)
    except Exception:
        raise Unavailable() from None


# Separate records let users disconnect OAuth while keeping their app settings.
_LOGIN = " / OAuth"


def save_login(provider, record):
    _write_record(provider, record, oauth.credential_path(provider), {"device_login": True}, _LOGIN)


def read_login(provider):
    return _read_record(provider, _LOGIN)


def remove_login(provider):
    try:
        marker = json.loads(oauth.credential_path(provider).read_text())
    except (FileNotFoundError, ValueError):
        return
    if isinstance(marker, dict) and marker.get("device_login") is True:
        _delete_record(provider, _LOGIN)
