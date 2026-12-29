"""Official Sign-Speak IRIS 5 (/v1) REST API Client.

Verified against https://docs.sign-speak.com (OpenAPI v1):
- Base URL: https://api.sign-speak.com/v1
- Auth: Authorization: Bearer s8k_sk_...
- Usage: GET /v1/usage?start_time=<unix_seconds>
- Create translation: POST /v1/sign/translations -> 202 Accepted (status: queued)
- Poll translation: GET /v1/sign/translations/{id} -> completed | failed | canceled
- File upload (>max_inline_bytes): POST /v1/files (purpose BEFORE file) -> poll GET /v1/files/{id} -> DELETE /v1/files/{id} after use
"""
from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import re
import time
import warnings
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from .models import TelemetryEntry
from .store import atomic_write_text, file_lock


TERMINAL_JOB_STATUSES = {"completed", "failed", "canceled"}
TERMINAL_FILE_STATUSES = {"ready", "rejected"}
NO_RETRY_ERROR_CODES = {"insufficient_credits", "quota_exceeded", "invalid_api_key", "wrong_key_type"}

# Sign-Speak credentials (secret keys, client secrets) all start with "s8k_".
_CREDENTIAL_RE = re.compile(r"s8k_[A-Za-z0-9_\-]+")
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]{20,}")


def redact_secrets(text: str | None, *extra: str | None) -> str:
    """Remove credentials from text that came from outside (an upstream error body).

    An API may echo the key it was given. Such text is shown to users and
    written to telemetry, so anything that looks like a credential is masked.
    ``extra`` are exact values to mask as well, such as the configured key.
    """
    out = text or ""
    for value in extra:
        if value:
            out = out.replace(value, "[redacted]")
    out = _BEARER_RE.sub("Bearer [redacted]", out)
    return _CREDENTIAL_RE.sub("[redacted]", out)


def _cache_key(content_hash: str, hint: str | None) -> str:
    # Retain the original bytes+model digest so even archived clips can be rekeyed.
    return hashlib.sha256(f"{content_hash}:{hint or ''}".encode("utf-8")).hexdigest()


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
    cached: bool = False
    # True when Sign-Speak answered the create request with ``Idempotent-Replayed: true``:
    # it returned the job an earlier identical request created and ran nothing new.
    replayed: bool = False


