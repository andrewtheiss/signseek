// A small fake browser page for testing static/signed_search.js in Node.
// Elements come from the real static/index.html, so the script and the markup must agree on ids.
// Timers, the clock, the camera, MediaRecorder, fetch and the real-time client are all fakes:
// no network, no camera, no credit.
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const STATIC = path.join(__dirname, "..", "..", "static");
const flush = async (n = 8) => { for (let i = 0; i < n; i++) await new Promise((r) => setImmediate(r)); };

function makeElement(tag, page) {
  const listeners = new Map();
  const classes = new Set();
  const attrs = new Map();
  const el = {
    tagName: tag.toUpperCase(),
    children: [],
    dataset: {},
    style: {},
    disabled: false,
    value: "",
    files: [],
    _text: "",
    get textContent() { return this._text + this.children.map((c) => c.textContent || "").join(""); },
    set textContent(v) { this._text = String(v); this.children = []; },
    get className() { return [...classes].join(" "); },
    set className(v) { classes.clear(); String(v).split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); page._classChanged(el); },
    classList: {
      add: (c) => { classes.add(c); page._classChanged(el); },
      remove: (c) => { classes.delete(c); page._classChanged(el); },
      contains: (c) => classes.has(c),
      toggle: (c, force) => {
        const on = force === undefined ? !classes.has(c) : Boolean(force);
        if (on) classes.add(c); else classes.delete(c);
        page._classChanged(el);
        return on;
      },
    },
    setAttribute: (k, v) => { attrs.set(k, String(v)); if (k === "src") el.src = v; },
    getAttribute: (k) => (k === "src" ? (el._src || null) : (attrs.has(k) ? attrs.get(k) : null)),
    removeAttribute: (k) => { attrs.delete(k); if (k === "src") el._src = ""; },
    addEventListener: (name, fn) => { if (!listeners.has(name)) listeners.set(name, []); listeners.get(name).push(fn); },
    removeEventListener: (name, fn) => { const l = listeners.get(name) || []; const i = l.indexOf(fn); if (i >= 0) l.splice(i, 1); },
    dispatch: (name, event = {}) => {
      const e = Object.assign({ type: name, target: el, preventDefault() { e.defaultPrevented = true; }, stopPropagation() {} }, event);
      for (const fn of [...(listeners.get(name) || [])]) fn(e);
      return e;
    },
    click: () => { if (!el.disabled) el.dispatch("click"); },
    focus: () => { page.document.activeElement = el; },
    append: (...nodes) => { el.children.push(...nodes); },
    replaceChildren: (...nodes) => { el._text = ""; el.children = [...nodes]; },
    get visible() { return !classes.has("hidden"); },
  };
  if (tag === "video") {
    Object.assign(el, {
      srcObject: null, _src: "", readyState: 0, duration: NaN, currentTime: 0, videoWidth: 0, videoHeight: 0,
      loop: false, muted: false, paused: true, onended: null, onerror: null, onloadedmetadata: null, plays: 0,
      play: () => {
        el.paused = false; el.plays += 1;
        if (page.playHangs) return new Promise(() => {});
        return page.playFails ? Promise.reject(new Error("play failed")) : Promise.resolve();
      },
      pause: () => { el.paused = true; },
      load: () => { el.readyState = 0; },
      captureStream: () => (page.captureStream ? page.captureStream(el) : { getVideoTracks: () => [{ kind: "video", id: "clip-track" }] }),
      end: () => { el.paused = true; if (el.onended) el.onended(); el.dispatch("ended"); },
      fail: () => { if (el.onerror) el.onerror(); el.dispatch("error"); },
    });
    Object.defineProperty(el, "src", {
      get: () => el._src,
      set: (v) => {
        el._src = String(v || "");
        if (!el._src) return;
        const duration = page.durations.has(el._src) ? page.durations.get(el._src) : 10;
        Promise.resolve().then(() => {
          if (el._src !== String(v)) return;
          if (duration === "unreadable") { el.fail(); return; } // a file the browser can't decode
          if (duration === "silent") return; // metadata never arrives
          el.duration = duration;
          el.readyState = 1;
          if (el.onloadedmetadata) el.onloadedmetadata();
          el.dispatch("loadedmetadata");
        });
      },
    });
  }
  if (tag === "canvas") {
    el.width = 160; el.height = 120;
    el.getContext = () => ({ drawImage() {}, getImageData: () => ({ data: new Uint8ClampedArray(160 * 120 * 4).fill(128) }) });
  }
  return el;
}

/**
 * Build the page and run signed_search.js in it.
 * options: { status, examples, realtime (fake SignSeekRealtime or null), routes: { "METHOD /path": handler } }
 */
