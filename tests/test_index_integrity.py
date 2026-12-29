"""Offline tests for indexing, concurrent edits and translation cache identity."""
import hashlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from scripts import index_live_iris5 as cli
from signseek.app import _index_video_live, create_app
from signseek.config import load_settings
from signseek.iris_client import IrisTranslationResult, SignSpeakError, SignSpeakIrisClient, _cache_key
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
def test_reindex_merges_concurrent_edits_across_changed_boundaries(library, monkeypatch, use_cli, capsys):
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
        assert "Omitted 3 machine captions" in capsys.readouterr().out
    else:
        r = client.post(f"/api/videos/{video.video_id}/index")
        assert r.status_code == 200, r.text
        assert r.headers["X-SignSeek-Omitted-Captions"] == "3"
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
    assert updated.segments[1].input_seconds_billed == 10


def test_long_video_auto_after_edit_reindex_and_revert(library, monkeypatch):
    store, client = library
    video = store.get("cdc-parents-supporting-children")
    original = video.segments[0]
    store.edit_transcript(video.video_id, original.segment_id, "reviewed")
    calls = []

    def fake(self, path, **kwargs):
        calls.append(kwargs["metadata"]["mode"])
        return result((0, 2), (10, 17))

    monkeypatch.setattr(SignSpeakIrisClient, "translate_video_file", fake)
    url = f"/api/videos/{video.video_id}/index"
    assert client.post(url, params={"hint": "new hint"}).status_code == 200
    current = store.get(video.video_id)
    assert current.segments[0].index_source == "human_corrected"
    current.segments[0] = original
    assert len({s.iris_job_id for s in current.segments}) == 2
    store.upsert(current)
    response = client.post(url)
    assert response.status_code == 200, response.text
    assert calls == ["whole", "whole"]


@pytest.mark.parametrize("same_ids", [True, False])
def test_concurrent_indexes_never_splice_jobs(library, monkeypatch, same_ids):
    store, client = library
    video = store.load_all()[0]
    url = f"/api/videos/{video.video_id}/index"

    def fake(self, path, **kwargs):
        if kwargs["hint"] == "started first":
            # Finish a second job while the first is still in recognition.
            assert client.post(url, params={"hint": "saved first"}).status_code == 200
            return replace(result((0, 1), (3, 4)), job_id="stale")
        first = result((0, 1))
        if same_ids:
            first.segments[0]["id"] = video.segments[0].segment_id
            first.segments[0]["start"] = video.segments[0].start_sec
            first.segments[0]["end"] = video.segments[0].end_sec
        return first

    if same_ids:
        video.segments = video.segments[:1]
        store.upsert(video)
    monkeypatch.setattr(SignSpeakIrisClient, "translate_video_file", fake)
    stale = client.post(url, params={"hint": "started first"})
    assert stale.status_code == 409, stale.text
    assert [s.iris_job_id for s in store.get(video.video_id).segments] == ["new"]


@pytest.mark.parametrize("mode", ["segments", "whole", "auto"])
def test_fully_corrected_video_skips_recognition_and_preserves_source(library, monkeypatch, mode):
    store, client = library
    video = store.load_all()[0]
    video.index_source = "unindexed"
    video.segments = [video.segments[0].model_copy(update={
        "start_sec": 0, "end_sec": video.duration_sec, "duration_sec": video.duration_sec,
        "split_reason": "video_end", "index_source": "human_corrected", "iris_job_id": None,
    })]
    if mode == "segments":
        video.segments[0].end_sec -= 1  # Reviewed clips can leave silent gaps.
    store.upsert(video)
    monkeypatch.setattr(SignSpeakIrisClient, "translate_video_file", lambda *a, **kw: pytest.fail("must not bill"))
    response = client.post(f"/api/videos/{video.video_id}/index", params={"mode": mode})
    assert response.status_code == 200
    assert response.headers["X-SignSeek-Index-Skipped"] == "true"
    assert response.json()["index_source"] == "unindexed"
    assert store.get(video.video_id) == video


def test_all_new_captions_conflict_keeps_other_passages(library, monkeypatch):
    store, client = library
    video = store.load_all()[0]
    reviewed = store.edit_transcript(video.video_id, video.segments[0].segment_id, "reviewed")
    monkeypatch.setattr(SignSpeakIrisClient, "translate_video_file", lambda *a, **kw: result((0, 0.5), (0.5, 1)))
    response = client.post(f"/api/videos/{video.video_id}/index")
    assert response.headers["X-SignSeek-Omitted-Captions"] == "2"
    assert store.get(video.video_id) == reviewed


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

    # For the eight clips no longer shipped, use their pre-migration
    # bytes+model digests. Two additional FCC jobs used the same trial hint.
    hints = {t["key"]: t["hint"] for t in evidence["trials"]}
    archived = [
        ("4102bdc22f88c280363e327f3c8596030d9f8b4eaf6b0e85ae8841dcb5d7fce5", hints["nws"], "c12d9c42"),
        ("e05913879b44f396e1ef58f39e9d3f7c80f6df3d21136b3516d1ebf99b8ddbb6", hints["fcc"], "8c4afa57"),
        ("d44238404fdf6a221cafa65c854a340a947035e3c20ef4ac15da4a21b5b40c50", hints["fcc"], "59c4baea"),
        ("e237728f85cd12f50c957846cf6862a4cd645def21baca0c8630a43e2aaafc9f", hints["fcc"], "a6fe0063"),
        ("e575490877096a61d42d369d6dfd5e9d804d21940f97c64e739f06aafd9f285a", QUERY_HINT, "a1ef782e"),
        ("b716d786ddfd73a1195d58e3ec3714932cb282e539377f30345a904ca02b3e8a", hints["nws_crop"], "77d11c23"),
        ("470527d093d9eea5ae9ecff03440387bd6b609b342f5b25f73a895741a53c02d", hints["tortoise"], "e7b66f4e"),
        ("4391c77402a891588cd87770346742a069db27324679deb07c28102851366087", QUERY_HINT, "14182b45"),
    ]
    jobs = json.loads(cache.read_bytes())
    for digest, hint, job_prefix in archived:
        assert jobs[_cache_key(digest, hint)]["id"].startswith("slrtx_" + job_prefix)
        assert _cache_key(digest, hint + "!") not in jobs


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
    assert client.lookup_cached(cache, model=MODEL) is None
    with pytest.raises(SignSpeakError, match="translation cache"):
        client.translate_video_file(cache)
    assert cache.read_bytes() == b"{"


def test_malformed_cached_job_unavailable_offline_and_blocks_paid_retry(tmp_path):
    clip = tmp_path / "clip.mp4"
    client = SignSpeakIrisClient(None, cache_path=tmp_path / "cache.json")
    assert client.lookup_cached(clip, model=MODEL) is None
    clip.write_bytes(b"clip")
    digest = hashlib.sha256(clip.read_bytes() + MODEL.encode()).hexdigest()
    client._save_cache_entry(_cache_key(digest, None), {"status": "completed"})
    assert client.lookup_cached(clip, model=MODEL) is None
    with pytest.raises(SignSpeakError, match="Invalid job"):
        client.translate_video_file(clip, model=MODEL)


def test_first_cache_read_waits_for_creator(tmp_path, monkeypatch):
    cache = tmp_path / "cache.json"

    @contextmanager
    def writer_finishes(path):
        assert path == cache
        cache.write_text('{"first": {}}')
        yield

    monkeypatch.setattr("signseek.iris_client.file_lock", writer_finishes)
    assert SignSpeakIrisClient(None, cache_path=cache)._load_cache() == {"first": {}}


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
