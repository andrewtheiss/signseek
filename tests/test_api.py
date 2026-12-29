"""End-to-end FastAPI endpoint tests for SignSeek."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from query_clips import tiny_clip
from signseek.app import create_app
from signseek.config import load_settings

ROOT = Path(__file__).resolve().parent.parent


def test_ui_status_search_edit_and_exports(monkeypatch) -> None:
    monkeypatch.delenv("SIGN_SPEAK_API_KEY", raising=False)
    cfg = load_settings(ROOT)
    app = create_app(cfg)
    client = TestClient(app)

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "SignSeek" in r_home.text

    r_status = client.get("/api/status")
    assert r_status.status_code == 200
    status = r_status.json()
    assert status["video_count"] >= 3
    assert status["api_state"] == "unconfigured"

    r_search = client.get("/api/search", params={"q": "Deaf culture"})
    assert r_search.status_code == 200
    sdata = r_search.json()
    assert sdata["total_matches"] >= 1
    vid_id = sdata["matches"][0]["video_id"]

    for fmt in ("md", "json", "vtt", "srt"):
        r_exp = client.get(f"/api/videos/{vid_id}/export/{fmt}")
        assert r_exp.status_code == 200
        assert len(r_exp.text) > 20

    # Without an API key, an unknown clip is refused. No query is ever made up.
    r_sign = client.post(
        "/api/search/sign",
        files={"file": ("query.mp4", tiny_clip(), "video/mp4")},
        data={"fallback_query": "American Sign Language"},
    )
    assert r_sign.status_code == 503
    assert "recognized_text" not in r_sign.json()
    assert "API key" in r_sign.json()["detail"]

    # The bundled signed example replays its saved IRIS 5 result, labeled as saved.
    r_example = client.post("/api/search/sign/examples/deaf-culture-acquisition")
    assert r_example.status_code == 200
    example = r_example.json()
    assert example["mode"] == "iris5_saved"
    assert example["recognized_text"].startswith("Deaf culture, in the past")
    assert example["search"]["total_matches"] >= 1
