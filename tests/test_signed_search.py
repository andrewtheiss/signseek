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
from signseek.iris_client import SignSpeakIrisClient, redact_secrets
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
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        # Without FFmpeg the test clips are placeholders. Clip validation has its own tests.
        monkeypatch.setattr(signed_search, "inspect_query_clip", lambda path, name: (2.0, Path(name).suffix))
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
    cache = json.loads((ROOT / "data" / "iris_cache.json").read_text(encoding="utf-8"))
    assert module._find_job(cache, EXAMPLE_CLIP.read_bytes() + b"x", "iris.5.glance") is None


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


# --- Replays by Sign-Speak itself (Idempotent-Replayed) ----------------------------

def _replay_handler(calls: list, *, replayed: bool = True):
    """Sign-Speak answers the create request with a job that already exists and is complete."""
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        assert request.method == "POST" and request.url.path == "/v1/sign/translations"
        assert request.headers["Idempotency-Key"].startswith("signseek-")
        return httpx.Response(
            200,
            headers={"Idempotent-Replayed": "true"} if replayed else {},
            json={"id": "slrtx_old", "status": "completed", "model": "iris.5.glance", "text": "Deaf culture",
                  "confidence": 0.8, "segments": [], "usage": {"input_seconds": 3.0}, "completed_at": 1798400000},
        )
    return handler


def test_a_job_replayed_by_sign_speak_is_saved_not_live(monkeypatch, isolated_data):
    """Local cache miss, but Sign-Speak returns the job an earlier request created: not a new recognition."""
    calls: list = []
    assert not (isolated_data / "iris_cache.json").exists()
    _, _, client = _make(monkeypatch, key="s8k_sk_test", handler=_replay_handler(calls))
    clip = tiny_clip(4)

    r = client.post("/api/search/sign", files={"file": ("q.mp4", clip, "video/mp4")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "iris5_saved"
    assert body["saved_source"] == "sign_speak"
    assert body["iris_job_id"] == "slrtx_old"
    assert body["recognized_text"] == "Deaf culture"
    assert body["saved_recorded_at"].startswith("2026-12-2")  # when the original job completed
    assert "sent to Sign-Speak" in body["note"] and "Nothing new was sent" not in body["note"]
    assert len(calls) == 1

    # It is now saved on this server too, so the next search sends nothing.
    again = client.post("/api/search/sign", files={"file": ("q.mp4", clip, "video/mp4")}).json()
    assert again["mode"] == "iris5_saved" and again["saved_source"] == "local"
    assert "Nothing new was sent" in again["note"]
    assert len(calls) == 1


def test_a_new_job_without_the_replay_header_is_live(monkeypatch):
    calls: list = []
    _, _, client = _make(monkeypatch, key="s8k_sk_test", handler=_replay_handler(calls, replayed=False))
    body = client.post("/api/search/sign", files={"file": ("q.mp4", tiny_clip(5), "video/mp4")}).json()
    assert body["mode"] == "iris5_live"
    assert body["saved_source"] is None and body["note"] is None


def test_saved_results_from_this_server_say_local(monkeypatch):
    _, _, client = _make(monkeypatch)
    assert client.post(f"/api/search/sign/examples/{EXAMPLE_ID}").json()["saved_source"] == "local"
    upload = client.post("/api/search/sign", files={"file": ("clip.mp4", EXAMPLE_CLIP.read_bytes(), "video/mp4")}).json()
    assert upload["mode"] == "iris5_saved" and upload["saved_source"] == "local"


@pytest.mark.parametrize("header,expected", [({"Idempotent-Replayed": "true"}, True), ({"idempotent-replayed": "TRUE"}, True),
                                             ({"Idempotent-Replayed": "false"}, False), ({}, False)])
def test_client_reports_the_replay_header(tmp_path, header, expected):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"clip-bytes")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers=header, json={"id": "slrtx_1", "status": "completed", "model": "iris.5.glance", "text": "Hi"})

    client = SignSpeakIrisClient(api_key="s8k_sk_test", cache_path=tmp_path / "cache.json", transport=httpx.MockTransport(handler))
    first = client.translate_video_file(clip, model="iris.5.glance")
    assert first.replayed is expected and first.cached is False
    second = client.translate_video_file(clip, model="iris.5.glance")
    assert second.cached is True and second.replayed is False  # a local cache hit is its own kind of replay


