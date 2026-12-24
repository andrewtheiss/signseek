"""Contract tests for the Sign-Speak IRIS 5 /v1 REST API client."""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from signseek.iris_client import SignSpeakError, SignSpeakIrisClient


def test_inline_translation_polls_202_caches_and_logs_telemetry(tmp_path: Path) -> None:
    clip = tmp_path / "sample.mp4"
    clip.write_bytes(b"fake-mp4-bytes" * 32)
    telemetry = tmp_path / "telemetry.jsonl"
    cache = tmp_path / "iris_cache.json"
    calls: list[tuple[str, str]] = []
    poll_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        calls.append((request.method, request.url.path))
        assert request.headers["Authorization"] == "Bearer s8k_sk_test_secret_123"

        if request.method == "POST" and request.url.path == "/v1/sign/translations":
            assert request.headers["Idempotency-Key"].startswith("signseek-")
            body = json.loads(request.content.decode("utf-8"))
            assert body["model"] == "iris.5.gaze"
            assert "data" in body["input"]
            return httpx.Response(
                202,
                json={"id": "slrtx_abc", "object": "sign.translation", "status": "queued", "model": "iris.5.gaze"},
            )

        if request.method == "GET" and request.url.path == "/v1/sign/translations/slrtx_abc":
            poll_count += 1
            if poll_count == 1:
                return httpx.Response(200, json={"id": "slrtx_abc", "object": "sign.translation", "status": "processing", "model": "iris.5.gaze"})
            return httpx.Response(
                200,
                json={
                    "id": "slrtx_abc",
                    "object": "sign.translation",
                    "status": "completed",
                    "model": "iris.5.gaze-2026-11",
                    "text": "When you see a flash, dash inside.",
                    "confidence": 0.91,
                    "segments": [{"id": "seg_1", "start": 0.0, "end": 4.2, "text": "When you see a flash, dash inside."}],
                    "usage": {"input_seconds": 4.2},
                },
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    client = SignSpeakIrisClient(
        api_key="s8k_sk_test_secret_123",
        telemetry_path=telemetry,
        cache_path=cache,
        poll_interval_sec=0.01,
        transport=httpx.MockTransport(handler),
    )
    res1 = client.translate_video_file(clip, model="iris.5.gaze")
    res2 = client.translate_video_file(clip, model="iris.5.gaze")

    assert res1.job_id == "slrtx_abc"
    assert res1.cached is False
    assert res2.cached is True
    assert len(calls) == 3  # Second call served from content-hash cache with zero API requests

    log_raw = telemetry.read_text(encoding="utf-8")
    assert "slrtx_abc" in log_raw
    assert "s8k_sk_test_secret_123" not in log_raw


def test_large_clip_uploads_with_purpose_first_and_deletes_after(tmp_path: Path) -> None:
    clip = tmp_path / "large.mp4"
    clip.write_bytes(b"0" * 2048)
    deleted: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/files":
            raw = request.content.decode("latin1")
            assert raw.index('name="purpose"') < raw.index('name="file"')
            return httpx.Response(201, json={"id": "file_999", "status": "ready"})
        if request.method == "POST" and request.url.path == "/v1/sign/translations":
            return httpx.Response(
                202,
                json={"id": "slrtx_big", "object": "sign.translation", "status": "completed", "model": "iris.5.gaze", "text": "Hello", "segments": [], "usage": {"input_seconds": 10.0}},
            )
        if request.method == "DELETE" and request.url.path == "/v1/files/file_999":
            deleted.append("file_999")
            return httpx.Response(200, json={"id": "file_999", "deleted": True})
        raise AssertionError(f"Unexpected: {request.method} {request.url}")

    client = SignSpeakIrisClient(
        api_key="s8k_sk_test",
        max_inline_bytes=1024,
        poll_interval_sec=0.01,
        transport=httpx.MockTransport(handler),
    )
    res = client.translate_video_file(clip, model="iris.5.gaze")
    assert res.job_id == "slrtx_big"
    assert deleted == ["file_999"]


def test_402_insufficient_credits_fails_fast_without_retries(tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"123456")
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(402, json={"error": {"code": "insufficient_credits", "message": "No credits left"}})

    client = SignSpeakIrisClient(
        api_key="s8k_sk_test",
        max_retries=3,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(SignSpeakError) as exc:
        client.translate_video_file(clip)
    assert exc.value.status_code == 402
    assert exc.value.code == "insufficient_credits"
    assert attempts == 1  # Zero retries on 402
