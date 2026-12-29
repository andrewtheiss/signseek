"""Dual-mode 'Ctrl+F for Signed Video' search engine.

Combines token-boundary exact phrase and bigram matching, Snowball stemming,
IDF-weighted deduplicated query terms, curated non-contradictory synonym
expansion, bounded fuzzy matching, nearest-moment fallback, and HTML-safe
highlighting. Lightweight and 100% offline.
"""
from __future__ import annotations

import html
import math
import re
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any, Literal

import snowballstemmer

from .models import SearchMatch, SearchResponse, VideoRecord


STEMMER = snowballstemmer.stemmer("english")

STOPWORDS = {
    "a", "about", "after", "all", "also", "am", "an", "and", "any", "are",
    "aren't", "as", "at", "be", "because", "been", "being", "but", "by",
    "came", "can", "can't", "come", "could", "couldn't", "did", "didn't",
    "do", "does", "doesn't", "doing", "don't", "down", "even", "for", "from",
    "get", "gets", "getting", "go", "going", "got", "had", "has", "have",
    "having", "he", "her", "here", "hers", "him", "his", "how", "i", "i'm",
    "i've", "if", "in", "into", "is", "isn't", "it", "it's", "its", "just",
    "let's", "like", "made", "make", "many", "may", "me", "might", "more",
    "most", "much", "my", "no", "not", "now", "of", "off", "often", "on",
    "only", "or", "other", "our", "ours", "out", "over", "really", "said",
    "say", "says", "she", "should", "shouldn't", "so", "some", "still",
    "such", "than", "that", "that's", "the", "their", "theirs", "them",
    "then", "there", "there's", "these", "they", "thing", "things", "this",
    "those", "through", "to", "too", "up", "us", "very", "want", "was",
    "wasn't", "way", "ways", "we", "well", "were", "weren't", "what",
    "what's", "when", "where", "where's", "which", "who", "who's", "why",
    "will", "with", "won't", "would", "wouldn't", "you", "you're", "your",
    "yours",
}

# Strictly non-contradictory synonym groups (no antonym pairs).
SYNONYM_GROUPS: list[set[str]] = [
    # ASL, Deaf culture, education, and community
    {"alphabet", "letters", "fingerspell", "fingerspelling", "abc", "abcs", "spell", "spelling"},
    {"hand", "hands", "handshape", "handshapes", "manual"},
    {"school", "schools", "education", "educational", "classroom", "classrooms", "schooling", "academic"},
    {"teacher", "teachers", "educator", "educators", "instructor", "instructors"},
    {"culture", "cultural", "tradition", "traditions", "custom", "customs", "heritage"},
    {"language", "linguistic", "linguistics"},
    {"disability", "disabilities", "disabled", "impairment"},
    {"rights", "convention", "treaty"},
    {"connect", "connected", "connecting", "connection", "contact", "communicate", "communication", "interact", "interacting", "touch"},
    # Parenting, children, stress, routines, and daily wellbeing
    {"kid", "kids", "child", "children", "youth", "teen", "teens", "teenager", "teenagers", "toddler", "toddlers", "baby", "babies", "youngster", "youngsters"},
    {"parent", "parents", "caregiver", "caregivers", "mom", "dad", "mother", "father", "guardian", "guardians"},
    {"family", "families", "relative", "relatives", "grandparent", "grandparents"},
    {"stress", "stressed", "stressful", "anxiety", "anxious", "worry", "worried", "worries", "overwhelmed", "overwhelming", "nervous"},
    {"upset", "sad", "sadness", "distressed", "scared", "afraid", "fear", "frightened"},
    {"yell", "scream", "shout", "tantrum", "cry", "crying"},
    {"calm", "calmly", "reassure", "reassuring", "confident", "composed"},
    {"routine", "routines", "schedule", "schedules", "consistent", "stability", "habit", "habits"},
    {"sleep", "sleeping", "nap", "naps", "rest", "bedtime"},
    {"eat", "eating", "food", "foods", "meal", "meals", "nutrition", "diet"},
    {"exercise", "exercising", "workout", "fitness", "physical"},
    {"focus", "focusing", "concentrate", "concentrating", "concentration", "attention"},
    {"bathroom", "toilet", "toileting", "bedwetting", "potty"},
    {"sick", "ill", "illness", "unwell"},
    {"covid", "covid19", "coronavirus", "pandemic"},
    {"limit", "reduce", "restrict", "minimize"},
    {"help", "helpful", "support", "supporting", "assist", "assistance", "guidance"},
    {"react", "reaction", "respond", "response"},
    {"problem", "problems", "difficulty", "difficulties", "challenge", "challenges", "struggle", "struggles", "trouble"},
    {"play", "fun", "relax", "relaxing", "activity", "activities"},
    {"phone", "call", "calls", "email", "emails", "text", "messages", "messaging"},
    # Media, accessibility, and general emergency/safety terms
    {"caption", "captions", "captioning", "subtitle", "subtitles"},
    {"television", "tv", "dtv", "broadcast", "screen", "screens"},
    {"online", "internet", "social"},
    {"lightning", "thunder", "thunderstorm", "storm"},
    {"shelter", "inside", "indoors", "building", "house"},
    {"alert", "alerts", "warning", "warnings", "notification", "notifications"},
    {"thirty", "30"},
]

