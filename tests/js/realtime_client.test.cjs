// Contract tests for static/realtime_client.js against the documented Sign-Speak
// real-time flow. Everything is mocked: no network, no camera, no credit.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const Realtime = require(path.join(__dirname, "..", "..", "static", "realtime_client.js"));

const SECRET = "s8k_cs_test_client_secret";
const CALLS_URL = "https://api.sign-speak.com/v1/realtime/calls";
const CREDS = { client_secret: SECRET, calls_url: CALLS_URL, ice_servers: [{ urls: ["stun:stun.example.org:3478"] }] };

function makeHarness(overrides = {}) {
  const log = []; // order of peer-connection calls
  const requests = []; // fetch calls
  const timers = new Map();
  let timerId = 0;
  let clock = 1000;
  let idCounter = 0;
  const h = { log, requests, pcs: [] };

  class FakeChannel {
    constructor(label) { this.label = label; this.readyState = "open"; this.sent = []; this.onmessage = null; this.onclose = null; }
    send(data) { this.sent.push(JSON.parse(data)); }
    close() { this.readyState = "closed"; }
    emit(evt) { if (this.onmessage) this.onmessage({ data: typeof evt === "string" ? evt : JSON.stringify(evt) }); }
  }
  class FakePC {
    constructor(config) {
      this.config = config; this.closed = false; this.connectionState = "new";
      this.transceivers = []; this.localDescription = null; this.remoteDescription = null;
      h.pcs.push(this); h.pc = this;
    }
    createDataChannel(label) { log.push("createDataChannel:" + label); this.channel = new FakeChannel(label); h.channel = this.channel; return this.channel; }
    addTransceiver(kind) { log.push("addTransceiver:" + kind); this.transceivers.push({ mid: String(this.transceivers.length + 1), receiver: { track: { kind } } }); }
    addTrack(track, stream) { log.push("addTrack:" + track.kind); this.sentTrack = track; this.sentStream = stream; this.transceivers.push({ mid: String(this.transceivers.length + 1), receiver: { track: { kind: track.kind } } }); }
    getTransceivers() { return this.transceivers; }
    async createOffer() { log.push("createOffer"); return { type: "offer", sdp: "v=0 fake-offer" }; }
    async setLocalDescription(desc) { log.push("setLocalDescription"); this.localDescription = desc; }
    async setRemoteDescription(desc) { log.push("setRemoteDescription"); this.remoteDescription = desc; }
    close() { this.closed = true; log.push("pc.close"); }
  }

  const callResponse = overrides.callResponse || (() => ({
    status: 201,
    headers: { get: (name) => (name.toLowerCase() === "location" ? "/v1/realtime/calls/call_123" : null) },
    text: async () => "v=0 fake-answer",
    json: async () => ({}),
  }));
  const fetch = async (url, init = {}) => {
    requests.push({ url: String(url), method: init.method || "GET", headers: init.headers || {}, body: init.body, init });
    if (overrides.fetch) return overrides.fetch(url, init);
    if (init.method === "POST") return callResponse();
    return { status: 204, headers: { get: () => null }, text: async () => "", json: async () => ({}) };
  };

  h.advance = (ms) => {
    clock += ms;
    for (const [id, t] of [...timers]) {
      if (t.at <= clock) { timers.delete(id); t.fn(); }
    }
  };
  h.tick = () => new Promise((resolve) => setImmediate(resolve));
  h.pendingTimers = () => timers.size;
  h.callbacks = { states: [], deltas: [], waiting: [], usage: [], errors: [] };
  h.session = Realtime.createRealtimeSession(
    {
      RTCPeerConnection: FakePC,
      fetch,
      now: () => clock,
      setTimeout: (fn, ms) => { const id = ++timerId; timers.set(id, { fn, at: clock + ms }); return id; },
      clearTimeout: (id) => timers.delete(id),
      randomId: () => "evt_client_" + ++idCounter,
    },
    Object.assign({
      onState: (s) => h.callbacks.states.push(s),
      onDelta: (d) => h.callbacks.deltas.push(d),
      onWaiting: (q) => h.callbacks.waiting.push(q),
      onUsage: (u) => h.callbacks.usage.push(u),
      onError: (e) => h.callbacks.errors.push(e),
    }, overrides.options || {})
  );
  h.track = { kind: "video", id: "track-1" };
  h.stream = { id: "stream-1" };
  // Start connecting and let the offer/answer exchange finish. The connect promise is
  // kept in h.connecting (returning it from an async function would wait for admission).
  h.open = async () => {
    h.connecting = h.session.connect(CREDS, h.track, h.stream);
    h.connecting.catch(() => {});
    for (let i = 0; i < 6; i++) await h.tick();
  };
  h.connect = () => h.open().then(() => h.connecting); // for calls expected to fail
  h.admit = async () => {
    h.channel.emit({ type: "session.created", event_id: "evt_1", session: { id: "call_123" } });
    h.channel.emit({ type: "session.admitted", event_id: "evt_2", client_event_id: null, session: { id: "call_123", status: "active" } });
    await h.tick();
  };
  h.connected = async () => {
    await h.open();
    await h.admit();
    await h.connecting;
    return h;
  };
  return h;
}

