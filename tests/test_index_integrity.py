"""Offline tests for indexing, concurrent edits and translation cache identity."""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from scripts import index_live_iris5 as cli
from signseek.app import _index_video_live, create_app
from signseek.config import load_settings
from signseek.iris_client import IrisTranslationResult, SignSpeakError, SignSpeakIrisClient
from signseek.store import LibraryStore, file_lock

ROOT = Path(__file__).resolve().parents[1]
MODEL = "iris.5.gaze"
QUERY_HINT = "Short ASL search query for video retrieval"


@pytest.fixture
def library(monkeypatch):
    monkeypatch.setenv("SIGN_SPEAK_API_KEY", "mock")
    cfg = load_settings(ROOT)
    return LibraryStore(cfg.library_path, ROOT), TestClient(create_app(cfg))


def result(*spans):
    return IrisTranslationResult(
        "new", MODEL, "machine", None,
        [{"id": f"new-{i}", "start": a, "end": b, "text": "machine"} for i, (a, b) in enumerate(spans)],
        10, 0, {},
    )


def test_blank_edits_and_first_original(library):
    store, client = library
    video = store.load_all()[0]
    seg = video.segments[0]
    url = f"/api/videos/{video.video_id}/segments/{seg.segment_id}"
    before = store.library_path.read_bytes()
    assert client.patch(url, json={"transcript": " \t\n "}).status_code == 422
    assert store.library_path.read_bytes() == before
    for text in ("first", "  second  "):
        assert client.patch(url, json={"transcript": text}).status_code == 200
    edited = store.get(video.video_id).segments[0]
    assert edited.transcript == "second"
    assert edited.original_transcript == seg.transcript
    assert edited.original_index_source == seg.index_source


@pytest.mark.parametrize("use_cli", [False, True])
def test_reindex_merges_concurrent_edits_across_changed_boundaries(library, monkeypatch, use_cli):
    store, client = library
    video, other = store.load_all()[:2]
    first, second = video.segments[1:3]
    store.edit_transcript(video.video_id, first.segment_id, "teacher")

    def fake(self, path, **kwargs):
        # Another thread must be able to edit while the paid call runs.
        with ThreadPoolExecutor(1) as pool:
            pool.submit(store.edit_transcript, video.video_id, second.segment_id, "student").result(timeout=5)
        store.update(video.video_id, lambda v: v.model_copy(update={"description": "new description"}))
        store.edit_transcript(other.video_id, other.segments[0].segment_id, "other edit")
        store.upsert(other.model_copy(update={"video_id": "new-upload"}))
        return result((0, first.start_sec), (first.start_sec, 3), (3, 8), (8, second.end_sec), (10, 15))

    monkeypatch.setattr(SignSpeakIrisClient, "translate_video_file", fake)
    if use_cli:
        monkeypatch.setattr(SignSpeakIrisClient, "get_usage", lambda *a, **kw: {})
        monkeypatch.setattr(sys, "argv", ["index", "--video", video.video_id])
        cli.main()
    else:
        r = client.post(f"/api/videos/{video.video_id}/index")
        assert r.status_code == 200, r.text
    updated = store.get(video.video_id)
    assert updated.description == "new description"
    assert [s.transcript for s in updated.segments] == ["machine", "teacher", "student", "machine"]
    assert [s.segment_index for s in updated.segments] == list(range(4))
    for s, old in zip(updated.segments[1:3], [first, second]):
        assert (s.segment_id, s.start_sec, s.end_sec) == (old.segment_id, old.start_sec, old.end_sec)
        assert s.index_source == "human_corrected"
        assert s.original_transcript == old.transcript
    assert store.get(other.video_id).segments[0].transcript == "other edit"
    assert store.get("new-upload")


def test_whole_untimed_fallback_keeps_correction(library, monkeypatch):
    store, _ = library
    video = store.load_all()[0]
    reviewed = store.edit_transcript(video.video_id, video.segments[0].segment_id, "reviewed")
    monkeypatch.setattr(SignSpeakIrisClient, "translate_video_file", lambda *a, **kw: result())
    updated = _index_video_live(reviewed, SignSpeakIrisClient(None), model=MODEL)
    assert reviewed.segments == updated.segments


def test_revert_during_whole_video_reindex_wins(library, monkeypatch):
    store, client = library
    video = store.load_all()[0]
    store.edit_transcript(video.video_id, video.segments[0].segment_id, "reviewed")

    def fake(*args, **kwargs):
        store.update(video.video_id, lambda _: video)
        return result((0, 1.4), (1.4, 5))

    monkeypatch.setattr(SignSpeakIrisClient, "translate_video_file", fake)
    assert client.post(f"/api/videos/{video.video_id}/index").status_code == 200
    updated = store.get(video.video_id)
    assert updated.segments[0] == video.segments[0]
    assert updated.segments[1].transcript == "machine"


