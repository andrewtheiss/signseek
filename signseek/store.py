"""JSON persistence layer and study-note / caption exporters for SignSeek."""
from __future__ import annotations

import json
from pathlib import Path

from .models import VideoRecord


def format_timestamp_hms(seconds: float, comma_ms: bool = False) -> str:
    ms = int(round((seconds - int(seconds)) * 1000))
    total = int(seconds)
    if ms >= 1000:
        total += 1
        ms = 0
    hrs = total // 3600
    mins = (total % 3600) // 60
    secs = total % 60
    sep = "," if comma_ms else "."
    return f"{hrs:02d}:{mins:02d}:{secs:02d}{sep}{ms:03d}"


def format_timestamp_short(seconds: float) -> str:
    total = int(round(seconds))
    mins = total // 60
    secs = total % 60
    return f"{mins:02d}:{secs:02d}"


class LibraryStore:
    """Local JSON store for indexed ASL videos."""

    def __init__(self, library_path: Path) -> None:
        self.library_path = library_path
        self.library_path.parent.mkdir(parents=True, exist_ok=True)

    def load_all(self) -> list[VideoRecord]:
        if not self.library_path.exists():
            return []
        raw = json.loads(self.library_path.read_text(encoding="utf-8"))
        return [VideoRecord.model_validate(item) for item in raw]

    def save_all(self, videos: list[VideoRecord]) -> None:
        payload = [v.model_dump(mode="json") for v in videos]
        tmp = self.library_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.library_path)

    def get(self, video_id: str) -> VideoRecord | None:
        for v in self.load_all():
            if v.video_id == video_id:
                return v
        return None

    def upsert(self, video: VideoRecord) -> VideoRecord:
        videos = self.load_all()
        updated = False
        for i, existing in enumerate(videos):
            if existing.video_id == video.video_id:
                videos[i] = video
                updated = True
                break
        if not updated:
            videos.append(video)
        self.save_all(videos)
        return video


def export_markdown_notes(video: VideoRecord) -> str:
    """Export timestamped Deaf-accessible study notes in Markdown."""
    lines = [
        f"# {video.title} — Timestamped ASL Study Notes",
        "",
        f"- **Duration:** {format_timestamp_short(video.duration_sec)} ({video.duration_sec:.1f}s)",
        f"- **Segments:** {len(video.segments)} natural-pause chapters",
        f"- **Index Source:** {video.index_source}",
        f"- **License:** {video.license_name}",
    ]
    if video.source_url:
        lines.append(f"- **Source:** {video.source_url}")
    if video.attribution:
        lines.append(f"- **Attribution:** {video.attribution}")
    lines.extend(["", "## Segments", ""])

    for seg in video.segments:
        ts_range = f"{format_timestamp_short(seg.start_sec)} - {format_timestamp_short(seg.end_sec)}"
        conf_str = f" | confidence {seg.confidence:.2f}" if seg.confidence is not None else ""
        lines.append(f"### [{ts_range}] Segment {seg.segment_index + 1} ({seg.split_reason.replace('_', ' ')}{conf_str})")
        lines.append("")
        lines.append(seg.transcript.strip() or "_(Not yet indexed with IRIS 5)_")
        lines.append("")
    return "\n".join(lines)


def export_vtt(video: VideoRecord) -> str:
    lines = ["WEBVTT", ""]
    for seg in video.segments:
        if not seg.transcript.strip():
            continue
        lines.append(f"{format_timestamp_hms(seg.start_sec)} --> {format_timestamp_hms(seg.end_sec)}")
        lines.append(seg.transcript.strip())
        lines.append("")
    return "\n".join(lines)


def export_srt(video: VideoRecord) -> str:
    lines: list[str] = []
    cue = 1
    for seg in video.segments:
        if not seg.transcript.strip():
            continue
        lines.append(str(cue))
        lines.append(f"{format_timestamp_hms(seg.start_sec, comma_ms=True)} --> {format_timestamp_hms(seg.end_sec, comma_ms=True)}")
        lines.append(seg.transcript.strip())
        lines.append("")
        cue += 1
    return "\n".join(lines)
