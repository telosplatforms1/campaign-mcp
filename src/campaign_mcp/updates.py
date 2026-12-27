"""Opt-in local updates for the supervised stdio worker only."""

import hashlib
import io
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from contextlib import closing, contextmanager
from email.parser import BytesParser
from importlib.metadata import requires
from pathlib import Path

import httpx

BASE = "0.2.0"
PROTOCOL = 1
REPO = "telosplatforms1/campaign-mcp"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
LIMIT = 16 * 1024 * 1024
INTERVAL = 6 * 3600


def _file():
    key = hashlib.sha256(str(Path(sys.prefix).resolve()).encode()).hexdigest()[:16]
    return Path.home() / ".campaign-mcp" / "worker-updates" / key / "state.sqlite3"


@contextmanager
def _db():
    path = _file()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS settings(
            id INTEGER PRIMARY KEY, enabled INTEGER, checked REAL, status TEXT, selected TEXT, previous TEXT)""")
        db.execute("INSERT OR IGNORE INTO settings VALUES (1,0,0,'not checked',?,?)", (BASE, BASE))
        db.execute("CREATE TABLE IF NOT EXISTS versions(version TEXT PRIMARY KEY, digest TEXT, wheel BLOB)")
        yield db


def _number(version):
    if not isinstance(version, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", version
    ):
        raise ValueError("Expected a stable release version.")
    return tuple(map(int, version.split(".")))


def status(base=BASE):
    if not _file().is_file():
        return dict(enabled=False, installed=base, selected=base, status="not enabled")
    with _db() as db:
        enabled, checked, note, version, previous = db.execute(
            "SELECT enabled,checked,status,selected,previous FROM settings"
        ).fetchone()
    return dict(
        enabled=bool(enabled),
        installed=base,
        selected=max(version, base, key=_number),
        previous=previous,
        checked=checked,
        status=note,
    )


def _download(url, limit):
    # Never forward GitHub credentials or inherit environment proxies.
    with httpx.Client(trust_env=False, timeout=15) as client:
        for _ in range(3):
            with client.stream("GET", url) as response:
                if response.is_redirect:
                    target = response.next_request.url
                    if (
                        target.scheme != "https"
                        or target.host
                        not in {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
                        or target.port not in (None, 443)
                        or target.userinfo
                    ):
                        raise ValueError("Unexpected release host.")
                    url = target
                    continue
                response.raise_for_status()
                data = bytearray()
                for part in response.iter_bytes(65536):
                    if len(data) + len(part) > limit:
                        raise ValueError("Release too large.")
                    data.extend(part)
                return bytes(data)
    raise ValueError("Too many redirects.")


def _unpack(folder, version, digest, body):
    if len(body) > LIMIT or hashlib.sha256(body).hexdigest() != digest:
        raise ValueError("Release digest mismatch.")
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        entries = z.infolist()
        if len(entries) > 5000 or sum(i.file_size for i in entries) > 64 * 1024 * 1024:
            raise ValueError("Release is too large.")
        meta = BytesParser().parsebytes(z.read(f"campaign_mcp-{version}.dist-info/METADATA"))
        if (
            meta["Name"] != "campaign-mcp"
            or meta["Version"] != version
            or meta["Requires-Python"] != ">=3.11"
            or sorted(meta.get_all("Requires-Dist", [])) != sorted(requires("campaign-mcp") or [])
        ):
            raise ValueError("This release requires a new base installation.")
        for info in entries:
            name = info.filename
            if not name.startswith("campaign_mcp/") or info.is_dir():
                continue
            if (
                any(x in ("", ".", "..") for x in name.split("/"))
                or "\\" in name
                or ":" in name
                or stat.S_ISLNK(info.external_attr >> 16)
                or name.endswith((".pyc", ".so", ".pyd"))
            ):
                raise ValueError("Invalid wheel entry.")
            file = folder / name
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("xb") as out:
                out.write(z.read(info))
        for name in ("__init__.py", "profile_server.py", "updates.py", "cli.py"):
            if not (folder / "campaign_mcp" / name).is_file():
                raise ValueError("Incomplete worker package.")


def _test(version, digest, body):
    with tempfile.TemporaryDirectory() as tmp:
        _unpack(Path(tmp), version, digest, body)
        command = (
            "import sys; sys.path.insert(0,sys.argv[1]); "
            "from campaign_mcp import cli, updates, profile_server; "
            "sys.exit(0 if updates.PROTOCOL==int(sys.argv[2]) and updates.BASE==sys.argv[3] and callable(profile_server.worker) else 1)"
        )
        subprocess.run(
            [sys.executable, "-P", "-c", command, tmp, str(PROTOCOL), version],
            cwd=tmp,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={
                **{k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR", "SystemRoot") if k in os.environ},
                "XDG_CONFIG_HOME": tmp,
                "HOME": tmp,
            },
            timeout=30,
            check=True,
        )


def refresh(force=False):
    if not _file().is_file():
        return
    with _db() as db:
        enabled, checked, current = db.execute("SELECT enabled,checked,selected FROM settings").fetchone()
        now = time.time()
        if not enabled or (not force and now - checked < INTERVAL):
            return
        db.execute("UPDATE settings SET checked=?,status='checking'", (now,))
    try:
        release = json.loads(_download(LATEST, 1024 * 1024))
        tag = release["tag_name"]
        if not tag.startswith("v") or release["draft"] is not False or release["prerelease"] is not False:
            raise ValueError("Not a stable release.")
        version = tag[1:]
        if _number(version) <= max(_number(current), _number(BASE)):
            note = "up to date"
        else:
            if release.get("immutable") is not True:
                raise ValueError("Require immutable release.")
            filename = f"campaign_mcp-{version}-py3-none-any.whl"
            url = f"https://github.com/{REPO}/releases/download/{tag}/{filename}"
            (asset,) = [a for a in release["assets"] if a["name"] == filename]
            if asset["browser_download_url"] != url or not re.fullmatch(
                "sha256:[0-9a-f]{64}", asset["digest"]
            ):
                raise ValueError("Missing official artifact or digest.")
            digest = asset["digest"][7:]
            body = _download(url, LIMIT)
            _test(version, digest, body)
            with _db() as db:
                if not db.execute(
                    """UPDATE settings SET previous=selected,selected=?,status='verified'
                    WHERE enabled=1 AND checked=? AND selected=?""",
                    (version, now, current),
                ).rowcount:
                    return
                db.execute("INSERT OR REPLACE INTO versions VALUES(?,?,?)", (version, digest, body))
                db.execute("DELETE FROM versions WHERE version NOT IN (?,?)", (version, current))
            return
    except httpx.HTTPStatusError as e:
        note = "no published release" if e.response.status_code == 404 else "release service unavailable"
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RuntimeError,
        subprocess.SubprocessError,
        httpx.HTTPError,
        zipfile.BadZipFile,
    ):
        note = "update unavailable or failed validation, keeping current worker"
    with _db() as db:
        db.execute("UPDATE settings SET status=? WHERE checked=?", (note, now))


def rollback(version):
    with _db() as db:
        db.execute(
            """UPDATE settings SET selected=previous,previous=?,enabled=0,checked=0,
            status='rolled back, checks paused' WHERE selected=?""",
            (BASE, version),
        )


def command(action):
    if action in ("enable", "disable"):
        with _db() as db:
            db.execute(
                "UPDATE settings SET enabled=?,checked=0,status=?",
                (int(action == "enable"), "enabled" if action == "enable" else "checks paused"),
            )
    if action == "rollback":
        rollback(status()["selected"])
    if action in ("check", "enable"):
        refresh(force=True)
    print(json.dumps(status(), indent=2))


def watch():
    def loop():
        while True:
            try:
                refresh()
            except (OSError, sqlite3.Error, ValueError):
                pass
            time.sleep(60)

    threading.Thread(target=loop, name="distribution-update-check", daemon=True).start()


def selected():
    try:
        return status()["selected"]
    except (sqlite3.Error, ValueError, OSError):
        return BASE


def load(version, folder):
    if version == BASE:
        return
    with _db() as db:
        row = db.execute("SELECT digest,wheel FROM versions WHERE version=?", (version,)).fetchone()
    if not row:
        raise ValueError("Missing worker release.")
    _unpack(folder, version, *row)