SYNONYM_MAP: dict[str, set[str]] = {}
for _group in SYNONYM_GROUPS:
    for _word in _group:
        SYNONYM_MAP.setdefault(_word, set()).update(_group - {_word})

TOKEN_RE = re.compile(r"[a-z0-9']+")
CLAUSE_SPLIT_RE = re.compile(r"[.!?,;:]+")
LETTER_QUERY_RE = re.compile(r"^\s*(?:letter\s+)?[a-z]\s*$", re.IGNORECASE)
NEGATION_PREFIXES = ("un", "non", "dis", "in", "im")
NEGATION_ANTONYM_PREFIXES = ("un", "non")
NEGATION_WORDS = frozenset({
    "no", "not", "never", "neither", "nor", "without", "cannot",
    "aren't", "can't", "couldn't", "didn't", "doesn't", "don't",
    "isn't", "shouldn't", "wasn't", "weren't", "won't", "wouldn't",
})
MIN_SCORE_FLOOR = 0.35
FALLBACK_LIMIT = 5


def normalize_text(text: str) -> str:
    return " ".join(TOKEN_RE.findall(text.lower()))


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower())


@lru_cache(maxsize=4096)
def stem_word(word: str) -> str:
    """Consistent English Snowball stemmer."""
    w = word.lower().strip("'")
    if len(w) <= 2:
        return w
    return str(STEMMER.stemWord(w))


SYNONYM_STEMS: dict[str, tuple[tuple[str, str], ...]] = {
    word: tuple((s, stem_word(s)) for s in sorted(syns))
    for word, syns in SYNONYM_MAP.items()
}


def _is_negation_pair(a: str, b: str) -> bool:
    return any((b == p + a) or (a == p + b) for p in NEGATION_PREFIXES)


def _extract_negated_query_stems(query: str) -> set[str]:
    """Identify content-word stems explicitly modified by a negation cue in the query."""
    negated: set[str] = set()
    for clause in CLAUSE_SPLIT_RE.split(query.lower()):
        toks = TOKEN_RE.findall(clause)
        for i, tok in enumerate(toks):
            if tok not in NEGATION_WORDS:
                continue
            for nxt in toks[i + 1 : i + 4]:
                if nxt in NEGATION_WORDS:
                    break
                if nxt not in STOPWORDS:
                    negated.add(stem_word(nxt))
                    break
    return negated


def _extract_negated_transcript_terms(transcript: str) -> tuple[set[str], dict[str, list[str]]]:
    """Collect tokens and stems falling within a negated clause window in a transcript."""
    neg_tokens: set[str] = set()
    neg_stems: dict[str, list[str]] = {}
    for clause in CLAUSE_SPLIT_RE.split(transcript.lower()):
        toks = TOKEN_RE.findall(clause)
        window = 0
        for tok in toks:
            if tok in NEGATION_WORDS:
                window = 5
                continue
            if tok == "but":
                window = 0
                continue
            if window > 0:
                neg_tokens.add(tok)
                neg_stems.setdefault(stem_word(tok), []).append(tok)
                window -= 1
    return neg_tokens, neg_stems


def _extract_query_tokens(query: str) -> list[str]:
    """Tokenize, strip stopwords (except single-letter queries), and deduplicate."""
    q_tokens_all = tokenize(query)
    is_letter = bool(LETTER_QUERY_RE.match(query))
    if is_letter:
        filtered = q_tokens_all
    else:
        filtered = [t for t in q_tokens_all if t not in STOPWORDS] or q_tokens_all

    seen: set[str] = set()
    deduped: list[str] = []
    for tok in filtered:
        key = tok if is_letter else stem_word(tok)
        if key not in seen:
            seen.add(key)
            deduped.append(tok)
    return deduped


