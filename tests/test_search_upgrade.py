"""Tests for upgraded search: full sentences, paraphrases, stopwords, dedup, fallback, and evaluation."""
from __future__ import annotations

import json
from pathlib import Path

from scripts.evaluate import eval_angle2
from signseek.models import SegmentRecord, VideoRecord
from signseek.search_engine import _extract_query_tokens, score_segment, search_library
from signseek.store import LibraryStore

ROOT = Path(__file__).resolve().parent.parent


def _library_videos():
    return LibraryStore(ROOT / "data" / "library.json", base_dir=ROOT).load_all()


def test_paraphrases_kids_and_school_retrieve_relevant_segments() -> None:
    videos = _library_videos()

    kids_res = search_library(videos, "kids", limit=10)
    assert kids_res.fallback is False
    assert kids_res.total_matches >= 1
    top3_kids = [(m.video_id, m.segment_index) for m in kids_res.matches[:3]]
    assert ("cdc-parents-supporting-children", 8) in top3_kids

    school_res = search_library(videos, "school", limit=10)
    assert school_res.fallback is False
    assert school_res.total_matches >= 1
    assert (school_res.matches[0].video_id, school_res.matches[0].segment_index) == ("deaf-culture-intro", 3)


def test_full_sentence_questions_and_signed_sentence_queries() -> None:
    videos = _library_videos()

    q1 = search_library(videos, "How do kids react when they feel stressed?")
    assert q1.fallback is False
    assert (q1.matches[0].video_id, q1.matches[0].segment_index) == ("cdc-parents-supporting-children", 8)

    q2 = search_library(videos, "What should parents limit on TV and online to help worried children?")
    assert q2.fallback is False
    assert (q2.matches[0].video_id, q2.matches[0].segment_index) == ("cdc-parents-supporting-children", 20)

    q3 = search_library(videos, "Why is school difficult for Deaf students when educators are hearing?")
    assert q3.fallback is False
    assert (q3.matches[0].video_id, q3.matches[0].segment_index) == ("deaf-culture-intro", 3)

    # Long live signed-query sentence that previously failed due to linear token-count penalty.
    q4 = search_library(
        videos,
        "In 1972, a man from Hong Kong named James Wood explained the terminology about Deaf people.",
    )
    assert q4.fallback is False
    assert q4.total_matches == 4
    top3_q4 = {(m.video_id, m.segment_index) for m in q4.matches[:3]}
    assert top3_q4 == {
        ("deaf-culture-intro", 1),
        ("deaf-culture-intro", 3),
        ("deaf-community", 4),
    }

    # Bundled live IRIS 5 signed-search sentence ranks the Deaf culture definition first.
    q5 = search_library(
        videos,
        "Deaf culture, in the past, came from Deaf schools and Deaf clubs, where people came together and built up Deaf culture.",
    )
    assert q5.fallback is False
    assert q5.total_matches == 8
    assert (q5.matches[0].video_id, q5.matches[0].segment_index) == ("deaf-culture-intro", 0)


def test_broader_stopwords_and_deduplication() -> None:
    tokens = _extract_query_tokens(
        "What did they say about a Deaf culture and Deaf culture built up in the past?"
    )
    for sw in ("what", "did", "they", "about", "a", "and", "up", "in", "the"):
        assert sw not in tokens
    # Repeated 'Deaf' and 'culture' are deduplicated.
    assert tokens.count("deaf") == 1
    assert tokens.count("culture") == 1

    # Single-letter alphabet queries still preserve 'a' and 'i'.
    assert _extract_query_tokens("letter a") == ["letter", "a"]
    assert _extract_query_tokens("i") == ["i"]


def test_fallback_returns_nearest_results_instead_of_nothing_while_keeping_negatives_empty() -> None:
    videos = _library_videos()

    # Partial overlap below primary score floor triggers fallback=True with nearest moments.
    partial = search_library(videos, "baseball rules for kids")
    assert partial.fallback is True
    assert 1 <= partial.total_matches <= 5
    assert partial.matches[0].video_id == "cdc-parents-supporting-children"

    # Completely unrelated out-of-corpus queries still return 0 matches and fallback=False.
    for neg in ("chocolate cake", "bicycle repair", "lightning shelter", "quantum computing", "stock market investing"):
        res = search_library(videos, neg)
        assert res.total_matches == 0, f"Unexpected hit for {neg}: {res.matches}"
        assert res.fallback is False


