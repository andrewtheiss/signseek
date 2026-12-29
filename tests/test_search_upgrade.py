"""Tests for upgraded search: full sentences, paraphrases, stopwords, dedup, fallback, and evaluation."""
from __future__ import annotations

import json
from pathlib import Path

from scripts.evaluate import eval_angle2
from signseek.search_engine import _extract_query_tokens, search_library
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
    assert q4.total_matches >= 1
    assert any(m.video_id in {"deaf-culture-intro", "deaf-community"} for m in q4.matches)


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


def test_search_library_positional_signature_preserved() -> None:
    videos = _library_videos()
    res = search_library(videos, "United Nations", "deaf-community", 5)
    assert res.total_matches == 1
    assert res.video_id_filter == "deaf-community"
    assert res.matches[0].segment_index == 5


def test_evaluate_script_angle2_and_heldout_benchmark() -> None:
    videos = _library_videos()
    report = eval_angle2(videos)
    assert report["num_queries"] == 20
    assert report["precision_at_1"] >= 0.90
    assert report["hit_at_3"] == 1.0
    assert report["negative_queries_with_no_matches"] == 4

    heldout_path = ROOT / "data" / "search_benchmark_heldout.json"
    assert heldout_path.exists()
    heldout_raw = json.loads(heldout_path.read_text(encoding="utf-8"))
    assert len(heldout_raw["queries"]) >= 10

    heldout = report["heldout_benchmark"]
    assert heldout is not None
    assert heldout["num_queries"] == len(heldout_raw["queries"])
    assert heldout["hit_at_3"] >= 0.90
    assert heldout["negative_queries_with_no_matches"] == len(heldout_raw["negative_queries"])
