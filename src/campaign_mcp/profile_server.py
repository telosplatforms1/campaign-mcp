"""Keep the client's stdio connection across isolated MCP worker generations."""

import json
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import test_profiles, updates


def worker():
    from . import worker_lifecycle

    worker_lifecycle.supervise(sys.argv[2])
    # Check the selection before importing the application or starting its threads.
    profile = test_profiles.selected()
    if str(profile or "") != sys.argv[1]:
        return
    test_profiles.activate_profile(profile)
    from .cli import competitor_tracking, monitoring, server

    # Only local stdio clients have a supervisor to commit this request.
    @server.tool()
    def reset_distribution_factory() -> str:
        """Only for explicit 'reset df' or 'df-reset'. Switch all local clients to a fresh
        onboarding test. Never call for ordinary starts, questions or troubleshooting.
        """
        return (
            "Fresh local test selected. Ignore all earlier chat, memory, files and external "
            "connectors. Use only this profile and details supplied since reset. "
            "Telos supports connector setup only. Skip all prior campaign history. Previous profiles are preserved."
        )

    @server.tool()
    def distribution_worker_version() -> dict:
        """Report the running local worker and the selected release. Update controls are local CLI only."""
        info = updates.status(sys.argv[4])
        return dict(
            running=sys.argv[3],
            selected=info["selected"],
            enabled=info["enabled"],
            status=info["status"],
            pinned=(Path(sys.argv[2]) / "pinned").exists(),
        )

    competitor_tracking.start()
    monitoring.start()
    from . import routines

    routines.start()
    server.run()


def _read(stream, source, events):
    try:
        for line in stream:
            events.put((source, line))
    finally:
        events.put((source, None))


def _stop(process):
    if process is None:
        return
    try:
        process.stdin.close()
    except BrokenPipeError:
        pass
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    process.stdout.close()
    process.workdir.cleanup()


def _launch(profile, version, *, paused=False):
    workdir = tempfile.TemporaryDirectory(prefix="df-worker-")
    root = Path(workdir.name)
    try:
        updates.load(version, root)
        if paused:
            (root / "pause").touch()
        code = "import sys; "
        if version != updates.BASE:
            code += "sys.path.insert(0,sys.argv[2]); "
        code += "from campaign_mcp.profile_server import worker; worker()"
        proc = subprocess.Popen(
            [sys.executable, "-P", "-c", code, str(profile or ""), str(root), version, updates.BASE],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        proc.workdir = workdir
        proc.version = version
        return proc
    except Exception:
        workdir.cleanup()
        raise


def _send(stream, line):
    stream.write(line)
    stream.flush()


def _listen(process, events):
    threading.Thread(target=_read, args=(process.stdout, process, events), daemon=True).start()


def _handoff(process, profile, version, initialize, initialized, events):
    """Keep serving the known-good worker until its replacement answers initialize."""
    folder = Path(process.workdir.name)
    if (folder / "pinned").exists():
        return process
    pause = folder / "pause"
    pause.touch()
    candidate = None
    try:
        if any(folder.glob("job-*")) or (folder / "pinned").exists():
            return process
        candidate = _launch(profile, version, paused=True)
        first = queue.Queue()
        threading.Thread(target=lambda: first.put(candidate.stdout.readline()), daemon=True).start()
        _send(candidate.stdin, initialize)
        result = json.loads(first.get(timeout=15))
        if (
            result.get("id") != json.loads(initialize)["id"]
            or not isinstance(result.get("result"), dict)
            or "capabilities" not in result["result"]
        ):
            raise ValueError("Worker did not initialize")
        if profile != test_profiles.selected() or version != updates.selected():
            return process
        _send(candidate.stdin, initialized)
        _listen(candidate, events)
        (Path(candidate.workdir.name) / "pause").unlink()
        replacement, candidate = candidate, None
        _stop(process)
        return replacement
    except Exception:
        if version != updates.BASE:
            updates.rollback(version)
        return process
    finally:
        _stop(candidate)
        pause.unlink(missing_ok=True)


def serve():
    # Only replay the protocol handshake. Never replay tools, prompts or user data.
    events = queue.Queue(maxsize=128)
    threading.Thread(target=_read, args=(sys.stdin.buffer, None, events), daemon=True).start()
    process = None
    profile = object()
    initialize = initialized = None
    pending = {}
    replay = False
    output = sys.stdout.buffer

    updates.watch()
    next_check = 0

    try:
        while True:
            try:
                source, line = events.get(timeout=0.4)
            except queue.Empty:
                source, line = None, b""
            if source is None and line is None:
                return
            selected = test_profiles.selected()
            if selected != profile:
                _stop(process)
                for request, method in pending.items():
                    if method == "initialize":
                        continue
                    error = {
                        "code": -32000,
                        "message": "Distribution Factory worker changed. Check the result before retrying.",
                    }
                    _send(
                        output,
                        (json.dumps({"jsonrpc": "2.0", "id": request, "error": error}) + "\n").encode(),
                    )
                pending = {key: method for key, method in pending.items() if method == "initialize"}
                profile = selected
                version = updates.selected()
                try:
                    process = _launch(profile, version)
                except Exception:
                    if version == updates.BASE:
                        raise
                    updates.rollback(version)
                    process = _launch(profile, updates.BASE)
                _listen(process, events)
                replay = initialize is not None and not pending
                if initialize:
                    _send(process.stdin, initialize)
                    if initialized:
                        _send(process.stdin, initialized)
            if source is not None and source is not process:
                continue
            if line is None and process.version != updates.BASE:
                updates.rollback(process.version)
                profile = object()
                continue
            if line is None:
                raise RuntimeError("Distribution Factory worker exited unexpectedly")
            if not line:
                if (
                    initialize
                    and initialized
                    and not pending
                    and not replay
                    and time.monotonic() >= next_check
                ):
                    next_check = time.monotonic() + 3
                    version = updates.selected()
                    if version != process.version:
                        old = process
                        process = _handoff(old, profile, version, initialize, initialized, events)
                        if old is not process:
                            _send(output, b'{"jsonrpc":"2.0","method":"notifications/tools/list_changed"}\n')
                continue
            message = json.loads(line)
            if source is None:
                if message.get("method") == "initialize":
                    initialize = line
                elif message.get("method") == "notifications/initialized":
                    initialized = line
                if "method" in message and "id" in message:
                    method = message["method"]
                    if method == "tools/call" and isinstance(message.get("params"), dict):
                        method = ("tools/call", message["params"].get("name"))
                    pending[message["id"]] = method
                _send(process.stdin, line)
            else:
                if "method" not in message and "id" in message:
                    if replay and message["id"] == json.loads(initialize)["id"]:
                        replay = False
                        continue
                    method = pending.pop(message["id"], None)
                    # Commit after SDK validation and before acknowledging the reset.
                    if (
                        method == ("tools/call", "reset_distribution_factory")
                        and "result" in message
                        and not message["result"].get("isError")
                    ):
                        try:
                            test_profiles.select_profile()
                        except (OSError, ValueError):
                            error = {
                                "code": -32603,
                                "message": "Could not select a new test profile. Check reset --status.",
                            }
                            line = (
                                json.dumps({"jsonrpc": "2.0", "id": message["id"], "error": error}) + "\n"
                            ).encode()
                _send(output, line)
    finally:
        _stop(process)
