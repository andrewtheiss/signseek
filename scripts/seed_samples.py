"""Create an unindexed SignSeek library from the bundled open-licensed ASL videos.

The repository already includes live transcripts. This script replaces that library
only when explicitly forced, and creates empty segments for subsequent live indexing.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from signseek.config import load_settings
from signseek.models import VideoRecord
from signseek.segmenter import SegmentationConfig, segment_asl_video
from signseek.store import LibraryStore, file_lock


SAMPLE_SPECS = [
    {
        "video_id": "travis-asl-alphabet",
        "title": "American Sign Language Manual Alphabet Demo",
        "description": "Clear visual demonstration of the American Sign Language manual alphabet and fingerspelling handshapes.",
        "source_url": "https://commons.wikimedia.org/wiki/File:American_Sign_Language_demo_-_Travis_Dougherty.ogv",
        "license_name": "Creative Commons Attribution-ShareAlike 3.0 Unported (CC BY-SA 3.0)",
        "attribution": "Travis Dougherty / Fuzheado via Wikimedia Commons",
        "filename": "travis_asl_demo.mp4"
    },
    {
        "video_id": "deaf-culture-intro",
        "title": "Introduction to Deaf Culture",
        "description": "Tyler Hetu introduces shared beliefs, traditions, and experiences in Deaf culture.",
        "source_url": "https://commons.wikimedia.org/wiki/File:Deaf_culture_intro.webm",
        "license_name": "Creative Commons Attribution 3.0 Unported (CC BY 3.0)",
        "attribution": "Tyler Hetu via Wikimedia Commons",
        "filename": "deaf_culture_intro.mp4"
    },
    {
        "video_id": "deaf-community",
        "title": "The Deaf Community",
        "description": "Tyler Hetu explains who belongs to the Deaf community and how Deaf culture is recognized.",
        "source_url": "https://commons.wikimedia.org/wiki/File:Deaf_community_1.webm",
        "license_name": "Creative Commons Attribution 3.0 Unported (CC BY 3.0)",
        "attribution": "Tyler Hetu via Wikimedia Commons",
        "filename": "deaf_community.mp4"
    },
    {
        "video_id": "cdc-parents-supporting-children",
        "title": "Parents Supporting Children",
        "description": "Centers for Disease Control and Prevention guidance in American Sign Language on helping children and teens cope with stress.",
        "source_url": "https://commons.wikimedia.org/wiki/File:ASL_Video_Series-_Parents_Supporting_Children.webm",
        "license_name": "US Federal Government Public Domain (17 U.S.C. 105)",
        "attribution": "Centers for Disease Control and Prevention (CDC)",
        "filename": "cdc_parents_supporting_children.mp4"
    }
]


def seed(force: bool = False) -> None:
    cfg = load_settings(ROOT)
    store = LibraryStore(cfg.library_path, base_dir=cfg.base_dir)
    def check_protected() -> None:
        protected = any(
            v.index_source in {"iris5_live", "human_corrected"}
            or any(s.index_source in {"iris5_live", "human_corrected"} for s in v.segments)
            for v in store.load_all()
        )
        if protected and not force:
            raise SystemExit(
                "Library already contains live or corrected transcripts. "
                "Refusing to overwrite it; pass --force to replace the entire library with unindexed samples."
            )

    check_protected()
    seg_cfg = SegmentationConfig(min_segment_sec=5.0, max_segment_sec=16.0, export_clips=True)

    records: list[VideoRecord] = []
    for spec in SAMPLE_SPECS:
        video_path = cfg.sample_media_dir / spec["filename"]
        if not video_path.exists():
            print(f"[skip] missing {video_path}")
            continue

        result = segment_asl_video(spec["video_id"], video_path, cfg.clips_dir, seg_cfg)
        segments = [
            seg.model_copy(update={"transcript": "", "confidence": None, "index_source": "unindexed"})
            for seg in result.segments
        ]

        rec = VideoRecord(
            video_id=spec["video_id"],
            title=spec["title"],
            description=spec["description"],
            source_url=spec["source_url"],
            license_name=spec["license_name"],
            attribution=spec["attribution"],
            video_path=str(video_path),
            media_url=f"/media/samples/{video_path.name}",
            duration_sec=result.metadata.duration_sec,
            width=result.metadata.width,
            height=result.metadata.height,
            fps=result.metadata.fps,
            created_at=datetime.now(timezone.utc).isoformat(),
            index_source="unindexed",
            motion_profile=result.motion_profile,
            segments=segments,
        )
        records.append(rec)
        print(
            f"[seeded] {rec.video_id}: {rec.duration_sec:.1f}s -> {len(rec.segments)} segments "
            f"(natural pauses: {sum(1 for s in rec.segments if s.split_reason == 'natural_pause')})"
        )

    # Segmentation is slow. Recheck under the lock so a correction saved meanwhile survives.
    with file_lock(store.library_path):
        check_protected()
        store.save_all(records)
    print(f"Saved {len(records)} videos to {cfg.library_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="Replace existing live or corrected transcripts.")
    seed(force=parser.parse_args().force)
