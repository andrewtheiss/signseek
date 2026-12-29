"""FastAPI web application for SignSeek: Ctrl+F for Signed Video."""
from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings, load_settings
from .iris_client import SignSpeakError, SignSpeakIrisClient
from .models import (
    ApiState,
    SearchResponse,
    SegmentEditRequest,
    SegmentRecord,
    SignQueryResponse,
    VideoRecord,
)
from .moments import MomentCreateRequest, MomentStore, MomentUpdateRequest, SavedMoment
from .preprocess import crop_pixels, crop_video
from .search_engine import search_library
from .segmenter import SegmentationConfig, segment_asl_video
from .store import IndexConflict, LibraryStore, export_markdown_notes, export_srt, export_vtt, file_lock, preserve_corrections
from .validation import QUERY_FORMATS, inspect_query_clip, validate_model

logger = logging.getLogger(__name__)
MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB cap


def _request_model(model: str, default: str) -> str:
    try:
        return validate_model(model, default)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:40] or "asl-video"


def _compute_api_state(iris: SignSpeakIrisClient, telemetry_path: Path) -> tuple[ApiState, str]:
    """Compute truthful API health state without burning paid inference credits."""
    if not iris.is_configured:
        return "unconfigured", "Offline library ready. Add a Sign-Speak API key to enable live recognition."

    last_entry: dict | None = None
    has_completed = False
    if telemetry_path.exists():
        for ln in telemetry_path.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            try:
                row = json.loads(ln)
            except ValueError:
                continue
            last_entry = row
            if row.get("status") == "completed":
                has_completed = True

    if last_entry:
        code = last_entry.get("error_code")
        status_code = last_entry.get("status_code")
        http_err = status_code if isinstance(status_code, int) and status_code >= 400 else None
        status = last_entry.get("status")
        if status_code == 402 or code == "insufficient_credits":
            return "credits_exhausted", "Sign-Speak account has no remaining credits."
        if code == "quota_exceeded":
            return "quota_exhausted", "Sign-Speak rolling 30-day usage quota has been reached."
        if status == "completed":
            return "ready", "Connected to Sign-Speak IRIS 5."
        if (
            status in {"error", "failed", "canceled"}
            or bool(last_entry.get("error"))
            or http_err is not None
        ):
            if code in {"invalid_api_key", "wrong_key_type", "missing_api_key"} or http_err in {401, 403}:
                return "error", "Sign-Speak authentication failed. Check SIGN_SPEAK_API_KEY."
            if code == "rate_limited" or http_err == 429:
                return "error", "Sign-Speak rate limit reached (HTTP 429). Please retry shortly."
            if status == "canceled":
                return "error", "Last IRIS 5 request was canceled."
            if http_err is not None and http_err >= 500:
                return "error", f"Last IRIS 5 request failed (HTTP {http_err})."
            if http_err is not None:
                return "error", f"Last IRIS 5 request was rejected (HTTP {http_err})."
            return "error", "Last IRIS 5 request failed."

    if has_completed:
        return "ready", "Connected to Sign-Speak IRIS 5."
    return "unverified", "Live Sign-Speak key configured; ready for first live request."


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or load_settings()
    store = LibraryStore(cfg.library_path, base_dir=cfg.base_dir)
    moment_store = MomentStore(cfg.data_dir / "moments.json")
    iris = SignSpeakIrisClient(
        api_key=cfg.sign_speak_api_key,
        base_url=cfg.sign_speak_base_url,
        telemetry_path=cfg.telemetry_path,
        cache_path=cfg.data_dir / "iris_cache.json",
        max_inline_bytes=cfg.max_inline_bytes,
        poll_interval_sec=cfg.poll_interval_sec,
        poll_timeout_sec=cfg.poll_timeout_sec,
    )

    app = FastAPI(
        title="SignSeek",
        description="Ctrl+F for Signed Video — natural-pause ASL segmentation, IRIS 5 indexing, and dual-mode visual search.",
        version="0.2.0",
    )

    static_dir = cfg.base_dir / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
    if cfg.sample_media_dir.exists():
        app.mount("/media/samples", StaticFiles(directory=str(cfg.sample_media_dir)), name="sample_media")

    @app.get("/", include_in_schema=False)
    def root() -> FileResponse:
        return FileResponse(str(static_dir / "index.html"))

    @app.get("/api/videos/{video_id}/media", include_in_schema=False)
    def serve_video_media(video_id: str) -> FileResponse:
        video = store.get(video_id)
        if not video:
            raise HTTPException(status_code=404, detail="Video not found.")
        p = Path(video.video_path)
        if not p.exists():
            raise HTTPException(status_code=404, detail="Media file missing.")
        return FileResponse(str(p), media_type="video/mp4")

    @app.get("/api/status")
    def get_status() -> dict:
        videos = store.load_all()
        total_segments = sum(len(v.segments) for v in videos)
        live_segments = sum(1 for v in videos for s in v.segments if s.index_source == "iris5_live")
        demo_segments = sum(1 for v in videos for s in v.segments if s.index_source == "demo_sample")
        human_segments = sum(1 for v in videos for s in v.segments if s.index_source == "human_corrected")
        api_state, api_detail = _compute_api_state(iris, cfg.telemetry_path)
        return {
            "app": "SignSeek",
            "version": "0.2.0",
            "live_api_configured": iris.is_configured,
            "api_state": api_state,
            "api_state_detail": api_detail,
            "api_base_url": cfg.sign_speak_base_url,
            "default_model": cfg.default_model,
            "query_model": cfg.query_model,
            "video_count": len(videos),
            "total_segments": total_segments,
            "live_iris5_segments": live_segments,
            "demo_sample_segments": demo_segments,
            "human_corrected_segments": human_segments,
        }

    @app.get("/api/videos", response_model=list[VideoRecord])
    def list_videos() -> list[VideoRecord]:
        return store.load_all()

    @app.get("/api/videos/{video_id}", response_model=VideoRecord)
    def get_video(video_id: str) -> VideoRecord:
        video = store.get(video_id)
        if not video:
            raise HTTPException(status_code=404, detail=f"Video '{video_id}' not found.")
        return video

    @app.post("/api/videos/upload", response_model=VideoRecord)
    def upload_and_segment_video(
        file: UploadFile = File(...),
        title: str = Form(""),
        description: str = Form(""),
        license_name: str = Form("User Consented Upload"),
        consent_confirmed: bool = Form(False),
        min_segment_sec: float = Form(4.0),
        max_segment_sec: float = Form(18.0),
        auto_index: bool = Form(False),
        model: str = Form(""),
    ) -> VideoRecord:
        if not consent_confirmed:
            raise HTTPException(status_code=400, detail="Signer consent confirmation is required before uploading ASL video.")
        chosen_model = _request_model(model, cfg.default_model)
        if not file.filename:
            raise HTTPException(status_code=400, detail="Missing filename.")
        ext = Path(file.filename).suffix.lower() or ".mp4"
        if ext not in {".mp4", ".webm", ".mov", ".mkv", ".ogv"}:
            raise HTTPException(status_code=400, detail=f"Unsupported video extension: {ext}")

        clean_title = title.strip() or Path(file.filename).stem.replace("_", " ").replace("-", " ").title()
        video_id = f"{_slugify(clean_title)}-{uuid.uuid4().hex[:6]}"
        dest_path = cfg.uploads_dir / f"{video_id}{ext}"

        written = 0
        try:
            with dest_path.open("wb") as out:
                while True:
                    chunk = file.file.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail="Upload exceeds 100 MB limit.")
                    out.write(chunk)
        except Exception:
            dest_path.unlink(missing_ok=True)
            raise

        seg_cfg = SegmentationConfig(
            min_segment_sec=max(2.0, min(min_segment_sec, 15.0)),
            max_segment_sec=max(6.0, min(max_segment_sec, 60.0)),
            export_clips=True,
        )
        try:
            result = segment_asl_video(video_id, dest_path, cfg.clips_dir, seg_cfg)
        except Exception as exc:
            dest_path.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail=f"Failed to segment video: {exc}") from exc

        record = VideoRecord(
            video_id=video_id,
            title=clean_title,
            description=description.strip(),
            license_name=license_name.strip() or "User Consented Upload",
            video_path=str(dest_path),
            media_url=f"/api/videos/{video_id}/media",
            duration_sec=result.metadata.duration_sec,
            width=result.metadata.width,
            height=result.metadata.height,
            fps=result.metadata.fps,
            created_at=datetime.now(timezone.utc).isoformat(),
            index_source="unindexed",
            motion_profile=result.motion_profile,
            segments=result.segments,
        )

        if auto_index and iris.is_configured:
            record = _index_video_live(record, iris, model=chosen_model)

        return store.upsert(record)

    @app.post("/api/videos/{video_id}/index", response_model=VideoRecord)
    def index_video_with_iris(
        video_id: str,
        response: Response,
        model: str = Query(default=""),
        hint: str = Query(default=""),
        mode: Literal["auto", "whole", "segments"] = Query(default="auto"),
        crop: str | None = Query(default=None, description="Normalized x,y,width,height of the signer region; 'none' clears a saved crop."),
    ) -> VideoRecord:
        video = store.get(video_id)
        if not video:
            raise HTTPException(status_code=404, detail=f"Video '{video_id}' not found.")
        chosen_model = _request_model(model, cfg.default_model)
        if not iris.is_configured:
            raise HTTPException(
                status_code=503,
                detail="SIGN_SPEAK_API_KEY is not set. Set SIGN_SPEAK_API_KEY in the server environment to run live IRIS 5 indexing.",
            )
        try:
            report = IndexReport()
            indexed = _index_video_live(
                video, iris, model=chosen_model, hint=hint.strip() or None, mode=mode, crop=crop,
                store=store, report=report,
            )
            response.headers["X-SignSeek-Omitted-Captions"] = str(report.omitted)
            if report.skipped:
                response.headers["X-SignSeek-Index-Skipped"] = "true"
            return indexed
        except IndexConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except SignSpeakError as exc:
            raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
        except (FileNotFoundError, LookupError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except CropError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def _load_moments_for_search() -> list[SavedMoment]:
        try:
            return moment_store.load_all()
        except (ValueError, OSError) as exc:
            logger.warning("Could not load saved moments for search (%s); continuing without moments.", exc)
            return []

    @app.patch("/api/videos/{video_id}/segments/{segment_id}", response_model=VideoRecord)
    def edit_segment_transcript(
        video_id: str,
        segment_id: str,
        body: SegmentEditRequest,
    ) -> VideoRecord:
        """Allow Deaf signers or educators to correct an AI-generated translation inline."""
        try:
            return store.edit_transcript(video_id, segment_id, body.transcript)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/videos/{video_id}/segments/{segment_id}/revert", response_model=VideoRecord)
    def revert_segment_transcript(
        video_id: str,
        segment_id: str,
    ) -> VideoRecord:
        """Revert a human-corrected segment back to its recorded original transcript."""
        with file_lock(store.library_path):
            video = store.get(video_id)
            if not video:
                raise HTTPException(status_code=404, detail=f"Video '{video_id}' not found.")
            found = False
            new_segments: list[SegmentRecord] = []
            for seg in video.segments:
                if seg.segment_id == segment_id:
                    found = True
                    if seg.index_source != "human_corrected" or seg.original_transcript is None:
                        raise HTTPException(
                            status_code=400,
                            detail="This segment has no recorded original transcript to revert to.",
                        )
                    restored_text = seg.original_transcript
                    restored_source = seg.original_index_source or "unindexed"
                    new_segments.append(
                        seg.model_copy(
                            update={
                                "transcript": restored_text,
                                "index_source": restored_source,
                                "original_transcript": None,
                                "original_index_source": None,
                            }
                        )
                    )
                else:
                    new_segments.append(seg)
            if not found:
                raise HTTPException(status_code=404, detail=f"Segment '{segment_id}' not found.")
            updated = video.model_copy(update={"segments": new_segments})
            return store.upsert(updated)

    @app.get("/api/search", response_model=SearchResponse)
    def search_videos(
        q: str = Query(..., min_length=1, description="Typed or signed search query"),
        video_id: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
    ) -> SearchResponse:
        videos = store.load_all()
        moments = _load_moments_for_search()
        return search_library(videos, q, video_id=video_id, limit=limit, moments=moments)

    @app.get("/api/moments", response_model=list[SavedMoment])
    def list_moments(video_id: str | None = Query(default=None)) -> list[SavedMoment]:
        return moment_store.load_all(video_id=video_id)

    @app.post("/api/moments", response_model=SavedMoment)
    def create_moment(body: MomentCreateRequest) -> SavedMoment:
        video = store.get(body.video_id)
        if not video:
            raise HTTPException(status_code=404, detail=f"Video '{body.video_id}' not found.")
        start_sec = min(max(0.0, float(body.start_sec)), video.duration_sec)
        end_sec = None
        if body.end_sec is not None:
            end_sec = min(max(start_sec, float(body.end_sec)), video.duration_sec)
        try:
            return moment_store.create(
                video_id=body.video_id,
                start_sec=start_sec,
                end_sec=end_sec,
                note=body.note,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.patch("/api/moments/{moment_id}", response_model=SavedMoment)
    def update_moment(moment_id: str, body: MomentUpdateRequest) -> SavedMoment:
        existing = moment_store.get(moment_id)
        if not existing:
            raise HTTPException(status_code=404, detail=f"Moment '{moment_id}' not found.")
        video = store.get(existing.video_id)
        max_dur = video.duration_sec if video else None
        start_sec = body.start_sec
        end_sec = body.end_sec
        if start_sec is not None and max_dur is not None:
            start_sec = min(max(0.0, float(start_sec)), max_dur)
        if end_sec is not None and max_dur is not None:
            floor = start_sec if start_sec is not None else existing.start_sec
            end_sec = min(max(floor, float(end_sec)), max_dur)
        try:
            updated = moment_store.update(
                moment_id,
                note=body.note,
                start_sec=start_sec,
                end_sec=end_sec,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail=f"Moment '{moment_id}' not found.")
        return updated

    @app.delete("/api/moments/{moment_id}")
    def delete_moment(moment_id: str) -> dict:
        if not moment_store.delete(moment_id):
            raise HTTPException(status_code=404, detail=f"Moment '{moment_id}' not found.")
        return {"deleted": True, "moment_id": moment_id}

    @app.post("/api/search/sign", response_model=SignQueryResponse)
    def search_by_signed_clip(
        file: UploadFile = File(...),
        video_id: str | None = Form(default=None),
        model: str = Form(default=""),
        fallback_query: str = Form(default=""),
    ) -> SignQueryResponse:
        """Accept a short webcam or uploaded ASL query clip, recognize via IRIS 5, and search."""
        started = time.monotonic()
        chosen_model = _request_model(model, cfg.query_model)
        ext = Path(file.filename or "").suffix.lower()
        if ext not in QUERY_FORMATS:
            raise HTTPException(status_code=422, detail="Choose an MP4, MOV or WebM video.")
        tmp_clip = cfg.uploads_dir / f"query_{uuid.uuid4().hex}{ext}"
        try:
            with tmp_clip.open("wb") as out:
                written = 0
                while chunk := file.file.read(1024 * 1024):
                    written += len(chunk)
                    if written > MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail="Signed query clip exceeds 100 MB limit.")
                    out.write(chunk)

            if iris.is_configured:
                hint = "Short ASL search query for video retrieval"
                res = iris.lookup_cached(tmp_clip, model=chosen_model, hint=hint)
                try:
                    if res is None:
                        # MediaRecorder can emit MP4 under a .webm filename. Use
                        # the verified container for the outgoing MIME type.
                        try:
                            _, suffix = inspect_query_clip(tmp_clip, file.filename or "")
                        except ValueError as exc:
                            raise HTTPException(status_code=422, detail=str(exc)) from exc
                        if suffix != ext:
                            tmp_clip = tmp_clip.rename(tmp_clip.with_suffix(suffix))
                        res = iris.translate_video_file(
                            tmp_clip, model=chosen_model, hint=hint, response_format="json",
                        )
                    recognized = res.text
                    search_res = search_library(
                        store.load_all(), recognized, video_id=video_id, moments=_load_moments_for_search()
                    )
                    return SignQueryResponse(
                        recognized_text=recognized,
                        confidence=res.confidence,
                        model=res.model,
                        mode="iris5_live",
                        iris_job_id=res.job_id,
                        latency_ms=res.latency_ms,
                        search=search_res,
                    )
                except SignSpeakError as exc:
                    raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
            else:
                demo_text = fallback_query.strip() or "Deaf culture"
                search_res = search_library(
                    store.load_all(), demo_text, video_id=video_id, moments=_load_moments_for_search()
                )
                elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
                return SignQueryResponse(
                    recognized_text=demo_text,
                    confidence=None,
                    model=chosen_model,
                    mode="demo_fallback",
                    iris_job_id=None,
                    latency_ms=elapsed_ms,
                    search=search_res,
                    note="Offline Demo Fallback: SIGN_SPEAK_API_KEY is not configured. Edit the recognized query box below or configure SIGN_SPEAK_API_KEY for live IRIS 5 recognition.",
                )
        finally:
            tmp_clip.unlink(missing_ok=True)

    @app.get("/api/videos/{video_id}/export/{fmt}")
    def export_video_notes(
        video_id: str,
        fmt: Literal["md", "json", "vtt", "srt"],
    ):
        video = store.get(video_id)
        if not video:
            raise HTTPException(status_code=404, detail=f"Video '{video_id}' not found.")
        if fmt == "json":
            return JSONResponse(
                content=store.portable(video).model_dump(mode="json"),
                headers={"Content-Disposition": f'attachment; filename="{video_id}_notes.json"'},
            )
        if fmt == "md":
            return PlainTextResponse(
                content=export_markdown_notes(video),
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{video_id}_notes.md"'},
            )
        if fmt == "vtt":
            return PlainTextResponse(
                content=export_vtt(video),
                media_type="text/vtt; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{video_id}.vtt"'},
            )
        return PlainTextResponse(
            content=export_srt(video),
            media_type="application/x-subrip; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{video_id}.srt"'},
        )

    @app.get("/api/telemetry")
    def get_telemetry(limit: int = Query(default=50, ge=1, le=200)) -> dict:
        if not cfg.telemetry_path.exists():
            return {"count": 0, "total_input_seconds": 0.0, "entries": []}
        lines = [ln for ln in cfg.telemetry_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        entries = [json.loads(ln) for ln in lines[-limit:]]
        total_sec = sum(float(e.get("input_seconds") or 0.0) for e in entries)
        return {
            "count": len(lines),
            "total_input_seconds": round(total_sec, 3),
            "entries": list(reversed(entries)),
        }

    return app


class CropError(ValueError):
    """Invalid crop region or failed crop preprocessing."""


class _CroppedIris:
    """Send cropped copies to IRIS 5 while retaining original playback media."""

    def __init__(self, iris: SignSpeakIrisClient, crop: str, directory: Path):
        self.iris = iris
        self.crop = crop
        self.directory = directory
        self.count = 0

    def translate_video_file(self, clip_path: Path, **kwargs):
        self.count += 1
        destination = self.directory / f"crop_{self.count:03d}.mp4"
        try:
            crop_video(clip_path, destination, self.crop)
        except FileNotFoundError:
            raise
        except (ValueError, RuntimeError) as exc:
            raise CropError(str(exc)) from exc
        return self.iris.translate_video_file(destination, **kwargs)


@dataclass
class IndexReport:
    omitted: int = 0
    skipped: bool = False


def _fully_corrected(video: VideoRecord) -> bool:
    end = 0.0
    for seg in sorted(video.segments, key=lambda s: s.start_sec):
        if seg.index_source != "human_corrected":
            continue
        if seg.start_sec > end:
            break
        end = max(end, seg.end_sec)
    return end > 0 and end >= video.duration_sec


def _index_video_live(
    video: VideoRecord,
    iris: SignSpeakIrisClient,
    *,
    model: str,
    hint: str | None = None,
    mode: Literal["auto", "whole", "segments"] = "auto",
    crop: str | None = None,
    store: LibraryStore | None = None,
    report: IndexReport | None = None,
) -> VideoRecord:
    """Index a video, optionally cropping to a saved or newly supplied signer region."""
    if _fully_corrected(video) or (mode == "segments" and all(
        s.index_source == "human_corrected" for s in video.segments
    )):
        if report is not None:
            report.skipped = True
        return video
    chosen = video.signer_crop if crop is None else crop.strip()
    if chosen and chosen.lower() == "none":
        chosen = None

    def recognize(client) -> VideoRecord:
        result = _index_video_media(video, client, model=model, hint=hint, mode=mode, store=store)
        result = result.model_copy(update={"signer_crop": chosen or None})
        saved = store.commit_index(video, result) if store is not None else preserve_corrections(video, result)
        if report is not None:
            retained = {(s.segment_id, s.iris_job_id) for s in saved.segments if s.index_source != "human_corrected"}
            report.omitted = sum(
                s.index_source != "human_corrected" and (s.segment_id, s.iris_job_id) not in retained
                for s in result.segments
            )
        return saved

    if not chosen:
        return recognize(iris)
    try:
        full_path = Path(video.video_path)
        if not full_path.exists():
            raise FileNotFoundError(f"Video file not found: {full_path}")
        from .segmenter import probe_video
        meta = probe_video(full_path)
        crop_pixels(chosen, meta.width, meta.height)
    except FileNotFoundError:
        raise
    except ValueError as exc:
        raise CropError(str(exc)) from exc
    with tempfile.TemporaryDirectory(prefix="signseek-crop-") as tmp:
        cropped = _CroppedIris(iris, chosen, Path(tmp))
        return recognize(cropped)


def _index_video_media(
    video: VideoRecord,
    iris: SignSpeakIrisClient,
    *,
    model: str,
    hint: str | None = None,
    mode: Literal["auto", "whole", "segments"] = "auto",
    store: LibraryStore | None = None,
) -> VideoRecord:
    """Index video atomically via IRIS 5 (whole-video native timed segments for <=180s or per-segment)."""
    # Keep using whole-video indexing for a long video that was previously indexed whole,
    # so reindexing reuses its cached result instead of submitting many new segments.
    unreviewed = [s for s in video.segments if s.index_source != "human_corrected"]
    previously_whole = (
        video.duration_sec > 180.0
        and bool(unreviewed)
        and all(s.split_reason == "iris_native" and s.iris_job_id for s in unreviewed)
    )
    use_whole = mode == "whole" or (mode == "auto" and (video.duration_sec <= 180.0 or previously_whole))
    full_path = Path(video.video_path)

    if use_whole and full_path.exists():
        res = iris.translate_video_file(
            full_path,
            model=model,
            hint=hint or video.title,
            response_format="json",
            metadata={"video_id": video.video_id, "mode": "whole"},
        )
        # A completed whole-video job is already billed. Never silently submit
        # every segment again if IRIS returns no timed segments.
        if res.segments:
            native_segs: list[SegmentRecord] = []
            for idx, s in enumerate(res.segments):
                start = round(float(s.get("start", 0.0)), 3)
                end = round(float(s.get("end", start + 1.0)), 3)
                native_segs.append(
                    SegmentRecord(
                        segment_id=s.get("id") or f"{video.video_id}_iris_{idx:03d}",
                        segment_index=idx,
                        start_sec=start,
                        end_sec=end,
                        duration_sec=round(max(0.1, end - start), 3),
                        motion_valley_score=1.0,
                        split_reason="iris_native",
                        transcript=(s.get("text") or "").strip(),
                        confidence=res.confidence,
                        iris_job_id=res.job_id,
                        iris_model=res.model,
                        index_source="iris5_live",
                        input_seconds_billed=res.input_seconds if idx == 0 else 0.0,
                    )
                )
        else:
            # Keep one editable span tied to the completed job, even when empty.
            native_segs = [
                SegmentRecord(
                    segment_id=f"{video.video_id}_iris_000",
                    segment_index=0,
                    start_sec=0.0,
                    end_sec=video.duration_sec,
                    duration_sec=video.duration_sec,
                    motion_valley_score=1.0,
                    split_reason="video_end",
                    transcript=res.text,
                    confidence=res.confidence,
                    iris_job_id=res.job_id,
                    iris_model=res.model,
                    index_source="iris5_live",
                    input_seconds_billed=res.input_seconds,
                )
            ]
        return video.model_copy(update={"segments": native_segs, "index_source": "iris5_live"})

    if use_whole:
        raise FileNotFoundError(f"Video file not found: {full_path}")

    missing = [
        seg.segment_id for seg in unreviewed if not seg.clip_path or not Path(seg.clip_path).is_file()
    ]
    if missing:
        raise FileNotFoundError(
            f"Segment clips are missing ({len(missing)}). Use --mode whole or regenerate the clips before per-segment indexing."
        )

    updated_segments: list[SegmentRecord] = []
    for seg in video.segments:
        if store is not None:
            # A later clip may have been reviewed while an earlier request ran.
            current = store.get(video.video_id)
            latest = next((s for s in current.segments if s.segment_id == seg.segment_id), None) if current else None
            if latest is None:
                raise LookupError("Segment changed while indexing. Reload the video.")
            if latest.index_source == "human_corrected":
                seg = latest
        if seg.index_source == "human_corrected":
            updated_segments.append(seg)
            continue
        clip_path = Path(seg.clip_path) if seg.clip_path else None
        if not clip_path or not clip_path.exists():
            raise FileNotFoundError(f"Segment clip not found for {seg.segment_id}.")
        res = iris.translate_video_file(
            clip_path,
            model=model,
            hint=hint or video.title,
            response_format="json",
            metadata={"video_id": video.video_id, "segment_id": seg.segment_id},
        )
        updated_segments.append(
            seg.model_copy(
                update={
                    "reference_text": seg.reference_text or seg.transcript,
                    "transcript": res.text,
                    "confidence": res.confidence,
                    "iris_job_id": res.job_id,
                    "iris_model": res.model,
                    "index_source": "iris5_live",
                    "input_seconds_billed": res.input_seconds,
                }
            )
        )
    recognized = any(s.index_source != "human_corrected" for s in updated_segments)
    return video.model_copy(update={
        "segments": updated_segments, "index_source": "iris5_live" if recognized else video.index_source,
    })


app = create_app()
