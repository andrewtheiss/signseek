"""Contract tests for the Sign-Speak IRIS 5 /v1 REST API client."""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from signseek.iris_client import SignSpeakError, SignSpeakIrisClient


def test_inline_translation_polls_202_and_logs_telemetry(tmp_path: Path) -> None:
    clip = tmp_path / "sample.mp4"
    clip.write_bytes(b"fake-mp4-bytes" * 32)
    telemetry = tmp_path / "telemetry.jsonl"
    calls: list[tuple[str, str]] = []
    poll_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        calls.append((request.method, request.url.path))
        assert request.headers["Authorization"] == "Bearer s8k_sk_test_secret_123"

        if request.method == "POST" and request.url.path == "/v1/sign/translations":
            assert "Idempotency-Key" in request.headers
            body = json.loads(request.content.decode("utf-8"))
            assert body["model"] == "iris.5.gaze"
            assert "data" in body["input"]
            assert body["input"]["mime_type"] == "video/mp4"
            return httpx.Response(
                202,
                json={"id": "slrtx_abc", "object": "sign.translation", "status": "queued", "model": "iris.5.gaze"},
                headers={"Location": "/v1/sign/translations/slrtx_abc"},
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
        poll_interval_sec=0.01,
        transport=httpx.MockTransport(handler),
    )
    res = client.translate_video_file(clip, model="iris.5.gaze")

    assert res.job_id == "slrtx_abc"
    assert res.text == "When you see a flash, dash inside."
    assert res.confidence == 0.91
    assert res.input_seconds == 4.2
    assert calls == [
        ("POST", "/v1/sign/translations"),
        ("GET", "/v1/sign/translations/slrtx_abc"),
        ("GET", "/v1/sign/translations/slrtx_abc"),
    ]

    log_raw = telemetry.read_text(encoding="utf-8")
    assert "slrtx_abc" in log_raw
    assert "s8k_sk_test_secret_123" not in log_raw  # Never log secrets


def test_large_clip_uploads_via_files_with_purpose_first(tmp_path: Path) -> None:
    clip = tmp_path / "large.mp4"
    clip.write_bytes(b"0" * 2048)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/files":
            raw = request.content.decode("latin1")
            assert raw.index('name="purpose"') < raw.index('name="file"')
            return httpx.Response(201, json={"id": "file_999", "status": "ready"})
        if request.method == "POST" and request.url.path == "/v1/sign/translations":
            body = json.loads(request.content.decode("utf-8"))
            assert body["input"] == {"file_id": "file_999"}
            return httpx.Response(
                202,
                json={"id": "slrtx_big", "object": "sign.translation", "status": "completed", "model": "iris.5.gaze", "text": "Hello", "segments": [], "usage": {"input_seconds": 10.0}},
            )
        raise AssertionError(f"Unexpected: {request.method} {request.url}")

    client = SignSpeakIrisClient(
        api_key="s8k_sk_test",
        max_inline_bytes=1024,  # Force /v1/files path
        poll_interval_sec=0.01,
        transport=httpx.MockTransport(handler),
    )
    res = client.translate_video_file(clip, model="iris.5.gaze")
    assert res.job_id == "slrtx_big"
    assert res.text == "Hello"


def test_missing_key_raises_clean_error(tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"123")
    client = SignSpeakIrisClient(api_key=None)
    with pytest.raises(SignSpeakError) as exc:
        client.translate_video_file(clip)
    assert exc.value.status_code == 401
