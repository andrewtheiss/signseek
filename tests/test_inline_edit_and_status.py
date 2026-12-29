"""Tests for inline transcript editing/revert, concurrency, truthful API status states, and frontend keyboard/a11y/UI behavior."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from signseek.app import _compute_api_state, create_app
from signseek.config import load_settings
from signseek.iris_client import SignSpeakIrisClient
from signseek.store import LibraryStore

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def client_and_cfg():
    cfg = load_settings(ROOT)
    app = create_app(cfg)
    return TestClient(app), cfg


def test_transcript_edit_searchable_and_revert_to_original_ai(client_and_cfg) -> None:
    client, _ = client_and_cfg
    vid = client.get("/api/videos/deaf-community").json()
    seg = vid["segments"][2]
    original_text = seg["transcript"]
    assert seg["index_source"] == "iris5_live"

    # 'membership' is initially absent from the library.
    assert client.get("/api/search", params={"q": "membership"}).json()["total_matches"] == 0

    # Whitespace-only edits are rejected.
    bad = client.patch(
        f"/api/videos/deaf-community/segments/{seg['segment_id']}",
        json={"transcript": "   \n\t  "},
    )
    assert bad.status_code == 422

    # First edit captures original AI text and source, and makes the corrected passage immediately searchable.
    edit1 = client.patch(
        f"/api/videos/deaf-community/segments/{seg['segment_id']}",
        json={"transcript": "Membership in the Deaf community is not based on hearing loss."},
    )
    assert edit1.status_code == 200
    edited_seg = edit1.json()["segments"][2]
    assert edited_seg["index_source"] == "human_corrected"
    assert edited_seg["original_transcript"] == original_text
    assert edited_seg["original_index_source"] == "iris5_live"

    found = client.get("/api/search", params={"q": "membership"}).json()
    assert found["total_matches"] == 1
    assert found["matches"][0]["segment_id"] == seg["segment_id"]

    # Second edit keeps the FIRST original AI transcript intact.
    edit2 = client.patch(
        f"/api/videos/deaf-community/segments/{seg['segment_id']}",
        json={"transcript": "Membership in the Deaf community is about identity and belonging."},
    )
    assert edit2.status_code == 200
    assert edit2.json()["segments"][2]["original_transcript"] == original_text

    # Revert restores the original AI transcript and clears original_* metadata.
    rev = client.post(f"/api/videos/deaf-community/segments/{seg['segment_id']}/revert")
    assert rev.status_code == 200
    reverted_seg = rev.json()["segments"][2]
    assert reverted_seg["transcript"] == original_text
    assert reverted_seg["index_source"] == "iris5_live"
    assert reverted_seg["original_transcript"] is None
    assert reverted_seg["original_index_source"] is None

    # After revert, 'membership' is no longer matched, and reverting again fails with 400.
    assert client.get("/api/search", params={"q": "membership"}).json()["total_matches"] == 0
    rev_again = client.post(f"/api/videos/deaf-community/segments/{seg['segment_id']}/revert")
    assert rev_again.status_code == 400


def test_legacy_human_corrected_segment_without_original_metadata_refuses_revert(client_and_cfg) -> None:
    client, cfg = client_and_cfg
    store = LibraryStore(cfg.library_path, base_dir=cfg.base_dir)
    video = store.get("deaf-community")
    assert video is not None

    legacy_seg = video.segments[2].model_copy(
        update={
            "transcript": "Legacy human edit",
            "reference_text": "Pre-index reference text that is not verified IRIS 5 output",
            "index_source": "human_corrected",
            "iris_job_id": "slrtx_legacy",
            "original_transcript": None,
            "original_index_source": None,
        }
    )
    segs = list(video.segments)
    segs[2] = legacy_seg
    store.upsert(video.model_copy(update={"segments": segs}))

    # Revert MUST be refused instead of stamping reference_text as iris5_live.
    rev = client.post(f"/api/videos/deaf-community/segments/{legacy_seg.segment_id}/revert")
    assert rev.status_code == 400

    # Further edits must NOT synthesize original_transcript from reference_text either.
    patched = client.patch(
        f"/api/videos/deaf-community/segments/{legacy_seg.segment_id}",
        json={"transcript": "Updated legacy edit"},
    )
    assert patched.status_code == 200
    after = patched.json()["segments"][2]
    assert after["original_transcript"] is None
    assert after["original_index_source"] is None


def test_concurrent_transcript_edits_and_reverts_preserve_all_changes(client_and_cfg) -> None:
    client, cfg = client_and_cfg
    vid = client.get("/api/videos/cdc-parents-supporting-children").json()
    target_segs = vid["segments"][:6]
    orig_by_id = {s["segment_id"]: s["transcript"] for s in target_segs}

    # 1. Multi-threaded concurrent PATCH edits to 6 distinct segments of the same video.
    def do_edit(idx: int) -> None:
        seg_id = target_segs[idx]["segment_id"]
        resp = client.patch(
            f"/api/videos/cdc-parents-supporting-children/segments/{seg_id}",
            json={"transcript": f"Thread edit {idx} for segment {seg_id}"},
        )
        assert resp.status_code == 200, resp.text

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(do_edit, range(6)))

    after_edits = client.get("/api/videos/cdc-parents-supporting-children").json()
    by_id = {s["segment_id"]: s for s in after_edits["segments"]}
    for idx in range(6):
        seg_id = target_segs[idx]["segment_id"]
        assert by_id[seg_id]["transcript"] == f"Thread edit {idx} for segment {seg_id}"
        assert by_id[seg_id]["original_transcript"] == orig_by_id[seg_id]

    # 2. Concurrent mix of reverts (0..2) and second edits (3..5).
    def edit_or_revert(idx: int) -> None:
        seg_id = target_segs[idx]["segment_id"]
        if idx < 3:
            resp = client.post(f"/api/videos/cdc-parents-supporting-children/segments/{seg_id}/revert")
        else:
            resp = client.patch(
                f"/api/videos/cdc-parents-supporting-children/segments/{seg_id}",
                json={"transcript": f"Second edit {idx}"},
            )
        assert resp.status_code == 200, resp.text

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(edit_or_revert, range(6)))

    after_mix = client.get("/api/videos/cdc-parents-supporting-children").json()
    by_id2 = {s["segment_id"]: s for s in after_mix["segments"]}
    for idx in range(3):
        seg_id = target_segs[idx]["segment_id"]
        assert by_id2[seg_id]["transcript"] == orig_by_id[seg_id]
        assert by_id2[seg_id]["index_source"] == "iris5_live"
    for idx in range(3, 6):
        seg_id = target_segs[idx]["segment_id"]
        assert by_id2[seg_id]["transcript"] == f"Second edit {idx}"
        assert by_id2[seg_id]["index_source"] == "human_corrected"

    # 3. Separate OS processes editing different segments concurrently via the FastAPI app.
    proc_segs = vid["segments"][6:10]
    worker_code = (
        "import sys; from pathlib import Path; "
        "from fastapi.testclient import TestClient; "
        "from signseek.app import create_app; "
        "from signseek.config import load_settings; "
        "cfg = load_settings(Path(sys.argv[1])); "
        "client = TestClient(create_app(cfg)); "
        "seg_id, text = sys.argv[2], sys.argv[3]; "
        "r = client.patch(f'/api/videos/cdc-parents-supporting-children/segments/{seg_id}', json={'transcript': text}); "
        "assert r.status_code == 200, r.text"
    )
    env = dict(os.environ, SIGNSEEK_DATA_DIR=str(cfg.data_dir))
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", worker_code, str(ROOT), seg["segment_id"], f"Process edit {i}"],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for i, seg in enumerate(proc_segs)
    ]
    for p in procs:
        out, err = p.communicate(timeout=30)
        assert p.returncode == 0, out + err

    after_procs = client.get("/api/videos/cdc-parents-supporting-children").json()
    by_id3 = {s["segment_id"]: s for s in after_procs["segments"]}
    for i, seg in enumerate(proc_segs):
        assert by_id3[seg["segment_id"]]["transcript"] == f"Process edit {i}"


def test_compute_api_state_reports_allowlisted_status_and_redacts_raw_errors(tmp_path) -> None:
    telemetry = tmp_path / "api_telemetry.jsonl"
    unconfigured = SignSpeakIrisClient(api_key=None)
    assert _compute_api_state(unconfigured, telemetry)[0] == "unconfigured"

    configured = SignSpeakIrisClient(api_key="test_key_placeholder")
    assert _compute_api_state(configured, telemetry)[0] == "unverified"

    def write_entries(rows: list[dict]) -> None:
        telemetry.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    # Completed -> ready
    write_entries([{"status": "completed", "status_code": 200}])
    assert _compute_api_state(configured, telemetry)[0] == "ready"

    # Latest request failed after an earlier completed request -> error with HTTP 503, never raw upstream text or secrets.
    write_entries([
        {"status": "completed", "status_code": 200},
        {
            "status": "error",
            "status_code": 503,
            "error": "Upstream error with Authorization: Bearer s8k_sk_secret_token_999",
        },
    ])
    state, detail = _compute_api_state(configured, telemetry)
    assert state == "error"
    assert "HTTP 503" in detail
    assert "s8k_sk_secret_token_999" not in detail
    assert "Bearer" not in detail
    assert "Upstream error" not in detail

    # Failed job recorded with create HTTP 200 -> MUST NOT print 'HTTP 200' or leak raw error string.
    write_entries([
        {"status": "completed", "status_code": 200},
        {"status": "failed", "status_code": 200, "error": "Raw provider failure detail"},
    ])
    state, detail = _compute_api_state(configured, telemetry)
    assert state == "error"
    assert detail == "Last IRIS 5 request failed."
    assert "200" not in detail
    assert "Raw provider" not in detail

    # Canceled job -> allow-listed canceled message without HTTP 200.
    write_entries([{"status": "canceled", "status_code": 200}])
    state, detail = _compute_api_state(configured, telemetry)
    assert state == "error"
    assert detail == "Last IRIS 5 request was canceled."

    # Auth failure -> allow-listed auth message, no token leak.
    write_entries([
        {"status": "error", "status_code": 401, "error_code": "invalid_api_key", "error": "Bearer s8k_sk_leak"}
    ])
    state, detail = _compute_api_state(configured, telemetry)
    assert state == "error"
    assert "authentication" in detail.lower()
    assert "s8k_sk_leak" not in detail

    # Quota exceeded -> quota_exhausted
    write_entries([
        {"status": "completed", "status_code": 200},
        {"status": "error", "status_code": 429, "error_code": "quota_exceeded", "error": "Quota exceeded"},
    ])
    assert _compute_api_state(configured, telemetry)[0] == "quota_exhausted"

    # Credits exhausted -> credits_exhausted
    write_entries([
        {"status": "completed", "status_code": 200},
        {"status": "error", "status_code": 402, "error_code": "insufficient_credits"},
    ])
    assert _compute_api_state(configured, telemetry)[0] == "credits_exhausted"


def test_static_frontend_contracts_and_timeline_aria_structure() -> None:
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    index_html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")

    assert "window.prompt" not in app_js
    assert "Math.max(0, m.start_sec - 1.5)" in app_js
    assert 'id="advancedTools"' in index_html
    assert 'aria-valuenow="0"' in index_html
    assert 'id="tabMoments"' in index_html
    assert 'id="saveMomentBtn"' in index_html
    assert 'id="shareLinkBtn"' in index_html
    # Raw per-card confidence, raw match score strings, and invented clarity labels removed from app.js
    assert " · conf " not in app_js
    assert "m.score.toFixed" not in app_js
    assert "recognition clarity" not in app_js

    # Interactive match/moment pins must live OUTSIDE the role="slider" element (#timelineTrack).
    stage_match = re.search(
        r'<div class="timeline-stage">(.*?)</div>\s*</div>\s*<div id="licenseBar"',
        index_html,
        re.DOTALL,
    )
    assert stage_match is not None, "Expected .timeline-stage wrapper around timelineTrack and pin overlays"
    stage_html = stage_match.group(1)
    track_match = re.search(r'<div\s+id="timelineTrack".*?>(.*?)</div>\s*<div id="matchPins"', stage_html, re.DOTALL)
    assert track_match is not None, "Expected #matchPins to follow closing #timelineTrack"
    assert 'id="matchPins"' not in track_match.group(1)
    assert 'id="momentPins"' not in track_match.group(1)


@pytest.mark.skipif(not shutil.which("node"), reason="Requires Node.js")
def test_frontend_js_modules_and_a11y_behaviors_in_node() -> None:
    script = r"""