def test_relaxed_fuzzy_second_pass_triggers_fallback() -> None:
    videos = _library_videos()
    # 'tradtionzz' has SequenceMatcher ratio 0.80 against 'traditions' (below 0.82 primary, above 0.76 relaxed).
    strict_score, _, _ = score_segment("tradtionzz", "Deaf culture is made up of traditions.", relaxed_fuzzy=False)
    relaxed_score, _, _ = score_segment("tradtionzz", "Deaf culture is made up of traditions.", relaxed_fuzzy=True)
    assert strict_score == 0.0
    assert relaxed_score > 0.0

    res = search_library(videos, "tradtionzz")
    assert res.fallback is True
    assert res.total_matches >= 1
    assert (res.matches[0].video_id, res.matches[0].segment_index) == ("deaf-culture-intro", 0)


def test_explicit_negation_preserves_polarity() -> None:
    videos = _library_videos()
    # 'not safe' must NOT match the affirmative passage 'Also, remind them that they are safe.'
    not_safe = search_library(videos, "not safe")
    assert not_safe.total_matches == 0
    assert not_safe.fallback is False

    # Negated queries DO match genuinely negated passages in the library.
    not_disabled = search_library(videos, "not disabled")
    assert not_disabled.total_matches >= 1
    assert (not_disabled.matches[0].video_id, not_disabled.matches[0].segment_index) == ("deaf-culture-intro", 1)

    dont_force = search_library(videos, "don't force a scared child")
    assert dont_force.total_matches >= 1
    assert (dont_force.matches[0].video_id, dont_force.matches[0].segment_index) == (
        "cdc-parents-supporting-children",
        13,
    )

    # Synthetic opposite-polarity corpus test: 'not safe' matches 'not safe' and 'unsafe', never affirmative 'safe'.
    synthetic = [
        VideoRecord(
            video_id="neg-test",
            title="Safety Polarity",
            video_path="/tmp/neg.mp4",
            media_url="/media/samples/neg.mp4",
            duration_sec=30.0,
            created_at="2026-12-29T00:00:00Z",
            index_source="iris5_live",
            segments=[
                SegmentRecord(
                    segment_id="aff",
                    segment_index=0,
                    start_sec=0.0,
                    end_sec=10.0,
                    duration_sec=10.0,
                    motion_valley_score=1.0,
                    transcript="Also, remind them that they are safe.",
                    index_source="iris5_live",
                ),
                SegmentRecord(
                    segment_id="neg_explicit",
                    segment_index=1,
                    start_sec=10.0,
                    end_sec=20.0,
                    duration_sec=10.0,
                    motion_valley_score=1.0,
                    transcript="It is not safe to stand near tall trees.",
                    index_source="iris5_live",
                ),
                SegmentRecord(
                    segment_id="neg_antonym",
                    segment_index=2,
                    start_sec=20.0,
                    end_sec=30.0,
                    duration_sec=10.0,
                    motion_valley_score=1.0,
                    transcript="Staying outside is unsafe during a thunderstorm.",
                    index_source="iris5_live",
                ),
            ],
        )
    ]
    res = search_library(synthetic, "not safe")
    hit_ids = [m.segment_id for m in res.matches]
    assert "aff" not in hit_ids
    assert hit_ids[0] == "neg_explicit"
    assert "neg_antonym" in hit_ids


def test_search_library_positional_signature_preserved() -> None:
    videos = _library_videos()
    res = search_library(videos, "United Nations", "deaf-community", 5)
    assert res.total_matches == 1
    assert res.video_id_filter == "deaf-community"
    assert res.matches[0].segment_index == 5


def test_evaluate_script_angle2_and_dev_benchmark() -> None:
    videos = _library_videos()
    report = eval_angle2(videos)
    assert report["num_queries"] == 20
    assert report["precision_at_1"] >= 0.90
    assert report["hit_at_3"] == 1.0
    assert report["negative_queries_with_no_matches"] == 4

    dev_path = ROOT / "data" / "search_benchmark_dev.json"
    assert dev_path.exists()
    dev_raw = json.loads(dev_path.read_text(encoding="utf-8"))
    assert len(dev_raw["queries"]) >= 10

    dev = report["dev_benchmark"]
    assert dev is not None
    assert dev["num_queries"] == len(dev_raw["queries"])
    assert dev["hit_at_3"] >= 0.90
    assert dev["negative_queries_with_no_matches"] == len(dev_raw["negative_queries"])
