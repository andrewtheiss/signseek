"""Tests for the SignSeek lexical, stem, synonym, and fuzzy search engine."""
from __future__ import annotations

from signseek.models import SegmentRecord, VideoRecord
from signseek.search_engine import search_library


def _sample_videos() -> list[VideoRecord]:
    return [
        VideoRecord(
            video_id="v1",
            title="Lightning Safety ASL",
            video_path="/tmp/v1.mp4",
            media_url="/media/samples/v1.mp4",
            duration_sec=60.0,
            created_at="2026-12-24T00:00:00Z",
            index_source="iris5_live",
            segments=[
                SegmentRecord(
                    segment_id="v1_0",
                    segment_index=0,
                    start_sec=0.0,
                    end_sec=15.0,
                    duration_sec=15.0,
                    motion_valley_score=0.9,
                    transcript="When you see a lightning flash, dash inside a sturdy building immediately.",
                    index_source="iris5_live",
                ),
                SegmentRecord(
                    segment_id="v1_1",
                    segment_index=1,
                    start_sec=15.0,
                    end_sec=30.0,
                    duration_sec=15.0,
                    motion_valley_score=0.85,
                    transcript="Wait thirty minutes after the last storm before going outdoors.",
                    index_source="iris5_live",
                ),
            ],
        ),
        VideoRecord(
            video_id="v2",
            title="FCC Captioning Guide",
            video_path="/tmp/v2.mp4",
            media_url="/media/samples/v2.mp4",
            duration_sec=45.0,
            created_at="2026-12-24T00:00:00Z",
            index_source="demo_sample",
            segments=[
                SegmentRecord(
                    segment_id="v2_0",
                    segment_index=0,
                    start_sec=0.0,
                    end_sec=20.0,
                    duration_sec=20.0,
                    motion_valley_score=0.8,
                    transcript="Older analog televisions require a digital converter box to keep closed captions working.",
                    index_source="demo_sample",
                ),
            ],
        ),
    ]


def test_exact_and_token_search_returns_exact_timestamp() -> None:
    res = search_library(_sample_videos(), "lightning flash")
    assert res.total_matches >= 1
    top = res.matches[0]
    assert top.video_id == "v1"
    assert top.start_sec == 0.0
    assert top.match_type == "exact"
    assert "<mark>" in top.snippet_html


def test_synonym_expansion_finds_shelter_and_subtitles() -> None:
    res_shelter = search_library(_sample_videos(), "shelter")
    assert any(m.segment_id == "v1_0" for m in res_shelter.matches)

    res_sub = search_library(_sample_videos(), "subtitles")
    assert any(m.segment_id == "v2_0" for m in res_sub.matches)


def test_fuzzy_typo_and_video_filter() -> None:
    res = search_library(_sample_videos(), "convertr", video_id="v2")
    assert res.total_matches == 1
    assert res.matches[0].video_id == "v2"
    assert res.matches[0].start_sec == 0.0
