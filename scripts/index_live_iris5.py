"""Index ASL videos in data/library.json live via Sign-Speak IRIS 5 (/v1).

Supports both whole-video indexing (preserves full ASL discourse context + native IRIS timed segments;
3 jobs for the 3 sample videos) and per-segment indexing (--mode segments).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from signseek.app import _index_video_live
from signseek.config import load_settings
from signseek.iris_client import SignSpeakIrisClient
from signseek.store import LibraryStore


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="iris.5.gaze")
    parser.add_argument("--mode", choices=["auto", "whole", "segments"], default="auto")
    args = parser.parse_args()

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
    for i, vid in enumerate(videos):
        print(f"\n=== Indexing {vid.video_id} ({vid.duration_sec:.1f}s) mode={args.mode} model={args.model} ===")
        updated = _index_video_live(vid, iris, model=args.model, mode=args.mode)
        videos[i] = updated
        store.save_all(videos)
        recognized = sum(1 for s in updated.segments if s.transcript.strip())
        if recognized:
            print(f"  [ok] {updated.video_id}: {recognized} live IRIS 5 transcript segments saved.")
        else:
            print(f"  [warning] {updated.video_id}: IRIS 5 completed but returned no transcript.")

    print("\n[usage] post-run:", iris.get_usage(lookback_days=7))


if __name__ == "__main__":
    main()
