"""Regression tests for consent, safe rendering, persistence, portability, and indexing."""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from signseek import app as app_module
from signseek import store as store_module
from signseek.config import load_settings
from signseek.iris_client import IrisTranslationResult, SignSpeakError, SignSpeakIrisClient
from signseek.models import SegmentRecord
from signseek.store import LibraryStore

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def setup():
    cfg = load_settings(ROOT)
    client = TestClient(app_module.create_app(cfg))
    store = LibraryStore(cfg.library_path, base_dir=cfg.base_dir)
    return cfg, client, store


@pytest.mark.parametrize("consent", [None, "false"])
def test_upload_requires_explicit_consent(setup, consent):
    cfg, client, store = setup
    before = cfg.library_path.read_bytes()
    data = {"title": "No consent"}
    if consent is not None:
        data["consent_confirmed"] = consent
    r = client.post("/api/videos/upload", files={"file": ("clip.mp4", b"video", "video/mp4")}, data=data)
    assert r.status_code == 400
    assert "consent" in r.json()["detail"].lower()
    assert list(cfg.uploads_dir.iterdir()) == []
    assert cfg.library_path.read_bytes() == before


def test_upload_with_explicit_consent_succeeds(setup, monkeypatch):
    cfg, client, store = setup
    result = SimpleNamespace(
        metadata=SimpleNamespace(duration_sec=3.0, width=640, height=480, fps=30.0),
        motion_profile=[],
        segments=[SegmentRecord(segment_id="s0", segment_index=0, start_sec=0, end_sec=3,
                                duration_sec=3, motion_valley_score=1.0)],
    )
    monkeypatch.setattr(app_module, "segment_asl_video", lambda *args, **kwargs: result)
    r = client.post(
        "/api/videos/upload",
        files={"file": ("clip.mp4", b"video", "video/mp4")},
        data={"title": "Consented", "consent_confirmed": "true"},
    )
    assert r.status_code == 200, r.text
    assert Path(r.json()["video_path"]).read_bytes() == b"video"


def test_concurrent_saves_use_unique_temporary_files(setup, monkeypatch):
    cfg, _, store = setup
    videos = store.load_all()
    names = []
    guard = threading.Lock()
    original = store_module.os.replace

    def track(src, dst):
        # A Windows reader can temporarily block a replace. Count published files.
        result = original(src, dst)
        with guard:
            names.append(str(src))
        return result

    monkeypatch.setattr(store_module.os, "replace", track)

    def save(i):
        other = LibraryStore(cfg.library_path, base_dir=cfg.base_dir)
        changed = [v.model_copy(update={"description": f"writer {i}"}) for v in videos]
        other.save_all(changed)
        loaded = json.loads(cfg.library_path.read_text(encoding="utf-8"))
        assert len(loaded) == len(videos)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(save, range(16)))
    assert len(names) == 16
    assert len(set(names)) == 16
    assert not list(cfg.data_dir.glob("*.tmp"))
    assert not list(cfg.data_dir.glob(".*.tmp"))


def test_concurrent_upserts_keep_every_video(setup):
    cfg, _, store = setup
    base = store.load_all()[0]

    def add(i):
        store.upsert(base.model_copy(update={"video_id": f"extra-{i}"}))

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(add, range(8)))
    ids = {v.video_id for v in store.load_all()}
    assert {f"extra-{i}" for i in range(8)} <= ids


def test_failed_save_preserves_library_and_cleans_up(setup, monkeypatch):
    cfg, _, store = setup
    before = cfg.library_path.read_bytes()

    def fail(src, dst):
        raise OSError("simulated failure")

    monkeypatch.setattr(store_module.os, "replace", fail)
    with pytest.raises(OSError):
        store.save_all(store.load_all())
    assert cfg.library_path.read_bytes() == before
    assert not list(cfg.data_dir.glob(".*.tmp"))


