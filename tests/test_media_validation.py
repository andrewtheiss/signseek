"""Exercise the paid endpoint gates with local media and no network."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from signseek import segmenter, validation
from signseek.app import create_app
from signseek.iris_client import IrisTranslationResult, SignSpeakIrisClient
from signseek.preprocess import crop_video
from signseek.validation import ALLOWED_MODELS, validate_model, validate_query_clip

ROOT = Path(__file__).resolve().parents[1]
CLIP = ROOT / "sample_media/deaf_culture_acquisition_query.mp4"
needs_probe = pytest.mark.skipif(not shutil.which("ffprobe"), reason="Requires FFprobe")
needs_encoder = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="Requires FFmpeg")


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


@pytest.mark.parametrize("name,content,error", [
    ("q.txt", CLIP, "Choose an MP4"),
    pytest.param("q.mp4", None, "Cannot verify", marks=needs_probe),
    pytest.param("q.mp4", ROOT / "sample_media/travis_asl_demo.mp4", "20 seconds", marks=needs_probe),
])
def test_invalid_signed_query(client, isolated_data, name, content, error):
    r = client.post("/api/search/sign", files={"file": (name, content.read_bytes() if content else b"invalid")})
    assert r.status_code == 422 and error in r.json()["detail"]
    assert not list((isolated_data / "uploads").iterdir())


@needs_probe
@needs_encoder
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


@needs_probe
@needs_encoder
def test_audio_only_rejected(tmp_path):
    path = tmp_path / "query.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", str(path)],
                   check=True, timeout=15)
    with pytest.raises(ValueError, match="video"):
        validate_query_clip(path, path.name)


@needs_probe
@pytest.mark.parametrize("suffix", [".mp4", pytest.param(".webm", marks=needs_encoder)])
def test_camera_container_controls_recognition_type(client, isolated_data, tmp_path, monkeypatch, suffix):
    clip = tmp_path / "camera.mp4"
    # Trailing bytes keep the container valid without matching the bundled saved example.
    clip.write_bytes(CLIP.read_bytes() + b"\x00\x00\x00\x08free")
    if suffix == ".webm":
        clip = tmp_path / "stream.webm"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64:r=5:d=2",
                        "-c:v", "libvpx", "-live", "1", str(clip)], timeout=15, check=True)
    calls = []

    def translate(self, path, **kwargs):
        calls.append(path.suffix)
        assert path.read_bytes() == clip.read_bytes()
        return IrisTranslationResult("job", kwargs["model"], "culture", None, [], 2, 1, {})

    monkeypatch.setattr(SignSpeakIrisClient, "translate_video_file", translate)
    response = client.post("/api/search/sign", files={"file": ("signed_query.webm", clip.read_bytes())})
    assert response.status_code == 200, response.text
    assert calls == [suffix]
    assert not list((isolated_data / "uploads").iterdir())


def test_probe_only_required_on_paid_miss(client, monkeypatch, isolated_data):
    calls = []

    def missing(*args, **kwargs):
        calls.append("probe")
        raise FileNotFoundError("ffprobe")

    monkeypatch.setattr(subprocess, "check_output", missing)
    files = {"file": ("query.mp4", CLIP.read_bytes())}
    monkeypatch.delenv("SIGN_SPEAK_API_KEY")
    offline = TestClient(create_app())
    assert offline.post("/api/search/sign", files=files, data={"fallback_query": "culture"}).status_code == 200
    shutil.copyfile(ROOT / "data/iris_cache.json", isolated_data / "iris_cache.json")
    hit = client.post("/api/search/sign", files=files, data={"model": "iris.5.glance"})
    assert hit.status_code == 200 and hit.json()["iris_job_id"]
    assert calls == []
    miss = client.post("/api/search/sign", files=files, data={"model": "iris.5.gaze"})
    assert miss.status_code == 422 and "FFprobe" in miss.text
    assert calls == ["probe"]


@pytest.mark.parametrize("attached,count,error", [(1, 1, "contain video"), (0, 3, "Too many packets")])
def test_probe_rejects_cover_art_and_packet_overflow(client, monkeypatch, attached, count, error):
    monkeypatch.setattr(validation, "_MAX_PACKETS", 2)
    probe = {"format": {"format_name": "mov,mp4", "duration": "2"},
             "streams": [{"index": 0, "codec_type": "video", "width": 64, "height": 64,
                          "disposition": {"attached_pic": attached}}],
             "packets": [{"stream_index": 0}] * count}
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: json.dumps(probe))
    r = client.post("/api/search/sign", files={"file": ("clip.mp4", b"fixture")})
    assert r.status_code == 422 and error in r.text


def test_missing_encoder_preserves_existing_clip(tmp_path, monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("ffmpeg")

    dest = tmp_path / "output.mp4"
    dest.write_bytes(b"original")
    monkeypatch.setattr(subprocess, "run", missing)
    with pytest.raises(ValueError, match="FFmpeg"):
        segmenter.export_clip_ffmpeg(CLIP, dest, 0, 1)
    assert dest.read_bytes() == b"original"


@pytest.mark.parametrize("crop", [True, False])
def test_encode_timeout_preserves_existing_clip(tmp_path, monkeypatch, crop):
    dest = tmp_path / "output.mp4"
    dest.write_bytes(b"original")

    def timeout(cmd, **kwargs):
        assert 0 < kwargs["timeout"] <= 300
        Path(cmd[-1]).write_bytes(b"partial")
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(shutil, "which", lambda name: name)
    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(ValueError, match="timed out"):
        if crop:
            crop_video(CLIP, dest, "0,0,1,1")
        else:
            segmenter.export_clip_ffmpeg(CLIP, dest, 0, 1)
    assert dest.read_bytes() == b"original"
    assert list(tmp_path.glob(".encode-*")) == []


@pytest.mark.parametrize("missing", [True, False])
def test_ffprobe_errors(client, monkeypatch, missing):
    def timeout(cmd, **kwargs):
        assert 0 < kwargs["timeout"] <= 30
        if missing:
            raise FileNotFoundError("ffprobe")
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
    response = client.post("/api/videos/travis-asl-alphabet/index?crop=0,0,1,1")
    assert response.status_code == 422 and "FFprobe" in response.text