test("opens the call exactly as documented: data channel, audio section, then video", async () => {
  const h = makeHarness();
  await h.open();
  const p = h.connecting;

  assert.deepEqual(h.log.slice(0, 5), [
    "createDataChannel:sign-speak-events",
    "addTransceiver:audio",
    "addTrack:video",
    "createOffer",
    "setLocalDescription",
  ]);
  assert.deepEqual(h.pc.config, { iceServers: CREDS.ice_servers });
  assert.equal(h.pc.sentTrack, h.track);
  assert.equal(h.pc.sentStream, h.stream);

  const offer = h.requests[0];
  assert.equal(offer.url, CALLS_URL);
  assert.equal(offer.method, "POST");
  assert.equal(offer.headers.Authorization, "Bearer " + SECRET);
  assert.equal(offer.headers["Content-Type"], "application/sdp");
  assert.equal(offer.body, "v=0 fake-offer");
  assert.deepEqual(h.pc.remoteDescription, { type: "answer", sdp: "v=0 fake-answer" });

  // Nothing is sent on the data channel until the session is admitted.
  assert.deepEqual(h.channel.sent, []);
  assert.equal(h.session.state, "connecting");
  await h.admit();
  assert.deepEqual(await p, { sessionId: "call_123" });
  assert.equal(h.session.state, "ready");
  assert.equal(h.pendingTimers(), 0);
});

test("reports the waiting room and only becomes ready on session.admitted", async () => {
  const h = makeHarness();
  await h.open();
  const p = h.connecting;
  h.channel.emit({ type: "session.created", session: { id: "call_123" } });
  h.channel.emit({ type: "session.waiting", queue_position: 2 });
  h.channel.emit({ type: "session.waiting", queue_position: null });
  assert.equal(h.session.state, "waiting");
  assert.deepEqual(h.callbacks.waiting, [2, null]);
  await assert.rejects(h.session.start(), { code: "not_ready" });
  assert.deepEqual(h.channel.sent, []);
  await h.admit();
  await p;
  assert.deepEqual(h.callbacks.states, ["connecting", "waiting", "ready"]);
});