def test_bundled_library_is_portable_and_live():
    raw = json.loads((ROOT / "data" / "library.json").read_text(encoding="utf-8"))
    evidence = json.loads((ROOT / "data" / "live_iris5_evidence.json").read_text(encoding="utf-8"))
    jobs = {j["id"]: j for j in evidence["jobs"]}
    assert len(raw) == 4
    for v in raw:
        assert not Path(v["video_path"]).is_absolute()
        assert (ROOT / v["video_path"]).is_file()
        for s in v["segments"]:
            if s["clip_path"]:
                assert not Path(s["clip_path"]).is_absolute()
            assert s["index_source"] == "iris5_live"
            job = jobs[s["iris_job_id"]]
            assert job["status"] == "completed"
            if job["segments"]:
                original = next(x for x in job["segments"] if x["id"] == s["segment_id"])
                assert (s["start_sec"], s["end_sec"], s["transcript"]) == (
                    original["start"], original["end"], original["text"].strip()
                )
            else:
                assert s["transcript"] == (job.get("text") or "")


def test_relocated_library_and_legacy_paths(tmp_path, monkeypatch):
    old = tmp_path / "old"
    (old / "sample_media").mkdir(parents=True)
    (old / "data").mkdir()
    video = LibraryStore(ROOT / "data" / "library.json").load_all()[0]
    (old / "sample_media" / "clip.mp4").write_bytes(b"video")
    video = video.model_copy(update={"video_path": str(old / "sample_media" / "clip.mp4")})
    LibraryStore(old / "data" / "library.json").save_all([video])
    saved = json.loads((old / "data" / "library.json").read_text())
    assert saved[0]["video_path"] == "sample_media/clip.mp4"

    new = tmp_path / "new"
    shutil.move(str(old), str(new))
    monkeypatch.chdir(tmp_path)
    store = LibraryStore(new / "data" / "library.json")
    assert store.load_all()[0].video_path == str(new / "sample_media" / "clip.mp4")

    saved[0]["video_path"] = str(old / "sample_media" / "clip.mp4")
    (new / "data" / "library.json").write_text(json.dumps(saved))
    loaded = store.load_all()
    assert loaded[0].video_path == str(new / "sample_media" / "clip.mp4")
    store.save_all(loaded)
    assert json.loads((new / "data" / "library.json").read_text())[0]["video_path"] == "sample_media/clip.mp4"


@pytest.mark.parametrize("text", ["", "Recognized text without timed segments."])
def test_whole_video_without_segments_does_not_rebill(setup, text):
    _, _, store = setup
    video = store.get("deaf-community")
    calls = []

    class FakeIris:
        def translate_video_file(self, path, **kwargs):
            calls.append(path)
            return IrisTranslationResult(
                job_id="job", model="iris.5.gaze", text=text, confidence=None,
                segments=[], input_seconds=video.duration_sec, latency_ms=1.0, raw_response={},
            )

    updated = app_module._index_video_live(video, FakeIris(), model="iris.5.gaze")
    assert len(calls) == 1
    assert len(updated.segments) == 1
    assert updated.segments[0].transcript == text
    assert updated.segments[0].iris_job_id == "job"


def test_missing_segment_clips_fail_before_billing(setup):
    _, _, store = setup
    video = store.get("deaf-culture-intro")

    class FakeIris:
        def translate_video_file(self, path, **kwargs):
            raise AssertionError("must not bill")

    with pytest.raises(FileNotFoundError):
        app_module._index_video_live(video, FakeIris(), model="iris.5.gaze", mode="segments")


def test_idempotency_key_changes_with_request_but_not_retries(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"video")
    keys = []

    def handler(request):
        keys.append(request.headers["Idempotency-Key"])
        if len(keys) == 1:
            return httpx.Response(503, json={"error": {"code": "unavailable", "message": "retry"}})
        return httpx.Response(202, json={"id": "j", "status": "completed", "text": "Hello", "segments": []})

    client = SignSpeakIrisClient(api_key="test", transport=httpx.MockTransport(handler))
    import signseek.iris_client as iris_module
    original_sleep = iris_module.time.sleep
    try:
        iris_module.time.sleep = lambda _: None
        client.translate_video_file(clip, hint="first")
    finally:
        iris_module.time.sleep = original_sleep
    client.translate_video_file(clip, hint="second")
    assert len(keys) == 3
    assert keys[0] == keys[1]
    assert keys[1] != keys[2]


