"""End-to-end FastAPI endpoint tests for SignSeek."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from signseek.app import create_app
from signseek.config import load_settings

ROOT = Path(__file__).resolve().parent.parent


def test_ui_status_search_and_exports() -> None:
    cfg = load_settings(ROOT)
    app = create_app(cfg)
    client = TestClient(app)

    # Serves Deaf-first SPA cleanly
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "SignSeek" in r_home.text

    r_status = client.get("/api/status")
    assert r_status.status_code == 200
    status = r_status.json()
    assert status["video_count"] >= 3

    # Search works across seeded open-licensed videos
    r_search = client.get("/api/search", params={"q": "lightning"})
    assert r_search.status_code == 200
    sdata = r_search.json()
    assert sdata["total_matches"] >= 1
    vid_id = sdata["matches"][0]["video_id"]

    # Export endpoints return valid notes/captions
    for fmt in ("md", "json", "vtt", "srt"):
        r_exp = client.get(f"/api/videos/{vid_id}/export/{fmt}")
        assert r_exp.status_code == 200
        assert len(r_exp.text) > 20

    # Sign-to-search endpoint works cleanly in demo fallback when no key is set
    r_sign = client.post(
        "/api/search/sign",
        files={"file": ("query.webm", b"fake-webm-clip", "video/webm")},
        data={"fallback_query": "converter box"},
    )
    assert r_sign.status_code == 200
    sign_data = r_sign.json()
    assert sign_data["recognized_text"] == "converter box"
    assert sign_data["search"]["total_matches"] >= 1
