"""Tests for deterministic natural-pause ASL video segmentation."""
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from signseek.segmenter import SegmentationConfig, find_pause_boundaries, segment_asl_video

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_NWS = ROOT / "sample_media" / "nws_lightning_safety.mp4"
SAMPLE_TRAVIS = ROOT / "sample_media" / "travis_asl_demo.mp4"


def test_find_pause_boundaries_synthetic_valleys() -> None:
    """Synthetic motion curve with clear low-motion valleys at 8s, 17s, and 26s."""
    ts = np.linspace(0.0, 34.0, 171)  # 5 fps
    motion = np.full_like(ts, 0.75)
    for center in (8.0, 17.0, 26.0):
        motion = np.minimum(motion, 0.05 + 0.7 * np.minimum(1.0, np.abs(ts - center) / 1.5))

    cfg = SegmentationConfig(min_segment_sec=4.0, max_segment_sec=14.0, export_clips=False)
    bounds = find_pause_boundaries(ts, motion, 34.0, cfg)

    assert len(bounds) == 4
    assert bounds[0][0] == 0.0
    assert bounds[-1][1] == pytest.approx(34.0, abs=0.05)
    # Every cut should land within 0.6s of the synthetic valleys
    assert bounds[0][1] == pytest.approx(8.0, abs=0.6)
    assert bounds[1][1] == pytest.approx(17.0, abs=0.6)
    assert bounds[2][1] == pytest.approx(26.0, abs=0.6)
    assert all(b[4] == "natural_pause" for b in bounds[:-1])


@pytest.mark.skipif(not SAMPLE_TRAVIS.exists(), reason="Sample ASL clip not present")
@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="Requires FFmpeg")
def test_segment_real_asl_clip_deterministic(tmp_path: Path) -> None:
    cfg = SegmentationConfig(min_segment_sec=5.0, max_segment_sec=16.0, export_clips=True)
    res1 = segment_asl_video("travis-test", SAMPLE_TRAVIS, tmp_path / "run1", cfg)
    res2 = segment_asl_video("travis-test", SAMPLE_TRAVIS, tmp_path / "run2", cfg)

    assert res1.metadata.duration_sec > 40.0
    assert len(res1.segments) >= 3
    # Non-overlapping, contiguous, bounded by max_segment_sec
    for i, seg in enumerate(res1.segments):
        assert seg.duration_sec <= cfg.max_segment_sec + 0.25
        assert seg.clip_path and Path(seg.clip_path).exists()
        assert Path(seg.clip_path).stat().st_size > 1000
        if i > 0:
            assert seg.start_sec == pytest.approx(res1.segments[i - 1].end_sec, abs=0.01)

    # Strictly deterministic across runs
    assert [(s.start_sec, s.end_sec, s.split_reason) for s in res1.segments] == [
        (s.start_sec, s.end_sec, s.split_reason) for s in res2.segments
    ]
    assert len(res1.motion_profile) > 10
