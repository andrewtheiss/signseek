"""Deterministic natural-pause ASL video segmenter using VFR-safe frame-to-frame motion energy."""
from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import cv2
import numpy as np

from .models import SegmentRecord


@dataclass(frozen=True)
class SegmentationConfig:
    sample_fps: float = 5.0
    analysis_width: int = 320
    smooth_window_sec: float = 0.8
    min_segment_sec: float = 4.0
    max_segment_sec: float = 18.0
    pause_percentile: float = 28.0
    min_valley_prominence: float = 0.08
    export_clips: bool = True


@dataclass(frozen=True)
class VideoMetadata:
    duration_sec: float
    width: int
    height: int
    fps: float


@dataclass(frozen=True)
class SegmentationResult:
    metadata: VideoMetadata
    segments: list[SegmentRecord]
    motion_profile: list[float]


def probe_video(video_path: Path) -> VideoMetadata:
    """Read video dimensions, fps, and duration using OpenCV with safe ffprobe fallback."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"Could not open video file: {video_path}")
    try:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        duration = (frame_count / fps) if (fps > 0 and frame_count > 0) else 0.0
    finally:
        cap.release()

    if duration <= 0.0:
        try:
            out = subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
                text=True, timeout=15,
            ).strip()
        except OSError as exc:
            raise ValueError("Could not start FFprobe. Check that it is installed and on PATH.") from exc
        except subprocess.SubprocessError as exc:
            raise ValueError("FFprobe could not determine video duration.") from exc
        try:
            duration = float(out)
        except ValueError:
            duration = 0.0
    return VideoMetadata(
        duration_sec=round(duration, 3),
        width=width,
        height=height,
        fps=round(fps, 3),
    )


def compute_motion_energy(
    video_path: Path,
    sample_fps: float = 5.0,
    analysis_width: int = 320,
    smooth_window_sec: float = 0.8,
) -> tuple[np.ndarray, np.ndarray, VideoMetadata]:
    """Compute normalized, smoothed VFR-safe frame-to-frame motion energy curve in [0, 1]."""
    meta = probe_video(video_path)
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"Could not open video file: {video_path}")

    native_fps = meta.fps if meta.fps > 0 else 30.0
    step = max(1, int(round(native_fps / max(sample_fps, 0.5))))
    effective_fps = native_fps / step

    energies: list[float] = []
    timestamps: list[float] = []
    prev_gray: np.ndarray | None = None
    frame_idx = 0
    last_t = -1.0

    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            if frame_idx % step == 0:
                h, w = frame.shape[:2]
                if w > analysis_width:
                    scale = analysis_width / float(w)
                    frame = cv2.resize(frame, (analysis_width, max(1, int(round(h * scale)))))
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                gray = cv2.GaussianBlur(gray, (5, 5), 0)

                pos_msec = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
                t_sec = (pos_msec / 1000.0) if (pos_msec > 0.0 and (pos_msec / 1000.0) > last_t) else (frame_idx / native_fps)
                last_t = t_sec

                if prev_gray is None:
                    energies.append(0.0)
                else:
                    diff = cv2.absdiff(gray, prev_gray)
                    energies.append(float(np.mean(diff)))
                timestamps.append(t_sec)
                prev_gray = gray
            frame_idx += 1
    finally:
        cap.release()

    if not energies:
        return np.array([0.0]), np.array([0.0]), meta

    raw = np.asarray(energies, dtype=np.float64)
    ts = np.asarray(timestamps, dtype=np.float64)
    if meta.duration_sec <= 0.0 and len(ts) > 0:
        meta = VideoMetadata(duration_sec=round(float(ts[-1]), 3), width=meta.width, height=meta.height, fps=meta.fps)

    win = max(1, int(round(smooth_window_sec * effective_fps)))
    if win % 2 == 0:
        win += 1
    if len(raw) >= win and win > 1:
        kernel = np.ones(win, dtype=np.float64) / float(win)
        padded = np.pad(raw, win // 2, mode="edge")
        smoothed = np.convolve(padded, kernel, mode="valid")
    else:
        smoothed = raw.copy()

    p95 = float(np.percentile(smoothed, 95)) if len(smoothed) > 1 else float(np.max(smoothed))
    denom = p95 if p95 > 1e-6 else max(float(np.max(smoothed)), 1e-6)
    norm = np.clip(smoothed / denom, 0.0, 1.0)
    return ts, norm, meta


def find_pause_boundaries(
    timestamps: np.ndarray,
    motion_norm: np.ndarray,
    duration_sec: float,
    cfg: SegmentationConfig,
) -> list[tuple[float, float, float, float, Literal["natural_pause", "max_duration_fallback", "video_end"]]]:
    """Deterministically partition [0, duration_sec] at natural low-motion pause valleys."""
    if duration_sec <= cfg.max_segment_sec or len(timestamps) < 3:
        mean_m = float(np.mean(motion_norm)) if len(motion_norm) else 0.0
        return [(0.0, round(duration_sec, 3), round(1.0 - mean_m, 4), round(mean_m, 4), "video_end")]

    pause_thresh = float(np.percentile(motion_norm, cfg.pause_percentile))
    pause_thresh = min(max(pause_thresh, 0.12), 0.45)

    local_minima: list[int] = []
    for i in range(1, len(motion_norm) - 1):
        if motion_norm[i] <= motion_norm[i - 1] and motion_norm[i] <= motion_norm[i + 1]:
            if motion_norm[i] <= pause_thresh:
                left = max(0, i - 10)
                right = min(len(motion_norm), i + 11)
                local_peak = float(np.max(motion_norm[left:right]))
                if (local_peak - float(motion_norm[i])) >= cfg.min_valley_prominence or motion_norm[i] <= 0.15:
                    local_minima.append(i)

    segments: list[tuple[float, float, float, float, Literal["natural_pause", "max_duration_fallback", "video_end"]]] = []
    seg_start = 0.0

    while seg_start < duration_sec - 0.25:
        remaining = duration_sec - seg_start
        if remaining <= cfg.max_segment_sec:
            mask = (timestamps >= seg_start) & (timestamps <= duration_sec)
            mean_m = float(np.mean(motion_norm[mask])) if np.any(mask) else 0.0
            segments.append((round(seg_start, 3), round(duration_sec, 3), 1.0, round(mean_m, 4), "video_end"))
            break

        min_cut = seg_start + cfg.min_segment_sec
        max_cut = min(duration_sec - cfg.min_segment_sec * 0.5, seg_start + cfg.max_segment_sec)
        if max_cut <= min_cut:
            max_cut = min(duration_sec, seg_start + cfg.max_segment_sec)

        candidates = [
            idx for idx in local_minima
            if min_cut <= float(timestamps[idx]) <= max_cut
        ]

        if candidates:
            target_t = seg_start + 0.65 * cfg.max_segment_sec
            best_idx = min(
                candidates,
                key=lambda idx: float(motion_norm[idx]) + 0.08 * abs(float(timestamps[idx]) - target_t) / cfg.max_segment_sec,
            )
            cut_t = float(timestamps[best_idx])
            valley_score = round(float(np.clip(1.0 - motion_norm[best_idx], 0.0, 1.0)), 4)
            reason: Literal["natural_pause", "max_duration_fallback", "video_end"] = "natural_pause"
        else:
            window_indices = np.where((timestamps >= min_cut) & (timestamps <= max_cut))[0]
            if len(window_indices) > 0:
                best_idx = int(window_indices[int(np.argmin(motion_norm[window_indices]))])
                cut_t = float(timestamps[best_idx])
                valley_score = round(float(np.clip(1.0 - motion_norm[best_idx], 0.0, 1.0)), 4)
            else:
                cut_t = max_cut
                valley_score = 0.0
            reason = "max_duration_fallback"

        mask = (timestamps >= seg_start) & (timestamps <= cut_t)
        mean_m = float(np.mean(motion_norm[mask])) if np.any(mask) else 0.0
        segments.append((round(seg_start, 3), round(cut_t, 3), valley_score, round(mean_m, 4), reason))
        seg_start = cut_t

    return segments


def run_ffmpeg_atomic(cmd: list[str], destination: Path) -> Path:
    """Publish only a complete encode, keeping any existing output on failure."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".encode-") as tmp:
        output = Path(tmp) / destination.name
        try:
            subprocess.run([*cmd, str(output)], check=True, capture_output=True, timeout=300)
        except OSError as exc:
            raise ValueError("Could not start FFmpeg. Check that it is installed and on PATH.") from exc
        except subprocess.TimeoutExpired as exc:
            raise ValueError("FFmpeg timed out after five minutes.") from exc
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or b"").decode(errors="replace").strip()
            raise ValueError(f"FFmpeg could not encode the video: {detail}") from exc
        if not output.is_file() or output.stat().st_size == 0:
            raise ValueError("FFmpeg produced no video.")
        output.replace(destination)
    return destination


