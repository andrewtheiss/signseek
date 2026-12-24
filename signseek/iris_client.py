"""Official Sign-Speak IRIS 5 (/v1) REST API Client.

Verified against https://docs.sign-speak.com (OpenAPI v1):
- Base URL: https://api.sign-speak.com/v1
- Auth: Authorization: Bearer s8k_sk_...
- Create translation: POST /v1/sign/translations -> 202 Accepted (status: queued)
- Poll translation: GET /v1/sign/translations/{id} -> completed | failed | canceled
- File upload (for >max_inline_bytes): POST /v1/files (purpose BEFORE file) -> poll GET /v1/files/{id}
- Models: iris.5.glimpse | iris.5.glance | iris.5.view | iris.5.gaze
"""
from __future__ import annotations

import base64
import mimetypes
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from .models import TelemetryEntry


TERMINAL_JOB_STATUSES = {"completed", "failed", "canceled"}
TERMINAL_FILE_STATUSES = {"ready", "rejected"}


class SignSpeakError(RuntimeError):
    """Structured error raised on Sign-Speak API failures."""

    def __init__(self, message: str, status_code: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


@dataclass(frozen=True)
class IrisTranslationResult:
    job_id: str
    model: str
    text: str
    confidence: float | None
    segments: list[dict[str, Any]]
    input_seconds: float | None
    latency_ms: float
    raw_response: dict[str, Any]


class SignSpeakIrisClient:
    """Async-job REST client for Sign-Speak IRIS 5 (/v1) with retries and telemetry logging."""

    def __init__(
        self,
        api_key: str | None,
        base_url: str = "https://api.sign-speak.com/v1",
        telemetry_path: Path | None = None,
        max_inline_bytes: int = 20 * 1024 * 1024,
        poll_interval_sec: float = 1.5,
        poll_timeout_sec: float = 300.0,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key else None
        self.base_url = base_url.rstrip("/")
        self.telemetry_path = telemetry_path
        self.max_inline_bytes = max_inline_bytes
        self.poll_interval_sec = poll_interval_sec
        self.poll_timeout_sec = poll_timeout_sec
        self.max_retries = max_retries
        self._transport = transport

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def _headers(self, idempotency_key: str | None = None) -> dict[str, str]:
        if not self._api_key:
            raise SignSpeakError("SIGN_SPEAK_API_KEY is not configured.", status_code=401, code="missing_api_key")
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    def _record_telemetry(self, entry: TelemetryEntry) -> None:
        if not self.telemetry_path:
            return
        self.telemetry_path.parent.mkdir(parents=True, exist_ok=True)
        with self.telemetry_path.open("a", encoding="utf-8") as fh:
            fh.write(entry.model_dump_json() + "\n")

    def _request_with_retry(
        self,
        client: httpx.Client,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        files: list[tuple[str, Any]] | None = None,
    ) -> httpx.Response:
        url = f"{self.base_url}{path}"
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = client.request(
                    method,
                    url,
                    headers=headers,
                    json=json_body,
                    files=files,
                )
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(min(2.0 ** attempt, 8.0))
                    continue
                raise SignSpeakError(f"Network error calling Sign-Speak API: {exc}") from exc

            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt < self.max_retries:
                    retry_after = resp.headers.get("Retry-After")
                    delay = float(retry_after) if (retry_after and retry_after.isdigit()) else min(2.0 ** attempt, 8.0)
                    time.sleep(delay)
                    continue

            if resp.status_code >= 400:
                code = None
                msg = resp.text[:400]
                try:
                    err_json = resp.json()
                    if isinstance(err_json, dict):
                        err_obj = err_json.get("error", err_json)
                        if isinstance(err_obj, dict):
                            code = err_obj.get("code")
                            msg = err_obj.get("message") or msg
                except ValueError:
                    pass
                raise SignSpeakError(
                    f"Sign-Speak API HTTP {resp.status_code} ({code or 'error'}): {msg}",
                    status_code=resp.status_code,
                    code=code,
                )
            return resp
        raise SignSpeakError(f"Failed calling Sign-Speak API: {last_exc}")

    def upload_file(self, client: httpx.Client, clip_path: Path) -> str:
        """Upload media via POST /v1/files (purpose BEFORE file) and wait until ready."""
        mime_type = mimetypes.guess_type(str(clip_path))[0] or "video/mp4"
        with clip_path.open("rb") as fh:
            multipart = [
                ("purpose", (None, "input")),
                ("file", (clip_path.name, fh, mime_type)),
            ]
            resp = self._request_with_retry(
                client,
                "POST",
                "/files",
                headers=self._headers(),
                files=multipart,
            )
        file_obj = resp.json()
        file_id = file_obj["id"]
        status = file_obj.get("status", "processing")
        deadline = time.monotonic() + self.poll_timeout_sec
        while status not in TERMINAL_FILE_STATUSES:
            if time.monotonic() >= deadline:
                raise SignSpeakError(f"Timed out waiting for uploaded file {file_id} to become ready.")
            time.sleep(self.poll_interval_sec)
            poll_resp = self._request_with_retry(
                client,
                "GET",
                f"/files/{file_id}",
                headers=self._headers(),
            )
            file_obj = poll_resp.json()
            status = file_obj.get("status", "processing")
        if status != "ready":
            raise SignSpeakError(f"Uploaded file {file_id} rejected: {file_obj.get('error')}")
        return file_id

    def translate_video_file(
        self,
        clip_path: Path,
        *,
        model: str = "iris.5.gaze",
        hint: str | None = None,
        response_format: str = "json",
        metadata: dict[str, str] | None = None,
    ) -> IrisTranslationResult:
        """Submit an ASL video clip to IRIS 5 via /v1/sign/translations and poll until completion."""
        if not clip_path.exists():
            raise FileNotFoundError(f"Clip not found: {clip_path}")

        started = time.monotonic()
        clip_bytes = clip_path.stat().st_size
        mime_type = mimetypes.guess_type(str(clip_path))[0] or "video/mp4"
        job_id: str | None = None

        try:
            with httpx.Client(timeout=60.0, transport=self._transport) as client:
                if clip_bytes <= self.max_inline_bytes:
                    b64_data = base64.b64encode(clip_path.read_bytes()).decode("ascii")
                    media_input: dict[str, Any] = {"data": b64_data, "mime_type": mime_type}
                else:
                    file_id = self.upload_file(client, clip_path)
                    media_input = {"file_id": file_id}

                payload: dict[str, Any] = {
                    "model": model,
                    "input": media_input,
                    "response_format": response_format,
                }
                if hint:
                    payload["hint"] = hint
                if metadata:
                    payload["metadata"] = metadata

                create_resp = self._request_with_retry(
                    client,
                    "POST",
                    "/sign/translations",
                    headers={**self._headers(idempotency_key=str(uuid.uuid4())), "Content-Type": "application/json"},
                    json_body=payload,
                )
                job = create_resp.json()
                job_id = job["id"]
                status = job.get("status", "queued")

                deadline = time.monotonic() + self.poll_timeout_sec
                while status not in TERMINAL_JOB_STATUSES:
                    if time.monotonic() >= deadline:
                        raise SignSpeakError(f"Timed out polling IRIS 5 job {job_id} after {self.poll_timeout_sec}s.")
                    time.sleep(self.poll_interval_sec)
                    poll_resp = self._request_with_retry(
                        client,
                        "GET",
                        f"/sign/translations/{job_id}",
                        headers=self._headers(),
                    )
                    job = poll_resp.json()
                    status = job.get("status", "processing")

                elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
                usage = job.get("usage") or {}
                input_seconds = usage.get("input_seconds")

                if status != "completed":
                    err_detail = job.get("error") or f"Job ended with status={status}"
                    self._record_telemetry(
                        TelemetryEntry(
                            timestamp=datetime.now(timezone.utc).isoformat(),
                            endpoint="/sign/translations",
                            method="POST",
                            model=model,
                            job_id=job_id,
                            status_code=create_resp.status_code,
                            status=status,
                            latency_ms=elapsed_ms,
                            input_seconds=input_seconds,
                            clip_bytes=clip_bytes,
                            error=str(err_detail),
                        )
                    )
                    raise SignSpeakError(f"IRIS 5 job {job_id} did not complete ({status}): {err_detail}")

                self._record_telemetry(
                    TelemetryEntry(
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        endpoint="/sign/translations",
                        method="POST",
                        model=job.get("model") or model,
                        job_id=job_id,
                        status_code=200,
                        status="completed",
                        latency_ms=elapsed_ms,
                        input_seconds=input_seconds,
                        clip_bytes=clip_bytes,
                    )
                )

                return IrisTranslationResult(
                    job_id=job_id,
                    model=job.get("model") or model,
                    text=(job.get("text") or "").strip(),
                    confidence=job.get("confidence"),
                    segments=job.get("segments") or [],
                    input_seconds=input_seconds,
                    latency_ms=elapsed_ms,
                    raw_response=job,
                )
        except Exception as exc:
            elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
            if not isinstance(exc, SignSpeakError) or job_id is None:
                self._record_telemetry(
                    TelemetryEntry(
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        endpoint="/sign/translations",
                        method="POST",
                        model=model,
                        job_id=job_id,
                        status_code=getattr(exc, "status_code", None),
                        status="error",
                        latency_ms=elapsed_ms,
                        clip_bytes=clip_bytes,
                        error=str(exc),
                    )
                )
            raise