def test_rejected_remote_upload_is_deleted(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"video")
    deleted = []

    def handler(request):
        if request.method == "POST" and request.url.path == "/v1/files":
            return httpx.Response(201, json={"id": "file_bad", "status": "rejected", "error": "bad media"})
        if request.method == "DELETE":
            deleted.append(request.url.path)
            return httpx.Response(200, json={})
        raise AssertionError(str(request.url))

    client = SignSpeakIrisClient(api_key="test", max_inline_bytes=1, transport=httpx.MockTransport(handler))
    with pytest.raises(SignSpeakError):
        client.translate_video_file(clip)
    assert deleted == ["/v1/files/file_bad"]


def test_seed_does_not_overwrite_live_library(setup):
    cfg, _, _ = setup
    import importlib.util
    spec = importlib.util.spec_from_file_location("seed_samples", ROOT / "scripts" / "seed_samples.py")
    seed_samples = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed_samples)
    before = cfg.library_path.read_bytes()
    with pytest.raises(SystemExit):
        seed_samples.seed()
    assert cfg.library_path.read_bytes() == before


def test_seed_rechecks_protection_before_saving(setup, monkeypatch):
    cfg, _, _ = setup
    import importlib.util
    spec = importlib.util.spec_from_file_location("seed_samples", ROOT / "scripts" / "seed_samples.py")
    seed_samples = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed_samples)
    live = cfg.library_path.read_bytes()
    cfg.library_path.write_text("[]", encoding="utf-8")

    monkeypatch.setattr(seed_samples, "SAMPLE_SPECS", [])
    real = seed_samples.SegmentationConfig

    def racing_config(**kwargs):
        cfg.library_path.write_bytes(live)
        return real(**kwargs)

    monkeypatch.setattr(seed_samples, "SegmentationConfig", racing_config)
    with pytest.raises(SystemExit):
        seed_samples.seed()
    assert cfg.library_path.read_bytes() == live


def test_pre_roll_documentation_matches_playback():
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Math.max(0, m.start_sec - 1.5)" in js
    assert "1.5-second pre-roll" in readme
    assert "pause-snapped pre-roll" not in readme


def _browser():
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


@pytest.mark.skipif(not shutil.which("node") or not _browser(), reason="Requires Node.js 22+ and Chrome or Chromium")
def test_frontend_renders_metadata_as_text(setup, tmp_path):
    cfg, client, store = setup
    video = store.get("travis-asl-alphabet")
    payload = '<img src=x onerror="window.__xss=1">'
    video = video.model_copy(update={
        "title": "<b>Injected title</b>",
        "license_name": payload,
        "attribution": "<svg onload=alert(1)>",
        "source_url": "javascript:alert(1)",
    })
    store.upsert(video)
    videos = client.get("/api/videos").json()
    # Put the modified video first so the initial view renders it.
    videos.sort(key=lambda v: v["video_id"] != video.video_id)
    matches = client.get("/api/search", params={"q": "spell the alphabet"}).json()
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps({
        "videos": videos, "matches": matches, "status": client.get("/api/status").json()
    }))
    proc = subprocess.run(
        ["node", str(ROOT / "tests" / "browser_render.cjs"), _browser(), str(fixture), str(tmp_path / "chrome")],
        capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload in out["license"]
    assert "<svg onload=alert(1)>" in out["license"]
    assert out["titles"] and all(t == "<b>Injected title</b>" for t in out["titles"])
    assert out["injected"] == 0
    assert out["unsafeLinks"] == 0
    assert out["xss"] is False
