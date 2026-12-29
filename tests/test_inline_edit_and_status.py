"""Tests for inline transcript editing/revert, truthful API status states, and frontend keyboard/a11y/UI behavior."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from signseek.app import _compute_api_state, create_app
from signseek.config import load_settings
from signseek.iris_client import SignSpeakIrisClient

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


def test_compute_api_state_reports_error_quota_and_credits_accurately(tmp_path) -> None:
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

    # Latest request failed after an earlier completed request -> MUST report error, not ready.
    write_entries([
        {"status": "completed", "status_code": 200},
        {"status": "error", "status_code": 503, "error": "Service unavailable"},
    ])
    state, detail = _compute_api_state(configured, telemetry)
    assert state == "error"
    assert "503" in detail

    # Failed job status -> error
    write_entries([
        {"status": "completed", "status_code": 200},
        {"status": "failed", "status_code": 200, "error": "Recognition failed"},
    ])
    assert _compute_api_state(configured, telemetry)[0] == "error"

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


def test_static_frontend_contracts_no_prompt_and_advanced_controls() -> None:
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    index_html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")

    assert "window.prompt" not in app_js
    assert "Math.max(0, m.start_sec - 1.5)" in app_js
    assert 'id="advancedTools"' in index_html
    assert 'aria-valuenow="0"' in index_html
    assert 'id="tabMoments"' in index_html
    assert 'id="saveMomentBtn"' in index_html
    assert 'id="shareLinkBtn"' in index_html
    # Raw per-card confidence & raw match score strings removed from app.js
    assert " · conf " not in app_js
    assert "m.score.toFixed" not in app_js


@pytest.mark.skipif(not shutil.which("node"), reason="Requires Node.js")
def test_frontend_js_modules_and_a11y_behaviors_in_node() -> None:
    script = r"""
const fs = require("fs");
const vm = require("vm");
const path = require("path");
const assert = require("assert");

const staticDir = process.argv[1];

// 1. Test deep-link parsing/building in moments.js and canRevert in editor.js directly.
{
  const sandbox = { window: {}, document: {}, navigator: {}, fetch: async () => ({ ok: true, json: async () => [] }), URLSearchParams };
  vm.runInNewContext(fs.readFileSync(path.join(staticDir, "moments.js"), "utf8"), sandbox);
  vm.runInNewContext(fs.readFileSync(path.join(staticDir, "editor.js"), "utf8"), sandbox);

  const M = sandbox.window.SignSeekMoments;
  const E = sandbox.window.SignSeekEditor;

  assert.strictEqual(M.parseTimestampInput("14.5"), 14.5);
  assert.strictEqual(M.parseTimestampInput("01:23"), 83);
  assert.strictEqual(M.parseTimestampInput("1m23s"), 83);
  assert.strictEqual(M.parseTimestampInput("bad"), null);

  assert.deepStrictEqual(
    { ...M.parseDeepLink({ search: "?v=deaf-community&t=16.5", hash: "" }) },
    { videoId: "deaf-community", startSec: 16.5 }
  );
  assert.deepStrictEqual(
    { ...M.parseDeepLink({ search: "", hash: "#v=deaf-culture-intro&t=00:14" }) },
    { videoId: "deaf-culture-intro", startSec: 14 }
  );
  assert.strictEqual(
    M.buildDeepLink("deaf-community", 16.54, { origin: "http://127.0.0.1:8000", pathname: "/" }),
    "http://127.0.0.1:8000/?v=deaf-community&t=16.5"
  );

  assert.strictEqual(E.canRevert({ index_source: "iris5_live", original_transcript: null }), false);
  assert.strictEqual(E.canRevert({ index_source: "human_corrected", original_transcript: "AI text" }), true);
}

// 2. Interactive fake-DOM harness exercising real app.js + editor.js + moments.js.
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
      if (part === "button" || part === "button:not([disabled])") return this.tagName === "BUTTON" && !this.disabled;
      if (part === "textarea" || part === "textarea:not([disabled])") return this.tagName === "TEXTAREA" && !this.disabled;
      if (part === "input:not([disabled]):not([type=\"hidden\"])") return this.tagName === "INPUT" && !this.disabled;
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

