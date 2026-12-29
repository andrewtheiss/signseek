"""Real-time signed search, server side: minting a client secret safely (all mocked)."""
from __future__ import annotations

import json
import logging
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from signseek import realtime
from signseek.app import create_app
from signseek.config import load_settings

ROOT = Path(__file__).resolve().parent.parent
SECRET_KEY = "s8k_sk_test_secret_key_123"
CLIENT_SECRET = "s8k_cs_test_client_secret_456"
PAGE = {"X-SignSeek-Request": "1"}


def _mint_ok(seen: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        assert request.method == "POST"
        assert request.url.path == "/v1/realtime/client_secrets"
        return httpx.Response(200, json={
            "id": "cs_1",
            "object": "realtime.client_secret",
            "client_secret": {"value": CLIENT_SECRET, "expires_at": 1796161130},
            "session": json.loads(request.content)["session"],
            "ice_servers": [{"urls": ["stun:stun.example.org:3478"], "username": "u", "credential": "c"}],
        })
    return handler


def _make(monkeypatch, *, flag: str | None = "1", key: str | None = SECRET_KEY, handler=None, env: dict | None = None):
    if flag is not None:
        monkeypatch.setenv("SIGNSEEK_REALTIME", flag)
    else:
        monkeypatch.delenv("SIGNSEEK_REALTIME", raising=False)
    if key:
        monkeypatch.setenv("SIGN_SPEAK_API_KEY", key)
    for name, value in (env or {}).items():
        monkeypatch.setenv(name, value)
    cfg = load_settings(ROOT)
    app = create_app(cfg)
    if app.state.realtime_minter is not None:
        def forbid(request):
            raise AssertionError(f"Unexpected Sign-Speak request: {request.url}")
        app.state.realtime_minter.transport = httpx.MockTransport(handler or forbid)
    return cfg, app, TestClient(app)


# --- Feature flag and status -------------------------------------------------

def test_realtime_is_off_by_default(monkeypatch):
    _, app, client = _make(monkeypatch, flag=None)
    assert app.state.realtime_minter is None
    status = client.get("/api/status").json()
    assert status["realtime_enabled"] is False
    assert status["realtime_available"] is False
    r = client.post("/api/realtime/session", headers=PAGE)
    assert r.status_code == 404
    assert "turned off" in r.json()["detail"]


@pytest.mark.parametrize("flag,expected", [("1", True), ("true", True), ("on", True), ("0", False), ("", False), ("no", False)])
def test_flag_values(monkeypatch, flag, expected):
    _, _, client = _make(monkeypatch, flag=flag)
    assert client.get("/api/status").json()["realtime_enabled"] is expected


def test_status_reports_enabled_but_unavailable_without_a_key(monkeypatch):
    _, _, client = _make(monkeypatch, key=None)
    status = client.get("/api/status").json()
    assert status["realtime_enabled"] is True
    assert status["realtime_available"] is False
    r = client.post("/api/realtime/session", headers=PAGE)
    assert r.status_code == 503
    assert "API key" in r.json()["detail"]


def test_status_reports_available_with_flag_and_key(monkeypatch):
    _, _, client = _make(monkeypatch)
    status = client.get("/api/status").json()
    assert status["realtime_enabled"] is True and status["realtime_available"] is True
    assert status["realtime_model"] == "iris.5.glance"
    assert SECRET_KEY not in json.dumps(status)


# --- Minting ------------------------------------------------------------------

def test_mint_sends_fixed_config_and_returns_only_the_client_secret(monkeypatch, isolated_data, caplog):
    seen: list[httpx.Request] = []
    caplog.set_level(logging.DEBUG)
    _, _, client = _make(monkeypatch, handler=_mint_ok(seen))

    r = client.post("/api/realtime/session", headers=PAGE)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["client_secret"] == CLIENT_SECRET
    assert body["expires_at"] == 1796161130
    assert body["calls_url"] == "https://api.sign-speak.com/v1/realtime/calls"
    assert body["ice_servers"][0]["urls"] == ["stun:stun.example.org:3478"]
    assert body["model"] == "iris.5.glance" and body["interim_model"] == "iris.5.glimpse"
    assert body["max_utterance_sec"] == realtime.MAX_UTTERANCE_SEC
    assert SECRET_KEY not in r.text  # the secret key never reaches the browser

    [request] = seen
    assert request.headers["Authorization"] == f"Bearer {SECRET_KEY}"
    assert "sign-speak-beta" not in request.headers  # no preview features
    sent = json.loads(request.content)
    assert sent == {
        "expires_after_seconds": 60,
        "session": {
            "modalities": ["slr"],
            "slr": {"model": "iris.5.glance", "fps": 30, "interim": {"rate_hz": 3, "model": "iris.5.glimpse"}},
        },
    }

    # Neither secret is written to telemetry or logs.
    telemetry = (isolated_data / "api_telemetry.jsonl").read_text(encoding="utf-8")
    assert "/realtime/client_secrets" in telemetry and '"status":"minted"' in telemetry
    for secret in (CLIENT_SECRET, SECRET_KEY):
        assert secret not in telemetry
        assert secret not in caplog.text
    assert CLIENT_SECRET not in repr(realtime.MintedSession(CLIENT_SECRET, 1, []))


def test_browser_cannot_change_the_session_config(monkeypatch):
    seen: list[httpx.Request] = []
    _, _, client = _make(monkeypatch, handler=_mint_ok(seen))
    r = client.post(
        "/api/realtime/session?model=iris.5.gaze",
        headers=PAGE,
        json={"session": {"modalities": ["slr", "slg"], "slr": {"model": "iris.5.gaze", "continuous": True}},
              "model": "iris.5.gaze", "expires_after_seconds": 600},
    )
    assert r.status_code == 200
    sent = json.loads(seen[0].content)
    assert sent["session"]["modalities"] == ["slr"]
    assert sent["session"]["slr"]["model"] == "iris.5.glance"
    assert "continuous" not in sent["session"]["slr"]
    assert sent["expires_after_seconds"] == 60


@pytest.mark.parametrize("env", [
    {"SIGNSEEK_REALTIME_MODEL": "slr.4.md"},
    {"SIGNSEEK_REALTIME_MODEL": "iris.5.glance; drop"},
    {"SIGNSEEK_REALTIME_INTERIM_MODEL": "gpt"},
    {"SIGNSEEK_REALTIME_FPS": "60"},
    {"SIGNSEEK_REALTIME_INTERIM_HZ": "0"},
    {"SIGNSEEK_REALTIME_INTERIM_HZ": "31"},
])
def test_settings_outside_the_allow_list_are_rejected_at_startup(monkeypatch, env):
    with pytest.raises(realtime.RealtimeConfigError):
        _make(monkeypatch, env=env)


def test_allowed_settings_are_applied(monkeypatch):
    seen: list[httpx.Request] = []
    _, _, client = _make(monkeypatch, handler=_mint_ok(seen), env={
        "SIGNSEEK_REALTIME_MODEL": "iris.5.view", "SIGNSEEK_REALTIME_INTERIM_MODEL": "none",
        "SIGNSEEK_REALTIME_FPS": "15", "SIGNSEEK_REALTIME_INTERIM_HZ": "2",
    })
    assert client.post("/api/realtime/session", headers=PAGE).status_code == 200
    assert json.loads(seen[0].content)["session"]["slr"] == {"model": "iris.5.view", "fps": 15, "interim": {"rate_hz": 2}}


def test_bad_settings_are_ignored_while_the_flag_is_off(monkeypatch):
    _, _, client = _make(monkeypatch, flag="0", env={"SIGNSEEK_REALTIME_MODEL": "nope"})
    assert client.get("/api/status").json()["realtime_enabled"] is False


# --- Abuse limits ---------------------------------------------------------------

def test_requests_from_other_sites_are_refused_before_any_upstream_call(monkeypatch):
    seen: list = []
    _, _, client = _make(monkeypatch, handler=_mint_ok(seen))
    assert client.post("/api/realtime/session").status_code == 403  # no page header
    r = client.post("/api/realtime/session", headers={**PAGE, "Origin": "https://evil.example"})
    assert r.status_code == 403
    assert seen == []
    ok = client.post("/api/realtime/session", headers={**PAGE, "Origin": "http://testserver"})
    assert ok.status_code == 200


def test_minting_is_rate_limited(monkeypatch):
    seen: list = []
    _, _, client = _make(monkeypatch, handler=_mint_ok(seen), env={"SIGNSEEK_REALTIME_MINTS_PER_MINUTE": "2"})
    assert client.post("/api/realtime/session", headers=PAGE).status_code == 200
    assert client.post("/api/realtime/session", headers=PAGE).status_code == 200
    r = client.post("/api/realtime/session", headers=PAGE)
    assert r.status_code == 429
    assert 1 <= int(r.headers["retry-after"]) <= 60
    assert "client_secret" not in r.json()
    assert len(seen) == 2  # the third request never reached Sign-Speak


def test_failed_mints_also_count_against_the_limit(monkeypatch):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503, json={"error": {"code": "overloaded", "message": "busy"}})

    _, _, client = _make(monkeypatch, handler=handler, env={"SIGNSEEK_REALTIME_MINTS_PER_MINUTE": "1"})
    assert client.post("/api/realtime/session", headers=PAGE).status_code == 503
    assert client.post("/api/realtime/session", headers=PAGE).status_code == 429
    assert len(calls) == 1  # no retry storm


