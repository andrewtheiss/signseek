"""Real-time (WebRTC) signed search: server side.

The browser talks to Sign-Speak directly over WebRTC. This server's only job
is to mint a short-lived client secret (``POST /realtime/client_secrets``)
with its secret key, as the Sign-Speak real-time guide describes.

Safety rules kept here:

* The session config is fixed on the server from an allow-list. The browser
  cannot choose models, frame rate, modalities, or preview features.
* The secret key never leaves the server. The client secret is returned to
  the page once and is never written to telemetry or logs.
* Minting is rate-limited, and only same-origin page requests are accepted.
* Upstream error text is never passed to the browser, and is redacted before
  it is written to telemetry, in case Sign-Speak echoes a credential.
* The whole feature is off unless ``SIGNSEEK_REALTIME`` is set.
"""
from __future__ import annotations

import math
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

from .config import Settings
from .iris_client import SignSpeakError, SignSpeakIrisClient, redact_secrets
from .models import RealtimeSessionResponse, TelemetryEntry

# Models allowed in a real-time session (Sign-Speak "Choosing a recognition model").
REALTIME_MODELS: frozenset[str] = frozenset({"iris.5.glimpse", "iris.5.glance", "iris.5.view", "iris.5.gaze"})
REALTIME_FPS: frozenset[int] = frozenset({15, 30})
MAX_INTERIM_HZ = 30
# A client secret must be used within this many seconds (API range 10 to 600).
SECRET_TTL_SEC = 60
# The browser stops an utterance after this long, which bounds what one call can bill.
MAX_UTTERANCE_SEC = 20.0
MINT_TIMEOUT_SEC = 10.0
# Sent by the page's own JavaScript. A custom header cannot be added by a
# cross-site form post, so other websites cannot trigger minting.
REQUEST_HEADER = "x-signseek-request"

RATE_LIMIT_DETAIL = "Too many real-time sessions were started. Wait a moment, or record a clip instead."
# What the browser is told for each upstream error code. Upstream message text is never
# forwarded: it is outside this app's control and could echo a credential.
SAFE_UPSTREAM_DETAILS: dict[str, str] = {
    "insufficient_credits": "The Sign-Speak account is out of credit.",
    "account_suspended": "The Sign-Speak account is suspended.",
    "quota_exceeded": "The Sign-Speak usage limit was reached.",
    "rate_limited": "Sign-Speak is receiving too many requests. Wait a moment.",
    "too_many_waiting": "Too many real-time sessions are already waiting. Wait a moment.",
    "realtime_disabled": "Real-time sessions are turned off for this server's Sign-Speak key.",
    "invalid_api_key": "This server's Sign-Speak key was not accepted.",
    "wrong_key_type": "This server's Sign-Speak key is the wrong type of key.",
    "beta_required": "This server asked for a Sign-Speak preview feature it has no access to.",
}
_CODE_RE = re.compile(r"[a-z0-9_.\-]{1,64}")


def _safe_code(code: Any, status_code: int) -> str:
    """An upstream error code that is safe to show: a short identifier, or the HTTP status."""
    if isinstance(code, str) and _CODE_RE.fullmatch(code) and not code.startswith("s8k_"):
        return code
    return f"http_{status_code}"


class MintRateLimited(SignSpeakError):
    """This server's own limit on new real-time sessions was reached."""

    def __init__(self, retry_after: float) -> None:
        super().__init__("Too many real-time sessions were started. Wait a moment.", status_code=429,
                         code="signseek_rate_limited")
        self.retry_after = retry_after


class RealtimeConfigError(ValueError):
    """The real-time settings name something outside the allow-list."""


@dataclass(frozen=True)
class RealtimeConfig:
    model: str = "iris.5.glance"
    interim_model: str | None = "iris.5.glimpse"
    fps: int = 15  # stop-to-final was 1.1 to 2.1 s at 15 and 1.5 to 5.4 s at 30 in live tests (Dec 29)
    interim_hz: int = 3

    def session(self) -> dict[str, Any]:
        """The session object sent when minting. Recognition only; no preview features."""
        slr: dict[str, Any] = {"model": self.model, "fps": self.fps}
        interim: dict[str, Any] = {"rate_hz": self.interim_hz}
        if self.interim_model:
            interim["model"] = self.interim_model
        slr["interim"] = interim
        return {"modalities": ["slr"], "slr": slr}


