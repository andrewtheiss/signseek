"""Tests for server-side saved moments persistence, atomic writes, search integration, and exports."""
from __future__ import annotations

import json
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from signseek import store as store_module
from signseek import signed_search
from signseek.app import create_app
from signseek.config import load_settings
from signseek.moments import MomentStore, _moment_file_lock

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


def test_corrupt_moments_json_does_not_break_search(client_and_cfg) -> None:
    client, cfg = client_and_cfg
    (cfg.data_dir / "moments.json").write_text("{not valid json!!!", encoding="utf-8")

    r_search = client.get("/api/search", params={"q": "Deaf culture"})
    assert r_search.status_code == 200
    assert r_search.json()["total_matches"] >= 1

    r_sign = client.post(
        "/api/search/sign",
        files={"file": ("query.mp4", (ROOT / "sample_media/deaf_culture_acquisition_query.mp4").read_bytes(), "video/mp4")},
    )
    assert r_sign.status_code == 200
    assert r_sign.json()["search"]["total_matches"] >= 1


def test_signed_search_includes_saved_moments(client_and_cfg, monkeypatch) -> None:
    client, _ = client_and_cfg
    created = client.post(
        "/api/moments",
        json={
            "video_id": "deaf-culture-intro",
            "start_sec": 14.321,
            "note": "Unique bookmark phrase xylophone-sign-note",
        },
    ).json()

    saved = signed_search.SavedResult(
        text="xylophone-sign-note", confidence=None, model="iris.5.glance", job_id="job", recorded_at=None
    )
    monkeypatch.setattr(signed_search, "find_saved_result", lambda *a, **kw: saved)
    r_sign = client.post(
        "/api/search/sign",
        files={"file": ("query.webm", b"fake-webm-clip", "video/webm")},
    )
    assert r_sign.status_code == 200
    search = r_sign.json()["search"]
    assert search["total_matches"] == 1
    assert search["fallback"] is False
    assert search["matches"][0]["source_kind"] == "moment"
    assert search["matches"][0]["moment_id"] == created["moment_id"]
    assert search["matches"][0]["start_sec"] == 14.321


def test_moment_store_cross_process_concurrency(tmp_path) -> None:
    moments_path = tmp_path / "moments.json"
    worker_code = "\n".join([
        "import sys",
        "from pathlib import Path",
        "from signseek.moments import MomentStore",
        "store = MomentStore(Path(sys.argv[1]))",
        "wid = int(sys.argv[2])",
        "for j in range(5):",
        "    store.create(video_id='deaf-community', start_sec=float(wid * 10 + j), note=f'proc-{wid}-item-{j}')",
    ])
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", worker_code, str(moments_path), str(wid)],
            cwd=str(ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for wid in range(4)
    ]
    for p in procs:
        out, err = p.communicate(timeout=30)
        assert p.returncode == 0, out + err

    loaded = MomentStore(moments_path).load_all()
    notes = {m.note for m in loaded}
    expected = {f"proc-{wid}-item-{j}" for wid in range(4) for j in range(5)}
    assert notes == expected
    assert not list(tmp_path.glob(".*.tmp"))


def test_moment_file_lock_windows_msvcrt_branch(tmp_path, monkeypatch) -> None:
    import sys
    from types import SimpleNamespace

    calls: list[tuple[int, int]] = []
    fake = SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=lambda fd, mode, n: calls.append((mode, n)))
    monkeypatch.setitem(sys.modules, "msvcrt", fake)
    monkeypatch.setattr(store_module, "os", SimpleNamespace(name="nt", getpid=store_module.os.getpid))

    target = tmp_path / "win_moments.json"
    with _moment_file_lock(target):
        # Reentrant acquisition in same thread must not re-lock the OS file descriptor.
        with _moment_file_lock(target):
            pass

    assert calls == [(fake.LK_NBLCK, 1), (fake.LK_UNLCK, 1)]
    assert (tmp_path / "win_moments.json.lock").exists()