def test_sliding_window_limiter_with_a_fake_clock():
    now = [0.0]
    limiter = realtime.SlidingWindowLimiter(2, 60.0, clock=lambda: now[0])
    assert limiter.retry_after() == 0
    limiter.record()
    now[0] = 10.0
    limiter.record()
    assert limiter.retry_after() == pytest.approx(50.0)
    now[0] = 59.9
    assert limiter.retry_after() > 0
    now[0] = 60.0
    assert limiter.retry_after() == 0  # the first event left the window
    assert realtime.SlidingWindowLimiter(0, 60.0, clock=lambda: 0.0).retry_after() == 60.0


def test_hourly_limit_applies_across_minutes():
    now = [0.0]
    minter = realtime.RealtimeMinter(
        api_key=SECRET_KEY, base_url="https://api.sign-speak.com/v1", config=realtime.RealtimeConfig(),
        per_minute=10, per_hour=3, transport=httpx.MockTransport(_mint_ok()), clock=lambda: now[0],
    )
    for _ in range(3):
        minter.mint()
        now[0] += 120.0
    assert minter.retry_after() > 0
    with pytest.raises(realtime.SignSpeakError) as err:
        minter.mint()
    assert err.value.status_code == 429
    now[0] += 3600.0
    assert minter.retry_after() == 0


