"""Exercise the paid endpoint gates with local media and no network."""
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from signseek import segmenter
from signseek.app import create_app
from signseek.iris_client import SignSpeakIrisClient
from signseek.preprocess import crop_video
from signseek.validation import ALLOWED_MODELS, validate_model, validate_query_clip

ROOT = Path(__file__).resolve().parents[1]
CLIP = ROOT / "sample_media/deaf_culture_acquisition_query.mp4"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SIGN_SPEAK_API_KEY", "mock")
    monkeypatch.setattr(SignSpeakIrisClient, "translate_video_file", lambda *a, **kw: pytest.fail("must not bill"))
    return TestClient(create_app())


def test_model_allowlist(client, isolated_data):
    for model in ALLOWED_MODELS:
        assert validate_model(" ", model) == validate_model(f" {model} ", "") == model
    with pytest.raises(ValueError):
        validate_model("", "unknown")
    files = {"file": ("q.mp4", b"clip", "video/mp4")}
    for endpoint in ("/api/videos/upload", "/api/search/sign"):
        r = client.post(endpoint, files=files, data={"model": "unknown", "consent_confirmed": "true", "auto_index": "true"})
        assert r.status_code == 422 and "model" in r.text
    r = client.post("/api/videos/deaf-community/index?model=unknown")
    assert r.status_code == 422 and "model" in r.text
    assert not list((isolated_data / "uploads").iterdir())


@pytest.mark.parametrize("name,content", [
    ("q.txt", CLIP), ("q.webm", CLIP), ("q.mp4", None),
    ("q.mp4", ROOT / "sample_media/travis_asl_demo.mp4"),
])
def test_invalid_signed_query(client, isolated_data, name, content):
    r = client.post("/api/search/sign", files={"file": (name, content.read_bytes() if content else b"invalid")})
    assert r.status_code == 422
    assert not list((isolated_data / "uploads").iterdir())


@pytest.mark.parametrize("seconds", [2, 20, 21])
def test_mediarecorder_webm_without_header(tmp_path, seconds):
    path = tmp_path / "query.webm"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=s=64x64:r=5:d={seconds}",
        "-c:v", "libvpx", "-live", "1", str(path),
    ], check=True, timeout=15)
    header = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)
    ], timeout=15)
    assert header.strip() == b"N/A"
    if seconds > 20:
        with pytest.raises(ValueError, match="20 seconds"):
            validate_query_clip(path, path.name)
    else:
        assert validate_query_clip(path, path.name) == pytest.approx(seconds)


def test_audio_only_rejected(tmp_path):
    path = tmp_path / "query.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", str(path)],
                   check=True, timeout=15)
    with pytest.raises(ValueError, match="video"):
        validate_query_clip(path, path.name)


@pytest.mark.parametrize("crop", [True, False])
def test_encode_timeout_preserves_existing_clip(tmp_path, monkeypatch, crop):
    dest = tmp_path / "output.mp4"
    dest.write_bytes(b"original")

    def timeout(cmd, **kwargs):
        assert 0 < kwargs["timeout"] <= 300
        Path(cmd[-1]).write_bytes(b"partial")
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(ValueError, match="timed out"):
        if crop:
            crop_video(CLIP, dest, "0,0,1,1")
        else:
            segmenter.export_clip_ffmpeg(CLIP, dest, 0, 1)
    assert dest.read_bytes() == b"original"
    assert list(tmp_path.glob(".encode-*")) == []


def test_ffprobe_timeouts(monkeypatch):
    def timeout(cmd, **kwargs):
        assert 0 < kwargs["timeout"] <= 30
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    class MissingDuration:
        def isOpened(self):
            return True

        def get(self, prop):
            return 0

        def release(self):
            pass

    monkeypatch.setattr(subprocess, "check_output", timeout)
    monkeypatch.setattr(segmenter.cv2, "VideoCapture", lambda path: MissingDuration())
    with pytest.raises(ValueError, match="FFprobe"):
        segmenter.probe_video(CLIP)
    with pytest.raises(ValueError, match="FFprobe"):
        validate_query_clip(CLIP, CLIP.name)