test("full utterance: slr.start, interim deltas, slr.stop, final text and measured latency", async () => {
  const h = await makeHarness().connected();

  const started = h.session.start();
  assert.deepEqual(h.channel.sent, [{ event_id: "evt_client_1", type: "slr.start" }]);
  h.channel.emit({ type: "slr.started", client_event_id: "evt_client_1" });
  await started;
  assert.equal(h.session.state, "recognizing");

  h.advance(1500);
  h.channel.emit({ type: "slr.transcript.delta", item_id: "item_1", model: "iris.5.glimpse", text: "Deaf" });
  h.channel.emit({ type: "slr.transcript.delta", item_id: "item_1", model: "iris.5.glimpse", text: "Deaf culture" });
  assert.deepEqual(h.callbacks.deltas.map((d) => d.text), ["Deaf", "Deaf culture"]);
  assert.equal(h.session.interimText, "Deaf culture");

  h.advance(2500);
  const done = h.session.stop();
  assert.deepEqual(h.channel.sent[1], { event_id: "evt_client_2", type: "slr.stop" });
  assert.equal(h.session.state, "finalizing");
  h.channel.emit({ type: "slr.stopped", client_event_id: "evt_client_2" });
  h.advance(1910); // server takes 1.91 s to answer
  h.channel.emit({ type: "usage.update", usage: { input_seconds: 4.0 } });
  h.channel.emit({
    type: "slr.transcript.done", item_id: "item_1", model: "iris.5.glance", text: " Deaf culture and schools ",
    segments: [{ id: "seg_1", start: 0.6, end: 2.4, text: "Deaf culture and schools" }], confidence: 0.65,
  });
  const result = await done;
  assert.equal(result.text, "Deaf culture and schools");
  assert.equal(result.model, "iris.5.glance");
  assert.equal(result.confidence, 0.65);
  assert.equal(result.itemId, "item_1");
  assert.equal(result.latencyMs, 1910); // slr.stop sent -> slr.transcript.done received
  assert.equal(result.utteranceMs, 4000);
  assert.equal(result.inputSeconds, 4.0);
  assert.equal(result.segments[0].id, "seg_1");
  assert.equal(h.session.state, "ready");
  assert.deepEqual(h.callbacks.usage, [4.0]);
  assert.equal(h.pendingTimers(), 0);
});

test("every event sent has a type and a unique event_id", async () => {
  const h = await makeHarness().connected();
  const s = h.session.start();
  h.channel.emit({ type: "slr.started" });
  await s;
  const d = h.session.stop();
  h.channel.emit({ type: "slr.transcript.done", text: "one" });
  await d;
  const s2 = h.session.start();
  h.channel.emit({ type: "slr.started" });
  await s2;
  const ids = h.channel.sent.map((e) => e.event_id);
  assert.equal(new Set(ids).size, ids.length);
  assert.ok(h.channel.sent.every((e) => typeof e.type === "string" && e.event_id));
  assert.deepEqual(h.channel.sent.map((e) => e.type), ["slr.start", "slr.stop", "slr.start"]);
});

test("hang up sends DELETE to the call URL with the client secret, then closes", async () => {
  const h = await makeHarness().connected();
  await h.session.hangUp();
  const del = h.requests.find((r) => r.method === "DELETE");
  assert.equal(del.url, "https://api.sign-speak.com/v1/realtime/calls/call_123");
  assert.equal(del.headers.Authorization, "Bearer " + SECRET);
  assert.equal(h.pc.closed, true);
  assert.equal(h.session.state, "closed");
  const count = h.requests.length;
  await h.session.hangUp(); // idempotent
  assert.equal(h.requests.length, count);
  await assert.rejects(h.session.start(), { code: "not_ready" });
});

test("hang up during an utterance cancels it and ignores a late result", async () => {
  const h = await makeHarness().connected();
  const s = h.session.start();
  h.channel.emit({ type: "slr.started" });
  await s;
  const done = h.session.stop();
  const outcome = assert.rejects(done, { code: "hung_up" });
  await h.session.hangUp();
  await outcome;
  h.channel.emit({ type: "slr.transcript.done", text: "late" }); // channel handlers are detached
  assert.equal(h.pendingTimers(), 0);
});