# --- Upstream errors --------------------------------------------------------------

@pytest.mark.parametrize("upstream,code,expected", [
    (402, "insufficient_credits", 402),
    (429, "quota_exceeded", 429),
    (403, "realtime_disabled", 502),
    (401, "invalid_api_key", 502),
    (500, "internal_error", 500),
])
def test_upstream_errors_are_reported_without_secrets(monkeypatch, isolated_data, upstream, code, expected):
    def handler(request):
        return httpx.Response(upstream, json={"error": {"code": code, "message": "nope"}})

    _, _, client = _make(monkeypatch, handler=handler)
    r = client.post("/api/realtime/session", headers=PAGE)
    assert r.status_code == expected
    assert code in r.json()["detail"]
    assert "client_secret" not in r.json()
    assert SECRET_KEY not in r.text
    telemetry = (isolated_data / "api_telemetry.jsonl").read_text(encoding="utf-8")
    assert code in telemetry and SECRET_KEY not in telemetry


def test_network_failure_and_malformed_response(monkeypatch):
    def down(request):
        raise httpx.ConnectError("no route", request=request)

    _, _, client = _make(monkeypatch, handler=down)
    r = client.post("/api/realtime/session", headers=PAGE)
    assert r.status_code == 502 and "client_secret" not in r.json()

    _, _, client2 = _make(monkeypatch, handler=lambda request: httpx.Response(200, json={"client_secret": {}}))
    r2 = client2.post("/api/realtime/session", headers=PAGE)
    assert r2.status_code == 502 and "unexpected" in r2.json()["detail"].lower()
