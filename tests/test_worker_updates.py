import asyncio
import hashlib
import io
import json
import os
import queue
import sys
import zipfile
from contextlib import AsyncExitStack
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from campaign_mcp import profile_server, updates, worker_lifecycle


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("CAMPAIGN_MCP_SANDBOX_FILE", raising=False)


NEXT = updates.BASE.rsplit(".", 1)[0] + "." + str(updates._number(updates.BASE)[2] + 1)


def release(version=NEXT, broken=False):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", compression=zipfile.ZIP_DEFLATED) as z:
        deps = "".join(f"Requires-Dist: {r}\n" for r in updates.requires("campaign-mcp"))
        z.writestr(
            f"campaign_mcp-{version}.dist-info/METADATA",
            f"Name: campaign-mcp\nVersion: {version}\nRequires-Python: >=3.11\n" + deps,
        )
        for file in Path(updates.__file__).parent.glob("*.py"):
            content = file.read_bytes()
            if file.name == "updates.py":
                content = content.replace(f'BASE = "{updates.BASE}"'.encode(), f'BASE = "{version}"'.encode())
            if file.name == "profile_server.py":
                content = content.replace(b"running=sys.argv[3]", b"running='loaded-from-wheel'")
                content = content.replace(b"running = sys.argv[3]", b"running = 'loaded-from-wheel'")
                if broken:
                    content = b"def worker(): raise RuntimeError('bad build')"
            z.writestr("campaign_mcp/" + file.name, content)
    body = b.getvalue()
    name = f"campaign_mcp-{version}-py3-none-any.whl"
    url = f"https://github.com/{updates.REPO}/releases/download/v{version}/{name}"
    release = dict(
        tag_name="v" + version,
        draft=False,
        prerelease=False,
        immutable=True,
        assets=[
            dict(name=name, browser_download_url=url, digest="sha256:" + hashlib.sha256(body).hexdigest())
        ],
    )
    return release, body


def fake(monkeypatch, release, body):
    calls = []

    def download(url, limit):
        calls.append(url)
        return json.dumps(release).encode() if url == updates.LATEST else body

    monkeypatch.setattr(updates, "_download", download)
    return calls


def test_off_by_default_and_verification(monkeypatch):
    meta, body = release()
    calls = fake(monkeypatch, meta, body)
    updates.refresh()
    assert calls == []
    updates.command("enable")
    assert updates.selected() == NEXT
    updates.refresh()
    assert len(calls) == 2
    updates.command("disable")
    updates.refresh(True)
    assert len(calls) == 2
    updates.command("rollback")
    assert not updates.status()["enabled"] and updates.selected() == updates.BASE


@pytest.mark.parametrize(
    "fault", ["mutable", "digest", "downgrade", "other_origin", "preview", "offline", "too_new"]
)
def test_invalid_release_keeps_base(monkeypatch, fault):
    meta, body = release()
    if fault == "mutable":
        meta["immutable"] = False
    if fault == "digest":
        body += b"changed"
    if fault == "downgrade":
        meta["tag_name"] = "v0.1.0"
    if fault == "other_origin":
        meta["assets"][0]["browser_download_url"] = "https://other.invalid/package"
    if fault == "preview":
        meta["prerelease"] = True
    if fault == "too_new":
        monkeypatch.setattr(updates, "requires", lambda name: ["different"])
    fake(monkeypatch, meta, body)
    if fault == "offline":

        def offline(*args):
            raise OSError("offline")

        monkeypatch.setattr(updates, "_download", offline)
    updates.command("enable")
    assert updates.selected() == updates.BASE


def test_scheduling_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(worker_lifecycle, "_control", tmp_path)
    with worker_lifecycle.job():
        assert list(tmp_path.glob("job-*"))
    assert not list(tmp_path.glob("job-*"))
    worker_lifecycle.pin()
    assert (tmp_path / "pinned").exists()


def test_two_sessions_swap_and_rollback(monkeypatch):
    meta, body = release()
    fake(monkeypatch, meta, body)
    params = StdioServerParameters(
        command=sys.executable,
        env=dict(os.environ),
        args=["-c", "from campaign_mcp.cli import main;main()", "serve"],
    )

    async def check():
        async with AsyncExitStack() as stack:

            async def connect():
                streams = await stack.enter_async_context(stdio_client(params))
                client = await stack.enter_async_context(ClientSession(*streams))
                await client.initialize()
                return client

            clients = [await connect(), await connect()]

            async def version(client):
                result = await client.call_tool("distribution_worker_version", {})
                assert not result.isError
                return (result.structuredContent or json.loads(result.content[0].text))["running"]

            async def until(wanted):
                for _ in range(18):
                    await asyncio.sleep(0.8)
                    if all(x == wanted for x in await asyncio.gather(*(version(c) for c in clients))):
                        return
                raise AssertionError((wanted, updates.status()))

            await until(updates.BASE)
            result = await clients[0].call_tool(
                "save_brand_profile", dict(brand="demo.example", document="PROGRESS.md", content="Prior task")
            )
            assert not result.isError
            await asyncio.to_thread(updates.command, "enable")
            await until("loaded-from-wheel")
            result = await clients[1].call_tool("get_brand_profile", {})
            assert "demo.example" in result.content[0].text
            updates.command("rollback")
            await until(updates.BASE)
            result = await clients[0].call_tool("get_brand_profile", {})
            assert "demo.example" in result.content[0].text

    asyncio.run(asyncio.wait_for(check(), 55))


@pytest.mark.parametrize("marker", ["job-1", "pinned", None])
def test_handoff_preserves_running_worker(tmp_path, monkeypatch, marker):
    old = SimpleNamespace(workdir=SimpleNamespace(name=str(tmp_path)))
    if marker:
        (tmp_path / marker).touch()
        monkeypatch.setattr(profile_server, "_launch", lambda *a, **k: pytest.fail("busy worker"))
    else:
        fake(monkeypatch, *release(broken=True))
        updates.command("enable")
        assert updates.selected() == NEXT
    result = profile_server._handoff(
        old, None, NEXT, b'{"jsonrpc":"2.0","id":1,"method":"initialize"}\n', b"", queue.Queue()
    )
    assert result is old
    assert not (tmp_path / "pause").exists()
    assert updates.selected() == updates.BASE
    assert not updates.status()["enabled"]


def test_broken_cached_worker_recovers_on_connect(monkeypatch):
    fake(monkeypatch, *release(broken=True))
    updates.command("enable")
    assert updates.selected() == NEXT
    params = StdioServerParameters(
        command=sys.executable,
        env=dict(os.environ),
        args=["-c", "from campaign_mcp.cli import main;main()", "serve"],
    )

    async def check():
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            result = await client.call_tool("distribution_worker_version", {})
            assert not result.isError
            assert updates.selected() == updates.BASE
            assert not updates.status()["enabled"]

    asyncio.run(asyncio.wait_for(check(), 25))