def _build_idf(texts: list[str]) -> dict[str, float]:
    """Compute smooth inverse document frequency by stem across the corpus."""
    doc_count = len(texts)
    if doc_count == 0:
        return {}
    df: dict[str, int] = {}
    for text in texts:
        stems = {stem_word(tok) for tok in tokenize(text) if tok not in STOPWORDS}
        for st in stems:
            df[st] = df.get(st, 0) + 1
    return {
        st: 1.0 + 0.5 * math.log((doc_count + 1.0) / (cnt + 1.0))
        for st, cnt in df.items()
    }


def _term_weight(qt: str, idf: dict[str, float] | None) -> float:
    """Return IDF weight for a query term, keeping unseen terms neutral."""
    if not idf:
        return 1.0
    q_stem = stem_word(qt)
    if q_stem in idf:
        return idf[q_stem]
    syns = SYNONYM_MAP.get(qt, set()) | SYNONYM_MAP.get(q_stem, set())
    syn_weights = [idf[stem_word(s)] for s in syns if stem_word(s) in idf]
    if syn_weights:
        return min(syn_weights)
    return 1.5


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
    *,
    idf: dict[str, float] | None = None,
    min_score: float = MIN_SCORE_FLOOR,
    relaxed_fuzzy: bool = False,
) -> tuple[float, Literal["exact", "token", "stem", "synonym", "fuzzy"], list[str]]:
    """Compute relevance score and match explanation for one segment transcript."""
    norm_q = normalize_text(query)
    norm_t = normalize_text(transcript)
    if not norm_q or not norm_t:
        return 0.0, "fuzzy", []

    q_tokens = _extract_query_tokens(query)
    if not q_tokens:
        return 0.0, "fuzzy", []

    t_tokens = tokenize(transcript)
    t_set = set(t_tokens)
    t_stems: dict[str, list[str]] = {}
    for tok in t_tokens:
        t_stems.setdefault(stem_word(tok), []).append(tok)

    negated_q_stems = _extract_negated_query_stems(query)
    if negated_q_stems:
        t_neg_tokens, t_neg_stems = _extract_negated_transcript_terms(transcript)
    else:
        t_neg_tokens, t_neg_stems = set(), {}

    score = 0.0
    matched_terms: list[str] = []
    best_type: Literal["exact", "token", "stem", "synonym", "fuzzy"] = "fuzzy"

    # 1. Token-boundary exact phrase match (prevents 'safe' matching 'unsafe')
    if re.search(rf"(?<!\w){re.escape(norm_q)}(?!\w)", norm_t):
        score += 0.85
        best_type = "exact"
        matched_terms.extend(q_tokens)
    elif len(q_tokens) >= 2:
        # Boost adjacent content-word bigrams inside longer full-sentence queries.
        for i in range(len(q_tokens) - 1):
            if stem_word(q_tokens[i]) in negated_q_stems or stem_word(q_tokens[i + 1]) in negated_q_stems:
                continue
            bigram = f"{q_tokens[i]} {q_tokens[i + 1]}"
            if re.search(rf"(?<!\w){re.escape(bigram)}(?!\w)", norm_t):
                score += 0.25
                break

    # 2. Per-token IDF-weighted scoring: exact token > Snowball stem > synonym > fuzzy
    weighted_hits = 0.0
    total_weight = 0.0
    synonym_variety_bonus = 0.0
    fuzzy_threshold = 0.76 if relaxed_fuzzy else 0.82
    fuzzy_min_len = 6 if relaxed_fuzzy else 5

    for qt in q_tokens:
        w = _term_weight(qt, idf)
        total_weight += w
        q_stem = stem_word(qt)
        is_negated = q_stem in negated_q_stems

        active_tokens = t_neg_tokens if is_negated else t_set
        active_stems = t_neg_stems if is_negated else t_stems

        if qt in active_tokens:
            weighted_hits += w * 1.0
            matched_terms.append(qt)
            if best_type != "exact":
                best_type = "token"
            continue

        if q_stem in active_stems:
            weighted_hits += w * 0.85
            matched_terms.extend(active_stems[q_stem][:2])
            if best_type not in ("exact", "token"):
                best_type = "stem"
            continue

        if is_negated:
            # Explicit negation like 'not safe' may match a non-negated morphological antonym ('unsafe').
            antonym_hits = [
                tt
                for tt in t_set
                if tt not in t_neg_tokens
                and any(
                    tt == p + qt or stem_word(tt) == stem_word(p + qt)
                    for p in NEGATION_ANTONYM_PREFIXES
                )
            ]
            if antonym_hits:
                weighted_hits += w * 0.72
                matched_terms.append(sorted(antonym_hits)[0])
                if best_type not in ("exact", "token", "stem"):
                    best_type = "synonym"
                continue

        syn_pairs = SYNONYM_STEMS.get(qt, ()) + SYNONYM_STEMS.get(q_stem, ())
        syn_hit: list[str] = []
        seen_syn_stems: set[str] = set()
        for s, s_stem in syn_pairs:
            if s in active_tokens or s_stem in active_stems:
                if s_stem not in seen_syn_stems:
                    seen_syn_stems.add(s_stem)
                    syn_hit.append(s)
        if syn_hit:
            weighted_hits += w * 0.72
            if len(syn_hit) > 1:
                synonym_variety_bonus = min(0.06, synonym_variety_bonus + 0.03)
            for s in syn_hit[:2]:
                if s in active_tokens:
                    matched_terms.append(s)
                else:
                    matched_terms.extend(active_stems.get(stem_word(s), [])[:1])
            if best_type not in ("exact", "token", "stem"):
                best_type = "synonym"
            continue

        if len(qt) >= fuzzy_min_len:
            best_ratio = 0.0
            best_tok = ""
            for tt in active_tokens:
                if tt in STOPWORDS or len(tt) < 5:
                    continue
                if abs(len(tt) - len(qt)) > 2:
                    continue
                # Never fuzzy-match across English negation prefixes (e.g., safe/unsafe, able/unable).
                if _is_negation_pair(qt, tt):
                    continue
                ratio = SequenceMatcher(None, qt, tt).ratio()
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_tok = tt
            if best_ratio >= fuzzy_threshold:
                weighted_hits += w * (0.55 * best_ratio)
                matched_terms.append(best_tok)

    if weighted_hits <= 0.0 and score <= 0.0:
        return 0.0, best_type, []

    n_terms = len(q_tokens)
    if n_terms <= 3:
        coverage = weighted_hits / max(total_weight, 1e-6)
    else:
        # Sublinear dampening for full-sentence questions and signed-sentence queries
        # so extra conversational words do not push valid multi-term hits below the floor.
        mean_w = total_weight / n_terms
        effective_weight = mean_w * (n_terms ** 0.65)
        linear_cov = weighted_hits / max(total_weight, 1e-6)
        sublinear_cov = min(1.0, weighted_hits / max(effective_weight, 1e-6))
        coverage = 0.35 * linear_cov + 0.65 * sublinear_cov

    score += coverage + synonym_variety_bonus

    if score < min_score:
        return 0.0, best_type, []

    dedup_terms = list(dict.fromkeys(matched_terms))
    return round(min(score, 2.0), 4), best_type, dedup_terms


