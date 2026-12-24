"""Dual-mode 'Ctrl+F for Signed Video' search engine.

Combines token-boundary exact phrase matching, Snowball stemming, curated
non-contradictory synonym expansion, and bounded fuzzy matching with a strict
minimum score floor and HTML-safe highlighting.
"""
from __future__ import annotations

import html
import re
from difflib import SequenceMatcher
from typing import Literal

import snowballstemmer

from .models import SearchMatch, SearchResponse, VideoRecord


STEMMER = snowballstemmer.stemmer("english")

STOPWORDS = {
    "an", "and", "are", "as", "at", "be", "by", "for", "from", "how",
    "in", "is", "it", "of", "on", "or", "that", "the", "this", "to",
    "was", "what", "when", "where", "which", "who", "will", "with", "you",
}

# Strictly non-contradictory synonym groups (no antonym pairs).
SYNONYM_GROUPS: list[set[str]] = [
    {"lightning", "thunder", "thunderstorm", "storm", "flash", "strike"},
    {"shelter", "inside", "indoors", "building", "house"},
    {"caption", "captions", "captioning", "subtitle", "subtitles"},
    {"television", "tv", "dtv", "broadcast"},
    {"alphabet", "letters", "fingerspell", "fingerspelling", "abc"},
    {"thirty", "30"},
    {"alert", "alerts", "warning", "warnings", "notification", "notifications"},
    {"car", "vehicle", "hardtop"},
]

SYNONYM_MAP: dict[str, set[str]] = {}
for group in SYNONYM_GROUPS:
    for word in group:
        SYNONYM_MAP.setdefault(word, set()).update(group - {word})

TOKEN_RE = re.compile(r"[a-z0-9']+")
LETTER_QUERY_RE = re.compile(r"^\s*(?:letter\s+)?[a-z]\s*$", re.IGNORECASE)
MIN_SCORE_FLOOR = 0.35


def normalize_text(text: str) -> str:
    return " ".join(TOKEN_RE.findall(text.lower()))


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower())


def stem_word(word: str) -> str:
    """Consistent English Snowball stemmer."""
    w = word.lower().strip("'")
    if len(w) <= 2:
        return w
    return str(STEMMER.stemWord(w))


def highlight_snippet(transcript: str, matched_terms: list[str]) -> str:
    """Match on unescaped text at token boundaries, then HTML-escape each slice safely."""
    if not matched_terms:
        return html.escape(transcript)
    unique_terms = sorted({t for t in matched_terms if t}, key=len, reverse=True)
    if not unique_terms:
        return html.escape(transcript)
    pattern = re.compile(
        r"(?<!\w)(" + "|".join(re.escape(t) for t in unique_terms) + r")(?!\w)",
        re.IGNORECASE,
    )
    parts: list[str] = []
    last = 0
    for m in pattern.finditer(transcript):
        if m.start() > last:
            parts.append(html.escape(transcript[last : m.start()]))
        parts.append(f"<mark>{html.escape(m.group(0))}</mark>")
        last = m.end()
    if last < len(transcript):
        parts.append(html.escape(transcript[last:]))
    return "".join(parts)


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
    if LETTER_QUERY_RE.match(query):
        q_tokens = q_tokens_all
    else:
        q_tokens = [t for t in q_tokens_all if t not in STOPWORDS] or q_tokens_all

    t_tokens = tokenize(transcript)
    t_set = set(t_tokens)
    t_stems: dict[str, list[str]] = {}
    for tok in t_tokens:
        t_stems.setdefault(stem_word(tok), []).append(tok)

    score = 0.0
    matched_terms: list[str] = []
    best_type: Literal["exact", "token", "stem", "synonym", "fuzzy"] = "fuzzy"

    # 1. Token-boundary exact phrase match (prevents 'safe' matching 'unsafe')
    if re.search(rf"(?<!\w){re.escape(norm_q)}(?!\w)", norm_t):
        score += 1.0
        best_type = "exact"
        matched_terms.extend(q_tokens)

    # 2. Per-token scoring: exact token > Snowball stem > synonym > fuzzy
    token_hits = 0.0
    for qt in q_tokens:
        if qt in t_set:
            token_hits += 1.0
            matched_terms.append(qt)
            if best_type != "exact":
                best_type = "token"
            continue

        q_stem = stem_word(qt)
        if q_stem in t_stems:
            token_hits += 0.85
            matched_terms.extend(t_stems[q_stem][:2])
            if best_type not in ("exact", "token"):
                best_type = "stem"
            continue

        syns = SYNONYM_MAP.get(qt, set()) | SYNONYM_MAP.get(q_stem, set())
        syn_hit = [s for s in syns if s in t_set or stem_word(s) in t_stems]
        if syn_hit:
            token_hits += 0.65
            for s in syn_hit[:2]:
                if s in t_set:
                    matched_terms.append(s)
                else:
                    matched_terms.extend(t_stems.get(stem_word(s), [])[:1])
            if best_type not in ("exact", "token", "stem"):
                best_type = "synonym"
            continue

        if len(qt) >= 5:
            best_ratio = 0.0
            best_tok = ""
            for tt in t_set:
                if abs(len(tt) - len(qt)) > 2:
                    continue
                # Never fuzzy-match across English negation prefixes (e.g., safe/unsafe, able/unable).
                if any((tt == p + qt) or (qt == p + tt) for p in ("un", "non", "dis", "in", "im")):
                    continue
                ratio = SequenceMatcher(None, qt, tt).ratio()
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_tok = tt
            if best_ratio >= 0.82:
                token_hits += 0.55 * best_ratio
                matched_terms.append(best_tok)

    coverage = token_hits / max(len(q_tokens), 1)
    score += coverage

    if score < MIN_SCORE_FLOOR:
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
            if score < MIN_SCORE_FLOOR:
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
