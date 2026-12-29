"""Tests for server-side saved moments persistence, atomic writes, search integration, and exports."""
from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from signseek import store as store_module
from signseek.app import create_app
from signseek.config import load_settings
from signseek.moments import MomentStore

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def client_and_cfg():
    cfg = load_settings(ROOT)
    app = create_app(cfg)
    return TestClient(app), cfg


def test_saved_moments_crud_and_search_for_ai_missed_passage(client_and_cfg) -> None:
    client, cfg = client_and_cfg

    # Before saving a moment, 'lowercase' is missing from the AI transcript of deaf-culture-intro.
    before = client.get("/api/search", params={"q": "lowercase"}).json()
    assert before["total_matches"] == 0

    # Save a moment at 14.5s (where the video explains capital-D Deaf vs lowercase d deaf).
    create_resp = client.post(
        "/api/moments",
        json={
            "video_id": "deaf-culture-intro",
            "start_sec": 14.5,
            "end_sec": 19.0,
            "note": "Capital-D Deaf versus lowercase d deaf explanation",
        },
    )
    assert create_resp.status_code == 200, create_resp.text
    created = create_resp.json()
    assert created["moment_id"].startswith("mom_")
    assert created["video_id"] == "deaf-culture-intro"
    assert created["start_sec"] == 14.5
    assert created["end_sec"] == 19.0

    # Persisted server-side in data/moments.json inside the active data_dir.
    moments_file = cfg.data_dir / "moments.json"
    assert moments_file.exists()
    persisted = json.loads(moments_file.read_text(encoding="utf-8"))
    assert len(persisted) == 1
    assert persisted[0]["moment_id"] == created["moment_id"]

    # Immediately searchable across library and when scoped to the video.
    after = client.get("/api/search", params={"q": "lowercase"}).json()
    assert after["total_matches"] == 1
    match = after["matches"][0]
    assert match["source_kind"] == "moment"
    assert match["index_source"] == "saved_moment"
    assert match["moment_id"] == created["moment_id"]
    assert match["start_sec"] == 14.5
    assert "<mark>lowercase</mark>" in match["snippet_html"]

    # Scoped to a different video returns 0 matches.
    other = client.get("/api/search", params={"q": "lowercase", "video_id": "travis-asl-alphabet"}).json()
    assert other["total_matches"] == 0

    # Exports (.vtt, .srt) stay pure transcripts and do not mix personal notes.
    for fmt in ("vtt", "srt"):
        exp = client.get(f"/api/videos/deaf-culture-intro/export/{fmt}")
        assert exp.status_code == 200
        assert "lowercase" not in exp.text.lower()

    # Update the moment note and verify search picks up the new note.
    upd = client.patch(
        f"/api/moments/{created['moment_id']}",
        json={"note": "Big-D Deaf identity vs medical audiological deaf"},
    )
    assert upd.status_code == 200
    assert client.get("/api/search", params={"q": "audiological"}).json()["total_matches"] == 1
    assert client.get("/api/search", params={"q": "lowercase"}).json()["total_matches"] == 0

    # Delete the moment and verify removal.
    del_resp = client.delete(f"/api/moments/{created['moment_id']}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True
    assert client.get("/api/moments").json() == []
    assert client.get("/api/search", params={"q": "audiological"}).json()["total_matches"] == 0


def test_saved_moments_validation_and_clamping(client_and_cfg) -> None:
    client, _ = client_and_cfg

    # Unknown video -> 404.
    r404 = client.post("/api/moments", json={"video_id": "does-not-exist", "start_sec": 5.0, "note": "Note"})
    assert r404.status_code == 404

    # Whitespace-only note -> 422.
    r422 = client.post("/api/moments", json={"video_id": "deaf-community", "start_sec": 5.0, "note": "   \t  "})
    assert r422.status_code == 422

    # Timestamp beyond video duration is clamped to duration_sec.
    vid = client.get("/api/videos/deaf-community").json()
    clamped = client.post(
        "/api/moments",
        json={"video_id": "deaf-community", "start_sec": 9999.0, "note": "End bookmark"},
    )
    assert clamped.status_code == 200
    assert clamped.json()["start_sec"] <= vid["duration_sec"]


def test_moment_store_atomic_writes_and_concurrency(tmp_path, monkeypatch) -> None:
    moments_path = tmp_path / "moments.json"
    mstore = MomentStore(moments_path)

    replaced_sources: list[str] = []
    guard = threading.Lock()
    real_replace = store_module.os.replace

    def track_replace(src, dst):
        with guard:
            replaced_sources.append(str(src))
        return real_replace(src, dst)

    monkeypatch.setattr(store_module.os, "replace", track_replace)

    def worker(i: int) -> None:
        other = MomentStore(moments_path)
        other.create(video_id="deaf-community", start_sec=float(i), note=f"Saved note {i}")

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(worker, range(12)))

    loaded = mstore.load_all()
    assert len(loaded) == 12
    assert len(replaced_sources) == 12
    assert len(set(replaced_sources)) == 12
    assert not list(tmp_path.glob(".*.tmp"))

    # Failed atomic replace preserves existing file and cleans up temporary file.
    before_bytes = moments_path.read_bytes()

    def fail_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(store_module.os, "replace", fail_replace)
    with pytest.raises(OSError):
        mstore.create(video_id="deaf-community", start_sec=1.0, note="Should fail")
    assert moments_path.read_bytes() == before_bytes
    assert not list(tmp_path.glob(".*.tmp"))


def test_moments_json_is_gitignored() -> None:
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "data/moments.json" in gitignore