def search_library(
    videos: list[VideoRecord],
    query: str,
    video_id: str | None = None,
    limit: int = 30,
    *,
    moments: list[Any] | None = None,
) -> SearchResponse:
    """Search across one or all indexed ASL videos (and optional saved moments)."""
    norm_q = normalize_text(query)
    if not norm_q:
        return SearchResponse(
            query=query,
            normalized_query="",
            total_matches=0,
            video_id_filter=video_id,
            matches=[],
            fallback=False,
        )

    video_map = {v.video_id: v for v in videos}

    # Build corpus-wide IDF across all transcripts and saved moment notes.
    corpus_texts: list[str] = [
        seg.transcript
        for vid in videos
        for seg in vid.segments
        if seg.transcript.strip()
    ]
    if moments:
        for mom in moments:
            note = getattr(mom, "note", "") or ""
            if note.strip():
                corpus_texts.append(note)
    idf = _build_idf(corpus_texts)

    # Collect searchable candidates filtered by video_id if requested.
    candidates: list[dict[str, Any]] = []
    for vid in videos:
        if video_id and vid.video_id != video_id:
            continue
        for seg in vid.segments:
            if not seg.transcript.strip():
                continue
            candidates.append(
                {
                    "video_id": vid.video_id,
                    "video_title": vid.title,
                    "segment_id": seg.segment_id,
                    "segment_index": seg.segment_index,
                    "start_sec": seg.start_sec,
                    "end_sec": seg.end_sec,
                    "duration_sec": seg.duration_sec,
                    "transcript": seg.transcript,
                    "confidence": seg.confidence,
                    "index_source": seg.index_source,
                    "source_kind": "segment",
                    "moment_id": None,
                }
            )

    if moments:
        for mom in moments:
            mom_vid_id = getattr(mom, "video_id", None)
            if not mom_vid_id or (video_id and mom_vid_id != video_id):
                continue
            vid = video_map.get(mom_vid_id)
            if not vid:
                continue
            note = (getattr(mom, "note", "") or "").strip()
            if not note:
                continue
            start_sec = float(getattr(mom, "start_sec", 0.0))
            end_sec_raw = getattr(mom, "end_sec", None)
            end_sec = (
                float(end_sec_raw)
                if end_sec_raw is not None and float(end_sec_raw) > start_sec
                else min(vid.duration_sec, start_sec + 5.0)
            )
            candidates.append(
                {
                    "video_id": vid.video_id,
                    "video_title": vid.title,
                    "segment_id": getattr(mom, "moment_id", "moment"),
                    "segment_index": -1,
                    "start_sec": round(start_sec, 3),
                    "end_sec": round(max(end_sec, start_sec), 3),
                    "duration_sec": round(max(0.1, end_sec - start_sec), 3),
                    "transcript": note,
                    "confidence": None,
                    "index_source": "saved_moment",
                    "source_kind": "moment",
                    "moment_id": getattr(mom, "moment_id", None),
                }
            )

    matches: list[SearchMatch] = []
    weak_matches: list[SearchMatch] = []

    for item in candidates:
        score, mtype, matched = score_segment(query, item["transcript"], idf=idf, min_score=0.0)
        if score <= 0.0:
            continue
        match_obj = SearchMatch(
            video_id=item["video_id"],
            video_title=item["video_title"],
            segment_id=item["segment_id"],
            segment_index=item["segment_index"],
            start_sec=item["start_sec"],
            end_sec=item["end_sec"],
            duration_sec=item["duration_sec"],
            score=score,
            match_type=mtype,
            matched_terms=matched,
            transcript=item["transcript"],
            snippet_html=highlight_snippet(item["transcript"], matched),
            confidence=item["confidence"],
            index_source=item["index_source"],
            source_kind=item["source_kind"],
            moment_id=item["moment_id"],
        )
        if score >= MIN_SCORE_FLOOR:
            matches.append(match_obj)
        else:
            weak_matches.append(match_obj)

    if matches:
        matches.sort(key=lambda m: (-m.score, m.video_title, m.start_sec))
        return SearchResponse(
            query=query,
            normalized_query=norm_q,
            total_matches=len(matches),
            video_id_filter=video_id,
            matches=matches[:limit],
            fallback=False,
        )

    # Fallback pass: show nearest partial or near-fuzzy results instead of a dead end,
    # while still returning 0 matches for completely unrelated out-of-corpus queries.
    if not weak_matches:
        for item in candidates:
            score, mtype, matched = score_segment(
                query,
                item["transcript"],
                idf=idf,
                min_score=0.0,
                relaxed_fuzzy=True,
            )
            if score <= 0.0:
                continue
            weak_matches.append(
                SearchMatch(
                    video_id=item["video_id"],
                    video_title=item["video_title"],
                    segment_id=item["segment_id"],
                    segment_index=item["segment_index"],
                    start_sec=item["start_sec"],
                    end_sec=item["end_sec"],
                    duration_sec=item["duration_sec"],
                    score=score,
                    match_type=mtype,
                    matched_terms=matched,
                    transcript=item["transcript"],
                    snippet_html=highlight_snippet(item["transcript"], matched),
                    confidence=item["confidence"],
                    index_source=item["index_source"],
                    source_kind=item["source_kind"],
                    moment_id=item["moment_id"],
                )
            )

    if weak_matches:
        weak_matches.sort(key=lambda m: (-m.score, m.video_title, m.start_sec))
        fallback_matches = weak_matches[: min(limit, FALLBACK_LIMIT)]
        return SearchResponse(
            query=query,
            normalized_query=norm_q,
            total_matches=len(fallback_matches),
            video_id_filter=video_id,
            matches=fallback_matches,
            fallback=True,
        )

    return SearchResponse(
        query=query,
        normalized_query=norm_q,
        total_matches=0,
        video_id_filter=video_id,
        matches=[],
        fallback=False,
    )