# --- Saved results for downscaled clips, without a key --------------------------

def _fake_downscale(source: Path, *, enabled: bool = True) -> Path:
    """Stands in for FFmpeg: a different, deterministic file for the same input."""
    dest = source.with_name(source.stem + "_small.mp4")
    dest.write_bytes(b"small:" + hashlib.sha256(source.read_bytes()).digest())
    return dest


def test_a_large_clip_recognized_earlier_still_replays_without_a_key(monkeypatch, isolated_data):
    monkeypatch.setattr(signed_search, "prepare_query_clip", _fake_downscale)
    calls: list = []
    cfg, _, client = _make(monkeypatch, key="s8k_sk_test", handler=_job_handler(calls))
    big = tiny_clip(6)
    first = client.post("/api/search/sign", files={"file": ("big.mp4", big, "video/mp4")})
    assert first.status_code == 200 and first.json()["mode"] == "iris5_live"

    # Same data folder, no key: the result was saved under the downscaled copy.
    monkeypatch.delenv("SIGN_SPEAK_API_KEY")
    _, _, offline = _make(monkeypatch, handler=_forbid_network)
    r = offline.post("/api/search/sign", files={"file": ("big.mp4", big, "video/mp4")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "iris5_saved" and body["saved_source"] == "local"
    assert body["iris_job_id"] == "slrtx_new"

    # A clip with no saved result is still refused, and nothing is left behind.
    refused = offline.post("/api/search/sign", files={"file": ("other.mp4", tiny_clip(7), "video/mp4")})
    assert refused.status_code == 503 and "API key" in refused.json()["detail"]
    assert not list(cfg.uploads_dir.glob("query_*"))


# --- Upstream errors must not leak credentials ------------------------------------

def test_redact_secrets():
    assert redact_secrets("key s8k_sk_live_abc-123 and s8k_cs_x9") == "key [redacted] and [redacted]"
    assert redact_secrets("Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123") == "Authorization: Bearer [redacted]"
    assert redact_secrets("my-custom-key was rejected", "my-custom-key") == "[redacted] was rejected"
    assert redact_secrets("No credits left") == "No credits left"
    assert redact_secrets("Missing bearer credential") == "Missing bearer credential"
    assert redact_secrets(None) == ""


@pytest.mark.parametrize("response", [
    {"json": {"error": {"code": "invalid_api_key", "message": "Incorrect API key provided: s8k_sk_test_echo_me"}}},
    {"json": {"error": {"code": "s8k_sk_test_echo_me", "message": "bad"}}},
    {"text": "upstream proxy error for Bearer s8k_sk_test_echo_me"},
])
def test_upstream_error_that_echoes_the_key_is_redacted_everywhere(monkeypatch, isolated_data, response):
    def handler(request):
        return httpx.Response(401, **response)

    _, _, client = _make(monkeypatch, key="s8k_sk_test_echo_me", handler=handler)
    r = client.post("/api/search/sign", files={"file": ("q.mp4", tiny_clip(8), "video/mp4")})
    assert r.status_code == 401
    assert "s8k_" not in r.text
    telemetry = (isolated_data / "api_telemetry.jsonl").read_text(encoding="utf-8")
    assert '"status":"error"' in telemetry
    assert "s8k_" not in telemetry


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


@pytest.mark.parametrize("poll", ["failed", "unauthorized"])
def test_job_failures_are_recorded_once_without_the_key(tmp_path, poll):
    key = "custom-dummy-key"
    clip = tmp_path / "q.mp4"
    clip.write_bytes(b"clip")

    def handler(request):
        if request.method == "POST":
            return httpx.Response(202, json={"id": "job1", "status": "queued"})
        if poll == "failed":
            return httpx.Response(200, json={"id": "job1", "status": "failed", "error": {"message": "bad " + key}})
        return httpx.Response(401, json={"error": {"code": "invalid_api_key", "message": "bad " + key}})

    log = tmp_path / "t.jsonl"
    client = SignSpeakIrisClient(key, telemetry_path=log, transport=httpx.MockTransport(handler), poll_interval_sec=0)
    with pytest.raises(Exception) as err:
        client.translate_video_file(clip)
    assert key not in str(err.value)
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and key not in lines[0]
    assert json.loads(lines[0])["status"] in {"failed", "error"}