test("trickles ICE candidates with PATCH as an SDP fragment after the call URL is known", async () => {
  const h = makeHarness();
  const p = h.session.connect(CREDS, h.track, h.stream);
  await h.tick();
  // A candidate found before the answer arrives is held back.
  h.pc.onicecandidate({ candidate: { candidate: "candidate:1 1 udp 2122260223 192.0.2.1 54400 typ host", sdpMid: "1" } });
  assert.equal(h.requests.filter((r) => r.method === "PATCH").length, 0);
  for (let i = 0; i < 6; i++) await h.tick();
  h.pc.onicecandidate({ candidate: { candidate: "candidate:2 1 udp 1686052607 198.51.100.7 54401 typ srflx", sdpMid: "2" } });
  h.pc.onicecandidate({ candidate: null });
  await h.tick();

  const patches = h.requests.filter((r) => r.method === "PATCH");
  assert.equal(patches.length, 3);
  for (const patch of patches) {
    assert.equal(patch.url, "https://api.sign-speak.com/v1/realtime/calls/call_123");
    assert.equal(patch.headers.Authorization, "Bearer " + SECRET);
    assert.equal(patch.headers["Content-Type"], "application/trickle-ice-sdpfrag");
  }
  assert.equal(patches[0].body,
    "m=audio 9 UDP/TLS/RTP/SAVPF 0\r\na=mid:1\r\na=candidate:1 1 udp 2122260223 192.0.2.1 54400 typ host\r\n");
  assert.equal(patches[1].body,
    "m=video 9 UDP/TLS/RTP/SAVPF 0\r\na=mid:2\r\na=candidate:2 1 udp 1686052607 198.51.100.7 54401 typ srflx\r\n");
  assert.equal(patches[2].body, "a=end-of-candidates\r\n");
  await h.admit();
  await p;
});

test("buildTrickleFragment groups by mid and defaults unknown sections to audio", () => {
  const body = Realtime.buildTrickleFragment(
    [
      { candidate: "candidate:1 host", sdpMid: "0" },
      { candidate: "candidate:2 host", sdpMid: "2" },
      { candidate: "candidate:3 host", sdpMid: "0" },
      { candidate: "", sdpMid: "0" },
    ],
    (mid) => (mid === "2" ? "video" : null)
  );
  assert.equal(body, [
    "m=audio 9 UDP/TLS/RTP/SAVPF 0", "a=mid:0", "a=candidate:1 host", "a=candidate:3 host",
    "m=video 9 UDP/TLS/RTP/SAVPF 0", "a=mid:2", "a=candidate:2 host",
    "a=end-of-candidates", "",
  ].join("\r\n"));
  assert.equal(Realtime.buildTrickleFragment([], null), null);
});

test("a rejected call surfaces the API error code and never the secret", async () => {
  const h = makeHarness({
    callResponse: () => ({
      status: 401, headers: { get: () => null }, text: async () => "",
      json: async () => ({ error: { code: "invalid_api_key", message: "The client secret is unknown, expired or already used." } }),
    }),
  });
  await assert.rejects(h.connect(), (err) => {
    assert.equal(err.name, "RealtimeError");
    assert.equal(err.code, "invalid_api_key");
    assert.equal(err.stage, "call");
    assert.ok(!err.message.includes(SECRET));
    return true;
  });
  assert.equal(h.pc.closed, true);
  assert.equal(h.session.state, "closed");
  assert.equal(h.requests.filter((r) => r.method === "DELETE").length, 0); // no call URL was issued
  assert.equal(h.pendingTimers(), 0);
});

test("a network failure while opening the call is reported and cleaned up", async () => {
  const h = makeHarness({ fetch: async () => { throw new TypeError("Failed to fetch " + SECRET); } });
  await assert.rejects(h.connect(), (err) => {
    assert.equal(err.code, "connect_failed");
    assert.ok(!err.message.includes(SECRET));
    return true;
  });
  assert.equal(h.pc.closed, true);
  assert.equal(h.pendingTimers(), 0);
});

