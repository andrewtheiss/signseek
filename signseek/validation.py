"""Validate client choices and measure signed queries before recognition."""
from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

ALLOWED_MODELS: frozenset[str] = frozenset({
    "iris.5.glimpse", "iris.5.glance", "iris.5.view", "iris.5.gaze",
})
MAX_QUERY_SECONDS = 20.0
QUERY_FORMATS = {".mp4": "mov", ".mov": "mov", ".webm": "matroska"}
_MAX_PACKETS = 20_000  # Bound probe output even for a malformed or very long upload.


def validate_model(model: str, default: str) -> str:
    chosen = model.strip() or default.strip()
    if chosen not in ALLOWED_MODELS:
        raise ValueError("Unsupported IRIS model. Choose " + ", ".join(sorted(ALLOWED_MODELS)) + ".")
    return chosen


def _seconds(value: str | None) -> float:
    if value in (None, "N/A"):
        return 0.0
    seconds = float(value)
    if not math.isfinite(seconds):
        raise ValueError("Invalid clip timestamp.")
    return seconds


def validate_query_clip(path: Path, filename: str) -> float:
    """Check the actual container, moving video stream and duration, including streaming WebM."""
    expected = QUERY_FORMATS.get(Path(filename).suffix.lower())
    if not expected:
        raise ValueError("Choose an MP4, MOV or WebM video.")
    try:
        output = subprocess.check_output([
            "ffprobe", "-v", "error", "-protocol_whitelist", "file",
            "-format_whitelist", "mov,matroska", "-read_intervals", f"%+#{_MAX_PACKETS + 1}",
            "-show_entries", "format=format_name,duration:stream=index,codec_type,width,height,duration:"
            "stream_disposition=attached_pic:packet=stream_index,pts_time,duration_time",
            "-of", "json", str(path.resolve()),
        ], timeout=15, stderr=subprocess.PIPE)
        info = json.loads(output)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ValueError("Cannot verify this video. Check the clip and FFprobe installation.") from exc

    container = info.get("format", {})
    if expected not in container.get("format_name", "").split(","):
        raise ValueError("Video format does not match the file extension.")
    streams = info.get("streams", [])
    video_ids = {
        s["index"] for s in streams if s["codec_type"] == "video"
        and s.get("width") and s.get("height") and not s.get("disposition", {}).get("attached_pic")
    }
    packets = info.get("packets", [])
    if len(packets) > _MAX_PACKETS:
        raise ValueError("Too many packets in this query. Choose a shorter clip.")
    if not any(p["stream_index"] in video_ids for p in packets):
        raise ValueError("A signed query must contain video.")

    # MediaRecorder often omits duration. Measure the packet span even when a
    # header exists, allowing for a nonzero first PTS and out-of-order frames.
    duration = max(_seconds(s.get("duration")) for s in [container, *streams])
    times = [
        (_seconds(p["pts_time"]), _seconds(p.get("duration_time")))
        for p in packets if p.get("pts_time") not in (None, "N/A")
    ]
    if times:
        start = min(t for t, _ in times)
        end = max(t + length for t, length in times)
        duration = max(duration, end - start)
    if not 0 < duration <= MAX_QUERY_SECONDS:
        raise ValueError(f"Choose a video longer than zero and at most {MAX_QUERY_SECONDS:g} seconds.")
    return duration