def test_segment_mode_skips_reviewed_even_without_clip_and_rechecks_before_billing(library, monkeypatch):
    store, client = library
    video = store.load_all()[0]
    video.segments = video.segments[:3]
    for seg in video.segments[1:]:
        seg.clip_path = video.video_path
    store.upsert(video)
    store.edit_transcript(video.video_id, video.segments[0].segment_id, "reviewed")
    calls = []

    def fake(self, path, **kwargs):
        calls.append(kwargs["metadata"]["segment_id"])
        store.edit_transcript(video.video_id, video.segments[2].segment_id, "just reviewed")
        return result()

    monkeypatch.setattr(SignSpeakIrisClient, "translate_video_file", fake)
    r = client.post(f"/api/videos/{video.video_id}/index?mode=segments")
    assert r.status_code == 200, r.text
    assert calls == [video.segments[1].segment_id]
    assert [s["transcript"] for s in r.json()["segments"]] == ["reviewed", "machine", "just reviewed"]


def test_concurrent_patch_requests(library):
    store, client = library
    video = store.load_all()[0]

    def edit(seg):
        r = client.patch(f"/api/videos/{video.video_id}/segments/{seg.segment_id}",
                         json={"transcript": str(seg.segment_index)})
        assert r.status_code == 200

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(edit, video.segments))
    assert all(s.transcript == str(s.segment_index) for s in store.get(video.video_id).segments)


def test_bundled_hint_migration(isolated_data):
    cache = isolated_data / "iris_cache.json"
    cache.write_bytes((ROOT / "data/iris_cache.json").read_bytes())
    client = SignSpeakIrisClient(None, cache_path=cache)
    examples = [
        (Path(v.video_path), MODEL, v.title, v.segments[0].iris_job_id)
        for v in LibraryStore(isolated_data / "library.json", ROOT).load_all()
    ]
    evidence = json.loads((ROOT / "data/live_iris5_evidence.json").read_bytes())
    query = next(q for q in evidence["rebuild_signed_search_attempts"] if q["key"] == "query_acquisition")
    examples.append((ROOT / "sample_media/deaf_culture_acquisition_query.mp4",
                     "iris.5.glance", QUERY_HINT, query["job_id"]))
    for path, model, hint, job in examples:
        assert client.lookup_cached(path, model=model, hint=hint).job_id == job
        assert client.lookup_cached(path, model=model, hint=hint + "!") is None
        assert client.lookup_cached(path, model=model) is None
        assert client.translate_video_file(path, model=model, hint=hint).cached


def test_hint_cache_round_trip(tmp_path):
    clip = tmp_path / "query.mp4"
    clip.write_bytes(b"mock")
    calls = []

    def respond(request):
        calls.append(json.loads(request.content).get("hint"))
        return httpx.Response(200, json={"status": "completed", "id": str(len(calls))})

    client = SignSpeakIrisClient("mock", cache_path=tmp_path / "cache.json", transport=httpx.MockTransport(respond))
    for hint, job in [(None, "1"), ("", "1"), ("one", "2"), ("two", "3"), ("one", "2")]:
        assert client.translate_video_file(clip, hint=hint).job_id == job
    assert calls == [None, "one", "two"]


def test_unreadable_cache_does_not_trigger_billing(tmp_path):
    cache = tmp_path / "cache.json"
    cache.write_bytes(b"{")
    client = SignSpeakIrisClient(None, cache_path=cache)
    with pytest.raises(SignSpeakError, match="translation cache"):
        client.translate_video_file(cache)
    assert cache.read_bytes() == b"{"


def test_process_writers_and_nested_locks(isolated_data):
    library = isolated_data / "library.json"
    cache = isolated_data / "cache.json"
    with file_lock(library), file_lock(library.resolve()):
        count = len(LibraryStore(library, ROOT).load_all())
    worker = """
import sys
from pathlib import Path
from signseek.store import LibraryStore
from signseek.iris_client import SignSpeakIrisClient
store = LibraryStore(Path(sys.argv[1]), Path.cwd())
client = SignSpeakIrisClient(None, cache_path=Path(sys.argv[2]))
base = store.load_all()[0]
for i in range(5):
    key = sys.argv[3] + str(i)
    store.upsert(base.model_copy(update={'video_id': key}))
    client._save_cache_entry(key, {'id': key})
"""
    def run(i):
        subprocess.run([sys.executable, "-c", worker, str(library), str(cache), str(i)],
                       cwd=ROOT, timeout=45, check=True)

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(run, range(3)))
    assert len(json.loads(library.read_bytes())) == count + 15
    assert len(json.loads(cache.read_bytes())) == 15
