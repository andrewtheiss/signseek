"""Dual-mode 'Ctrl+F for Signed Video' search engine.

Combines exact phrase matching, token overlap, lightweight stemming, ASL-friendly
domain synonym expansion, and fuzzy edit-distance fallback so both typed and
IRIS 5-recognized signed queries reliably jump to exact timestamps.
"""
from __future__ import annotations

import html
import re
from difflib import SequenceMatcher
from typing import Literal

from .models import SearchMatch, SearchResponse, VideoRecord


STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
    "i", "in", "is", "it", "of", "on", "or", "that", "the", "this", "to",
    "was", "what", "when", "where", "which", "who", "will", "with", "you",
}

SYNONYM_GROUPS: list[set[str]] = [
    {"lightning", "thunder", "thunderstorm", "storm", "flash", "strike", "weather"},
    {"shelter", "inside", "indoors", "building", "house", "safe", "safety", "protect"},
    {"deaf", "hard", "hearing", "hoh", "community", "asl", "sign", "signing"},
    {"caption", "captions", "captioning", "subtitle", "subtitles", "closed", "text"},
    {"television", "tv", "dtv", "digital", "analog", "broadcast", "antenna", "converter", "box"},
    {"alphabet", "letters", "fingerspell", "fingerspelling", "abc", "manual"},
    {"wait", "delay", "minutes", "thirty", "30", "after", "before"},
    {"outside", "outdoors", "open", "field", "tree", "trees", "water", "pool"},
    {"alert", "alerts", "warning", "warnings", "visual", "cue", "cues", "notification"},
    {"car", "vehicle", "metal", "roof", "hardtop", "windows"},
]

SYNONYM_MAP: dict[str, set[str]] = {}
for group in SYNONYM_GROUPS:
    for word in group:
        SYNONYM_MAP.setdefault(word, set()).update(group - {word})


TOKEN_RE = re.compile(r"[a-z0-9']+")


def normalize_text(text: str) -> str:
    return " ".join(TOKEN_RE.findall(text.lower()))


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower())


def light_stem(word: str) -> str:
    """Deterministic suffix stripper."""
    w = word.lower().strip("'")
    if len(w) <= 3:
        return w
    for suffix in ("ingly", "edly", "ing", "ies", "ied", "tion", "ment", "ness", "ers", "ed", "es", "s"):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3:
            if suffix in ("ies", "ied"):
                return w[:-3] + "y"
            return w[: -len(suffix)]
    return w


def highlight_snippet(transcript: str, matched_terms: list[str]) -> str:
    """Safely HTML-escape transcript and wrap matched words in <mark> tags."""
    safe = html.escape(transcript)
    if not matched_terms:
        return safe
    unique_terms = sorted({t for t in matched_terms if len(t) >= 2}, key=len, reverse=True)
    if not unique_terms:
        return safe
    pattern = re.compile(r"(" + "|".join(re.escape(t) for t in unique_terms) + r")", re.IGNORECASE)
    return pattern.sub(r"<mark>\1</mark>", safe)


def score_segment(
    query: str,
    transcript: str,
) -> tuple[float, Literal["exact", "token", "stem", "synonym", "fuzzy"], list[str]]:
    """Compute relevance score and match explanation for one segment transcript."""
    norm_q = normalize_text(query)
    norm_t = normalize_text(transcript)
    if not norm_q or not norm_t:
        return 0.0, "fuzzy", []

    q_tokens_all = tokenize(query)
    q_tokens = [t for t in q_tokens_all if t not in STOPWORDS] or q_tokens_all
    t_tokens = tokenize(transcript)
    t_set = set(t_tokens)
    t_stems: dict[str, list[str]] = {}
    for tok in t_tokens:
        t_stems.setdefault(light_stem(tok), []).append(tok)

    score = 0.0
    matched_terms: list[str] = []
    best_type: Literal["exact", "token", "stem", "synonym", "fuzzy"] = "fuzzy"

    if norm_q in norm_t:
        score += 1.0
        best_type = "exact"
        matched_terms.extend(q_tokens)

    token_hits = 0.0
    for qt in q_tokens:
        if qt in t_set:
            token_hits += 1.0
            matched_terms.append(qt)
            if best_type != "exact":
                best_type = "token"
            continue

        q_stem = light_stem(qt)
        if q_stem in t_stems:
            token_hits += 0.85
            matched_terms.extend(t_stems[q_stem][:2])
            if best_type not in ("exact", "token"):
                best_type = "stem"
            continue

        syns = SYNONYM_MAP.get(qt, set()) | SYNONYM_MAP.get(q_stem, set())
        syn_hit = [s for s in syns if s in t_set or light_stem(s) in t_stems]
        if syn_hit:
            token_hits += 0.65
            for s in syn_hit[:2]:
                if s in t_set:
                    matched_terms.append(s)
                else:
                    matched_terms.extend(t_stems.get(light_stem(s), [])[:1])
            if best_type not in ("exact", "token", "stem"):
                best_type = "synonym"
            continue

        if len(qt) >= 4:
            best_ratio = 0.0
            best_tok = ""
            for tt in t_set:
                if abs(len(tt) - len(qt)) > 3:
                    continue
                ratio = SequenceMatcher(None, qt, tt).ratio()
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_tok = tt
            if best_ratio >= 0.78:
                token_hits += 0.55 * best_ratio
                matched_terms.append(best_tok)

    coverage = token_hits / max(len(q_tokens), 1)
    score += coverage

    if score < 0.25:
        return 0.0, best_type, []

    dedup_terms = list(dict.fromkeys(matched_terms))
    return round(min(score, 2.0), 4), best_type, dedup_terms


def search_library(
    videos: list[VideoRecord],
    query: str,
    *,
    video_id: str | None = None,
    limit: int = 30,
) -> SearchResponse:
    """Search across one or all indexed ASL videos and return ranked timestamp matches."""
    norm_q = normalize_text(query)
    matches: list[SearchMatch] = []

    for vid in videos:
        if video_id and vid.video_id != video_id:
            continue
        for seg in vid.segments:
            if not seg.transcript.strip():
                continue
            score, mtype, matched = score_segment(query, seg.transcript)
            if score <= 0.0:
                continue
            matches.append(
                SearchMatch(
                    video_id=vid.video_id,
                    video_title=vid.title,
                    segment_id=seg.segment_id,
                    segment_index=seg.segment_index,
                    start_sec=seg.start_sec,
                    end_sec=seg.end_sec,
                    duration_sec=seg.duration_sec,
                    score=score,
                    match_type=mtype,
                    matched_terms=matched,
                    transcript=seg.transcript,
                    snippet_html=highlight_snippet(seg.transcript, matched),
                    confidence=seg.confidence,
                    index_source=seg.index_source,
                )
            )

    matches.sort(key=lambda m: (-m.score, m.video_title, m.start_sec))
    return SearchResponse(
        query=query,
        normalized_query=norm_q,
        total_matches=len(matches),
        video_id_filter=video_id,
        matches=matches[:limit],
    )