async function loadPage(options = {}) {
  const html = fs.readFileSync(path.join(STATIC, "index.html"), "utf8");
  const page = {
    durations: new Map(), requests: [], recorders: [], cameraRequests: [], tracks: [], clones: [], appCalls: [],
    observers: [], playFails: false, captureStream: null,
    // Recorder faults a test can switch on: "start" throws, "stop" throws, "silent" never fires onstop.
    recorderFault: options.recorderFault || null,
  };
  // Tell fake MutationObservers when an element's classes change.
  page._classChanged = (el) => {
    for (const o of page.observers) if (o.target === el) Promise.resolve().then(() => o.cb([{ target: el }]));
  };
  const byId = new Map();
  const chips = [];
  const tagRe = /<(\w+)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*\/?>/g;
  let m;
  while ((m = tagRe.exec(html))) {
    const [, tag, attrText] = m;
    const attr = {};
    attrText.replace(/([\w-]+)(?:="([^"]*)")?/g, (_, k, v) => { attr[k] = v === undefined ? true : v; return ""; });
    if (!attr.id && attr["data-example-query"] === undefined) continue;
    const el = makeElement(tag.toLowerCase(), page);
    if (attr.class) el.className = attr.class;
    if (attr.disabled) el.disabled = true;
    if (attr["data-example-query"] !== undefined) { el.dataset.exampleQuery = attr["data-example-query"]; chips.push(el); }
    if (attr.id) { el.id = attr.id; byId.set(attr.id, el); }
  }
  page.el = (id) => byId.get(id);
  page.chips = chips;

  // --- fake clock and timers
  let clock = 0;
  let seq = 0;
  const timers = new Map();
  const addTimer = (fn, ms, every) => { const id = ++seq; timers.set(id, { fn, at: clock + Math.max(0, ms || 0), every }); return id; };
  page.advance = async (ms, step = 100) => {
    const end = clock + ms;
    while (clock < end) {
      clock = Math.min(end, clock + step);
      for (const [id, t] of [...timers]) {
        if (!timers.has(id) || t.at > clock) continue;
        if (t.every) t.at = clock + t.every; else timers.delete(id);
        t.fn();
      }
      await flush(4);
    }
  };

  // --- camera and recorder
  class FakeMediaRecorder {
    constructor(stream, opts) { this.stream = stream; this.opts = opts; this.state = "inactive"; this.mimeType = "video/webm"; page.recorders.push(this); }
    start() {
      if (page.recorderFault === "start") throw new Error("NotSupportedError");
      this.state = "recording";
    }
    stop() {
      if (this.state === "inactive") throw new Error("not recording");
      if (page.recorderFault === "stop") throw new Error("InvalidStateError");
      this.state = "inactive";
      if (page.recorderFault === "silent") return; // a broken recorder that never reports back
      Promise.resolve().then(() => {
        if (this.ondataavailable) this.ondataavailable({ data: new Blob(["fake-recording"], { type: "video/webm" }) });
        if (this.onstop) this.onstop();
      });
    }
  }
  const getUserMedia = async (constraints) => {
    page.cameraRequests.push(constraints);
    if (options.cameraError) { const e = new Error("denied"); e.name = options.cameraError; throw e; }
    const track = {
      kind: "video", enabled: true, stopped: false, onended: null,
      stop() { this.stopped = true; },
      // A copy shares the camera but is switched on and off, and stopped, on its own.
      clone() {
        const copy = { kind: "video", enabled: this.enabled, stopped: false, cloneOf: this, enabledLog: [], stop() { this.stopped = true; } };
        let on = copy.enabled;
        Object.defineProperty(copy, "enabled", { get: () => on, set: (v) => { on = Boolean(v); copy.enabledLog.push(on); } });
        page.clones.push(copy);
        return copy;
      },
    };
    if (options.noTrackClone) delete track.clone;
    page.tracks.push(track);
    return { getTracks: () => [track], getVideoTracks: () => [track] };
  };

  // --- fetch
  const status = Object.assign({ live_api_configured: false, realtime_enabled: false, realtime_available: false }, options.status || {});
  const routes = Object.assign({
    "GET /api/status": () => ({ status: 200, body: status }),
    "GET /api/search/sign/examples": () => ({ status: 200, body: options.examples || [] }),
  }, options.routes || {});
  page.routes = routes;
  const fakeFetch = async (url, init = {}) => {
    const method = (init.method || "GET").toUpperCase();
    const u = String(url);
    const pathOnly = u.split("?")[0];
    const req = { method, url: u, path: pathOnly, headers: init.headers || {}, body: init.body, signal: init.signal };
    page.requests.push(req);
    const handler = routes[method + " " + pathOnly] || routes[method + " " + pathOnly.replace(/\/[^/]+$/, "/*")];
    if (!handler) return { ok: false, status: 404, json: async () => ({ detail: "Not found" }) };
    const out = await handler(req);
    if (init.signal && init.signal.aborted) { const e = new Error("aborted"); e.name = "AbortError"; throw e; }
    return { ok: out.status >= 200 && out.status < 300, status: out.status, json: async () => out.body };
  };
  class FakeFormData {
    constructor() { this.entries = []; }
    append(name, value, filename) { this.entries.push({ name, value, filename }); }
    get(name) { const e = this.entries.find((x) => x.name === name); return e ? e.value : null; }
  }

  // --- the bridge app.js would provide
  page.scopeVideoId = null;
  const app = {
    showExternalResults: (query, search, autoJump) => page.appCalls.push({ fn: "showExternalResults", query, search, autoJump }),
    runSearch: (query, autoJump) => page.appCalls.push({ fn: "runSearch", query, autoJump }),
    scopeVideoId: () => page.scopeVideoId,
    searchWholeLibrary: () => page.appCalls.push({ fn: "searchWholeLibrary" }),
    pausePlayer: () => page.appCalls.push({ fn: "pausePlayer" }),
    showToast: (msg) => page.appCalls.push({ fn: "showToast", msg }),
    refreshStatus: () => { page.statusRefreshes = (page.statusRefreshes || 0) + 1; },
  };

  let urlSeq = 0;
  const docListeners = new Map();
  const winListeners = new Map();
  const document = {
    activeElement: null,
    getElementById: (id) => byId.get(id) || null,
    createElement: (tag) => makeElement(tag, page),
    createTextNode: (text) => ({ textContent: String(text) }),
    querySelectorAll: (sel) => (sel === "[data-example-query]" ? chips : []),
    addEventListener: (name, fn) => { if (!docListeners.has(name)) docListeners.set(name, []); docListeners.get(name).push(fn); },
  };
  page.document = document;
  page.key = (key) => {
    const e = { key, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
    for (const fn of docListeners.get("keydown") || []) fn(e);
    return e;
  };
  page.window = (name) => { for (const fn of winListeners.get(name) || []) fn({}); };

  const sandbox = {
    document,
    navigator: { mediaDevices: { getUserMedia } },
    fetch: fakeFetch,
    FormData: FakeFormData,
    Blob,
    URL: { createObjectURL: (obj) => { const u = "blob:fake/" + ++urlSeq; page.durations.set(u, obj && obj.fakeDuration !== undefined ? obj.fakeDuration : 5); return u; }, revokeObjectURL() {} },
    URLSearchParams,
    AbortController,
    MediaRecorder: FakeMediaRecorder,
    MutationObserver: class { constructor(cb) { this.cb = cb; } observe(target) { page.observers.push({ target, cb: this.cb }); } },
    performance: { now: () => clock },
    setTimeout: (fn, ms) => addTimer(fn, ms, 0),
    clearTimeout: (id) => timers.delete(id),
    setInterval: (fn, ms) => addTimer(fn, ms, Math.max(1, ms)),
    clearInterval: (id) => timers.delete(id),
    addEventListener: (name, fn) => { if (!winListeners.has(name)) winListeners.set(name, []); winListeners.get(name).push(fn); },
    console,
    SignSeekApp: app,
  };
  sandbox.self = sandbox;
  sandbox.window = sandbox;
  if (options.realtime) sandbox.SignSeekRealtime = options.realtime;
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(STATIC, "signed_search.js"), "utf8"), sandbox, { filename: "signed_search.js" });
  page.api = sandbox.SignSeekSignedSearch;
  page.flush = flush;
  page.requestsTo = (method, p) => page.requests.filter((r) => r.method === method && r.path === p);
  page.file = (name, fakeDuration = 5) => { const b = new Blob(["clip-bytes"], { type: "video/mp4" }); b.name = name; b.fakeDuration = fakeDuration; return b; };
  await flush();
  return page;
}

