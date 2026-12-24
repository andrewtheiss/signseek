"""Tests for the SignSeek lexical, Snowball stem, synonym, fuzzy, and HTML-safe highlighting engine."""
from __future__ import annotations

from signseek.models import SegmentRecord, VideoRecord
from signseek.search_engine import highlight_snippet, search_library, stem_word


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
                    transcript="Staying outside near tall trees is unsafe during a thunderstorm.",
                    index_source="iris5_live",
                ),
            ],
        ),
        VideoRecord(
            video_id="v2",
            title="FCC Captioning & Alphabet",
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
                    transcript="Older televisions require a digital converter box to keep closed captions working.",
                    index_source="demo_sample",
                ),
                SegmentRecord(
                    segment_id="v2_1",
                    segment_index=1,
                    start_sec=20.0,
                    end_sec=40.0,
                    duration_sec=20.0,
                    motion_valley_score=0.8,
                    transcript="Watch letter A and letter I handshapes carefully.",
                    index_source="demo_sample",
                ),
            ],
        ),
    ]


def test_exact_phrase_uses_token_boundaries() -> None:
    """'safe' must NEVER match 'unsafe'."""
    res = search_library(_sample_videos(), "safe")
    assert res.total_matches == 0


def test_snowball_stemmer_consistency() -> None:
    assert stem_word("caption") == stem_word("captions")
    assert stem_word("warning") == stem_word("warnings")
    assert stem_word("converter") == stem_word("converters")


def test_single_letter_alphabet_queries_work() -> None:
    res = search_library(_sample_videos(), "letter a")
    assert res.total_matches >= 1
    assert res.matches[0].segment_id == "v2_1"


def test_out_of_corpus_query_returns_zero_matches() -> None:
    res = search_library(_sample_videos(), "quantum entanglement photosynthesis")
    assert res.total_matches == 0


def test_highlight_snippet_preserves_html_entities() -> None:
    """Matching '27' must never corrupt escaped apostrophe &#x27;."""
    out = highlight_snippet("Don't wait 27 seconds", ["27"])
    assert "&#x27;" in out
    assert "<mark>27</mark>" in out
    assert "&#x<mark>27</mark>" not in out


def test_synonym_and_fuzzy_search() -> None:
    assert any(m.segment_id == "v1_0" for m in search_library(_sample_videos(), "shelter").matches)
    assert any(m.segment_id == "v2_0" for m in search_library(_sample_videos(), "subtitles").matches)
    assert any(m.segment_id == "v2_0" for m in search_library(_sample_videos(), "convertr", video_id="v2").matches)
