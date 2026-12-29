import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from signseek import app as app_module
from signseek.config import load_settings
from signseek.iris_client import IrisTranslationResult
from signseek.preprocess import crop_pixels, parse_crop
from signseek.segmenter import probe_video
from signseek.store import LibraryStore

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("value", ["", "0,0,1", "a,0,1,1", "-0.1,0,0.5,1", "0,0,0,1", "0.5,0,0.6,1", "nan,0,1,1", "0,0,inf,1"])
def test_invalid_crop_rejected(value):
    with pytest.raises(ValueError):
        parse_crop(value)


def test_crop_pixels():
    assert crop_pixels("0.05,0,0.5375,1", 1920, 1080) == (96, 0, 1032, 1080)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="Requires FFmpeg")
def test_crop_indexing_preserves_original_and_persists(tmp_path):
    cfg = load_settings(ROOT)
    store = LibraryStore(cfg.library_path, base_dir=cfg.base_dir)
    video = store.get("travis-asl-alphabet")
    source = Path(video.video_path)
    original = source.read_bytes()
    calls = []

    class FakeIris:
        def translate_video_file(self, path, **kwargs):
            path = Path(path)
            calls.append((path, probe_video(path)))
            return IrisTranslationResult(
                job_id="crop-job", model="iris.5.gaze", text="Hello", confidence=0.9,
                segments=[{"id": "s1", "start": 1.0, "end": 2.0, "text": "Hello"}],
                input_seconds=video.duration_sec, latency_ms=1.0, raw_response={},
            )

    fake = FakeIris()
    updated = app_module._index_video_live(video, fake, model="iris.5.gaze", crop="0.25,0,0.5,1")
    path, meta = calls[0]
    assert (meta.width, meta.height) == (480, 540)
    assert abs(meta.duration_sec - video.duration_sec) < 0.2
    assert not path.exists()
    assert source.read_bytes() == original
    assert updated.video_path == video.video_path
    assert updated.signer_crop == "0.25,0,0.5,1"
    assert (updated.segments[0].start_sec, updated.segments[0].end_sec) == (1.0, 2.0)

    reused = app_module._index_video_live(updated, fake, model="iris.5.gaze")
    assert calls[1][1].width == 480
    cleared = app_module._index_video_live(reused, fake, model="iris.5.gaze", crop="none")
    assert calls[2][0] == source
    assert cleared.signer_crop is None


def test_invalid_crop_api_does_not_index(monkeypatch):
    monkeypatch.setenv("SIGN_SPEAK_API_KEY", "test-key")
    cfg = load_settings(ROOT)
    client = TestClient(app_module.create_app(cfg))

    def fail(*args, **kwargs):
        raise AssertionError("must not bill")

    monkeypatch.setattr(app_module.SignSpeakIrisClient, "translate_video_file", fail)
    response = client.post("/api/videos/travis-asl-alphabet/index", params={"crop": "0,0,2,1"})
    assert response.status_code == 422


def test_long_video_previously_indexed_whole_keeps_whole_mode():
    cfg = load_settings(ROOT)
    store = LibraryStore(cfg.library_path, base_dir=cfg.base_dir)
    video = store.get("cdc-parents-supporting-children")
    calls = []

    class FakeIris:
        def translate_video_file(self, path, **kwargs):
            calls.append(Path(path))
            return IrisTranslationResult(
                job_id="job", model="iris.5.gaze", text="Hello", confidence=None,
                segments=[{"id": "s1", "start": 0, "end": 1, "text": "Hello"}],
                input_seconds=video.duration_sec, latency_ms=1, raw_response={},
            )

    app_module._index_video_live(video, FakeIris(), model="iris.5.gaze")
    assert calls == [Path(video.video_path)]


def test_fidelity_metrics():
    from scripts.fidelity import compare

    same = compare("Hello, world!", "hello world")
    assert same["wer"] == 0
    assert same["rouge_l_f1"] == 1
    empty = compare("Hello world", "")
    assert empty["wer"] == 1
    assert empty["content_word_f1"] == 0
