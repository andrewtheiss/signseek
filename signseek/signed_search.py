"""Honest signed search.

A signed query is answered in exactly one of three ways:

* ``iris5_live``  - IRIS 5 ran a new job for this request.
* ``iris5_saved`` - an earlier IRIS 5 result for the same clip was replayed.
  Usually from this server's saved results (``saved_source="local"``): nothing
  is sent to Sign-Speak. If the clip was sent and Sign-Speak itself answered
  with the job an earlier identical request created
  (``saved_source="sign_speak"``), that is also a replay, never "live".
* refused        - no API key and no saved result. The caller gets a clear
  error. A made-up query is never returned.

The bundled signed examples (``data/signed_examples.json``) are saved results
copied from real completed jobs by ``scripts/build_signed_examples.py``.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Form, HTTPException

from .config import Settings
from .iris_client import IrisTranslationResult, SignSpeakIrisClient
from .models import SignedExample, SignQueryResponse
from .search_engine import search_library
from .store import LibraryStore
from .validation import inspect_query_clip

QUERY_HINT = "Short ASL search query for video retrieval"

NO_KEY_DETAIL = (
    "Signed search can't recognize a new clip right now: this server has no Sign-Speak API key, "
    "and this clip has no saved result. Try the signed example or type your search."
)
SAVED_NOTE = "Saved IRIS 5 result. Nothing new was sent to Sign-Speak for this search."
PROVIDER_REPLAY_NOTE = (
    "Saved IRIS 5 result. The clip was sent to Sign-Speak, which returned the result of an "
    "earlier request for the same clip instead of recognizing it again."
)

# Uploaded query clips larger than this on their long side are downscaled before
# a live request. Sign-Speak's FAQ recommends about 640x480 for speed.
DOWNSCALE_IF_LONG_SIDE_OVER = 960
DOWNSCALE_HEIGHT = 480
DOWNSCALE_TIMEOUT_SEC = 20.0


@dataclass(frozen=True)
class SavedExample:
    """A bundled query clip and the completed IRIS 5 job recorded for it."""

    id: str
    label: str
    description: str
    clip_path: Path
    media_url: str
    sha256: str
    job: dict[str, Any]
    duration_sec: float | None = None
    recorded_date: str | None = None
    original_latency_ms: float | None = None
    source_url: str | None = None
    license_name: str = ""
    attribution: str = ""

    @property
    def model(self) -> str:
        return str(self.job.get("model") or "")

    @property
    def text(self) -> str:
        return (self.job.get("text") or "").strip()

    def public(self) -> SignedExample:
        return SignedExample(
            id=self.id,
            label=self.label,
            description=self.description,
            media_url=self.media_url,
            duration_sec=self.duration_sec,
            model=self.model,
            recorded_date=self.recorded_date,
            source_url=self.source_url,
            license_name=self.license_name,
            attribution=self.attribution,
        )


@dataclass(frozen=True)
class SavedResult:
    text: str
    confidence: float | None
    model: str
    job_id: str | None
    recorded_at: str | None
    original_latency_ms: float | None = None
    example_id: str | None = None
    # "local": replayed from this server's saved results. "sign_speak": Sign-Speak replayed it.
    source: str = "local"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _recorded_at(job: dict[str, Any], fallback_date: str | None = None) -> str | None:
    """ISO time the job completed, from the job itself; else the recorded date."""
    stamp = job.get("completed_at") or job.get("created_at")
    if isinstance(stamp, (int, float)) and stamp > 0:
        return datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat()
    return fallback_date


def load_signed_examples(cfg: Settings) -> list[SavedExample]:
    """Load bundled signed examples whose clip exists and whose job completed with text.

    Reads the data directory first, then the repository's own ``data`` folder,
    so the example works when SIGNSEEK_DATA_DIR points somewhere else.
    """
    candidates = [cfg.data_dir / "signed_examples.json", cfg.base_dir / "data" / "signed_examples.json"]
    raw: Any = None
    for path in candidates:
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            break
    if not isinstance(raw, dict):
        return []

    examples: list[SavedExample] = []
    for item in raw.get("examples") or []:
        try:
            job = item["job"]
            clip_path = (cfg.base_dir / item["clip"]).resolve()
            if not isinstance(job, dict) or job.get("status") != "completed" or not (job.get("text") or "").strip():
                continue
            if not clip_path.is_file() or not clip_path.is_relative_to(cfg.base_dir.resolve()):
                continue
            examples.append(
                SavedExample(
                    id=str(item["id"]),
                    label=str(item.get("label") or item["id"]),
                    description=str(item.get("description") or ""),
                    clip_path=clip_path,
                    media_url=str(item["media_url"]),
                    sha256=str(item.get("sha256") or sha256_file(clip_path)),
                    job=job,
                    duration_sec=item.get("duration_sec"),
                    recorded_date=item.get("recorded_date"),
                    original_latency_ms=item.get("original_latency_ms"),
                    source_url=item.get("source_url"),
                    license_name=str(item.get("license_name") or ""),
                    attribution=str(item.get("attribution") or ""),
                )
            )
        except (KeyError, TypeError, ValueError, OSError):
            continue
    return examples


def _saved_from_example(example: SavedExample) -> SavedResult:
    return SavedResult(
        text=example.text,
        confidence=example.job.get("confidence"),
        model=example.model,
        job_id=example.job.get("id"),
        recorded_at=_recorded_at(example.job, example.recorded_date),
        original_latency_ms=example.original_latency_ms,
        example_id=example.id,
    )


def _saved_from_cache(
    res: IrisTranslationResult, examples: list[SavedExample], *, source: str = "local"
) -> SavedResult:
    known = next((e for e in examples if e.job.get("id") == res.job_id), None)
    return SavedResult(
        text=res.text,
        confidence=res.confidence,
        model=res.model,
        job_id=res.job_id,
        recorded_at=_recorded_at(res.raw_response or {}, known.recorded_date if known else None),
        original_latency_ms=known.original_latency_ms if known else None,
        example_id=known.id if known else None,
        source=source,
    )


def find_saved_result(
    clip_path: Path,
    iris: SignSpeakIrisClient,
    model: str,
    examples: list[SavedExample],
) -> SavedResult | None:
    """Find an earlier IRIS 5 result for exactly this clip. Never calls the network."""
    cached = iris.lookup_cached(clip_path, model=model, hint=QUERY_HINT)
    if cached is not None:
        return _saved_from_cache(cached, examples)
    if examples:
        digest = sha256_file(clip_path)
        for example in examples:
            # With a key, only replay an example recorded with the requested model;
            # otherwise the caller gets a new job with the model they asked for.
            if example.sha256 == digest and (example.model == model or not iris.is_configured):
                return _saved_from_example(example)
    return None


def _video_size(path: Path) -> tuple[int, int]:
    import cv2  # Local import: only needed for uploaded clips.

    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            return 0, 0
        return int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    finally:
        cap.release()


def prepare_query_clip(source: Path, *, enabled: bool = True) -> Path:
    """Return a smaller copy of a large query clip, or the clip itself.

    Only clips clearly larger than the recommended size are re-encoded, and any
    problem (no FFmpeg, unreadable file, timeout) falls back to the original.
    The output is deterministic for the same input and FFmpeg build, so the
    same upload reuses its cached result.
    """
    if not enabled or not shutil.which("ffmpeg"):
        return source
    try:
        width, height = _video_size(source)
    except Exception:
        return source
    if max(width, height) <= DOWNSCALE_IF_LONG_SIDE_OVER:
        return source

    dest = source.with_name(source.stem + "_small.mp4")
    scale = f"scale=-2:{DOWNSCALE_HEIGHT}" if width >= height else f"scale={DOWNSCALE_HEIGHT}:-2"
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(source), "-map", "0:v:0", "-vf", f"{scale},setsar=1", "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
        "-threads", "1", "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact",
        "-movflags", "+faststart", str(dest),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=DOWNSCALE_TIMEOUT_SEC)
    except (subprocess.SubprocessError, OSError):
        dest.unlink(missing_ok=True)
        return source
    if not dest.is_file() or dest.stat().st_size == 0 or dest.stat().st_size >= source.stat().st_size:
        dest.unlink(missing_ok=True)
        return source
    return dest


def _saved_response(
    saved: SavedResult,
    *,
    store: LibraryStore,
    video_id: str | None,
    started: float,
    moments: list | None = None,
) -> SignQueryResponse:
    search_res = search_library(store.load_all(), saved.text, video_id=video_id, moments=moments)
    return SignQueryResponse(
        recognized_text=saved.text,
        confidence=saved.confidence,
        model=saved.model,
        mode="iris5_saved",
        iris_job_id=saved.job_id,
        latency_ms=round((time.monotonic() - started) * 1000.0, 2),
        search=search_res,
        note=PROVIDER_REPLAY_NOTE if saved.source == "sign_speak" else SAVED_NOTE,
        saved_recorded_at=saved.recorded_at,
        saved_latency_ms=saved.original_latency_ms,
        saved_source="sign_speak" if saved.source == "sign_speak" else "local",
        example_id=saved.example_id,
    )


def run_signed_query(
    clip_path: Path,
    *,
    iris: SignSpeakIrisClient,
    store: LibraryStore,
    examples: list[SavedExample],
    model: str,
    video_id: str | None = None,
    downscale: bool = True,
    started: float | None = None,
    moments: list | None = None,
    validate: bool = True,
) -> SignQueryResponse:
    """Recognize one query clip and search the library.

    Raises ``HTTPException(503)`` when the clip has no saved result and no API
    key is configured. ``SignSpeakError`` from a live call is left to the caller.
    """
    started = time.monotonic() if started is None else started

    saved = find_saved_result(clip_path, iris, model, examples)
    if saved is not None:
        return _saved_response(saved, store=store, video_id=video_id, started=started, moments=moments)

    # A large clip is recognized, and saved, as its downscaled copy. Look that copy up
    # before refusing, so its saved result still works without an API key.
    source = clip_path
    if validate and iris.is_configured:
        # Only a possible paid call needs FFprobe. MediaRecorder can emit MP4 under
        # a .webm filename, so the verified container decides the outgoing type.
        try:
            _, suffix = inspect_query_clip(clip_path, clip_path.name)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if suffix != clip_path.suffix:
            source = clip_path.rename(clip_path.with_suffix(suffix))
    send_path = source
    try:
        send_path = prepare_query_clip(source, enabled=downscale)
        if send_path != source:
            cached_small = iris.lookup_cached(send_path, model=model, hint=QUERY_HINT)
            if cached_small is not None:
                return _saved_response(
                    _saved_from_cache(cached_small, examples), store=store, video_id=video_id, started=started, moments=moments
                )
        if not iris.is_configured:
            raise HTTPException(status_code=503, detail=NO_KEY_DETAIL)
        res = iris.translate_video_file(send_path, model=model, hint=QUERY_HINT, response_format="json")
    finally:
        if send_path != source:
            send_path.unlink(missing_ok=True)
        if source != clip_path:
            source.unlink(missing_ok=True)

    if res.cached:
        # The client's own cache answered. That is a replay, not a new job.
        return _saved_response(_saved_from_cache(res, examples), store=store, video_id=video_id, started=started, moments=moments)
    if getattr(res, "replayed", False):
        # Sign-Speak answered with the job an earlier identical request created (the request
        # key is derived from the clip). No new recognition ran, so this is not "live".
        return _saved_response(
            _saved_from_cache(res, examples, source="sign_speak"), store=store, video_id=video_id, started=started, moments=moments
        )

    search_res = search_library(store.load_all(), res.text, video_id=video_id, moments=moments)
    return SignQueryResponse(
        recognized_text=res.text,
        confidence=res.confidence,
        model=res.model,
        mode="iris5_live",
        iris_job_id=res.job_id,
        latency_ms=round((time.monotonic() - started) * 1000.0, 2),
        search=search_res,
    )


def build_router(cfg: Settings, store: LibraryStore, load_moments: Callable[[], list] | None = None) -> APIRouter:
    """Routes for the bundled signed examples. They never call Sign-Speak, with or without a key."""
    router = APIRouter()

    @router.get("/api/search/sign/examples", response_model=list[SignedExample])
    def list_signed_examples() -> list[SignedExample]:
        return [e.public() for e in load_signed_examples(cfg)]

    @router.post("/api/search/sign/examples/{example_id}", response_model=SignQueryResponse)
    def search_with_signed_example(example_id: str, video_id: str | None = Form(default=None)) -> SignQueryResponse:
        started = time.monotonic()
        example = next((e for e in load_signed_examples(cfg) if e.id == example_id), None)
        if example is None:
            raise HTTPException(status_code=404, detail="That signed example is not available.")
        return _saved_response(_saved_from_example(example), store=store, video_id=video_id or None, started=started,
                               moments=load_moments() if load_moments else None)

    return router
