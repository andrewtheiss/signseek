"""Small, valid video clips for signed-search tests.

Real (if tiny) videos are used so these tests keep working when uploads are
checked for type and duration. Falls back to placeholder bytes without FFmpeg.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=None)
def tiny_clip(variant: int = 0) -> bytes:
    """A 2-second 320x240 test-pattern MP4. Each variant has different bytes and no saved result."""
    if not shutil.which("ffmpeg"):
        return b"placeholder-signed-query-clip-%d" % variant
    with tempfile.TemporaryDirectory(prefix="signseek-test-clip-") as tmp:
        out = Path(tmp) / "clip.mp4"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
             f"testsrc2=size=320x240:rate=15:duration=2,hue=h={variant * 40}",
             "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)],
            check=True, capture_output=True, timeout=60,
        )
        return out.read_bytes()
