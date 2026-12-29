"""Signed search must be honest: live, saved, or refused. Never a made-up query."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from query_clips import tiny_clip
from signseek import signed_search
from signseek.app import create_app
from signseek.config import load_settings
from signseek.iris_client import SignSpeakIrisClient
from signseek.search_engine import search_library
from signseek.store import LibraryStore

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_ID = "deaf-culture-acquisition"
EXAMPLE_CLIP = ROOT / "sample_media" / "deaf_culture_acquisition_query.mp4"
EXAMPLE_TEXT = (
    "Deaf culture, in the past, came from Deaf schools and Deaf clubs, "
    "where people came together and built up Deaf culture."
)


def _forbid_network(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"Unexpected Sign-Speak request: {request.method} {request.url}")


def _make(monkeypatch, *, key: str | None = None, handler=None):
    if key:
        monkeypatch.setenv("SIGN_SPEAK_API_KEY", key)
    cfg = load_settings(ROOT)
    app = create_app(cfg)
    transport = httpx.MockTransport(handler or _forbid_network)
    app.state.iris._transport = transport
    app.state.query_iris._transport = transport
    return cfg, app, TestClient(app)


def _job_handler(calls: list, text: str = "Deaf culture"):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "POST" and request.url.path == "/v1/sign/translations":
            body = json.loads(request.content)
            assert body["model"] == "iris.5.glance"
            return httpx.Response(202, json={"id": "slrtx_new", "status": "queued", "model": "iris.5.glance"})
        if request.method == "GET" and request.url.path == "/v1/sign/translations/slrtx_new":
            return httpx.Response(200, json={
                "id": "slrtx_new", "status": "completed", "model": "iris.5.glance", "text": text,
                "confidence": 0.8, "segments": [], "usage": {"input_seconds": 3.0}, "completed_at": 1798400000,
            })
        raise AssertionError(f"Unexpected: {request.method} {request.url}")
    return handler


# --- Bundled example data -------------------------------------------------

def test_signed_examples_file_is_the_real_recorded_job():
    """The example is a copy of the completed job in the bundled cache and evidence file."""
    data = json.loads((ROOT / "data" / "signed_examples.json").read_text(encoding="utf-8"))
    cache = json.loads((ROOT / "data" / "iris_cache.json").read_text(encoding="utf-8"))
    evidence = json.loads((ROOT / "data" / "live_iris5_evidence.json").read_text(encoding="utf-8"))
    [example] = [e for e in data["examples"] if e["id"] == EXAMPLE_ID]

    raw = EXAMPLE_CLIP.read_bytes()
    assert example["sha256"] == hashlib.sha256(raw).hexdigest()
    cached_jobs = {j["id"]: j for j in cache.values()}
    assert example["job"] == cached_jobs[example["job"]["id"]]
    assert example["job"]["status"] == "completed"
    assert example["job"]["text"] == EXAMPLE_TEXT

    recorded = evidence["signed_search"]
    assert recorded["clip"] == example["clip"]
    assert recorded["response"]["iris_job_id"] == example["job"]["id"]
    assert recorded["response"]["recognized_text"] == example["job"]["text"]
    assert recorded["response"]["latency_ms"] == example["original_latency_ms"]


def test_build_script_reproduces_the_committed_file():
    import importlib.util
    spec = importlib.util.spec_from_file_location("build_signed_examples", ROOT / "scripts" / "build_signed_examples.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    committed = json.loads((ROOT / "data" / "signed_examples.json").read_text(encoding="utf-8"))
    assert module.build() == committed


# --- No API key ------------------------------------------------------------

def test_no_key_unknown_clip_is_refused_and_never_gets_a_fixed_query(monkeypatch):
    cfg, _, client = _make(monkeypatch)
    for data in ({}, {"fallback_query": "Deaf culture"}):
        r = client.post("/api/search/sign", files={"file": ("q.mp4", tiny_clip(0), "video/mp4")}, data=data)
        assert r.status_code == 503
        body = r.json()
        assert set(body) == {"detail"}
        assert "Deaf culture" not in body["detail"]
        assert "API key" in body["detail"]
    assert not list(cfg.uploads_dir.glob("query_*"))


def test_no_key_example_button_replays_saved_result_without_the_cache(monkeypatch, isolated_data):
    assert not (isolated_data / "iris_cache.json").exists()  # conftest isolates the data folder
    _, _, client = _make(monkeypatch)

    listed = client.get("/api/search/sign/examples").json()
    [example] = [e for e in listed if e["id"] == EXAMPLE_ID]
    assert example["media_url"] == "/media/samples/deaf_culture_acquisition_query.mp4"
    assert example["model"] == "iris.5.glance"
    assert "job" not in example and "sha256" not in example
    assert client.get(example["media_url"]).status_code == 200

    r = client.post(f"/api/search/sign/examples/{EXAMPLE_ID}")
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "iris5_saved"
    assert body["recognized_text"] == EXAMPLE_TEXT
    assert body["model"] == "iris.5.glance"
    assert body["iris_job_id"] == "slrtx_48ac3cecee344071a28f93f3dd42a590"
    assert body["example_id"] == EXAMPLE_ID
    assert body["saved_latency_ms"] == 24208.5
    assert body["saved_recorded_at"].startswith("2026-12-27")
    assert "saved" in body["note"].lower()
    assert body["search"]["total_matches"] >= 1
    assert body["search"]["matches"][0]["video_id"] == "deaf-culture-intro"


def test_unknown_example_is_404(monkeypatch):
    _, _, client = _make(monkeypatch)
    assert client.post("/api/search/sign/examples/nope").status_code == 404


def test_no_key_uploading_the_example_clip_replays_as_saved(monkeypatch):
    _, _, client = _make(monkeypatch)
    r = client.post("/api/search/sign", files={"file": ("clip.mp4", EXAMPLE_CLIP.read_bytes(), "video/mp4")})
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "iris5_saved"
    assert body["recognized_text"] == EXAMPLE_TEXT


def test_no_key_clip_in_translation_cache_replays_as_saved(monkeypatch, isolated_data):
    shutil.copy2(ROOT / "data" / "iris_cache.json", isolated_data / "iris_cache.json")
    monkeypatch.setattr(signed_search, "load_signed_examples", lambda cfg: [])  # cache alone must be enough
    _, _, client = _make(monkeypatch)
    r = client.post("/api/search/sign", files={"file": ("clip.mp4", EXAMPLE_CLIP.read_bytes(), "video/mp4")})
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "iris5_saved"
    assert body["recognized_text"] == EXAMPLE_TEXT
    assert body["saved_recorded_at"].startswith("2026-12-27")


def test_example_scope_can_be_limited_to_one_video(monkeypatch):
    _, _, client = _make(monkeypatch)
    r = client.post(f"/api/search/sign/examples/{EXAMPLE_ID}", data={"video_id": "deaf-community"})
    assert r.status_code == 200
    matches = r.json()["search"]["matches"]
    assert matches and all(m["video_id"] == "deaf-community" for m in matches)


# --- With an API key (mocked; no real requests) -----------------------------

def test_example_never_spends_credit_even_with_a_key(monkeypatch):
    _, _, client = _make(monkeypatch, key="s8k_sk_test", handler=_forbid_network)
    r = client.post(f"/api/search/sign/examples/{EXAMPLE_ID}")
    assert r.status_code == 200
    assert r.json()["mode"] == "iris5_saved"
    # Uploading the same clip is also a replay, not a new job.
    r2 = client.post("/api/search/sign", files={"file": ("clip.mp4", EXAMPLE_CLIP.read_bytes(), "video/mp4")})
    assert r2.status_code == 200
    assert r2.json()["mode"] == "iris5_saved"


def test_fresh_job_is_live_and_the_same_clip_again_is_saved(monkeypatch, isolated_data):
    calls: list = []
    _, _, client = _make(monkeypatch, key="s8k_sk_test", handler=_job_handler(calls))
    clip = tiny_clip(1)

    first = client.post("/api/search/sign", files={"file": ("q.mp4", clip, "video/mp4")})
    assert first.status_code == 200, first.text
    a = first.json()
    assert a["mode"] == "iris5_live"
    assert a["recognized_text"] == "Deaf culture"
    assert a["iris_job_id"] == "slrtx_new"
    assert a["saved_recorded_at"] is None and a["note"] is None
    assert a["latency_ms"] > 0
    n_calls = len(calls)
    assert n_calls >= 2

    second = client.post("/api/search/sign", files={"file": ("q.mp4", clip, "video/mp4")})
    b = second.json()
    assert b["mode"] == "iris5_saved"
    assert b["recognized_text"] == "Deaf culture"
    assert b["iris_job_id"] == "slrtx_new"
    assert len(calls) == n_calls  # nothing was sent the second time
    assert "s8k_sk_test" not in (isolated_data / "api_telemetry.jsonl").read_text(encoding="utf-8")


def test_a_cache_hit_inside_the_client_is_never_labeled_live(monkeypatch):
    """Even if lookup_cached misses (e.g. a different cache key scheme), a cached result stays 'saved'."""
    calls: list = []
    _, app, client = _make(monkeypatch, key="s8k_sk_test", handler=_job_handler(calls))
    clip = tiny_clip(2)
    assert client.post("/api/search/sign", files={"file": ("q.mp4", clip, "video/mp4")}).json()["mode"] == "iris5_live"
    monkeypatch.setattr(SignSpeakIrisClient, "lookup_cached", lambda self, path, **kw: None)
    again = client.post("/api/search/sign", files={"file": ("q.mp4", clip, "video/mp4")}).json()
    assert again["mode"] == "iris5_saved"


def test_signed_queries_poll_faster_than_library_indexing(monkeypatch):
    cfg, app, _ = _make(monkeypatch, key="s8k_sk_test")
    assert app.state.query_iris.poll_interval_sec <= 0.5 < app.state.iris.poll_interval_sec
    assert app.state.query_iris.poll_timeout_sec < app.state.iris.poll_timeout_sec
    assert app.state.query_iris.cache_path == app.state.iris.cache_path


def test_upstream_error_is_reported_not_replaced(monkeypatch):
    def handler(request):
        return httpx.Response(402, json={"error": {"code": "insufficient_credits", "message": "No credits left"}})
    _, _, client = _make(monkeypatch, key="s8k_sk_test", handler=handler)
    r = client.post("/api/search/sign", files={"file": ("q.mp4", tiny_clip(3), "video/mp4")})
    assert r.status_code == 402
    assert "recognized_text" not in r.json()


# --- Clip preparation --------------------------------------------------------

def test_small_or_unreadable_clips_are_sent_unchanged(tmp_path):
    junk = tmp_path / "junk.webm"
    junk.write_bytes(b"not a video")
    assert signed_search.prepare_query_clip(junk) == junk
    assert signed_search.prepare_query_clip(EXAMPLE_CLIP) == EXAMPLE_CLIP  # 640x360 is already small
    assert signed_search.prepare_query_clip(EXAMPLE_CLIP, enabled=False) == EXAMPLE_CLIP


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="Requires FFmpeg")
def test_large_clip_is_downscaled_deterministically(tmp_path):
    big = tmp_path / "big.mp4"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         "testsrc2=size=1920x1080:rate=30:duration=1", "-c:v", "libx264", "-preset", "ultrafast",
         "-pix_fmt", "yuv420p", str(big)],
        check=True, timeout=60,
    )
    small = signed_search.prepare_query_clip(big)
    assert small != big and small.is_file()
    assert signed_search._video_size(small) == (854, 480)
    first = small.read_bytes()
    small.unlink()
    again = signed_search.prepare_query_clip(big)
    assert again.read_bytes() == first  # same bytes, so the result cache still matches


def test_downscale_failure_falls_back_to_the_original(tmp_path, monkeypatch):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"video")
    monkeypatch.setattr(signed_search.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(signed_search, "_video_size", lambda path: (1920, 1080))

    def boom(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=1)

    monkeypatch.setattr(signed_search.subprocess, "run", boom)
    assert signed_search.prepare_query_clip(clip) == clip
    assert not list(tmp_path.glob("*_small.mp4"))


# --- Frontend contract ----------------------------------------------------------

def _html() -> str:
    return (ROOT / "static" / "index.html").read_text(encoding="utf-8")


def test_example_search_chips_return_results_on_the_bundled_library():
    chips = re.findall(r'data-example-query="([^"]+)"', _html())
    assert len(chips) >= 4
    videos = LibraryStore(ROOT / "data" / "library.json", base_dir=ROOT).load_all()
    landed = set()
    for query in chips:
        res = search_library(videos, query)
        assert res.total_matches >= 1, f"Example chip '{query}' returns nothing"
        landed.add(res.matches[0].video_id)
    assert len(landed) >= 3  # the chips show off more than one video


def test_page_has_signed_example_button_and_loads_signed_search_scripts():
    html = _html()
    assert 'id="trySignedExampleBtn"' in html
    assert "/static/realtime_client.js" in html and "/static/signed_search.js" in html
    assert html.index("/static/app.js") < html.index("/static/signed_search.js")


def test_no_fallback_wording_or_fixed_query_left_in_the_code():
    for rel in ("signseek/app.py", "signseek/signed_search.py", "signseek/models.py",
                "static/app.js", "static/signed_search.js", "static/index.html"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "demo_fallback" not in text, rel
        assert "Demo Fallback" not in text, rel
        assert "fallback_query" not in text, rel