test("admission timeout hangs up so the caller can fall back to a recording", async () => {
  const h = makeHarness({ options: { admitTimeoutMs: 8000 } });
  await h.open();
  const p = h.connecting;
  h.channel.emit({ type: "session.waiting", queue_position: 5 });
  h.advance(7999);
  assert.equal(h.session.state, "waiting");
  h.advance(1);
  await assert.rejects(p, { code: "admit_timeout" });
  assert.equal(h.pc.closed, true);
  assert.equal(h.requests.filter((r) => r.method === "DELETE").length, 1);
  assert.equal(h.session.state, "closed");
});

test("final-result timeout rejects stop()", async () => {
  const h = await makeHarness({ options: { finalTimeoutMs: 6000 } }).connected();
  const s = h.session.start();
  h.channel.emit({ type: "slr.started" });
  await s;
  const done = h.session.stop();
  const outcome = assert.rejects(done, { code: "final_timeout" });
  h.advance(6000);
  await outcome;
  await h.session.hangUp();
  assert.equal(h.pc.closed, true);
});

test("slr.start that is never acknowledged times out", async () => {
  const h = await makeHarness({ options: { startAckTimeoutMs: 3000 } }).connected();
  const s = h.session.start();
  const outcome = assert.rejects(s, { code: "start_timeout" });
  h.advance(3000);
  await outcome;
});

test("a fatal error event ends the session and rejects the pending result", async () => {
  const h = await makeHarness().connected();
  const s = h.session.start();
  h.channel.emit({ type: "slr.started" });
  await s;
  const done = h.session.stop();
  const outcome = assert.rejects(done, (err) => err.code === "insufficient_credits" && err.fatal === true);
  h.channel.emit({ type: "error", fatal: true, error: { code: "insufficient_credits", message: "No credits left." } });
  h.channel.emit({ type: "session.ended", reason: "quota_exceeded" });
  await outcome;
  assert.equal(h.session.state, "closed");
  assert.equal(h.pc.closed, true);
  assert.equal(h.pendingTimers(), 0);
  assert.deepEqual(h.callbacks.errors, []); // delivered through the rejected promise, not twice
});

test("a fatal error with nothing pending is delivered to onError", async () => {
  const h = await makeHarness().connected();
  h.channel.emit({ type: "error", fatal: true, error: { code: "session_expired", message: "Time limit." } });
  assert.equal(h.callbacks.errors.length, 1);
  assert.equal(h.callbacks.errors[0].code, "session_expired");
  assert.equal(h.session.state, "closed");
});

test("a non-fatal error for slr.start rejects start and keeps the session usable", async () => {
  const h = await makeHarness().connected();
  const s = h.session.start();
  const outcome = assert.rejects(s, (err) => err.code === "session_waiting" && err.fatal === false);
  h.channel.emit({ type: "error", fatal: false, client_event_id: "evt_client_1", error: { code: "session_waiting", message: "Wait." } });
  await outcome;
  assert.equal(h.session.state, "ready");
  assert.equal(h.pc.closed, false);
  h.channel.emit({ type: "error", error: { code: "invalid_event", message: "Not JSON." } });
  assert.equal(h.callbacks.errors.length, 1);
  assert.equal(h.session.state, "ready");
});

test("session.ended, a failed peer connection and a closed channel all end the session", async () => {
  const a = await makeHarness().connected();
  a.channel.emit({ type: "session.ended", reason: "worker_error" });
  assert.equal(a.session.state, "closed");
  assert.equal(a.session.endedReason, "worker_error");

  const b = await makeHarness().connected();
  b.pc.connectionState = "failed";
  b.pc.onconnectionstatechange();
  assert.equal(b.session.state, "closed");
  assert.equal(b.callbacks.errors[0].code, "connection_failed");

  const c = await makeHarness().connected();
  c.channel.onclose();
  assert.equal(c.session.state, "closed");
  assert.equal(c.callbacks.errors[0].code, "channel_closed");
});

