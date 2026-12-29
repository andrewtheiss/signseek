"""Data models for SignSeek."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field, field_validator


IndexSource = Literal["iris5_live", "demo_sample", "human_corrected", "unindexed"]
ApiState = Literal["unconfigured", "unverified", "ready", "credits_exhausted", "quota_exhausted", "error"]


class SegmentRecord(BaseModel):
    segment_id: str
    segment_index: int
    start_sec: float
    end_sec: float
    duration_sec: float
    motion_valley_score: float = Field(ge=0.0, le=1.0)
    mean_motion: float = Field(ge=0.0, le=1.0, default=0.0)
    split_reason: Literal["natural_pause", "max_duration_fallback", "video_end", "iris_native"] = "natural_pause"
    clip_path: str | None = None
    transcript: str = ""
    original_transcript: str | None = None
    original_index_source: IndexSource | None = None
    reference_text: str | None = None
    confidence: float | None = None
    iris_job_id: str | None = None
    iris_model: str | None = None
    index_source: IndexSource = "unindexed"
    input_seconds_billed: float | None = None


class VideoRecord(BaseModel):
    video_id: str
    title: str
    description: str = ""
    source_url: str | None = None
    license_name: str = "User Consented Upload"
    attribution: str = ""
    video_path: str
    media_url: str
    duration_sec: float
    width: int = 0
    height: int = 0
    fps: float = 0.0
    created_at: str
    index_source: IndexSource = "unindexed"
    signer_crop: str | None = None
    motion_profile: list[float] = Field(default_factory=list)
    segments: list[SegmentRecord] = Field(default_factory=list)


class SearchMatch(BaseModel):
    video_id: str
    video_title: str
    segment_id: str
    segment_index: int
    start_sec: float
    end_sec: float
    duration_sec: float
    score: float
    match_type: Literal["exact", "token", "stem", "synonym", "fuzzy"]
    matched_terms: list[str]
    transcript: str
    snippet_html: str
    confidence: float | None = None
    index_source: IndexSource | Literal["saved_moment"]
    source_kind: Literal["segment", "moment"] = "segment"
    moment_id: str | None = None


class SearchResponse(BaseModel):
    query: str
    normalized_query: str
    total_matches: int
    video_id_filter: str | None = None
    matches: list[SearchMatch]
    fallback: bool = False


class SignQueryResponse(BaseModel):
    recognized_text: str
    confidence: float | None = None
    model: str
    # "iris5_live": IRIS 5 ran a new job for this request.
    # "iris5_saved": an earlier IRIS 5 result was replayed; nothing was sent or billed.
    mode: Literal["iris5_live", "iris5_saved"]
    iris_job_id: str | None = None
    # Time this request took. For "iris5_saved" this is not a recognition time.
    latency_ms: float
    search: SearchResponse
    note: str | None = None
    # Only for "iris5_saved": when the result was recorded and how long it took then, if known.
    saved_recorded_at: str | None = None
    saved_latency_ms: float | None = None
    # Only for "iris5_saved": who replayed it. "local" = this server's saved results, nothing
    # was sent. "sign_speak" = the clip was sent, and Sign-Speak returned the job an earlier
    # identical request created instead of running a new one.
    saved_source: Literal["local", "sign_speak"] | None = None
    example_id: str | None = None


class SignedExample(BaseModel):
    """A bundled signed query clip with a saved IRIS 5 result."""

    id: str
    label: str
    description: str = ""
    media_url: str
    duration_sec: float | None = None
    model: str
    recorded_date: str | None = None
    source_url: str | None = None
    license_name: str = ""
    attribution: str = ""


class RealtimeSessionResponse(BaseModel):
    """One-session credentials for the browser's WebRTC call. Never contains the secret key."""

    client_secret: str
    expires_at: int | None = None
    calls_url: str
    ice_servers: list[dict] = Field(default_factory=list)
    model: str
    interim_model: str | None = None
    max_utterance_sec: float


class SegmentEditRequest(BaseModel):
    transcript: str = Field(min_length=1, max_length=4000)

    @field_validator("transcript")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Transcript cannot be blank.")
        return value.strip()


class TelemetryEntry(BaseModel):
    timestamp: str
    endpoint: str
    method: str
    model: str | None = None
    job_id: str | None = None
    status_code: int | None = None
    error_code: str | None = None
    status: str
    latency_ms: float
    input_seconds: float | None = None
    clip_bytes: int | None = None
    error: str | None = None