const fs = require("fs");
const vm = require("vm");
const path = require("path");
const assert = require("assert");

const staticDir = process.argv[1];
const libraryPath = process.argv[2];
const bundledLibrary = JSON.parse(fs.readFileSync(libraryPath, "utf8"));

// 1. Unit tests for moments.js precision & editor.js revert rules.
{
  const sandbox = { window: {}, document: {}, navigator: {}, fetch: async () => ({ ok: true, json: async () => [] }), URLSearchParams };
  vm.runInNewContext(fs.readFileSync(path.join(staticDir, "moments.js"), "utf8"), sandbox);
  vm.runInNewContext(fs.readFileSync(path.join(staticDir, "editor.js"), "utf8"), sandbox);

  const M = sandbox.window.SignSeekMoments;
  const E = sandbox.window.SignSeekEditor;

  assert.strictEqual(M.parseTimestampInput("14.5"), 14.5);
  assert.strictEqual(M.parseTimestampInput("01:23"), 83);
  assert.strictEqual(M.parseTimestampInput("02:23.41"), 143.41);
  assert.strictEqual(M.parseTimestampInput("1m23s"), 83);
  assert.strictEqual(M.parseTimestampInput("bad"), null);

  assert.strictEqual(M.formatTimestampPrecise(143.41), "02:23.41");
  assert.strictEqual(M.formatTimestampPrecise(0.701), "00:00.701");
  assert.strictEqual(M.formatTimestampPrecise(14.0), "00:14");

  assert.deepStrictEqual(
    { ...M.parseDeepLink({ search: "?v=deaf-community&t=16.543", hash: "" }) },
    { videoId: "deaf-community", startSec: 16.543 }
  );
  assert.deepStrictEqual(
    { ...M.parseDeepLink({ search: "", hash: "#v=deaf-culture-intro&t=00:14.25" }) },
    { videoId: "deaf-culture-intro", startSec: 14.25 }
  );
  assert.strictEqual(
    M.buildDeepLink("deaf-community", 16.5436, { origin: "http://127.0.0.1:8000", pathname: "/" }),
    "http://127.0.0.1:8000/?v=deaf-community&t=16.544"
  );
  assert.strictEqual(
    M.buildDeepLink("cdc-parents-supporting-children", 143.41, { origin: "http://127.0.0.1:8000", pathname: "/" }),
    "http://127.0.0.1:8000/?v=cdc-parents-supporting-children&t=143.41"
  );

  // canRevert requires explicit original_transcript metadata (never legacy reference_text alone).
  assert.strictEqual(E.canRevert({ index_source: "iris5_live", original_transcript: null }), false);
  assert.strictEqual(E.canRevert({ index_source: "human_corrected", original_transcript: "AI text" }), true);
  assert.strictEqual(
    E.canRevert({ index_source: "human_corrected", original_transcript: null, reference_text: "old", iris_job_id: "j1" }),
    false
  );
}