test("malformed and unknown events are ignored", async () => {
  const h = await makeHarness().connected();
  h.channel.emit("not json");
  h.channel.emit({ type: "something.new", data: 1 });
  h.channel.emit({ type: "slr.transcript.done", text: "unexpected" }); // no stop pending
  h.channel.emit({ type: "slr.transcript.delta", text: "ignored while idle" });
  assert.equal(h.session.state, "ready");
  assert.deepEqual(h.callbacks.deltas, []);
  assert.deepEqual(h.callbacks.errors, []);
});

test("a session cannot be reused and bad inputs are refused before any request", async () => {
  const h = await makeHarness().connected();
  await assert.rejects(h.session.connect(CREDS, h.track, h.stream), { code: "already_used" });

  const noTrack = makeHarness();
  await assert.rejects(noTrack.session.connect(CREDS, null, null), { code: "no_video" });
  assert.equal(noTrack.requests.length, 0);

  const noCreds = makeHarness();
  await assert.rejects(noCreds.session.connect({ calls_url: CALLS_URL }, noCreds.track, noCreds.stream), { code: "bad_credentials" });
  assert.equal(noCreds.requests.length, 0);
});

test("hang up while the offer is in flight does not continue the call", async () => {
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const h = makeHarness({
    fetch: async (url, init) => {
      if (init.method === "POST") {
        await gate;
        return { status: 201, headers: { get: () => "/v1/realtime/calls/call_9" }, text: async () => "v=0 answer", json: async () => ({}) };
      }
      return { status: 204, headers: { get: () => null }, text: async () => "" };
    },
  });
  const p = h.session.connect(CREDS, h.track, h.stream);
  const outcome = assert.rejects(p, { code: "hung_up" });
  for (let i = 0; i < 4; i++) await h.tick();
  await h.session.hangUp();
  await outcome; // connect() ends at once; it does not wait for the offer to answer
  assert.equal(h.requests.filter((r) => r.method === "DELETE").length, 0); // no call URL is known yet
  release();
  for (let i = 0; i < 4; i++) await h.tick();
  assert.equal(h.pc.remoteDescription, null);
  assert.equal(h.pc.closed, true);
  // Sign-Speak created the call anyway: it is ended, so it does not hold a live session slot.
  const [del] = h.requests.filter((r) => r.method === "DELETE");
  assert.equal(del.url, "https://api.sign-speak.com/v1/realtime/calls/call_9");
  assert.equal(del.headers.Authorization, "Bearer " + SECRET);
  assert.equal(h.pendingTimers(), 0);
});

// ------------------------------------------------------------------ stalled requests
const never = () => new Promise(() => {});
const created = (location = "/v1/realtime/calls/call_123", text = async () => "v=0 fake-answer") =>
  ({ status: 201, headers: { get: (name) => (name.toLowerCase() === "location" ? location : null) }, text, json: async () => ({}) });
const noContent = () => ({ status: 204, headers: { get: () => null }, text: async () => "", json: async () => ({}) });

test("an offer that never answers is cut off by the admission timeout, then aborted", async () => {
  const h = makeHarness({
    options: { admitTimeoutMs: 8000, cleanupTimeoutMs: 3000 },
    fetch: (url, init) => (init.method === "POST" ? never() : Promise.resolve(noContent())),
  });
  await h.open();
  const p = h.connecting;
  assert.equal(h.session.state, "connecting");
  h.advance(7999);
  for (let i = 0; i < 3; i++) await h.tick();
  assert.equal(h.session.state, "connecting");
  h.advance(1);
  await assert.rejects(p, { code: "admit_timeout", stage: "admission" }); // the caller can now fall back
  assert.equal(h.session.state, "closed");
  assert.equal(h.pc.closed, true);
  const post = h.requests.find((r) => r.method === "POST");
  assert.equal(post.init.signal.aborted, false); // a late answer is still watched for a short while
  h.advance(3000);
  assert.equal(post.init.signal.aborted, true);
  assert.equal(h.pendingTimers(), 0);
});