def build_config(cfg: Settings) -> RealtimeConfig:
    """Validate the configured real-time settings against the allow-lists."""
    model = (cfg.realtime_model or "").strip()
    if model not in REALTIME_MODELS:
        raise RealtimeConfigError(f"SIGNSEEK_REALTIME_MODEL must be one of {sorted(REALTIME_MODELS)}.")
    interim = (cfg.realtime_interim_model or "").strip() or None
    if interim and interim.lower() == "none":
        interim = None
    if interim is not None and interim not in REALTIME_MODELS:
        raise RealtimeConfigError(f"SIGNSEEK_REALTIME_INTERIM_MODEL must be one of {sorted(REALTIME_MODELS)} or 'none'.")
    if cfg.realtime_fps not in REALTIME_FPS:
        raise RealtimeConfigError("SIGNSEEK_REALTIME_FPS must be 15 or 30.")
    if not 1 <= cfg.realtime_interim_hz <= MAX_INTERIM_HZ:
        raise RealtimeConfigError(f"SIGNSEEK_REALTIME_INTERIM_HZ must be between 1 and {MAX_INTERIM_HZ}.")
    return RealtimeConfig(model=model, interim_model=interim, fps=cfg.realtime_fps, interim_hz=cfg.realtime_interim_hz)


class SlidingWindowLimiter:
    """Allow at most ``limit`` events per ``window_sec``. Thread-safe, in-process."""

    def __init__(self, limit: int, window_sec: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = max(0, int(limit))
        self.window_sec = float(window_sec)
        self._clock = clock
        self._events: deque[float] = deque()
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        while self._events and now - self._events[0] >= self.window_sec:
            self._events.popleft()

    def retry_after(self) -> float:
        """Seconds until another event is allowed; 0 when one is allowed now."""
        with self._lock:
            now = self._clock()
            self._prune(now)
            if len(self._events) < self.limit:
                return 0.0
            if not self._events:
                return self.window_sec
            return max(0.0, self.window_sec - (now - self._events[0]))

    def record(self) -> None:
        with self._lock:
            now = self._clock()
            self._prune(now)
            self._events.append(now)


@dataclass(frozen=True)
class MintedSession:
    client_secret: str
    expires_at: int | None
    ice_servers: list[dict[str, Any]]

    def __repr__(self) -> str:  # Keep the secret out of tracebacks and debug output.
        return f"MintedSession(client_secret='***', expires_at={self.expires_at!r}, ice_servers={len(self.ice_servers)})"


class RealtimeMinter:
    """Mints one-session client secrets with a fixed config, under a rate limit."""

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str,
        config: RealtimeConfig,
        telemetry_path: Path | None = None,
        per_minute: int = 6,
        per_hour: int = 40,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._api_key = api_key.strip() if api_key else None
        self.base_url = base_url.rstrip("/")
        self.config = config
        self.telemetry_path = telemetry_path
        self.transport = transport
        self._limiters = [
            SlidingWindowLimiter(per_minute, 60.0, clock),
            SlidingWindowLimiter(per_hour, 3600.0, clock),
        ]
        # One lock over both windows, so "is there room?" and "take a slot" are a single step.
        self._reserve_lock = threading.Lock()

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    @property
    def calls_url(self) -> str:
        return f"{self.base_url}/realtime/calls"

    def retry_after(self) -> float:
        return max(limiter.retry_after() for limiter in self._limiters)

    def reserve(self) -> float:
        """Take one slot in every window, or none. Returns 0 on success, else seconds to wait.

        Checking and recording happen under one lock, so requests arriving together
        cannot all see a free slot. The lock is released before any network call.
        """
        with self._reserve_lock:
            wait = self.retry_after()
            if wait > 0:
                return wait
            for limiter in self._limiters:
                limiter.record()
            return 0.0

    def _record(self, *, status: str, status_code: int | None, error_code: str | None, latency_ms: float,
                error: str | None = None) -> None:
        """Telemetry for the mint request. It never includes the client secret or the key."""
        if not self.telemetry_path:
            return
        entry = TelemetryEntry(
            timestamp=datetime.now(timezone.utc).isoformat(),
            endpoint="/realtime/client_secrets",
            method="POST",
            model=self.config.model,
            status_code=status_code,
            error_code=error_code,
            status=status,
            latency_ms=latency_ms,
            error=error,
        )
        self.telemetry_path.parent.mkdir(parents=True, exist_ok=True)
        with self.telemetry_path.open("a", encoding="utf-8") as fh:
            fh.write(entry.model_dump_json() + "\n")

    def mint(self) -> MintedSession:
        """Mint a client secret. Raises SignSpeakError; counts every attempt against the limit."""
        if not self._api_key:
            raise SignSpeakError("SIGN_SPEAK_API_KEY is not configured.", status_code=503, code="missing_api_key")
        wait = self.reserve()
        if wait > 0:
            raise MintRateLimited(wait)

        started = time.monotonic()
        body = {"expires_after_seconds": SECRET_TTL_SEC, "session": self.config.session()}
        try:
            with httpx.Client(timeout=MINT_TIMEOUT_SEC, transport=self.transport) as client:
                resp = client.post(
                    f"{self.base_url}/realtime/client_secrets",
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Accept": "application/json",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
        except httpx.HTTPError as exc:
            elapsed = round((time.monotonic() - started) * 1000.0, 2)
            self._record(status="error", status_code=None, error_code="network_error", latency_ms=elapsed,
                         error=type(exc).__name__)
            raise SignSpeakError("Could not reach Sign-Speak to start a real-time session.", status_code=502,
                                 code="network_error") from exc

        elapsed = round((time.monotonic() - started) * 1000.0, 2)
        if resp.status_code >= 400:
            raw_code, message = SignSpeakIrisClient._parse_error(resp)
            code = _safe_code(raw_code, resp.status_code)
            # Telemetry keeps the upstream text for debugging, with credentials masked.
            self._record(status="error", status_code=resp.status_code, error_code=code, latency_ms=elapsed,
                         error=redact_secrets(message, self._api_key)[:400])
            # The message raised here is shown to the browser: fixed wording only.
            detail = SAFE_UPSTREAM_DETAILS.get(code, "Sign-Speak returned an error.")
            raise SignSpeakError(
                f"Sign-Speak could not start a real-time session ({code}). {detail}",
                status_code=resp.status_code,
                code=code,
            )

        try:
            data = resp.json()
            secret = data["client_secret"]["value"]
            expires_at = data["client_secret"].get("expires_at")
            ice_servers = data.get("ice_servers") or []
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            self._record(status="error", status_code=resp.status_code, error_code="bad_response", latency_ms=elapsed)
            raise SignSpeakError("Sign-Speak returned an unexpected real-time response.", status_code=502,
                                 code="bad_response") from exc
        if not isinstance(secret, str) or not secret:
            self._record(status="error", status_code=resp.status_code, error_code="bad_response", latency_ms=elapsed)
            raise SignSpeakError("Sign-Speak returned an unexpected real-time response.", status_code=502,
                                 code="bad_response")
        if not isinstance(ice_servers, list):
            ice_servers = []

        self._record(status="minted", status_code=resp.status_code, error_code=None, latency_ms=elapsed)
        return MintedSession(
            client_secret=secret,
            expires_at=expires_at if isinstance(expires_at, int) else None,
            ice_servers=[s for s in ice_servers if isinstance(s, dict)],
        )


def _same_origin(request: Request) -> bool:
    """True when the request has no Origin, or its Origin is this server (http or https)."""
    origin = request.headers.get("origin")
    if not origin:
        return True
    host = request.headers.get("host", "").strip().lower()
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    return bool(host) and parsed.scheme in {"http", "https"} and parsed.netloc.lower() == host


def build_minter(cfg: Settings) -> RealtimeMinter | None:
    """Create the minter when the feature flag is on; None when it is off."""
    if not cfg.realtime_enabled:
        return None
    return RealtimeMinter(
        api_key=cfg.sign_speak_api_key,
        base_url=cfg.sign_speak_base_url,
        config=build_config(cfg),
        telemetry_path=cfg.telemetry_path,
        per_minute=cfg.realtime_mints_per_minute,
        per_hour=cfg.realtime_mints_per_hour,
    )


def status_fields(cfg: Settings, minter: RealtimeMinter | None) -> dict[str, Any]:
    """Fields merged into /api/status."""
    return {
        "realtime_enabled": bool(cfg.realtime_enabled),
        "realtime_available": bool(minter is not None and minter.is_configured),
        "realtime_model": minter.config.model if minter else None,
    }


def build_router(get_minter: Callable[[], RealtimeMinter | None]) -> APIRouter:
    router = APIRouter()

    @router.post("/api/realtime/session", response_model=RealtimeSessionResponse)
    def create_realtime_session(request: Request, response: Response) -> RealtimeSessionResponse:
        """Mint a client secret for one real-time signed-search call."""
        minter = get_minter()
        if minter is None:
            raise HTTPException(status_code=404, detail="Real-time signed search is turned off on this server.")
        if request.headers.get(REQUEST_HEADER) != "1" or not _same_origin(request):
            raise HTTPException(status_code=403, detail="Real-time sessions can only be started from the SignSeek page.")
        if not minter.is_configured:
            raise HTTPException(status_code=503, detail="Real-time signed search needs a Sign-Speak API key on this server.")
        try:
            minted = minter.mint()  # checks and takes a rate-limit slot in one step
        except MintRateLimited as exc:
            raise HTTPException(
                status_code=429,
                detail=RATE_LIMIT_DETAIL,
                headers={"Retry-After": str(max(1, math.ceil(exc.retry_after)))},
            ) from exc
        except SignSpeakError as exc:
            status = exc.status_code if exc.status_code and 400 <= exc.status_code < 600 else 502
            # Upstream auth problems are this server's configuration, not the visitor's fault.
            if status in (401, 403):
                status = 502
            raise HTTPException(status_code=status, detail=str(exc)) from exc

        response.headers["Cache-Control"] = "no-store"
        return RealtimeSessionResponse(
            client_secret=minted.client_secret,
            expires_at=minted.expires_at,
            calls_url=minter.calls_url,
            ice_servers=minted.ice_servers,
            model=minter.config.model,
            interim_model=minter.config.interim_model,
            max_utterance_sec=MAX_UTTERANCE_SEC,
        )

    return router
