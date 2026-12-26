"""Keep the client's stdio connection across isolated MCP worker generations."""

import json
import queue
import subprocess
import sys
import threading

from . import test_profiles


def worker():
    # Check the selection before importing the application or starting its threads.
    profile = test_profiles.selected()
    if str(profile or "") != sys.argv[1]:
        return
    test_profiles.activate_profile(profile)
    from .cli import server, competitor_tracking, monitoring

    # Only local stdio clients have a supervisor to commit this request.
    @server.tool()
    def reset_distribution_factory() -> str:
        """Only for explicit 'reset df' or 'df-reset'. Switch all local clients to a fresh
        onboarding test. Never call for ordinary starts, questions or troubleshooting.
        """
        return ("Fresh local test selected. Ignore all earlier chat, memory, files and external "
                "connectors. Use only this profile and details supplied since reset. "
                "Telos supports connector setup only. Skip all prior campaign history. Previous profiles are preserved.")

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
    process.stdin.close()
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    process.stdout.close()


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

    def send(stream, line):
        stream.write(line)
        stream.flush()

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
                    error = {"code": -32000, "message": "Distribution Factory profile changed. Start setup again."}
                    send(output, (json.dumps({"jsonrpc": "2.0", "id": request, "error": error}) + "\n").encode())
                pending = {key: method for key, method in pending.items() if method == "initialize"}
                profile = selected
                process = subprocess.Popen(
                    [sys.executable, "-P", "-c", "from campaign_mcp.profile_server import worker; worker()", str(profile or "")],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                )
                threading.Thread(target=_read, args=(process.stdout, process, events), daemon=True).start()
                replay = initialize is not None and not pending
                if initialize:
                    send(process.stdin, initialize)
                    if initialized:
                        send(process.stdin, initialized)
            if source is not None and source is not process:
                continue
            if line is None:
                raise RuntimeError("Distribution Factory worker exited unexpectedly")
            if not line:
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
                send(process.stdin, line)
            else:
                if "method" not in message and "id" in message:
                    if replay and message["id"] == json.loads(initialize)["id"]:
                        replay = False
                        continue
                    method = pending.pop(message["id"], None)
                    # Commit after SDK validation and before acknowledging the reset.
                    if (method == ("tools/call", "reset_distribution_factory") and "result" in message
                            and not message["result"].get("isError")):
                        try:
                            test_profiles.select_profile()
                        except (OSError, ValueError):
                            error = {"code": -32603, "message": "Could not select a new test profile. Check reset --status."}
                            line = (json.dumps({"jsonrpc": "2.0", "id": message["id"], "error": error}) + "\n").encode()
                send(output, line)
    finally:
        _stop(process)