def export_clip_ffmpeg(
    source_video: Path,
    dest_clip: Path,
    start_sec: float,
    end_sec: float,
) -> Path:
    """Cut a clean, keyframe-accurate MP4 clip for IRIS 5 indexing."""
    duration = max(0.2, end_sec - start_sec)
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-ss",
        f"{start_sec:.3f}",
        "-i",
        str(source_video),
        "-t",
        f"{duration:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "24",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-an",
    ]
    return run_ffmpeg_atomic(cmd, dest_clip)


def downsample_profile(motion_norm: np.ndarray, points: int = 120) -> list[float]:
    """Compact motion sparkline for the visual timeline scrubber."""
    if len(motion_norm) == 0:
        return []
    if len(motion_norm) <= points:
        return [round(float(v), 3) for v in motion_norm]
    bins = np.array_split(motion_norm, points)
    return [round(float(np.mean(b)), 3) for b in bins]


def segment_asl_video(
    video_id: str,
    video_path: Path,
    clips_dir: Path,
    cfg: SegmentationConfig | None = None,
) -> SegmentationResult:
    """Run full natural-pause segmentation and optionally export individual MP4 clips."""
    config = cfg or SegmentationConfig()
    timestamps, motion_norm, meta = compute_motion_energy(
        video_path=video_path,
        sample_fps=config.sample_fps,
        analysis_width=config.analysis_width,
        smooth_window_sec=config.smooth_window_sec,
    )
    raw_bounds = find_pause_boundaries(timestamps, motion_norm, meta.duration_sec, config)

    video_clips_dir = clips_dir / video_id
    segments: list[SegmentRecord] = []
    for idx, (start_sec, end_sec, valley_score, mean_motion, reason) in enumerate(raw_bounds):
        clip_path_str: str | None = None
        if config.export_clips:
            clip_file = video_clips_dir / f"seg_{idx:03d}.mp4"
            export_clip_ffmpeg(video_path, clip_file, start_sec, end_sec)
            clip_path_str = str(clip_file)

        segments.append(
            SegmentRecord(
                segment_id=f"{video_id}_seg_{idx:03d}",
                segment_index=idx,
                start_sec=start_sec,
                end_sec=end_sec,
                duration_sec=round(end_sec - start_sec, 3),
                motion_valley_score=valley_score,
                mean_motion=mean_motion,
                split_reason=reason,
                clip_path=clip_path_str,
            )
        )

    return SegmentationResult(
        metadata=meta,
        segments=segments,
        motion_profile=downsample_profile(motion_norm, points=120),
    )