/** A controllable stand-in for static/realtime_client.js. */
function fakeRealtime(behavior = {}) {
  const made = [];
  const sending = (track) => (track.relay ? track.relay.enabled : track.enabled);
  return {
    made,
    createVideoRelay(cameraStream) {
      const camera = cameraStream.getVideoTracks()[0];
      if (!camera.clone) return null;
      const relay = camera.clone();
      relay.enabled = false;
      relay.hasPicture = !behavior.noPicture;
      relay.track = { kind: "video", enabled: true, relay };
      relay.stream = { getVideoTracks: () => [relay.track] };
      return relay;
    },
    createRealtimeSession(deps, opts) {
      const session = {
        opts, calls: [], state: "idle",
        async connect(creds, track, stream) {
          session.calls.push("connect"); session.creds = creds; session.track = track; session.stream = stream;
          session.sendingAt = { connect: sending(track) }; // was the picture switched on at each step?
          if (behavior.connect) await behavior.connect(session);
          session.state = "ready";
          return { sessionId: "call_1" };
        },
        async start() {
          session.calls.push("start");
          session.sendingAt.start = sending(session.track);
          if (behavior.start) await behavior.start(session);
          session.state = "recognizing";
        },
        async stop() {
          session.calls.push("stop");
          session.sendingAt.stop = sending(session.track);
          if (behavior.stop) return behavior.stop(session);
          return { text: "Deaf culture", model: "iris.5.glance", confidence: 0.7, latencyMs: 1900, segments: [] };
        },
        async hangUp() { session.calls.push("hangUp"); session.state = "closed"; if (opts && opts.onState) opts.onState("closed"); },
      };
      made.push(session);
      return session;
    },
  };
}

module.exports = { loadPage, fakeRealtime, flush };
