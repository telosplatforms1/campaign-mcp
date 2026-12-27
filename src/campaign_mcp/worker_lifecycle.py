"""Handshake with the local stdio supervisor. No network, persistent state or user data."""

import threading
import time
from contextlib import contextmanager
from pathlib import Path

_control: Path | None = None


def supervise(path):
    global _control
    _control = Path(path)


@contextmanager
def job():
    """Register before checking the pause flag so a handoff cannot race a new poll."""
    if _control is None:
        yield
        return
    marker = _control / f"job-{threading.get_ident()}"
    while True:
        marker.touch()
        if not (_control / "pause").exists():
            break
        marker.unlink(missing_ok=True)
        time.sleep(0.2)
    try:
        yield
    finally:
        marker.unlink(missing_ok=True)


def pin():
    """A URL served by this process must remain valid until the client disconnects."""
    if _control is not None:
        (_control / "pinned").touch()


def track_thread(target, args):
    # Acquire the marker before starting the thread, including detached reviews.
    if _control is None:
        threading.Thread(target=target, args=args, daemon=True).start()
        return
    from uuid import uuid4

    marker = _control / ("job-" + uuid4().hex)
    marker.touch()

    def run():
        try:
            target(*args)
        finally:
            marker.unlink(missing_ok=True)

    threading.Thread(target=run, daemon=True).start()