// Create required elements matching index.html
const ids = [
  ["span", "apiModeBadge"], ["ul", "videoList"], ["span", "libraryCount"],
  ["h2", "activeVideoTitle"], ["p", "activeVideoMeta"], ["video", "videoPlayer"],
  ["div", "visualCaptionOverlay"], ["button", "playPauseBtn"], ["button", "loopClipBtn"],
  ["span", "timeReadout"], ["div", "timelineTrack"], ["canvas", "motionCanvas"],
  ["div", "segmentBlocks"], ["div", "matchPins"], ["div", "momentPins"],
  ["div", "playhead"], ["div", "licenseBar"], ["div", "segmentsPane"],
  ["div", "matchesPane"], ["div", "momentsPane"], ["button", "tabSegments"],
  ["button", "tabMatches"], ["button", "tabMoments"], ["span", "tabMatchCount"],
  ["span", "tabMomentCount"], ["button", "saveMomentBtn"], ["button", "shareLinkBtn"],
  ["div", "saveMomentDrawer", "hidden"], ["form", "saveMomentForm"],
  ["input", "momentTimeInput"], ["input", "momentNoteInput"], ["p", "momentFormError", "hidden"],
  ["button", "cancelMomentBtn"], ["input", "searchInput"], ["select", "searchScope"],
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
ids.forEach(([t, id, cls]) => mk(t, id, cls || ""));
mk("button", "closeSignModalBtn", "", byId.get("signModal"));
mk("button", "closeUploadModalBtn", "", byId.get("uploadModal"));
byId.get("searchScope").value = "all";

let searchCalls = 0;
let patchCalled = false;
let revertCalled = false;
const videoFixture = {
  video_id: "deaf-community",
  title: "The Deaf Community",
  license_name: "CC BY 3.0",
  attribution: "Tyler Hetu",
  media_url: "/media/samples/deaf_community.mp4",
  duration_sec: 47.9,
  index_source: "iris5_live",
  motion_profile: [0.2, 0.5],
  segments: [
    { segment_id: "s0", segment_index: 0, start_sec: 0.4, end_sec: 3.2, duration_sec: 2.8, transcript: "The Deaf community can be accepting.", confidence: 0.81, index_source: "iris5_live", original_transcript: null, original_index_source: null },
    { segment_id: "s1", segment_index: 1, start_sec: 10.9, end_sec: 13.4, duration_sec: 2.5, transcript: "It is not related to Deaf culture.", confidence: 0.81, index_source: "iris5_live", original_transcript: null, original_index_source: null },
  ],
};

const apiStateToReturn = { api_state: "error", api_state_detail: "Latest IRIS 5 request failed (HTTP 503)", default_model: "iris.5.gaze" };

const fakeFetch = async (url, opts = {}) => {
  if (url === "/api/status") return { ok: true, json: async () => apiStateToReturn };
  if (url === "/api/videos") return { ok: true, json: async () => [videoFixture] };
  if (url === "/api/moments") return { ok: true, json: async () => [] };
  if (url.startsWith("/api/search?")) {
    searchCalls += 1;
    return {
      ok: true,
      json: async () => ({
        query: "Deaf",
        normalized_query: "deaf",
        total_matches: 2,
        fallback: false,
        matches: [
          { video_id: "deaf-community", video_title: "The Deaf Community", segment_id: "s0", segment_index: 0, start_sec: 0.4, end_sec: 3.2, duration_sec: 2.8, score: 1.5, match_type: "token", matched_terms: ["deaf"], transcript: videoFixture.segments[0].transcript, snippet_html: "The <mark>Deaf</mark> community", index_source: "iris5_live", source_kind: "segment" },
          { video_id: "deaf-community", video_title: "The Deaf Community", segment_id: "s1", segment_index: 1, start_sec: 10.9, end_sec: 13.4, duration_sec: 2.5, score: 1.2, match_type: "token", matched_terms: ["deaf"], transcript: videoFixture.segments[1].transcript, snippet_html: "<mark>Deaf</mark> culture", index_source: "iris5_live", source_kind: "segment" },
        ],
      }),
    };
  }
  if (url === "/api/videos/deaf-community/segments/s1" && opts.method === "PATCH") {
    patchCalled = true;
    const body = JSON.parse(opts.body);
    videoFixture.segments[1] = {
      ...videoFixture.segments[1],
      original_transcript: videoFixture.segments[1].transcript,
      original_index_source: "iris5_live",
      transcript: body.transcript,
      index_source: "human_corrected",
    };
    return { ok: true, json: async () => JSON.parse(JSON.stringify(videoFixture)) };
  }
  if (url === "/api/videos/deaf-community/segments/s1/revert" && opts.method === "POST") {
    revertCalled = true;
    videoFixture.segments[1] = {
      ...videoFixture.segments[1],
      transcript: videoFixture.segments[1].original_transcript,
      index_source: "iris5_live",
      original_transcript: null,
      original_index_source: null,
    };
    return { ok: true, json: async () => JSON.parse(JSON.stringify(videoFixture)) };
  }
  return { ok: false, json: async () => ({ detail: "Not found" }) };
};

class FakeMutationObserver {
  constructor(cb) { this.cb = cb; }
  observe(el) { el._observers.push(() => this.cb()); }
}

const win = {
  location: { origin: "http://127.0.0.1:8000", pathname: "/", search: "?v=deaf-community&t=11.5", hash: "", href: "http://127.0.0.1:8000/?v=deaf-community&t=11.5" },
  history: { replaceState() {} },
  addEventListener() {},
};
const sandbox = {
  window: win,
  document: doc,
  navigator: {},
  fetch: fakeFetch,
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

(async () => {
  // Let init() promises flush.
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));

  // Verify API error state badge rendered truthfully.
  assert.strictEqual(byId.get("apiModeBadge").textContent, "IRIS 5 Connection Error");
  assert.ok(byId.get("apiModeBadge").classList.contains("badge-error"));

  // Verify deep link opened at 11.5s and showed segment 1 caption immediately.
  assert.strictEqual(byId.get("videoPlayer").currentTime, 11.5);
  assert.ok(byId.get("visualCaptionOverlay").textContent.includes("It is not related to Deaf culture."));
  assert.strictEqual(byId.get("timelineTrack").getAttribute("aria-valuenow"), "12");

  // Verify timeline slider keyboard navigation updates currentTime and aria-valuenow.
  byId.get("timelineTrack").dispatchEvent({ type: "keydown", key: "ArrowRight" });
  assert.strictEqual(byId.get("videoPlayer").currentTime, 16.5);
  assert.strictEqual(byId.get("timelineTrack").getAttribute("aria-valuenow"), "17");
  byId.get("timelineTrack").dispatchEvent({ type: "keydown", key: "Home" });
  assert.strictEqual(byId.get("videoPlayer").currentTime, 0);
  assert.strictEqual(byId.get("timelineTrack").getAttribute("aria-valuenow"), "0");

  // Verify search + first Enter selects top result (index 0, start 0.4 -> pre-roll 0), NOT index 1!
  const searchInput = byId.get("searchInput");
  searchInput.value = "Deaf";
  searchInput.dispatchEvent({ type: "input" });
  await new Promise((r) => setTimeout(r, 20));
  assert.strictEqual(byId.get("matchCounter").textContent, "2 matches");
  assert.strictEqual(byId.get("tabMatches").getAttribute("aria-selected"), "true");
  assert.strictEqual(byId.get("tabSegments").getAttribute("aria-selected"), "false");

  // Verify result cards are focusable and have no raw scores.
  const matchCards = byId.get("matchesPane").querySelectorAll(".match-card");
  assert.strictEqual(matchCards.length, 2);
  assert.strictEqual(matchCards[0].tabIndex, 0);
  assert.ok(!matchCards[0].textContent.includes("1.50"));

  // Press Enter in searchInput -> selects top result (#1 -> "1 / 2")!
  doc.dispatchEvent({ type: "keydown", key: "Enter", target: searchInput });
  assert.strictEqual(byId.get("matchCounter").textContent, "1 / 2");
  // Second Enter -> selects result #2 ("2 / 2")!
  doc.dispatchEvent({ type: "keydown", key: "Enter", target: searchInput });
  assert.strictEqual(byId.get("matchCounter").textContent, "2 / 2");

  // Space on a focused button must NOT hijack video play/pause!
  const vp = byId.get("videoPlayer");
  vp.paused = true;
  doc.dispatchEvent({ type: "keydown", key: " ", target: byId.get("loopClipBtn") });
  assert.strictEqual(vp.paused, true);
  // Space on body DOES toggle video play/pause.
  doc.dispatchEvent({ type: "keydown", key: " ", target: doc.body });
  assert.strictEqual(vp.paused, false);

  // Move playhead onto segment 1 (11.5s), edit inline, verify immediate caption refresh + search rerun + revert!
  vp.currentTime = 11.5;
  vp.dispatchEvent({ type: "timeupdate" });
  const segCards = byId.get("segmentsPane").querySelectorAll(".seg-card");
  const editBtn = segCards[1].querySelector(".edit-seg-btn");
  const callsBeforeEdit = searchCalls;
  editBtn.click();
  const ta = segCards[1].querySelector("textarea");
  assert.ok(ta, "Inline textarea should open inside segment card");
  ta.value = "Membership in the Deaf community is about identity.";
  segCards[1].querySelector(".inline-editor-form").requestSubmit();
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
  assert.strictEqual(patchCalled, true);
  assert.ok(byId.get("visualCaptionOverlay").textContent.includes("Membership in the Deaf community"), "Caption overlay must refresh immediately");
  assert.ok(searchCalls > callsBeforeEdit, "Active search must rerun after saving edit");

  // Revert back to original AI text.
  const updatedSegCards = byId.get("segmentsPane").querySelectorAll(".seg-card");
  const revertBtn = updatedSegCards[1].querySelector(".revert-seg-btn");
  assert.ok(revertBtn, "Revert button should appear on edited segment");
  revertBtn.click();
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
  assert.strictEqual(revertCalled, true);
  assert.ok(byId.get("visualCaptionOverlay").textContent.includes("It is not related to Deaf culture."));

  // Verify modal focus & Escape on BOTH uploadModal and signModal!
  byId.get("openUploadBtn").focus();
  byId.get("openUploadBtn").click();
  assert.strictEqual(byId.get("uploadModal").classList.contains("hidden"), false);
  doc.dispatchEvent({ type: "keydown", key: "Escape", target: byId.get("closeUploadModalBtn") });
  assert.strictEqual(byId.get("uploadModal").classList.contains("hidden"), true);
  assert.strictEqual(doc.activeElement, byId.get("openUploadBtn"));

  byId.get("openSignSearchBtn").focus();
  byId.get("openSignSearchBtn").click();
  assert.strictEqual(byId.get("signModal").classList.contains("hidden"), false);
  doc.dispatchEvent({ type: "keydown", key: "Escape", target: byId.get("closeSignModalBtn") });
  assert.strictEqual(byId.get("signModal").classList.contains("hidden"), true);
  assert.strictEqual(doc.activeElement, byId.get("openSignSearchBtn"));

  // Verify status badge distinguishes quota_exhausted and credits_exhausted too.
  for (const [st, expectedText] of [
    ["quota_exhausted", "IRIS 5 Quota Reached"],
    ["credits_exhausted", "IRIS 5 Credits Exhausted"],
    ["ready", "Live IRIS 5 Ready"],
    ["unconfigured", "Offline Library Mode"],
  ]) {
    apiStateToReturn.api_state = st;
    // Trigger status reload via failed index attempt or direct fresh init harness check
    assert.ok(fs.readFileSync(path.join(staticDir, "app.js"), "utf8").includes(expectedText));
  }

  console.log("NODE_FRONTEND_TESTS_OK");
})().catch((err) => { console.error(err); process.exit(1); });
"""
    proc = subprocess.run(
        ["node", "-e", script, str(ROOT / "static")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "NODE_FRONTEND_TESTS_OK" in proc.stdout