// 2. Interactive DOM harness mirroring real index.html hierarchy.
class ClassList {
  constructor(el, initial = "") {
    this.el = el;
    this.set = new Set(initial.split(/\s+/).filter(Boolean));
  }
  _notify() {
    if (this.el._observers) {
      for (const fn of this.el._observers) fn();
    }
  }
  add(...names) { names.forEach((n) => this.set.add(n)); this._notify(); }
  remove(...names) { names.forEach((n) => this.set.delete(n)); this._notify(); }
  toggle(n, force) {
    const on = force === undefined ? !this.set.has(n) : Boolean(force);
    if (on) this.set.add(n); else this.set.delete(n);
    this._notify();
    return on;
  }
  contains(n) { return this.set.has(n); }
  toString() { return Array.from(this.set).join(" "); }
}

class FakeEl {
  constructor(tag, id = "", cls = "") {
    this.tagName = tag.toUpperCase();
    this.id = id;
    this.classList = new ClassList(this, cls);
    this.attrs = {};
    this.dataset = {};
    this.style = {};
    this.children = [];
    this.parentNode = null;
    this.listeners = {};
    this._text = "";
    this._html = "";
    this.value = "";
    this.disabled = false;
    this.checked = false;
    this.tabIndex = -1;
    this.paused = true;
    this.currentTime = 0;
    this.duration = 60;
    this.readyState = 4;
    this.playbackRate = 1;
    this.files = [];
    this._observers = [];
  }
  get className() { return this.classList.toString(); }
  set className(v) { this.classList = new ClassList(this, String(v || "")); this.classList._notify(); }
  get textContent() {
    if (this.children.length === 0) return this._text;
    return this._text + this.children.map((c) => c.textContent || "").join("");
  }
  set textContent(v) { this._text = String(v ?? ""); this.children = []; }
  get innerHTML() { return this._html; }
  set innerHTML(v) { this._html = String(v ?? ""); if (!v) this.children = []; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "tabindex") this.tabIndex = Number(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  appendChild(ch) {
    if (typeof ch === "string") { this._text += ch; return ch; }
    ch.parentNode = this;
    this.children.push(ch);
    return ch;
  }
  append(...nodes) { nodes.forEach((n) => this.appendChild(n)); }
  replaceChildren(...nodes) { this.children = []; this._text = ""; this.append(...nodes); }
  insertAdjacentElement(pos, el) {
    if (this.parentNode) {
      el.parentNode = this.parentNode;
      this.parentNode.children.push(el);
    }
  }
  remove() {
    if (this.parentNode) {
      this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
      this.parentNode = null;
    }
  }
  contains(other) {
    let cur = other;
    while (cur) { if (cur === this) return true; cur = cur.parentNode; }
    return false;
  }
  addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); }
  removeEventListener(ev, fn) {
    if (!this.listeners[ev]) return;
    this.listeners[ev] = this.listeners[ev].filter((f) => f !== fn);
  }
  dispatchEvent(ev) {
    ev.target = ev.target || this;
    ev.preventDefault = ev.preventDefault || (() => { ev.defaultPrevented = true; });
    ev.stopPropagation = ev.stopPropagation || (() => { ev.stopped = true; });
    for (const fn of [...(this.listeners[ev.type] || [])]) fn(ev);
    if (ev.bubbles && !ev.stopped && this.parentNode) {
      this.parentNode.dispatchEvent(ev);
    }
    if (ev.bubbles && !ev.stopped && !this.parentNode && this._doc) {
      this._doc.dispatchEvent(ev);
    }
  }
  click() { this.dispatchEvent({ type: "click", bubbles: true }); }
  focus() { this._doc && (this._doc.activeElement = this); }
  select() {}
  setSelectionRange() {}
  scrollIntoView() {}
  load() {}
  play() { this.paused = false; this.dispatchEvent({ type: "play" }); return Promise.resolve(); }
  pause() { this.paused = true; this.dispatchEvent({ type: "pause" }); }
  getContext() {
    return { clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, closePath() {}, fill() {}, stroke() {} };
  }
  getBoundingClientRect() { return { left: 0, width: 100 }; }
  getClientRects() { return this.classList.contains("hidden") ? [] : [{ width: 10, height: 10 }]; }
  requestSubmit() { this.dispatchEvent({ type: "submit" }); }
  _matches(sel) {
    return sel.split(",").some((part) => {
      part = part.trim();
      if (part === ".modal:not(.hidden)") return this.classList.contains("modal") && !this.classList.contains("hidden");
      if (part === ".modal") return this.classList.contains("modal");
      if (part === ".hidden") return this.classList.contains("hidden");
      if (part === "details:not([open])") return this.tagName === "DETAILS" && !this.open;
      if (part.startsWith("#")) return this.id === part.slice(1);
      if (part.startsWith(".")) {
        const parts = part.split(".").filter(Boolean);
        return parts.every((c) => this.classList.contains(c));
      }
      if (part.startsWith("[role='") || part.startsWith('[role="')) {
        const m = part.match(/role=['"]([^'"]+)['"]/);
        return m && this.getAttribute("role") === m[1];
      }
      if (part === 'button[type="submit"]') return this.tagName === "BUTTON" && this.type === "submit";
      if (part === "button" || part === "button:not([disabled])") return this.tagName === "BUTTON" && !this.disabled;
      if (part === "textarea" || part === "textarea:not([disabled])") return this.tagName === "TEXTAREA" && !this.disabled;
      if (part === 'input:not([disabled]):not([type="hidden"])') return this.tagName === "INPUT" && !this.disabled;
      if (part === "a[href]") return this.tagName === "A" && Boolean(this.href);
      return this.tagName.toLowerCase() === part.toLowerCase();
    });
  }
  closest(sel) {
    let cur = this;
    while (cur) { if (cur._matches(sel)) return cur; cur = cur.parentNode; }
    return null;
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (node) => {
      for (const ch of node.children) {
        if (ch._matches && ch._matches(sel)) out.push(ch);
        if (ch.children) walk(ch);
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

class FakeMutationObserver {
  constructor(cb) { this.cb = cb; }
  observe(el) { el._observers.push(() => this.cb()); }
}

class FakeFormData {
  constructor() { this.entries = []; }
  append(k, v) { this.entries.push([k, v]); }
}

function createHarness({ videos, status, moments = [], searchHandler, patchHandler, revertHandler, momentCreateHandler, momentUpdateHandler, signHandler, initialSearch = "" }) {
  const byId = new Map();
  const doc = {
    body: new FakeEl("body"),
    activeElement: null,
    listeners: {},
    createElement(tag) { const el = new FakeEl(tag); el._doc = doc; return el; },
    createTextNode(t) { return String(t); },
    getElementById(id) { return byId.get(id) || null; },
    querySelectorAll(sel) { return doc.body.querySelectorAll(sel); },
    querySelector(sel) { return doc.body.querySelector(sel); },
    contains(el) { return doc.body.contains(el); },
    addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
    dispatchEvent(ev) {
      ev.preventDefault = ev.preventDefault || (() => { ev.defaultPrevented = true; });
      ev.stopPropagation = ev.stopPropagation || (() => { ev.stopped = true; });
      for (const fn of [...(this.listeners[ev.type] || [])]) fn(ev);
    },
  };
  doc.body._doc = doc;
  doc.activeElement = doc.body;

  function mk(tag, id, cls = "", parent = doc.body) {
    const el = doc.createElement(tag);
    el.id = id;
    if (cls) el.className = cls;
    if (id) byId.set(id, el);
    parent.appendChild(el);
    return el;
  }

  // Real DOM hierarchy for timeline (.timeline-stage -> #timelineTrack + #matchPins + #momentPins)
  const timelineStage = mk("div", "", "timeline-stage");
  const timelineTrack = mk("div", "timelineTrack", "timeline-track", timelineStage);
  timelineTrack.setAttribute("role", "slider");
  timelineTrack.tabIndex = 0;
  mk("canvas", "motionCanvas", "motion-canvas", timelineTrack);
  mk("div", "segmentBlocks", "segment-blocks", timelineTrack);
  mk("div", "playhead", "playhead", timelineTrack);
  mk("div", "matchPins", "match-pins", timelineStage);
  mk("div", "momentPins", "moment-pins", timelineStage);

  const flatIds = [
    ["span", "apiModeBadge"], ["ul", "videoList"], ["span", "libraryCount"],
    ["h2", "activeVideoTitle"], ["p", "activeVideoMeta"], ["video", "videoPlayer"],
    ["div", "visualCaptionOverlay"], ["button", "playPauseBtn"], ["button", "loopClipBtn"],
    ["span", "timeReadout"], ["div", "licenseBar"], ["div", "segmentsPane"],
    ["div", "matchesPane"], ["div", "momentsPane"], ["button", "tabSegments"],
    ["button", "tabMatches"], ["button", "tabMoments"], ["span", "tabMatchCount"],
    ["span", "tabMomentCount"], ["button", "saveMomentBtn"], ["button", "shareLinkBtn"],
    ["div", "saveMomentDrawer", "hidden"], ["input", "searchInput"], ["select", "searchScope"],
    ["span", "matchCounter"], ["button", "prevMatchBtn"], ["button", "nextMatchBtn"],
    ["button", "indexIrisBtn"], ["a", "exportMd"], ["a", "exportJson"], ["a", "exportVtt"], ["a", "exportSrt"],
    ["div", "signedQueryBanner", "hidden"], ["span", "signedQueryMode"], ["input", "signedQueryEdit"],
    ["p", "signedQueryNote", "hidden"], ["button", "applySignedQueryBtn"], ["button", "resignQueryBtn"],
    ["button", "dismissSignedBannerBtn"], ["div", "signModal", "modal hidden"],
    ["button", "openSignSearchBtn"], ["video", "webcamPreview"], ["canvas", "readinessCanvas"],
    ["span", "lightingBadge"], ["span", "contrastBadge"], ["span", "framingBadge"],
    ["button", "startCamBtn"], ["button", "recordSignBtn"], ["button", "stopSignBtn"],
    ["form", "signUploadForm"], ["input", "signClipInput"], ["p", "signModalStatus"],
    ["div", "uploadModal", "modal hidden"], ["button", "openUploadBtn"],
    ["form", "uploadForm"], ["p", "uploadStatus"], ["div", "toast", "hidden"],
  ];
  flatIds.forEach(([t, id, cls]) => mk(t, id, cls || ""));
  const drawer = byId.get("saveMomentDrawer");
  const momentForm = mk("form", "saveMomentForm", "", drawer);
  mk("input", "momentTimeInput", "", momentForm);
  mk("input", "momentNoteInput", "", momentForm);
  mk("p", "momentFormError", "hidden", momentForm);
  const submitMomentBtn = mk("button", "", "btn btn-primary btn-sm", momentForm);
  submitMomentBtn.type = "submit";
  mk("button", "cancelMomentBtn", "", momentForm);
  mk("button", "closeSignModalBtn", "", byId.get("signModal"));
  mk("button", "closeUploadModalBtn", "", byId.get("uploadModal"));
  byId.get("searchScope").value = "all";

  const winListeners = {};
  const win = {
    location: {
      origin: "http://127.0.0.1:8000",
      pathname: "/",
      search: initialSearch,
      hash: "",
      href: "http://127.0.0.1:8000/" + initialSearch,
    },
    history: { replaceState() {} },
    addEventListener(ev, fn) { (winListeners[ev] ||= []).push(fn); },
    dispatch(ev) { for (const fn of (winListeners[ev] || [])) fn(); },
  };

  const fakeFetch = async (url, opts = {}) => {
    if (url === "/api/status") return { ok: true, json: async () => status };
    if (url === "/api/videos") return { ok: true, json: async () => JSON.parse(JSON.stringify(videos)) };
    if (url === "/api/moments" && (!opts.method || opts.method === "GET")) {
      return { ok: true, json: async () => JSON.parse(JSON.stringify(moments)) };
    }
    if (url === "/api/moments" && opts.method === "POST" && momentCreateHandler) {
      return momentCreateHandler(JSON.parse(opts.body));
    }
    if (url.startsWith("/api/moments/") && opts.method === "PATCH" && momentUpdateHandler) {
      return momentUpdateHandler(url, JSON.parse(opts.body));
    }
    if (url.startsWith("/api/search?") && searchHandler) {
      return searchHandler(url);
    }
    if (url === "/api/search/sign" && opts.method === "POST" && signHandler) {
      return signHandler(opts);
    }
    if (url.includes("/segments/") && opts.method === "PATCH" && patchHandler) {
      return patchHandler(url, JSON.parse(opts.body));
    }
    if (url.endsWith("/revert") && opts.method === "POST" && revertHandler) {
      return revertHandler(url);
    }
    return { ok: false, json: async () => ({ detail: "Not found: " + url }) };
  };

  const sandbox = {
    window: win,
    document: doc,
    navigator: {},
    fetch: fakeFetch,
    FormData: FakeFormData,
    URL,
    URLSearchParams,
    MutationObserver: FakeMutationObserver,
    setTimeout: (fn) => setTimeout(fn, 0),
    clearTimeout: (id) => clearTimeout(id),
    setInterval() { return 1; },
    clearInterval() {},
  };
  vm.runInNewContext(fs.readFileSync(path.join(staticDir, "editor.js"), "utf8"), sandbox);
  vm.runInNewContext(fs.readFileSync(path.join(staticDir, "moments.js"), "utf8"), sandbox);
  vm.runInNewContext(fs.readFileSync(path.join(staticDir, "app.js"), "utf8"), sandbox);

  return { doc, win, byId, sandbox };
}

async function flush(n = 4) {
  for (let i = 0; i < n; i++) await new Promise((r) => setImmediate(r));
}

(async () => {
  // A. Rendered API status badge transitions across all 6 states (actual DOM rendering, not source grep).
  const badgeCases = [
    ["ready", "Connected to Sign-Speak IRIS 5.", "Live IRIS 5 Ready", "badge-live"],
    ["credits_exhausted", "Sign-Speak account has no remaining credits.", "IRIS 5 Credits Exhausted", "badge-demo"],
    ["quota_exhausted", "Sign-Speak rolling 30-day usage quota has been reached.", "IRIS 5 Quota Reached", "badge-demo"],
    ["error", "Last IRIS 5 request failed.", "Last IRIS 5 Request Failed", "badge-error"],
    ["unverified", "Live Sign-Speak key configured; ready for first live request.", "Live IRIS 5 Configured", "badge-neutral"],
    ["unconfigured", "Offline library ready.", "Offline Library Mode", "badge-neutral"],
  ];
  for (const [api_state, api_state_detail, expectedText, expectedCls] of badgeCases) {
    const h = createHarness({
      videos: [bundledLibrary[0]],
      status: { api_state, api_state_detail, default_model: "iris.5.gaze" },
    });
    await flush();
    const badge = h.byId.get("apiModeBadge");
    assert.strictEqual(badge.textContent, expectedText, `State ${api_state} text mismatch`);
    assert.ok(badge.classList.contains(expectedCls), `State ${api_state} class mismatch: ${badge.className}`);
    assert.strictEqual(badge.title, api_state_detail);
  }

  // B. All 46 bundled library.json deep links open with exact non-blank captions (Codex #5).
  {
    const h = createHarness({
      videos: bundledLibrary,
      status: { api_state: "unconfigured", api_state_detail: "Offline" },
    });
    await flush();
    let totalChecked = 0;
    for (const vid of bundledLibrary) {
      for (const seg of vid.segments) {
        const url = new URL(
          h.sandbox.window.SignSeekMoments.buildDeepLink(vid.video_id, seg.start_sec, {
            origin: "http://127.0.0.1:8000",
            pathname: "/",
          })
        );
        h.win.location.search = url.search;
        h.win.location.hash = "";
        h.win.location.href = url.href;
        h.win.dispatch("popstate");
        const caption = h.byId.get("visualCaptionOverlay").textContent;
        assert.ok(
          caption.includes(seg.transcript),
          `Blank or wrong caption for ${vid.video_id} seg ${seg.segment_index} (start=${seg.start_sec}, search=${url.search}): got ${JSON.stringify(caption)}`
        );
        totalChecked += 1;
      }
    }
    assert.strictEqual(totalChecked, 46, "Expected to verify all 46 bundled segments");
  }

  // C. Full interactive workflow: delayed edit video switch, bookmark video capture/close & precision,
  //    stale Enter prevention, timeline pin Enter/Space, signed search fallback flag, provenance badges,
  //    ARIA cards without nested buttons, and focus restoration.
  const videosState = [
    {
      video_id: "vid-a",
      title: "Video A",
      license_name: "CC BY 3.0",
      attribution: "Signer A",
      media_url: "/media/samples/a.mp4",
      duration_sec: 47.9,
      index_source: "iris5_live",
      motion_profile: [0.2, 0.5],
      segments: [
        { segment_id: "a0", segment_index: 0, start_sec: 0.41, end_sec: 3.2, duration_sec: 2.79, transcript: "The Deaf community can be accepting.", confidence: 0.1, index_source: "iris5_live", original_transcript: null, original_index_source: null },
        { segment_id: "a1", segment_index: 1, start_sec: 10.91, end_sec: 13.4, duration_sec: 2.49, transcript: "It is not related to Deaf culture.", confidence: 0.1, index_source: "iris5_live", original_transcript: null, original_index_source: null },
      ],
    },
    {
      video_id: "vid-b",
      title: "Video B Sample",
      license_name: "CC BY 4.0",
      attribution: "Signer B",
      media_url: "/media/samples/b.mp4",
      duration_sec: 60.0,
      index_source: "demo_sample",
      motion_profile: [0.3, 0.6],
      segments: [
        { segment_id: "b0", segment_index: 0, start_sec: 1.25, end_sec: 8.0, duration_sec: 6.75, transcript: "Video B sample passage about school.", confidence: null, index_source: "demo_sample", original_transcript: null, original_index_source: null },
      ],
    },
  ];

  let searchCalls = 0;
  let searchMode = "normal";
  let pendingSearchResolve = null;
  let pendingPatchResolve = null;
  let patchDelay = false;
  let createdMomentPayloads = [];
  let signFallbackFlag = false;

  const h = createHarness({
    videos: videosState,
    status: { api_state: "error", api_state_detail: "Last IRIS 5 request failed." },
    initialSearch: "?v=vid-a&t=11.5",
    searchHandler: (url) => {
      searchCalls += 1;
      const q = new URL(url, "http://127.0.0.1:8000").searchParams.get("q");
      if (searchMode === "defer_zero") {
        return new Promise((resolve) => {
          pendingSearchResolve = () => resolve({
            ok: true,
            json: async () => ({ query: q, normalized_query: q, total_matches: 0, fallback: false, matches: [] }),
          });
        });
      }
      if (searchMode === "defer_school") {
        return new Promise((resolve) => {
          pendingSearchResolve = () => resolve({
            ok: true,
            json: async () => ({
              query: q,
              normalized_query: "school",
              total_matches: 1,
              fallback: false,
              matches: [
                { video_id: "vid-b", video_title: "Video B Sample", segment_id: "b0", segment_index: 0, start_sec: 20.0, end_sec: 25.0, duration_sec: 5.0, score: 1.3, match_type: "synonym", matched_terms: ["school"], transcript: "Video B sample passage about school.", snippet_html: "<mark>school</mark>", index_source: "demo_sample", source_kind: "segment" },
              ],
            }),
          });
        });
      }
      if (searchMode === "fallback") {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            query: q,
            normalized_query: q,
            total_matches: 1,
            fallback: true,
            matches: [
              { video_id: "vid-a", video_title: "Video A", segment_id: "a0", segment_index: 0, start_sec: 0.41, end_sec: 3.2, duration_sec: 2.79, score: 0.25, match_type: "token", matched_terms: ["deaf"], transcript: videosState[0].segments[0].transcript, snippet_html: "<mark>Deaf</mark>", index_source: "iris5_live", source_kind: "segment" },
            ],
          }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({
          query: q,
          normalized_query: "deaf",
          total_matches: 2,
          fallback: false,
          matches: [
            { video_id: "vid-a", video_title: "Video A", segment_id: "a0", segment_index: 0, start_sec: 0.41, end_sec: 3.2, duration_sec: 2.79, score: 1.5, match_type: "token", matched_terms: ["deaf"], transcript: videosState[0].segments[0].transcript, snippet_html: "The <mark>Deaf</mark> community", index_source: "iris5_live", source_kind: "segment" },
            { video_id: "vid-b", video_title: "Video B Sample", segment_id: "b0", segment_index: 0, start_sec: 1.25, end_sec: 8.0, duration_sec: 6.75, score: 1.1, match_type: "token", matched_terms: ["school"], transcript: videosState[1].segments[0].transcript, snippet_html: "Video B <mark>school</mark>", index_source: "demo_sample", source_kind: "segment" },
          ],
        }),
      });
    },
    patchHandler: (url, body) => {
      const apply = () => {
        videosState[0].segments[1] = {
          ...videosState[0].segments[1],
          original_transcript: videosState[0].segments[1].original_transcript || videosState[0].segments[1].transcript,
          original_index_source: videosState[0].segments[1].original_index_source || "iris5_live",
          transcript: body.transcript,
          index_source: "human_corrected",
        };
        return { ok: true, json: async () => JSON.parse(JSON.stringify(videosState[0])) };
      };
      if (patchDelay) {
        return new Promise((resolve) => { pendingPatchResolve = () => resolve(apply()); });
      }
      return Promise.resolve(apply());
    },
    revertHandler: () => {
      videosState[0].segments[1] = {
        ...videosState[0].segments[1],
        transcript: videosState[0].segments[1].original_transcript,
        index_source: videosState[0].segments[1].original_index_source || "iris5_live",
        original_transcript: null,
        original_index_source: null,
      };
      return Promise.resolve({ ok: true, json: async () => JSON.parse(JSON.stringify(videosState[0])) });
    },
    momentCreateHandler: (payload) => {
      createdMomentPayloads.push(payload);
      return Promise.resolve({
        ok: true,
        json: async () => ({
          moment_id: "mom_" + createdMomentPayloads.length,
          video_id: payload.video_id,
          start_sec: payload.start_sec,
          end_sec: null,
          note: payload.note,
          created_at: "2026-12-29T00:00:00Z",
        }),
      });
    },
    momentUpdateHandler: (url, payload) => {
      const id = url.split("/").pop();
      return Promise.resolve({
        ok: true,
        json: async () => ({
          moment_id: id,
          video_id: "vid-a",
          start_sec: 14.321,
          end_sec: null,
          note: payload.note,
          created_at: "2026-12-29T00:00:00Z",
        }),
      });
    },
    signHandler: () => Promise.resolve({
      ok: true,
      json: async () => ({
        recognized_text: "Deaf culture",
        confidence: 0.9,
        model: "iris.5.glance",
        mode: "iris5_saved",
        iris_job_id: null,
        latency_ms: 10,
        search: {
          query: "Deaf culture",
          normalized_query: "deaf culture",
          total_matches: 1,
          fallback: signFallbackFlag,
          matches: [
            { video_id: "vid-a", video_title: "Video A", segment_id: "a0", segment_index: 0, start_sec: 0.41, end_sec: 3.2, duration_sec: 2.79, score: 1.4, match_type: "token", matched_terms: ["deaf"], transcript: videosState[0].segments[0].transcript, snippet_html: "<mark>Deaf</mark>", index_source: "iris5_live", source_kind: "segment" },
          ],
        },
      }),
    }),
  });
  await flush();

  // No invented recognition clarity label anywhere, and Sample provenance badge renders on demo_sample video.
  assert.ok(!h.byId.get("activeVideoMeta").textContent.includes("recognition clarity"));
  const libItems = h.byId.get("videoList").querySelectorAll(".video-item");
  assert.ok(libItems[1].textContent.includes("Sample"), "demo_sample video must show Sample badge in library");

  // Segment cards must NOT carry role="button" (they contain real buttons); jump chip is a native <button>.
  const segCards = h.byId.get("segmentsPane").querySelectorAll(".seg-card");
  assert.strictEqual(segCards[0].getAttribute("role"), null);
  assert.strictEqual(segCards[0].querySelector(".seg-jump-btn").tagName, "BUTTON");

  // Save Moment precision + drawer closes on video switch (Codex #4 & #5).
  const vp = h.byId.get("videoPlayer");
  vp.currentTime = 14.321;
  h.byId.get("saveMomentBtn").click();
  assert.strictEqual(h.byId.get("saveMomentDrawer").classList.contains("hidden"), false);
  assert.strictEqual(h.byId.get("momentTimeInput").value, "00:14.321");

  // Switch to Video B while drawer is open -> drawer closes automatically and shows Sample provenance badge!
  libItems[1].click();
  assert.strictEqual(h.byId.get("saveMomentDrawer").classList.contains("hidden"), true);
  assert.ok(h.byId.get("activeVideoMeta").textContent.includes("Sample"));
  assert.ok(h.byId.get("segmentsPane").querySelector(".seg-card").textContent.includes("Sample"));

  // Switch back to Video A, open drawer at 14.321s, save moment -> millisecond timestamp & correct video_id.
  h.byId.get("videoList").querySelectorAll(".video-item")[0].click();
  vp.currentTime = 14.321;
  h.byId.get("saveMomentBtn").click();
  h.byId.get("momentNoteInput").value = "Capital-D Deaf note";
  h.byId.get("saveMomentForm").requestSubmit();
  await flush();
  assert.strictEqual(createdMomentPayloads.length, 1);
  assert.strictEqual(createdMomentPayloads[0].video_id, "vid-a");
  assert.strictEqual(createdMomentPayloads[0].start_sec, 14.321);

  // Moment card must NOT have role="button"; editing it restores focus to .edit-moment-btn (Claude #9).
  const momCards = h.byId.get("momentsPane").querySelectorAll(".moment-card");
  assert.strictEqual(momCards.length, 1);
  assert.strictEqual(momCards[0].getAttribute("role"), null);
  assert.strictEqual(momCards[0].querySelector(".moment-jump-btn").tagName, "BUTTON");
  momCards[0].querySelector(".edit-moment-btn").click();
  momCards[0].querySelector("textarea").value = "Updated moment note";
  momCards[0].querySelector(".inline-editor-form").requestSubmit();
  await flush();
  assert.strictEqual(h.doc.activeElement.classList.contains("edit-moment-btn"), true);

  // Search -> check Sample match badge, timeline pin DOM isolation & keyboard non-hijack (Codex #7 & Claude #2).
  const searchInput = h.byId.get("searchInput");
  searchInput.value = "Deaf";
  searchInput.dispatchEvent({ type: "input" });
  await new Promise((r) => setTimeout(r, 20));
  await flush();
  assert.strictEqual(h.byId.get("matchCounter").textContent, "2 matches");
  const matchCards = h.byId.get("matchesPane").querySelectorAll(".match-card");
  assert.ok(matchCards[1].textContent.includes("Sample"), "demo_sample match must display Sample badge");

  const matchPin = h.byId.get("matchPins").querySelector(".match-pin");
  const momentPin = h.byId.get("momentPins").querySelector(".moment-pin");
  assert.ok(matchPin && momentPin);
  assert.strictEqual(h.byId.get("timelineTrack").contains(matchPin), false, "matchPin must not sit inside role=slider");
  assert.strictEqual(h.byId.get("timelineTrack").contains(momentPin), false, "momentPin must not sit inside role=slider");
  vp.paused = true;
  for (const pin of [matchPin, momentPin]) {
    for (const key of ["Enter", " "]) {
      const ev = { type: "keydown", key, bubbles: true };
      pin.dispatchEvent(ev);
      assert.strictEqual(vp.paused, true, `Key ${key} on pin must not toggle playback`);
      assert.ok(!ev.defaultPrevented, `Key ${key} on pin must not be preventDefaulted`);
    }
  }
  // Defense-in-depth: even a nested button inside timelineTrack must not be hijacked by slider keydown.
  const nestedBtn = h.doc.createElement("button");
  h.byId.get("timelineTrack").appendChild(nestedBtn);
  for (const key of ["Enter", " "]) {
    const ev = { type: "keydown", key, bubbles: true };
    nestedBtn.dispatchEvent(ev);
    assert.strictEqual(vp.paused, true);
    assert.ok(!ev.defaultPrevented);
  }
  nestedBtn.remove();

  // Timeline slider itself STILL scrubs on ArrowRight & toggles on Space/Enter when directly focused.
  vp.currentTime = 10;
  h.byId.get("timelineTrack").dispatchEvent({ type: "keydown", key: "ArrowRight", bubbles: true });
  assert.strictEqual(vp.currentTime, 15);
  assert.strictEqual(h.byId.get("timelineTrack").getAttribute("aria-valuenow"), "15");

  // Stale Enter during pending search returning 0 matches must NOT activate old "Deaf" result (Codex #6).
  vp.currentTime = 22.0;
  searchMode = "defer_zero";
  searchInput.value = "zzzzz";
  searchInput.dispatchEvent({ type: "input" });
  await new Promise((r) => setTimeout(r, 20));
  // Now "zzzzz" is IN FLIGHT; press Enter BEFORE it resolves!
  h.doc.dispatchEvent({ type: "keydown", key: "Enter", target: searchInput });
  assert.strictEqual(vp.currentTime, 22.0, "Enter during pending search must NOT jump to stale match");
  assert.strictEqual(h.byId.get("matchCounter").textContent, "2 matches");
  pendingSearchResolve();
  await flush();
  assert.strictEqual(h.byId.get("matchCounter").textContent, "0 matches");
  assert.strictEqual(vp.currentTime, 22.0, "Pending search with 0 matches must not jump");

  // Queued Enter during pending search returning matches jumps once resolved without duplicate fetch!
  searchMode = "defer_school";
  searchInput.value = "school";
  searchInput.dispatchEvent({ type: "input" });
  await new Promise((r) => setTimeout(r, 20));
  const callsDuringInFlight = searchCalls;
  h.doc.dispatchEvent({ type: "keydown", key: "Enter", target: searchInput });
  assert.strictEqual(searchCalls, callsDuringInFlight, "Enter during same in-flight search should queue instead of duplicating fetch");
  pendingSearchResolve();
  await flush();
  assert.strictEqual(h.byId.get("matchCounter").textContent, "1 / 1");
  assert.strictEqual(vp.currentTime, 18.5, "Queued Enter must jump to new match #1 (20.0 - 1.5s pre-roll)");

  // Signed search updates state.searchFallback both false -> clear banner, and true -> show banner (Codex #9 / Claude #3).
  searchMode = "fallback";
  searchInput.value = "baseball deaf";
  searchInput.dispatchEvent({ type: "input" });
  await new Promise((r) => setTimeout(r, 20));
  await flush();
  assert.ok(h.byId.get("matchesPane").querySelector(".fallback-banner"), "Typed fallback search should show banner");

  // Now signed search returns fallback=false -> banner MUST disappear!
  // signed_search.js hands its results to the page through this bridge.
  const signedSearch = async () => {
    const data = await (await h.sandbox.fetch("/api/search/sign", { method: "POST" })).json();
    h.win.SignSeekApp.showExternalResults(data.recognized_text, data.search, true);
  };
  signFallbackFlag = false;
  await signedSearch();
  await flush();
  assert.strictEqual(
    h.byId.get("matchesPane").querySelector(".fallback-banner"),
    null,
    "Signed search with fallback=false must clear previous typed fallback banner"
  );

  // Now signed search returns fallback=true -> banner MUST appear and counter says closest!
  signFallbackFlag = true;
  await signedSearch();
  await flush();
  assert.ok(
    h.byId.get("matchesPane").querySelector(".fallback-banner"),
    "Signed search with fallback=true must render fallback banner"
  );
  assert.ok(h.byId.get("matchCounter").textContent.includes("closest"));

  // Inline edit saves, refreshes caption, restores focus to .edit-seg-btn, and reverts cleanly (Claude #9).
  searchMode = "normal";
  h.byId.get("videoList").querySelectorAll(".video-item")[0].click();
  vp.currentTime = 11.5;
  vp.dispatchEvent({ type: "timeupdate" });
  const aCards = h.byId.get("segmentsPane").querySelectorAll(".seg-card");
  aCards[1].querySelector(".edit-seg-btn").click();
  aCards[1].querySelector("textarea").value = "Corrected Deaf identity passage.";
  aCards[1].querySelector(".inline-editor-form").requestSubmit();
  await flush();
  assert.ok(h.byId.get("visualCaptionOverlay").textContent.includes("Corrected Deaf identity passage."));
  assert.strictEqual(h.doc.activeElement.classList.contains("edit-seg-btn"), true, "Focus must return to Edit button after save");
  assert.strictEqual(h.doc.activeElement.dataset.segmentId, "a1");

  // Revert back -> restores caption and focus!
  h.byId.get("segmentsPane").querySelectorAll(".seg-card")[1].querySelector(".revert-seg-btn").click();
  await flush();
  assert.ok(h.byId.get("visualCaptionOverlay").textContent.includes("It is not related to Deaf culture."));
  assert.strictEqual(h.doc.activeElement.classList.contains("edit-seg-btn"), true, "Focus must return to Edit button after revert");

  // Delayed PATCH edit on Video A while user switches to Video B must NOT overwrite Video B's panels (Codex #3).
  patchDelay = true;
  const aCards2 = h.byId.get("segmentsPane").querySelectorAll(".seg-card");
  aCards2[1].querySelector(".edit-seg-btn").click();
  aCards2[1].querySelector("textarea").value = "Delayed Video A edit";
  aCards2[1].querySelector(".inline-editor-form").requestSubmit();
  // Switch to Video B while PATCH for Video A is still pending!
  h.byId.get("videoList").querySelectorAll(".video-item")[1].click();
  assert.strictEqual(h.byId.get("activeVideoTitle").textContent, "Video B Sample");
  // Resolve Video A's delayed PATCH!
  pendingPatchResolve();
  await flush();
  assert.strictEqual(h.byId.get("activeVideoTitle").textContent, "Video B Sample");
  assert.ok(
    h.byId.get("segmentsPane").textContent.includes("Video B sample passage about school."),
    "Delayed Video A edit must NOT clobber Video B's transcript panel"
  );
  assert.ok(
    !h.byId.get("segmentsPane").textContent.includes("Delayed Video A edit"),
    "Video A's transcript must not appear under Video B"
  );
  // Switching back to Video A shows the saved edit!
  h.byId.get("videoList").querySelectorAll(".video-item")[0].click();
  assert.ok(h.byId.get("segmentsPane").textContent.includes("Delayed Video A edit"));

  // Space on focused button does NOT hijack playback; Space on body DOES; Escape closes modals and restores focus.
  vp.paused = true;
  h.doc.dispatchEvent({ type: "keydown", key: " ", target: h.byId.get("loopClipBtn") });
  assert.strictEqual(vp.paused, true);
  h.doc.dispatchEvent({ type: "keydown", key: " ", target: h.doc.body });
  assert.strictEqual(vp.paused, false);

  h.byId.get("openUploadBtn").focus();
  h.byId.get("openUploadBtn").click();
  assert.strictEqual(h.byId.get("uploadModal").classList.contains("hidden"), false);
  h.doc.dispatchEvent({ type: "keydown", key: "Escape", target: h.byId.get("closeUploadModalBtn") });
  assert.strictEqual(h.byId.get("uploadModal").classList.contains("hidden"), true);
  assert.strictEqual(h.doc.activeElement, h.byId.get("openUploadBtn"));

  console.log("NODE_FRONTEND_TESTS_OK");
})().catch((err) => { console.error(err); process.exit(1); });
"""
    proc = subprocess.run(
        ["node", "-e", script, str(ROOT / "static"), str(ROOT / "data" / "library.json")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "NODE_FRONTEND_TESTS_OK" in proc.stdout