class SignSpeakIrisClient:
    """Async-job REST client for Sign-Speak IRIS 5 (/v1) with hash caching, fail-fast billing checks, and telemetry."""

    def __init__(
        self,
        api_key: str | None,
        base_url: str = "https://api.sign-speak.com/v1",
        telemetry_path: Path | None = None,
        cache_path: Path | None = None,
        max_inline_bytes: int = 20 * 1024 * 1024,
        poll_interval_sec: float = 1.5,
        poll_timeout_sec: float = 300.0,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key else None
        self.base_url = base_url.rstrip("/")
        self.telemetry_path = telemetry_path
        self.cache_path = cache_path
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
        if entry.error:
            entry = entry.model_copy(update={"error": redact_secrets(entry.error, self._api_key)})
        self.telemetry_path.parent.mkdir(parents=True, exist_ok=True)
        with self.telemetry_path.open("a", encoding="utf-8") as fh:
            fh.write(entry.model_dump_json() + "\n")

    def _load_cache(self) -> dict[str, Any]:
        if not self.cache_path:
            return {}
        try:
            with file_lock(self.cache_path):
                if not self.cache_path.exists():
                    return {}
                cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
                if not isinstance(cache, dict):
                    raise ValueError("Expected a cache object.")
                return cache
        except (OSError, ValueError) as exc:
            # Treating an unreadable cache as empty risks billing again and
            # overwriting the only local copy of prior completed jobs.
            raise SignSpeakError("Cannot read the translation cache. Check iris_cache.json.") from exc

    def _save_cache_entry(self, key: str, job: dict[str, Any]) -> None:
        if not self.cache_path:
            return
        with file_lock(self.cache_path):
            cache = self._load_cache()
            cache[key] = job
            atomic_write_text(self.cache_path, json.dumps(cache, indent=2))

    def lookup_cached(
        self, clip_path: Path, *, model: str, hint: str | None = None
    ) -> IrisTranslationResult | None:
        """Read-only lookup. An unavailable cache has no usable offline result."""
        try:
            content_hash = hashlib.sha256(clip_path.read_bytes() + model.encode("utf-8")).hexdigest()
            return self._cached_result(_cache_key(content_hash, hint), model)
        except (OSError, SignSpeakError):
            # translate_video_file still checks the cache strictly before billing.
            return None

    def _cached_result(self, key: str, model: str) -> IrisTranslationResult | None:
        job = self._load_cache().get(key)
        if job is None:
            return None
        if (not isinstance(job, dict) or not job.get("id")
                or not isinstance(job.get("text") or "", str)
                or not isinstance(job.get("usage") or {}, dict)):
            raise SignSpeakError("Invalid job in the translation cache. Check iris_cache.json.")
        if job.get("status") != "completed":
            return None
        return IrisTranslationResult(
            job_id=job["id"],
            model=job.get("model") or model,
            text=(job.get("text") or "").strip(),
            confidence=job.get("confidence"),
            segments=job.get("segments") or [],
            input_seconds=(job.get("usage") or {}).get("input_seconds"),
            latency_ms=0.0,
            raw_response=job,
            cached=True,
        )

    @staticmethod
    def _parse_error(resp: httpx.Response) -> tuple[str | None, str]:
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
        # The message ends up in HTTP responses and telemetry; never let it carry a credential.
        code = redact_secrets(code) if isinstance(code, str) else None
        return code, redact_secrets(msg if isinstance(msg, str) else str(msg))

    def _request_with_retry(
        self,
        client: httpx.Client,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        files: list[tuple[str, Any]] | None = None,
    ) -> httpx.Response:
        url = f"{self.base_url}{path}"
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                if files:
                    for _, part in files:
                        if isinstance(part, tuple) and len(part) > 1 and hasattr(part[1], "seek"):
                            part[1].seek(0)
                resp = client.request(
                    method,
                    url,
                    headers=headers,
                    params=params,
                    json=json_body,
                    files=files,
                )
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(min(2.0 ** attempt, 8.0))
                    continue
                raise SignSpeakError(f"Network error calling Sign-Speak API: {exc}") from exc

            if resp.status_code >= 400:
                code, msg = self._parse_error(resp)
                msg = redact_secrets(msg, self._api_key)
                # Fail fast on billing/quota/auth errors — never retry 402 or quota_exceeded.
                if resp.status_code == 402 or code in NO_RETRY_ERROR_CODES:
                    raise SignSpeakError(
                        f"Sign-Speak API HTTP {resp.status_code} ({code or 'error'}): {msg}",
                        status_code=resp.status_code,
                        code=code,
                    )
                if (resp.status_code == 429 and code == "rate_limited") or resp.status_code >= 500:
                    if attempt < self.max_retries:
                        retry_after = resp.headers.get("Retry-After")
                        delay = float(retry_after) if (retry_after and retry_after.isdigit()) else min(2.0 ** attempt, 8.0)
                        time.sleep(min(delay, 15.0))
                        continue
                raise SignSpeakError(
                    f"Sign-Speak API HTTP {resp.status_code} ({code or 'error'}): {msg}",
                    status_code=resp.status_code,
                    code=code,
                )
            return resp
        raise SignSpeakError(f"Failed calling Sign-Speak API: {last_exc}")

    def get_usage(self, lookback_days: int = 7) -> dict[str, Any]:
        """Query GET /v1/usage using a valid Unix timestamp in seconds."""
        start_time = int(time.time()) - max(1, min(lookback_days, 360)) * 86400
        with httpx.Client(timeout=20.0, transport=self._transport) as client:
            resp = self._request_with_retry(
                client,
                "GET",
                "/usage",
                headers=self._headers(),
                params={"start_time": start_time},
            )
            return resp.json()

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
        try:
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
                reason = redact_secrets(str(file_obj.get('error')), self._api_key)
                raise SignSpeakError(f"Uploaded file {file_id} rejected: {reason}")
        except Exception:
            self.delete_file(client, file_id)
            raise
        return file_id

    def delete_file(self, client: httpx.Client, file_id: str) -> None:
        """Delete an uploaded remote file after translation so signer footage does not persist."""
        try:
            self._request_with_retry(client, "DELETE", f"/files/{file_id}", headers=self._headers())
        except SignSpeakError as exc:
            if exc.status_code != 404:
                warnings.warn(
                    f"Could not delete remote Sign-Speak file {file_id}: {exc}",
                    RuntimeWarning,
                    stacklevel=2,
                )

    def translate_video_file(
        self,
        clip_path: Path,
        *,
        model: str = "iris.5.gaze",
        hint: str | None = None,
        response_format: str = "json",
        metadata: dict[str, str] | None = None,
        use_cache: bool = True,
    ) -> IrisTranslationResult:
        """Submit an ASL video clip to IRIS 5 via /v1/sign/translations and poll until completion."""
        if not clip_path.exists():
            raise FileNotFoundError(f"Clip not found: {clip_path}")

        started = time.monotonic()
        raw_bytes = clip_path.read_bytes()
        clip_bytes = len(raw_bytes)
        content_hash = hashlib.sha256(raw_bytes + model.encode("utf-8")).hexdigest()
        cache_key = _cache_key(content_hash, hint)

        if use_cache:
            cached = self._cached_result(cache_key, model)
            if cached is not None:
                return cached

        mime_type = mimetypes.guess_type(str(clip_path))[0] or "video/mp4"
        job_id: str | None = None
        failure_recorded = False
        uploaded_file_id: str | None = None

        try:
            with httpx.Client(timeout=60.0, transport=self._transport) as client:
                try:
                    if clip_bytes <= self.max_inline_bytes:
                        b64_data = base64.b64encode(raw_bytes).decode("ascii")
                        media_input: dict[str, Any] = {"data": b64_data, "mime_type": mime_type}
                    else:
                        uploaded_file_id = self.upload_file(client, clip_path)
                        media_input = {"file_id": uploaded_file_id}

                    payload: dict[str, Any] = {
                        "model": model,
                        "input": media_input,
                        "response_format": response_format,
                    }
                    if hint:
                        payload["hint"] = hint
                    if metadata:
                        payload["metadata"] = metadata

                    # The API rejects reuse of an idempotency key with a different body.
                    # Each new file upload has a new file_id; retries within this call
                    # still reuse the same key.
                    request_fingerprint = json.dumps(
                        {
                            "content": content_hash,
                            "model": model,
                            "hint": hint,
                            "metadata": metadata,
                            "response_format": response_format,
                            "file_id": uploaded_file_id,
                        },
                        sort_keys=True,
                    )
                    idempotency_key = "signseek-" + hashlib.sha256(request_fingerprint.encode("utf-8")).hexdigest()[:32]
                    create_resp = self._request_with_retry(
                        client,
                        "POST",
                        "/sign/translations",
                        headers={**self._headers(idempotency_key=idempotency_key), "Content-Type": "application/json"},
                        json_body=payload,
                    )
                    job = create_resp.json()
                    job_id = job["id"]
                    status = job.get("status", "queued")
                    replayed = create_resp.headers.get("Idempotent-Replayed", "").strip().lower() == "true"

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
                        err_detail = redact_secrets(str(job.get("error") or f"Job ended with status={status}"), self._api_key)
                        failure_recorded = True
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

                    self._save_cache_entry(cache_key, job)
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
                        replayed=replayed,
                    )
                finally:
                    if uploaded_file_id:
                        self.delete_file(client, uploaded_file_id)
        except Exception as exc:
            elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
            if not failure_recorded:
                self._record_telemetry(
                    TelemetryEntry(
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        endpoint="/sign/translations",
                        method="POST",
                        model=model,
                        job_id=job_id,
                        status_code=getattr(exc, "status_code", None),
                        error_code=getattr(exc, "code", None),
                        status="error",
                        latency_ms=elapsed_ms,
                        clip_bytes=clip_bytes,
                        error=str(exc),
                    )
                )
            raise
