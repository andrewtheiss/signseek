"""JSON persistence layer and study-note / caption exporters for SignSeek."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from collections.abc import Callable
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
_LOCKS: dict[tuple[int, Path], threading.RLock] = {}
_LOCAL = threading.local()


@contextmanager
def file_lock(path: Path):
    """Lock a stable sibling across atomic replaces. Only the outer call takes the OS lock."""
    path = path.resolve()
    key = (os.getpid(), path)
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(key, threading.RLock())
    with lock:
        if not hasattr(_LOCAL, "held"):
            _LOCAL.held = set()
        if key in _LOCAL.held:
            yield
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        # Never unlink this file. Waiters must all lock the same inode.
        with path.with_name(path.name + ".lock").open("a+b") as fh:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                while True:
                    try:
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except PermissionError:
                        time.sleep(0.025)
            else:
                import fcntl

                fcntl.flock(fh, fcntl.LOCK_EX)
            _LOCAL.held.add(key)
            try:
                yield
            finally:
                _LOCAL.held.remove(key)
                if os.name == "nt":
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                # Closing the descriptor also releases flock on Unix.


class IndexConflict(RuntimeError):
    """Another recognition job replaced the index while this one ran."""


def _index_identity(video: VideoRecord) -> list[tuple]:
    # Transcript edits and reverts leave the underlying job and timing intact.
    return [(s.segment_id, s.iris_job_id, s.start_sec, s.end_sec) for s in video.segments]


def preserve_corrections(
    current: VideoRecord, indexed: VideoRecord, *, before: VideoRecord | None = None
) -> VideoRecord:
    """Keep reviewed intervals intact even if IRIS split, joined or omitted them."""
    if before is not None and _index_identity(current) != _index_identity(before):
        raise IndexConflict("Another index was saved during recognition. Reload the video.")
    # An edit can also be a revert. Respect changes made since the snapshot,
    # including skipped clips which were reverted during another paid call.
    baseline = {s.segment_id: s for s in (before or current).segments}
    skipped = {s.segment_id for s in indexed.segments if s.index_source == "human_corrected"}
    kept = [
        s for s in current.segments
        if s.index_source == "human_corrected" or s.segment_id in skipped or baseline.get(s.segment_id) != s
    ]
    if not kept:
        return indexed
    # No word timestamps are available to divide a conflicting machine caption.
    # Leave touching (half-open) intervals alone and never duplicate a correction.
    fresh = [
        s for s in indexed.segments
        if s.index_source != "human_corrected" and not any(
            s.segment_id == old.segment_id or (s.start_sec < old.end_sec and old.start_sec < s.end_sec)
            for old in kept
        )
    ]
    # If every result conflicts, keep the other searchable passages too.
    if not fresh:
        return current
    # Whole-video usage belongs to the job. If its first caption conflicts,
    # carry the charge on the first surviving caption from that same job.
    first = indexed.segments[0]
    if (first.split_reason == "iris_native" and first.input_seconds_billed
            and first.iris_job_id == fresh[0].iris_job_id and first is not fresh[0]
            and not any(s.iris_job_id == first.iris_job_id and s.input_seconds_billed for s in kept)):
        fresh[0] = fresh[0].model_copy(update={"input_seconds_billed": first.input_seconds_billed})
    merged = kept + fresh
    merged.sort(key=lambda s: s.start_sec)
    return indexed.model_copy(update={
        "segments": [s.model_copy(update={"segment_index": i}) for i, s in enumerate(merged)]
    })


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
        # On Windows even a short-lived external reader without FILE_SHARE_DELETE
        # can block replacement. Retry the same completed file, never truncate.
        for attempt in range(11):
            try:
                os.replace(tmp, path)
                break
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in (5, 32) or attempt == 10:
                    raise
                time.sleep(0.025)
    finally:
        tmp.unlink(missing_ok=True)


class LibraryStore:
    """Local JSON store for indexed ASL videos. Paths are stored relative to the repository."""

    def __init__(self, library_path: Path, base_dir: Path | None = None) -> None:
        self.library_path = Path(library_path)
        self.library_path.parent.mkdir(parents=True, exist_ok=True)
        self.base_dir = Path(base_dir or self.library_path.absolute().parent.parent).resolve()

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
        with file_lock(self.library_path):
            if not self.library_path.exists():
                return []
            raw = json.loads(self.library_path.read_text(encoding="utf-8"))
        return [self._map_paths(VideoRecord.model_validate(item), self._resolve_path) for item in raw]

    def save_all(self, videos: list[VideoRecord]) -> None:
        with file_lock(self.library_path):
            payload = [self.portable(v).model_dump(mode="json") for v in videos]
            atomic_write_text(self.library_path, json.dumps(payload, indent=2))

    def get(self, video_id: str) -> VideoRecord | None:
        for v in self.load_all():
            if v.video_id == video_id:
                return v
        return None

    def upsert(self, video: VideoRecord) -> VideoRecord:
        with file_lock(self.library_path):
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

    def update(self, video_id: str, change: Callable[[VideoRecord], VideoRecord]) -> VideoRecord:
        """Apply a local change to the latest version. Never perform recognition here."""
        with file_lock(self.library_path):
            videos = self.load_all()
            for i, video in enumerate(videos):
                if video.video_id == video_id:
                    videos[i] = change(video)
                    self.save_all(videos)
                    return videos[i]
            raise LookupError(f"Video '{video_id}' not found.")

    def commit_index(self, before: VideoRecord, indexed: VideoRecord) -> VideoRecord:
        def merge(current: VideoRecord) -> VideoRecord:
            updated = preserve_corrections(current, indexed, before=before)
            return current.model_copy(update={
                "segments": updated.segments,
                "index_source": updated.index_source,
                "signer_crop": updated.signer_crop if current.signer_crop == before.signer_crop else current.signer_crop,
            })

        return self.update(before.video_id, merge)

    def edit_transcript(self, video_id: str, segment_id: str, text: str) -> VideoRecord:
        def edit(video: VideoRecord) -> VideoRecord:
            for seg in video.segments:
                if seg.segment_id == segment_id:
                    if seg.index_source != "human_corrected":
                        seg.original_transcript = seg.transcript
                        seg.original_index_source = seg.index_source
                        seg.reference_text = seg.reference_text or seg.transcript
                    seg.transcript = text
                    seg.index_source = "human_corrected"
                    return video
            raise LookupError(f"Segment '{segment_id}' not found.")

        return self.update(video_id, edit)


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
