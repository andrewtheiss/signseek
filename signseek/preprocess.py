"""Optional signer-region cropping for IRIS 5 indexing.

The original video remains the playback source. Cropping changes only the
spatial region sent for recognition; timestamps are preserved.
"""
from __future__ import annotations

import argparse
import math
import shutil
import subprocess
from pathlib import Path

from .segmenter import probe_video


def parse_crop(value: str) -> tuple[float, float, float, float]:
    """Parse normalized x,y,width,height values in the range 0 to 1."""
    try:
        parts = tuple(float(p.strip()) for p in value.split(","))
    except (ValueError, AttributeError) as exc:
        raise ValueError("Crop must be four comma-separated numbers: x,y,width,height.") from exc
    if len(parts) != 4 or not all(math.isfinite(p) for p in parts):
        raise ValueError("Crop must be four finite comma-separated numbers: x,y,width,height.")
    x, y, w, h = parts
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > 1.000001 or y + h > 1.000001:
        raise ValueError("Crop values are fractions of the frame and must stay within 0 to 1.")
    return x, y, w, h


def crop_pixels(value: str, width: int, height: int) -> tuple[int, int, int, int]:
    """Convert a normalized region to even pixel coordinates for H.264."""
    x, y, w, h = parse_crop(value)
    left = int(round(x * width / 2)) * 2
    top = int(round(y * height / 2)) * 2
    right = min(width // 2 * 2, int(round((x + w) * width / 2)) * 2)
    bottom = min(height // 2 * 2, int(round((y + h) * height / 2)) * 2)
    if right - left < 16 or bottom - top < 16:
        raise ValueError("Crop region must be at least 16 by 16 pixels.")
    return left, top, right - left, bottom - top


def crop_video(source: Path, destination: Path, crop: str) -> Path:
    """Write a cropped, video-only H.264 copy without changing the timeline."""
    source, destination = Path(source), Path(destination)
    if source.resolve() == destination.resolve():
        raise ValueError("Cropped output must be different from the source video.")
    if not source.exists():
        raise FileNotFoundError(f"Video file not found: {source}")
    meta = probe_video(source)
    x, y, w, h = crop_pixels(crop, meta.width, meta.height)
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg is required to crop videos.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(source), "-map", "0:v:0",
        "-vf", f"crop={w}:{h}:{x}:{y},setsar=1",
        "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(destination),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as exc:
        destination.unlink(missing_ok=True)
        raise ValueError(f"FFmpeg could not crop the video: {exc.stderr.strip()}") from exc
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a cropped copy to preview the signer region. No API calls.")
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--crop", required=True, help="Normalized x,y,width,height, e.g. 0,0,0.633333,1")
    args = parser.parse_args()
    try:
        crop_video(args.source, args.destination, args.crop)
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        parser.error(str(exc))
    print(f"Wrote {args.destination}")


if __name__ == "__main__":
    main()