test("a call created after the timeout is ended, so it does not hold a session slot", async () => {
  let release;
  const h = makeHarness({
    options: { admitTimeoutMs: 5000 },
    fetch: (url, init) => (init.method === "POST"
      ? new Promise((resolve) => { release = () => resolve(created("/v1/realtime/calls/call_late")); })
      : Promise.resolve(noContent())),
  });
  await h.open();
  h.advance(5000);
  await assert.rejects(h.connecting, { code: "admit_timeout" });
  assert.equal(h.requests.filter((r) => r.method === "DELETE").length, 0);
  release();
  for (let i = 0; i < 4; i++) await h.tick();
  const [del] = h.requests.filter((r) => r.method === "DELETE");
  assert.equal(del.url, "https://api.sign-speak.com/v1/realtime/calls/call_late");
  assert.equal(h.pc.remoteDescription, null);
  assert.equal(h.pendingTimers(), 0);
});

test("an answer body that never arrives is cut off too, and the call is ended", async () => {
  const h = makeHarness({ options: { admitTimeoutMs: 6000 }, callResponse: () => created("/v1/realtime/calls/call_123", never) });
  await h.open();
  h.advance(6000);
  await assert.rejects(h.connecting, { code: "admit_timeout" });
  assert.equal(h.pc.remoteDescription, null);
  assert.equal(h.requests.filter((r) => r.method === "DELETE").length, 1);
  assert.equal(h.session.state, "closed");
});

test("a hang-up DELETE that never answers does not hold up the caller", async () => {
  const h = makeHarness({
    options: { admitTimeoutMs: 8000, cleanupTimeoutMs: 3000 },
    fetch: (url, init) => (init.method === "DELETE" ? never() : Promise.resolve(init.method === "POST" ? created() : noContent())),
  });
  await h.open();
  h.advance(8000);
  await assert.rejects(h.connecting, { code: "admit_timeout" }); // not held up by the stalled DELETE
  const del = h.requests.find((r) => r.method === "DELETE");
  assert.equal(del.init.signal.aborted, false);
  h.advance(3000);
  assert.equal(del.init.signal.aborted, true);
  assert.equal(h.pendingTimers(), 0);

  // An explicit hangUp() waits for the DELETE, but only for the cleanup window.
  const b = await makeHarness({
    options: { cleanupTimeoutMs: 3000 },
    fetch: (url, init) => (init.method === "DELETE" ? never() : Promise.resolve(init.method === "POST" ? created() : noContent())),
  }).connected();
  let done = false;
  const hung = b.session.hangUp().then(() => { done = true; });
  for (let i = 0; i < 3; i++) await b.tick();
  assert.equal(done, false);
  assert.equal(b.session.state, "closed"); // closed locally straight away
  b.advance(3000);
  await hung;
  assert.equal(b.pendingTimers(), 0);
});

// ------------------------------------------------------------------ where the client secret may go
test("the client secret is never sent to a call URL outside the Sign-Speak API", async () => {
  for (const location of ["https://evil.example/v1/realtime/calls/call_1", "//evil.example/call_1", "http://api.sign-speak.com/v1/realtime/calls/call_1"]) {
    const h = makeHarness({ callResponse: () => created(location) });
    await h.open();
    h.pc.onicecandidate({ candidate: { candidate: "candidate:1 1 udp 1 192.0.2.1 5 typ host", sdpMid: "1" } });
    await h.admit();
    await h.connecting; // the call itself still works
    await h.session.hangUp();
    for (let i = 0; i < 3; i++) await h.tick();
    assert.deepEqual(h.requests.map((r) => r.method), ["POST"], location); // no PATCH or DELETE anywhere
    assert.ok(h.requests.every((r) => r.url === CALLS_URL));
    assert.equal(h.pc.closed, true); // closing the peer connection ends the session
  }
});

