"""Reproducible 4-Angle Quantitative Evaluation for SignSeek.

Computes:
- Angle 1: Real natural-pause segmentation vs. naive fixed-window (10s) chunking on the 3 open-licensed ASL videos.
- Angle 2: Search retrieval Precision@1, MRR, and exact timestamp hit rate across typed queries.
- Angle 3: Live IRIS 5 latency, cost, and transcript coverage from the bundled evidence snapshot.
- Angle 4: Transcript fidelity against reference captions or official transcripts.
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from signseek.config import load_settings
from signseek.search_engine import search_library
from signseek.segmenter import SegmentationConfig, compute_motion_energy, find_pause_boundaries
from signseek.store import LibraryStore


LEGACY_DEMO_QUERIES = [
    # (query, expected_video_id, expected_segment_index, category)
    ("lightning safety", "nws-lightning-safety", 0, "exact"),
    ("visual cues dark clouds", "nws-lightning-safety", 1, "token"),
    ("shelter", "nws-lightning-safety", 2, "synonym"),
    ("open fields tall trees", "nws-lightning-safety", 3, "exact"),
    ("wait 30 minutes", "nws-lightning-safety", 4, "token"),
    ("emergency notifications", "nws-lightning-safety", 5, "token"),
    ("thunderstorm", "nws-lightning-safety", 3, "synonym"),
    ("closed captioning digital tv", "fcc-dtv-captioning", 0, "token"),
    ("analog to digital broadcasts", "fcc-dtv-captioning", 1, "token"),
    ("converter box antenna", "fcc-dtv-captioning", 2, "exact"),
    ("subtitles", "fcc-dtv-captioning", 3, "synonym"),
    ("convertr box", "fcc-dtv-captioning", 2, "fuzzy"),
    ("manual alphabet", "travis-asl-alphabet", 0, "exact"),
    ("fingerspelling handshape", "travis-asl-alphabet", 1, "stem"),
    ("letters A through Z", "travis-asl-alphabet", 0, "synonym"),
]


def eval_angle1(cfg_seg: SegmentationConfig, videos=None) -> dict:
    if videos is None:
        cfg = load_settings(ROOT)
        videos = LibraryStore(cfg.library_path, base_dir=cfg.base_dir).load_all()
    files = [(v.video_id, Path(v.video_path)) for v in videos]
    rows = []
    all_pause_e = []
    all_fixed_e = []
    for vid_id, path in files:
        ts, motion, meta = compute_motion_energy(path, sample_fps=cfg_seg.sample_fps)
        bounds = find_pause_boundaries(ts, motion, meta.duration_sec, cfg_seg)

        # Internal cut timestamps (excluding 0 and end)
        pause_cuts = [b[1] for b in bounds[:-1]]
        fixed_cuts = [float(t) for t in range(10, int(meta.duration_sec), 10) if (meta.duration_sec - t) >= 3.0]

        def energy_at(cut_t: float) -> float:
            idx = int(np.argmin(np.abs(ts - cut_t)))
            return float(motion[idx])

        pause_energies = [energy_at(t) for t in pause_cuts]
        fixed_energies = [energy_at(t) for t in fixed_cuts]
        all_pause_e.extend(pause_energies)
        all_fixed_e.extend(fixed_energies)

        nat_count = sum(1 for b in bounds[:-1] if b[4] == "natural_pause")
        mean_p = float(np.mean(pause_energies)) if pause_energies else 0.0
        mean_f = float(np.mean(fixed_energies)) if fixed_energies else 0.0
        reduction_pct = ((mean_f - mean_p) / mean_f * 100.0) if mean_f > 1e-6 else 0.0

        rows.append({
            "video_id": vid_id,
            "duration_sec": round(meta.duration_sec, 1),
            "segments": len(bounds),
            "internal_cuts": len(pause_cuts),
            "natural_pause_cuts": nat_count,
            "mean_seg_dur_sec": round(float(np.mean([b[1] - b[0] for b in bounds])), 2),
            "pause_cut_motion_energy": round(mean_p, 4),
            "fixed_10s_cut_motion_energy": round(mean_f, 4),
            "cut_motion_reduction_pct": round(reduction_pct, 1),
        })

    overall_p = float(np.mean(all_pause_e))
    overall_f = float(np.mean(all_fixed_e))
    overall_red = (overall_f - overall_p) / overall_f * 100.0 if overall_f > 1e-6 else 0.0
    return {
        "per_video": rows,
        "overall_pause_cut_energy": round(overall_p, 4),
        "overall_fixed_10s_cut_energy": round(overall_f, 4),
        "overall_cut_motion_reduction_pct": round(overall_red, 1),
    }


def _metrics(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return {"num_queries": 0}
    ranks = [r["first_relevant_rank"] for r in rows]
    return {
        "num_queries": n,
        "precision_at_1": round(sum(r == 1 for r in ranks) / n, 4),
        "hit_at_3": round(sum(r is not None and r <= 3 for r in ranks) / n, 4),
        "recall_at_3": round(sum(r["recall_at_3"] for r in rows) / n, 4),
        "mrr_at_10": round(sum(1.0 / r if r else 0.0 for r in ranks) / n, 4),
    }


def _row(query: str, category: str, relevant: set, ranked: list) -> dict:
    rank = next((i for i, key in enumerate(ranked, start=1) if key in relevant), None)
    return {
        "query": query,
        "category": category,
        "relevant": [list(k) for k in sorted(relevant)],
        "top3": [list(k) for k in ranked[:3]],
        "first_relevant_rank": rank,
        "recall_at_3": len(set(ranked[:3]) & relevant) / len(relevant) if relevant else 0.0,
    }


def eval_angle2(videos) -> dict:
    bench = json.loads((ROOT / "data" / "search_benchmark.json").read_text(encoding="utf-8"))
    rows, baseline_rows, latencies = [], [], []
    for item in bench["queries"]:
        q = item["query"]
        relevant = {(r["video_id"], r["segment_index"]) for r in item["relevant"]}
        t0 = time.perf_counter()
        res = search_library(videos, q, limit=10)
        latencies.append((time.perf_counter() - t0) * 1000.0)
        ranked = [(m.video_id, m.segment_index) for m in res.matches]
        rows.append(_row(q, item["category"], relevant, ranked))

        # Baseline: case-insensitive literal substring search, in library order.
        baseline = [
            (v.video_id, s.segment_index)
            for v in videos for s in v.segments
            if q.lower() in s.transcript.lower()
        ][:10]
        baseline_rows.append(_row(q, item["category"], relevant, baseline))

    previous_path = ROOT / "data" / "history" / "search_benchmark_previous.json"
    previous_rows = []
    if previous_path.exists():
        previous = json.loads(previous_path.read_text(encoding="utf-8"))
        for item in previous["queries"]:
            relevant = {(r["video_id"], r["segment_index"]) for r in item["relevant"]}
            res = search_library(videos, item["query"], limit=10)
            previous_rows.append(_row(item["query"], item["category"], relevant,
                                      [(m.video_id, m.segment_index) for m in res.matches]))

    legacy_rows = []
    for q, vid, idx, cat in LEGACY_DEMO_QUERIES:
        res = search_library(videos, q, limit=10)
        legacy_rows.append(_row(q, cat, {(vid, idx)}, [(m.video_id, m.segment_index) for m in res.matches]))

    negatives = []
    for q in bench["negative_queries"]:
        res = search_library(videos, q, limit=10)
        negatives.append({"query": q, "total_matches": res.total_matches, "fallback": res.fallback})

    heldout_report = None
    heldout_path = ROOT / "data" / "search_benchmark_heldout.json"
    if heldout_path.exists():
        heldout = json.loads(heldout_path.read_text(encoding="utf-8"))
        h_rows, h_base_rows, h_latencies = [], [], []
        h_fallback_used = 0
        for item in heldout["queries"]:
            q = item["query"]
            relevant = {(r["video_id"], r["segment_index"]) for r in item["relevant"]}
            t0 = time.perf_counter()
            res = search_library(videos, q, limit=10)
            h_latencies.append((time.perf_counter() - t0) * 1000.0)
            if res.fallback:
                h_fallback_used += 1
            ranked = [(m.video_id, m.segment_index) for m in res.matches]
            h_rows.append(_row(q, item["category"], relevant, ranked))
            baseline = [
                (v.video_id, s.segment_index)
                for v in videos for s in v.segments
                if q.lower() in s.transcript.lower()
            ][:10]
            h_base_rows.append(_row(q, item["category"], relevant, baseline))
        h_negatives = []
        for q in heldout.get("negative_queries", []):
            res = search_library(videos, q, limit=10)
            h_negatives.append({"query": q, "total_matches": res.total_matches, "fallback": res.fallback})
        h_cats = list(dict.fromkeys(r["category"] for r in h_rows))
        heldout_report = {
            **_metrics(h_rows),
            "by_category": {c: _metrics([r for r in h_rows if r["category"] == c]) for c in h_cats},
            "literal_substring_baseline": _metrics(h_base_rows),
            "fallback_queries": h_fallback_used,
            "negative_queries": h_negatives,
            "negative_queries_with_no_matches": sum(n["total_matches"] == 0 for n in h_negatives),
            "median_search_ms": round(statistics.median(h_latencies), 3) if h_latencies else None,
            "queries": h_rows,
        }

    categories = list(dict.fromkeys(r["category"] for r in rows))
    return {
        "index_sources": sorted({s.index_source for v in videos for s in v.segments}),
        **_metrics(rows),
        "by_category": {c: _metrics([r for r in rows if r["category"] == c]) for c in categories},
        "literal_substring_baseline": _metrics(baseline_rows),
        "heldout_benchmark": heldout_report,
        "legacy_demo_benchmark_on_current_library": _metrics(legacy_rows),
        "previous_live_benchmark_on_current_library": _metrics(previous_rows),
        "negative_queries": negatives,
        "negative_queries_with_no_matches": sum(n["total_matches"] == 0 for n in negatives),
        "median_search_ms": round(statistics.median(latencies), 3) if latencies else None,
        "queries": rows,
    }


def eval_angle3(videos, evidence_path: Path | None = None) -> dict:
    path = evidence_path or ROOT / "data" / "live_iris5_evidence.json"
    if not path.exists():
        return {"status": "no_live_evidence"}
    ev = json.loads(path.read_text(encoding="utf-8"))
    rates = ev["rates_usd_per_minute"]
    latency = {t["job_id"]: t["latency_ms"] / 1000.0 for t in ev["telemetry"] if t.get("job_id")}
    trials = {t["job_id"]: t for t in ev.get("trials", [])}
    current_jobs = {s.iris_job_id for v in videos for s in v.segments if s.iris_job_id}
    jobs = []
    for j in ev["jobs"]:
        meta = j.get("metadata") or {}
        if j["model"] == "iris.5.glance":
            role = "signed_search"
        elif j["id"] in trials and trials[j["id"]].get("crop"):
            role = "cropped_video_experiment"
        elif meta.get("mode") == "whole":
            role = "whole_video_indexing"
        else:
            role = "redundant_segment_fallback"
        seconds = float((j.get("usage") or {}).get("input_seconds") or 0.0)
        jobs.append({
            "job_id": j["id"],
            "video_id": meta.get("video_id"),
            "model": j["model"],
            "role": role,
            "status": j["status"],
            "input_seconds": seconds,
            "latency_sec": round(latency[j["id"]], 3) if j["id"] in latency else None,
            "cost_usd": round(seconds / 60.0 * rates[j["model"]], 6),
            "has_transcript": bool((j.get("text") or "").strip()),
            "confidence": j.get("confidence"),
        })

    current = [j for j in jobs if j["job_id"] in current_jobs]
    current_lat = [j["latency_sec"] for j in current if j["latency_sec"] is not None]
    whole = [j for j in jobs if j["role"] == "whole_video_indexing"]
    whole_lat = [j["latency_sec"] for j in whole if j["latency_sec"] is not None]
    whole_sec = sum(j["input_seconds"] for j in whole)
    credits = sum(float(r.get("credits") or 0.0) for r in ev["usage"]["data"])
    coverage = []
    for v in videos:
        nonempty = [s for s in v.segments if s.transcript.strip()]
        covered = sum(max(0.0, min(s.end_sec, v.duration_sec) - max(0.0, s.start_sec)) for s in nonempty)
        coverage.append({
            "video_id": v.video_id,
            "segments": len(v.segments),
            "nonempty_segments": len(nonempty),
            "live_segments": sum(s.index_source == "iris5_live" for s in v.segments),
            "duration_sec": v.duration_sec,
            "transcribed_span_sec": round(covered, 3),
            "transcribed_span_pct": round(100.0 * covered / v.duration_sec, 1) if v.duration_sec else 0.0,
        })

    signed = ev["signed_search"]
    sr = signed["response"]
    return {
        "jobs": jobs,
        "whole_video_jobs": len(whole),
        "whole_video_input_seconds": round(whole_sec, 3),
        "whole_video_total_latency_sec": round(sum(whole_lat), 3),
        "whole_video_mean_latency_sec": round(statistics.mean(whole_lat), 3) if whole_lat else None,
        "whole_video_latency_per_input_second": round(sum(whole_lat) / whole_sec, 3) if whole_sec else None,
        "cost_usd_by_role": {
            role: round(sum(j["cost_usd"] for j in jobs if j["role"] == role), 6)
            for role in dict.fromkeys(j["role"] for j in jobs)
        },
        "total_calculated_cost_usd": round(sum(j["cost_usd"] for j in jobs), 6),
        "reported_credits": round(credits, 3),
        "reported_cost_usd": round(credits * ev["usd_per_credit"], 6),
        "reported_input_seconds": ev["usage"]["quota"]["input_seconds"]["used_seconds"],
        "current_library": {
            "videos": len(current),
            "input_seconds": round(sum(j["input_seconds"] for j in current), 3),
            "total_latency_sec": round(sum(current_lat), 3),
            "min_latency_sec": round(min(current_lat), 3) if current_lat else None,
            "max_latency_sec": round(max(current_lat), 3) if current_lat else None,
            "cost_usd": round(sum(j["cost_usd"] for j in current), 6),
        },
        "rebuild_usage": _rebuild_usage(ev),
        "coverage": coverage,
        "signed_search": {
            "status_code": signed["status_code"],
            "mode": sr["mode"],
            "model": sr["model"],
            "recognized_text": sr["recognized_text"],
            "latency_sec": round(sr["latency_ms"] / 1000.0, 3),
            "total_matches": sr["search"]["total_matches"],
            "top_match": (
                {k: sr["search"]["matches"][0][k] for k in ("video_id", "segment_index", "start_sec", "transcript")}
                if sr["search"]["matches"] else None
            ),
        },
    }


def _rebuild_usage(ev: dict) -> dict | None:
    before, after = ev.get("rebuild_usage_before"), ev.get("rebuild_usage_after")
    if not before or not after:
        return None
    def total(u, key):
        return sum(float(r.get(key) or 0) for r in u["data"])
    credits = total(after, "credits") - total(before, "credits")
    return {
        "requests": int(total(after, "requests") - total(before, "requests")),
        "input_seconds": round(total(after, "input_seconds") - total(before, "input_seconds"), 3),
        "credits": round(credits, 3),
        "cost_usd": round(credits * ev["usd_per_credit"], 6),
    }


def eval_angle4(evidence_path: Path | None = None) -> dict:
    from scripts.fidelity import compare, read_reference

    path = evidence_path or ROOT / "data" / "live_iris5_evidence.json"
    ev = json.loads(path.read_text(encoding="utf-8"))
    jobs = {j["id"]: j for j in ev["jobs"]}
    rows = []
    for trial in ev.get("trials", []):
        job = jobs[trial["job_id"]]
        # Compare the same segment text that SignSeek stores and searches.
        segments = job.get("segments") or []
        hypothesis = " ".join((s.get("text") or "").strip() for s in segments).strip() if segments else (job.get("text") or "").strip()
        row = {
            "key": trial["key"],
            "title": trial["title"],
            "variant": trial["variant"],
            "decision": trial["decision"],
            "job_id": trial["job_id"],
            "reference": trial.get("reference"),
            "metrics": None,
        }
        if trial.get("reference"):
            row["metrics"] = compare(read_reference(ROOT / trial["reference"]), hypothesis)
        rows.append(row)
    return {"trials": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Also save the JSON report to this path.")
    args = parser.parse_args()
    cfg = load_settings(ROOT)
    store = LibraryStore(cfg.library_path, base_dir=cfg.base_dir)
    videos = store.load_all()

    a1 = eval_angle1(SegmentationConfig(min_segment_sec=5.0, max_segment_sec=16.0, export_clips=False), videos)
    a2 = eval_angle2(videos)
    a3 = eval_angle3(videos)

    a4 = eval_angle4()
    report = {"angle1_segmentation": a1, "angle2_retrieval": a2, "angle3_live_iris5": a3, "angle4_fidelity": a4}
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
