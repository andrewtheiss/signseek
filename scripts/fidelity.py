"""Offline lexical comparison between IRIS 5 transcripts and reference text."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from pathlib import Path

STOPWORDS = set("""
a an the and or but if of to in on at by for from with as is are was were be been
being am do does did it its it's this that these those there their they them he she
his her we our you your i me my not no so than then also can could will would may
might have has had what which who how when where why about into out up very just
""".split())


def normalize(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).replace("\\u2028", " ").lower()
    text = text.replace("’", "'").replace("‘", "'")
    return re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)?", text)


def read_reference(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() != ".vtt":
        return text.strip()
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        lines = block.strip().splitlines()
        for i, line in enumerate(lines):
            if "-->" in line:
                cues.append(" ".join(lines[i + 1:]))
                break
    return " ".join(cues).replace("\\u2028", " ").replace("\u2028", " ").strip()


def edit_counts(ref: list[str], hyp: list[str]) -> tuple[int, int, int]:
    """Minimum word edits; ties prefer substitutions, then deletions, then insertions."""
    n, m = len(ref), len(hyp)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        dp[i][0] = i
    for j in range(m + 1):
        dp[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            dp[i][j] = min(
                dp[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]),
                dp[i - 1][j] + 1,
                dp[i][j - 1] + 1,
            )
    i, j = n, m
    sub = dele = ins = 0
    while i or j:
        if i and j and dp[i][j] == dp[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            sub += int(ref[i - 1] != hyp[j - 1])
            i -= 1
            j -= 1
        elif i and dp[i][j] == dp[i - 1][j] + 1:
            dele += 1
            i -= 1
        else:
            ins += 1
            j -= 1
    return sub, dele, ins


def compare(reference: str, hypothesis: str) -> dict:
    ref, hyp = normalize(reference), normalize(hypothesis)
    if not ref:
        raise ValueError("Reference text is empty.")
    sub, dele, ins = edit_counts(ref, hyp)
    rc = Counter(w for w in ref if w not in STOPWORDS)
    hc = Counter(w for w in hyp if w not in STOPWORDS)
    overlap = sum((rc & hc).values())
    precision = overlap / sum(hc.values()) if hc else 0.0
    recall = overlap / sum(rc.values()) if rc else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    # Longest common subsequence, used for ROUGE-L.
    prev = [0] * (len(hyp) + 1)
    for a in ref:
        cur = [0]
        for j, b in enumerate(hyp, 1):
            cur.append(prev[j - 1] + 1 if a == b else max(prev[j], cur[j - 1]))
        prev = cur
    lcs = prev[-1]
    rouge = 2 * lcs / (len(ref) + len(hyp)) if ref or hyp else 0.0
    return {
        "reference_words": len(ref),
        "hypothesis_words": len(hyp),
        "substitutions": sub,
        "deletions": dele,
        "insertions": ins,
        "wer": round((sub + dele + ins) / len(ref), 4),
        "content_word_precision": round(precision, 4),
        "content_word_recall": round(recall, 4),
        "content_word_f1": round(f1, 4),
        "rouge_l_f1": round(rouge, 4),
    }
