"""End-to-end FastAPI endpoint tests for SignSeek."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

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

    r_sign = client.post(
        "/api/search/sign",
        files={"file": ("query.mp4", (ROOT / "sample_media/deaf_culture_acquisition_query.mp4").read_bytes(), "video/mp4")},
        data={"fallback_query": "American Sign Language"},
    )
    assert r_sign.status_code == 200
    sign_data = r_sign.json()
    assert sign_data["recognized_text"] == "American Sign Language"
    assert sign_data["search"]["total_matches"] >= 1
