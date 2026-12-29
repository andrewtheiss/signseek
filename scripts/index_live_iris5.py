"""Index ASL videos in data/library.json live via Sign-Speak IRIS 5 (/v1).

Supports both whole-video indexing (preserves full ASL discourse context + native IRIS timed segments;
one job per video) and per-segment indexing (--mode segments).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from signseek.app import IndexReport, _index_video_live
from signseek.config import load_settings
from signseek.iris_client import SignSpeakIrisClient
from signseek.store import IndexConflict, LibraryStore
from signseek.validation import ALLOWED_MODELS


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=sorted(ALLOWED_MODELS), default="iris.5.gaze")
    parser.add_argument("--mode", choices=["auto", "whole", "segments"], default="auto")
    parser.add_argument("--video", action="append", help="Index only this video ID; repeat to select several.")
    parser.add_argument("--crop", default=None, help="Normalized x,y,width,height signer region, or 'none' to clear it.")
    args = parser.parse_args()
    if args.crop and not args.video:
        parser.error("--crop requires --video so the region is not applied to every video.")

    cfg = load_settings(ROOT)
    if not cfg.sign_speak_api_key:
        raise SystemExit("SIGN_SPEAK_API_KEY is not set in environment.")

    iris = SignSpeakIrisClient(
        api_key=cfg.sign_speak_api_key,
        base_url=cfg.sign_speak_base_url,
        telemetry_path=cfg.telemetry_path,
        cache_path=cfg.data_dir / "iris_cache.json",
        max_inline_bytes=cfg.max_inline_bytes,
    )
    print("[usage] pre-run:", iris.get_usage(lookback_days=7))

    store = LibraryStore(cfg.library_path, base_dir=cfg.base_dir)
    videos = store.load_all()
    if args.video:
        unknown = set(args.video) - {v.video_id for v in videos}
        if unknown:
            parser.error("Unknown video ID: " + ", ".join(sorted(unknown)))
    for video in videos:
        if args.video and video.video_id not in args.video:
            continue
        vid = store.get(video.video_id)
        if vid is None:
            continue
        print(f"\n=== Indexing {vid.video_id} ({vid.duration_sec:.1f}s) mode={args.mode} model={args.model} ===")
        report = IndexReport()
        try:
            updated = _index_video_live(
                vid, iris, model=args.model, mode=args.mode, crop=args.crop, store=store, report=report
            )
        except IndexConflict as exc:
            raise SystemExit(str(exc)) from exc
        if report.skipped:
            print("  [skipped] No unreviewed material to index.")
            continue
        if report.omitted:
            print(f"  [warning] Omitted {report.omitted} machine captions to preserve reviewed passages.")
        recognized = sum(1 for s in updated.segments if s.transcript.strip())
        if recognized:
            print(f"  [ok] {updated.video_id}: {recognized} transcript segments saved.")
        else:
            print(f"  [warning] {updated.video_id}: IRIS 5 completed but returned no transcript.")

    print("\n[usage] post-run:", iris.get_usage(lookback_days=7))


if __name__ == "__main__":
    main()
