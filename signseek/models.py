"""Data models for SignSeek."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


IndexSource = Literal["iris5_live", "demo_sample", "unindexed"]


class SegmentRecord(BaseModel):
    segment_id: str
    segment_index: int
    start_sec: float
    end_sec: float
    duration_sec: float
    motion_valley_score: float = Field(ge=0.0, le=1.0)
    mean_motion: float = Field(ge=0.0, le=1.0, default=0.0)
    split_reason: Literal["natural_pause", "max_duration_fallback", "video_end"] = "natural_pause"
    clip_path: str | None = None
    transcript: str = ""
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
    index_source: IndexSource


class SearchResponse(BaseModel):
    query: str
    normalized_query: str
    total_matches: int
    video_id_filter: str | None = None
    matches: list[SearchMatch]


class SignQueryResponse(BaseModel):
    recognized_text: str
    confidence: float | None = None
    model: str
    mode: Literal["iris5_live", "demo_fallback"]
    iris_job_id: str | None = None
    latency_ms: float
    search: SearchResponse
    note: str | None = None


class TelemetryEntry(BaseModel):
    timestamp: str
    endpoint: str
    method: str
    model: str | None = None
    job_id: str | None = None
    status_code: int | None = None
    status: str
    latency_ms: float
    input_seconds: float | None = None
    clip_bytes: int | None = None
    error: str | None = None
