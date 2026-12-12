import base64
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/rq0AAAAASUVORK5CYII="
)
MP4 = b"\0\0\0\x18ftypisom" + bytes(range(256)) * 4


def campaign_profile(test) -> Path:
    """Give a test its own empty Distribution Factory profile."""
    directory = Path(test.enterContext(tempfile.TemporaryDirectory()))
    test.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": str(directory)}))
    return directory
