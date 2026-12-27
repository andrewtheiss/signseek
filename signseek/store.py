"""JSON persistence layer and study-note / caption exporters for SignSeek."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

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


_LOCKS_GUARD = threading.Lock()
_LOCKS: dict[str, threading.RLock] = {}


def atomic_write_text(path: Path, text: str) -> None:
    """Write to a unique sibling file and atomically replace the destination."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        mode = (path.stat().st_mode & 0o777) if path.exists() else 0o644
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class LibraryStore:
    """Local JSON store for indexed ASL videos. Paths are stored relative to the repository."""

    def __init__(self, library_path: Path, base_dir: Path | None = None) -> None:
        self.library_path = Path(library_path)
        self.library_path.parent.mkdir(parents=True, exist_ok=True)
        self.base_dir = Path(base_dir or self.library_path.absolute().parent.parent).resolve()
        key = str(self.library_path.resolve())
        with _LOCKS_GUARD:
            self._lock = _LOCKS.setdefault(key, threading.RLock())

    @contextmanager
    def _locked(self):
        with self._lock:
            yield

    def _resolve_path(self, value: str) -> str:
        p = Path(value)
        if not p.is_absolute():
            return str((self.base_dir / Path(*PurePosixPath(value.replace("\\", "/")).parts)).resolve())
        resolved = p.resolve()
        if resolved.is_relative_to(self.base_dir):
            return str(resolved)
        # Migrate libraries written by older versions in another checkout.
        parts = PurePosixPath(value.replace("\\", "/")).parts
        for i, part in enumerate(parts):
            if part == "sample_media" or (
                part == "data" and i + 1 < len(parts) and parts[i + 1] in {"clips", "uploads"}
            ):
                candidate = self.base_dir.joinpath(*parts[i:])
                if candidate.exists():
                    return str(candidate.resolve())
        return value

    def _portable_path(self, value: str) -> str:
        p = Path(self._resolve_path(value))
        if p.is_absolute():
            resolved = p.resolve()
            if resolved.is_relative_to(self.base_dir):
                return resolved.relative_to(self.base_dir).as_posix()
        return str(p)

    def _map_paths(self, video: VideoRecord, fn) -> VideoRecord:
        return video.model_copy(
            update={
                "video_path": fn(video.video_path),
                "segments": [
                    seg.model_copy(update={"clip_path": fn(seg.clip_path)}) if seg.clip_path else seg
                    for seg in video.segments
                ],
            }
        )

    def portable(self, video: VideoRecord) -> VideoRecord:
        return self._map_paths(video, self._portable_path)

    def load_all(self) -> list[VideoRecord]:
        if not self.library_path.exists():
            return []
        raw = json.loads(self.library_path.read_text(encoding="utf-8"))
        return [self._map_paths(VideoRecord.model_validate(item), self._resolve_path) for item in raw]

    def save_all(self, videos: list[VideoRecord]) -> None:
        with self._locked():
            payload = [self.portable(v).model_dump(mode="json") for v in videos]
            atomic_write_text(self.library_path, json.dumps(payload, indent=2))

    def get(self, video_id: str) -> VideoRecord | None:
        for v in self.load_all():
            if v.video_id == video_id:
                return v
        return None

    def upsert(self, video: VideoRecord) -> VideoRecord:
        with self._locked():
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
        return self._map_paths(video, self._resolve_path)


def export_markdown_notes(video: VideoRecord) -> str:
    """Export timestamped Deaf-accessible study notes in Markdown."""
    lines = [
        f"# {video.title} — Timestamped ASL Study Notes",
        "",
        f"- **Duration:** {format_timestamp_short(video.duration_sec)} ({video.duration_sec:.1f}s)",
        f"- **Segments:** {len(video.segments)} transcript segments",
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