test("trustedCallUrl accepts the API's own origin and sibling Sign-Speak hosts only", () => {
  const ok = Realtime.trustedCallUrl;
  assert.equal(ok("/v1/realtime/calls/call_1", CALLS_URL), "https://api.sign-speak.com/v1/realtime/calls/call_1");
  assert.equal(ok("https://api.sign-speak.com/v1/realtime/calls/call_1", CALLS_URL), "https://api.sign-speak.com/v1/realtime/calls/call_1");
  assert.equal(ok("https://rt-7.sign-speak.com/v1/realtime/calls/call_1", CALLS_URL), "https://rt-7.sign-speak.com/v1/realtime/calls/call_1");
  for (const bad of [
    null, "", "https://evil.example/call_1", "https://sign-speak.com.evil.example/call_1", "https://evilsign-speak.com/call_1",
    "http://rt-7.sign-speak.com/call_1", "https://user:pw@api.sign-speak.com/call_1", "javascript:alert(1)", "https://sign-speak.com/call_1",
  ]) {
    assert.equal(ok(bad, CALLS_URL), null, String(bad));
  }
  // A local or two-label API host only trusts itself.
  assert.equal(ok("/calls/1", "http://localhost:9000/v1/realtime/calls"), "http://localhost:9000/calls/1");
  assert.equal(ok("http://other:9000/calls/1", "http://localhost:9000/v1/realtime/calls"), null);
  assert.equal(ok("https://b.example.com/calls/1", "https://example.com/v1/realtime/calls"), null);
  assert.equal(ok("https://10.0.0.9/calls/1", "https://10.0.0.8/v1/realtime/calls"), null);
  assert.equal(ok("/calls/1", "not a url"), null);
});

test("the module never writes to the console", async () => {
  const original = { log: console.log, warn: console.warn, error: console.error, info: console.info, debug: console.debug };
  const printed = [];
  for (const k of Object.keys(original)) console[k] = (...args) => printed.push(args.join(" "));
  try {
    const h = await makeHarness().connected();
    h.channel.emit({ type: "error", fatal: true, error: { code: "internal_error", message: "boom" } });
    const bad = makeHarness({ fetch: async () => { throw new Error("down"); } });
    await assert.rejects(bad.connect());
  } finally {
    Object.assign(console, original);
  }
  assert.deepEqual(printed, []);
});

test("the video relay sends only a placeholder until opened, and the camera only while open", () => {
  const drawn = [];
  const out = { stopped: false, stop() { this.stopped = true; } };
  const canvas = {
    width: 0, height: 0,
    getContext: () => ({
      drawImage: (src) => drawn.push(src === video ? "camera" : "other"),
      fillRect: (x, y, w) => { if (w === canvas.width) drawn.push("placeholder"); },
    }),
    captureStream: () => ({ getVideoTracks: () => [out] }),
  };
  const video = { videoWidth: 1280, play: () => Promise.resolve() };
  let tick = null;
  const camera = { getVideoTracks: () => [{ getSettings: () => ({ width: 1280, height: 720 }) }] };
  const relay = Realtime.createVideoRelay(camera, {
    document: { createElement: (tag) => (tag === "canvas" ? canvas : video) },
    setInterval: (fn) => { tick = fn; return 1; },
    clearInterval: () => { tick = null; },
  });
  assert.equal(relay.track, out);
  assert.equal(relay.hasPicture, true);
  assert.equal(canvas.width, 640);
  assert.equal(canvas.height, 360);
  tick();
  assert.ok(!drawn.includes("camera"));
  relay.enabled = true;
  assert.equal(drawn.at(-1), "camera");
  relay.enabled = false;
  tick();
  assert.equal(drawn.at(-1), "placeholder");
  relay.stop();
  relay.enabled = true;
  assert.equal(relay.enabled, false);
  assert.equal(out.stopped, true);
  assert.equal(tick, null);
  assert.equal(video.srcObject, null);
  assert.equal(Realtime.createVideoRelay(camera, { document: { createElement: () => ({}) } }), null);
});
