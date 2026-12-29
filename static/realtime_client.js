/*
 * Sign-Speak real-time (WebRTC) client for signed search.
 *
 * Follows the documented session flow (docs.sign-speak.com/guides/realtime):
 *   1. The server mints a one-session client secret; this module only ever sees that.
 *   2. Create the "sign-speak-events" data channel, add an audio section, then the video track.
 *   3. POST the SDP offer to /realtime/calls; trickle ICE candidates with PATCH.
 *   4. Wait for session.admitted, then slr.start ... slr.stop.
 *   5. Interim text arrives as slr.transcript.delta, the final text as slr.transcript.done.
 *   6. Hang up with DELETE on the call URL and close the peer connection.
 *
 * No DOM access and no globals are required: RTCPeerConnection, fetch, timers and the
 * clock are injected, so the protocol can be tested in Node with mocks.
 * The client secret is never logged or put into error messages.
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.SignSeekRealtime = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const EVENTS_CHANNEL = "sign-speak-events";
  const DEFAULTS = {
    admitTimeoutMs: 20000, // offer sent -> session.admitted ("a few seconds even when nothing is waiting")
    startAckTimeoutMs: 5000, // slr.start -> slr.started
    finalTimeoutMs: 20000, // slr.stop -> slr.transcript.done
    cleanupTimeoutMs: 4000, // longest a hang-up DELETE (or an abandoned offer) may stay open
  };

  class RealtimeError extends Error {
    constructor(message, info) {
      super(message);
      this.name = "RealtimeError";
      this.code = (info && info.code) || "realtime_error";
      this.stage = (info && info.stage) || null;
      this.fatal = !info || info.fatal !== false;
    }
  }

  /**
   * Build an RFC 8840 SDP fragment for the candidates gathered so far, as the
   * Sign-Speak guide shows: an m= line and a=mid per media section, then its candidates.
   * A null candidate (or an empty candidate string) means gathering is done.
   * Returns null when there is nothing to send.
   */
  function buildTrickleFragment(candidates, kindForMid) {
    if (!candidates || !candidates.length) return null;
    const byMid = new Map();
    let done = false;
    for (const c of candidates) {
      if (!c || !c.candidate) { done = true; continue; }
      if (!byMid.has(c.sdpMid)) byMid.set(c.sdpMid, []);
      byMid.get(c.sdpMid).push("a=" + c.candidate);
    }
    const lines = [];
    for (const [mid, list] of byMid) {
      const kind = (kindForMid && kindForMid(mid)) || "audio";
      lines.push("m=" + kind + " 9 UDP/TLS/RTP/SAVPF 0", "a=mid:" + mid, ...list);
    }
    if (done) lines.push("a=end-of-candidates");
    if (!lines.length) return null;
    return lines.join("\r\n") + "\r\n";
  }

  function defaultRandomId() {
    const c = typeof crypto !== "undefined" ? crypto : null;
    if (c && typeof c.randomUUID === "function") return c.randomUUID();
    return "evt_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 12);
  }

  /**
   * Resolve the call URL from the Location header, and only trust it if it stays with
   * the API that issued the call: the same origin as the calls URL, or an https host
   * under the same parent domain (a call may live on another Sign-Speak host).
   * The client secret is sent to this URL, so anything else is refused (returns null).
   */
  function trustedCallUrl(location, callsUrl) {
    if (!location || typeof location !== "string") return null;
    let base;
    let url;
    try {
      base = new URL(callsUrl);
      url = new URL(location, base);
    } catch (_) {
      return null;
    }
    if (url.username || url.password) return null;
    if (url.origin === base.origin) return url.href;
    if (url.protocol !== "https:" || base.protocol !== "https:") return null;
    const labels = base.hostname.split(".");
    if (labels.length < 3 || /^[\d.]+$/.test(base.hostname)) return null;
    const parent = "." + labels.slice(1).join(".");
    return url.hostname.endsWith(parent) ? url.href : null;
  }

  function errorFromEvent(evt, stage) {
    const body = (evt && evt.error) || {};
    const code = body.code || evt.code || "error";
    const message = body.message || evt.message || "Sign-Speak reported an error.";
    return new RealtimeError(message + " (" + code + ")", { code, stage, fatal: evt.fatal === true });
  }

  /**
   * Create one real-time session. One session is one WebRTC call and one client secret.
   *
   * deps: { RTCPeerConnection, fetch, now, setTimeout, clearTimeout, randomId, AbortController }
   * options: timeouts (see DEFAULTS) and callbacks:
   *   onState(state), onWaiting(queuePosition), onDelta({text, itemId, segments}),
   *   onUsage(inputSeconds), onError(RealtimeError)  // errors not tied to a pending call
   */
  function createRealtimeSession(deps, options) {
    const d = deps || {};
    const g = typeof globalThis !== "undefined" ? globalThis : {};
    const PeerConnection = d.RTCPeerConnection || g.RTCPeerConnection;
    const doFetch = d.fetch || (g.fetch ? g.fetch.bind(g) : null);
    const now = d.now || (() => (g.performance && g.performance.now ? g.performance.now() : Date.now()));
    const setT = d.setTimeout || ((fn, ms) => setTimeout(fn, ms));
    const clearT = d.clearTimeout || ((id) => clearTimeout(id));
    const randomId = d.randomId || defaultRandomId;
    const Abort = d.AbortController || g.AbortController || null;
    const opts = Object.assign({}, DEFAULTS, options || {});

    let state = "idle"; // idle | connecting | waiting | ready | recognizing | finalizing | closed
    let pc = null;
    let channel = null;
    let callUrl = null;
    let clientSecret = null;
    let sessionId = null;
    let endedReason = null;
    let inputSeconds = null;
    const pendingCandidates = [];

    let admit = null; // { resolve, reject, timer }
    let startAck = null; // { resolve, reject, timer, eventId }
    let final = null; // { resolve, reject, timer, eventId, sentAt }
    let startedAt = null;
    let lastDelta = "";
    let offerAbort = null; // aborts the offer request if it is abandoned and never answers

    function setState(next) {
      if (state === next) return;
      state = next;
      if (opts.onState) { try { opts.onState(next); } catch (_) { /* UI callback errors must not break the session */ } }
    }
    function notify(name, value) {
      if (typeof opts[name] === "function") { try { opts[name](value); } catch (_) { /* ignore */ } }
    }
    function settle(slot, method, value) {
      if (!slot) return;
      if (slot.timer !== undefined && slot.timer !== null) clearT(slot.timer);
      slot[method](value);
    }
    function failAll(err) {
      const a = admit, s = startAck, f = final;
      admit = startAck = final = null;
      settle(a, "reject", err);
      settle(s, "reject", err);
      settle(f, "reject", err);
    }
    function authHeaders(extra) {
      return Object.assign({ Authorization: "Bearer " + clientSecret }, extra || {});
    }

    function trickle() {
      if (!callUrl || !pendingCandidates.length) return;
      const body = buildTrickleFragment(pendingCandidates.splice(0), (mid) => {
        const t = pc && pc.getTransceivers ? pc.getTransceivers().find((x) => x.mid === mid) : null;
        return t && t.receiver && t.receiver.track ? t.receiver.track.kind : null;
      });
      if (!body) return;
      // Best effort: a failed PATCH only loses some candidates.
      Promise.resolve()
        .then(() => doFetch(callUrl, {
          method: "PATCH",
          headers: authHeaders({ "Content-Type": "application/trickle-ice-sdpfrag" }),
          body,
        }))
        .catch(() => {});
    }

    function closeLocal() {
      if (channel) {
        channel.onmessage = null;
        channel.onclose = null;
        try { channel.close(); } catch (_) { /* already closed */ }
      }
      if (pc) {
        pc.onicecandidate = null;
        pc.onconnectionstatechange = null;
        try { pc.close(); } catch (_) { /* already closed */ }
      }
      setState("closed");
    }

    function fatal(err) {
      if (state === "closed") return;
      const hadWaiter = Boolean(admit || startAck || final);
      failAll(err);
      closeLocal();
      if (!hadWaiter) notify("onError", err);
    }

    function send(event) {
      if (!channel || channel.readyState !== "open") {
        throw new RealtimeError("The real-time connection is not open.", { code: "channel_not_open" });
      }
      const eventId = randomId();
      channel.send(JSON.stringify(Object.assign({ event_id: eventId }, event)));
      return eventId;
    }

    function handleEvent(evt) {
      if (!evt || typeof evt !== "object" || state === "closed") return;
      switch (evt.type) {
        case "session.created":
          sessionId = (evt.session && evt.session.id) || sessionId;
          break;
        case "session.waiting":
          if (state === "connecting") setState("waiting");
          notify("onWaiting", evt.queue_position === undefined ? null : evt.queue_position);
          break;
        case "session.admitted": {
          sessionId = (evt.session && evt.session.id) || sessionId;
          if (state === "connecting" || state === "waiting") setState("ready");
          const a = admit;
          admit = null;
          settle(a, "resolve", { sessionId });
          break;
        }
        case "slr.started": {
          const s = startAck;
          startAck = null;
          settle(s, "resolve", undefined);
          break;
        }
        case "slr.stopped":
          break;
        case "slr.transcript.delta":
          if (state === "recognizing" || state === "finalizing") {
            lastDelta = typeof evt.text === "string" ? evt.text : lastDelta;
            notify("onDelta", { text: lastDelta, itemId: evt.item_id || null, segments: evt.segments || [] });
          }
          break;
        case "slr.transcript.done": {
          if (!final) break; // not waiting for a result (for example after a cancel)
          const f = final;
          final = null;
          setState("ready");
          settle(f, "resolve", {
            text: typeof evt.text === "string" ? evt.text.trim() : "",
            confidence: typeof evt.confidence === "number" ? evt.confidence : null,
            model: evt.model || null,
            segments: evt.segments || [],
            itemId: evt.item_id || null,
            latencyMs: Math.max(0, now() - f.sentAt),
            utteranceMs: startedAt === null ? null : Math.max(0, f.sentAt - startedAt),
            inputSeconds,
            sessionId,
          });
          break;
        }
        case "usage.update":
          if (evt.usage && typeof evt.usage.input_seconds === "number") {
            inputSeconds = evt.usage.input_seconds;
            notify("onUsage", inputSeconds);
          }
          break;
        case "session.ended":
          endedReason = evt.reason || "ended";
          fatal(new RealtimeError("The real-time session ended (" + endedReason + ").", { code: endedReason, stage: "session" }));
          break;
        case "error": {
          const err = errorFromEvent(evt, state);
          if (err.fatal) { fatal(err); break; }
          const id = evt.client_event_id;
          if (startAck && (!id || id === startAck.eventId)) {
            const s = startAck;
            startAck = null;
            if (state === "recognizing") setState("ready");
            settle(s, "reject", err);
          } else if (final && id && id === final.eventId) {
            const f = final;
            final = null;
            setState("ready");
            settle(f, "reject", err);
          } else {
            notify("onError", err);
          }
          break;
        }
        default:
          break; // Unknown events are ignored so new server events don't break the page.
      }
    }

    function waitFor(slotSetter, ms, timeoutError) {
      return new Promise((resolve, reject) => {
        const slot = { resolve, reject, timer: null };
        slot.timer = setT(() => {
          slotSetter(null, slot);
          reject(timeoutError());
        }, ms);
        slotSetter(slot, null);
      });
    }

    /**
     * Open the call and resolve once the session is admitted.
     * creds: { client_secret, calls_url, ice_servers } from this app's server.
     */
    async function connect(creds, videoTrack, stream) {
      if (state !== "idle") throw new RealtimeError("This session was already used.", { code: "already_used" });
      if (!PeerConnection || !doFetch) {
        throw new RealtimeError("This browser does not support real-time video calls.", { code: "unsupported", stage: "connect" });
      }
      if (!creds || !creds.client_secret || !creds.calls_url) {
        throw new RealtimeError("Missing real-time session details.", { code: "bad_credentials", stage: "connect" });
      }
      if (!videoTrack) throw new RealtimeError("No video to send.", { code: "no_video", stage: "connect" });
      clientSecret = creds.client_secret;
      setState("connecting");

      // The admission clock covers the whole sequence: the offer, the answer and the wait
      // for session.admitted. `failed` rejects as soon as that clock runs out, the session
      // ends, or hangUp() is called, so a request that never answers cannot hold connect() open.
      const admitted = waitFor(
        (slot, expired) => { if (slot) admit = slot; else if (admit === expired) admit = null; },
        opts.admitTimeoutMs,
        () => new RealtimeError("Live recognition did not become ready in time.", { code: "admit_timeout", stage: "admission" })
      );
      const failed = new Promise((_, reject) => { admitted.catch(reject); });
      failed.catch(() => {}); // only ever observed through guard()
      const guard = (promise) => Promise.race([promise, failed]);
      const canceled = () => new RealtimeError("Canceled.", { code: "hung_up", stage: "connect" });
      let offer = null;

      try {
        pc = new PeerConnection({ iceServers: creds.ice_servers || [] });
        channel = pc.createDataChannel(EVENTS_CHANNEL);
        channel.onmessage = (e) => {
          let evt = null;
          try { evt = JSON.parse(e.data); } catch (_) { return; }
          handleEvent(evt);
        };
        channel.onclose = () => {
          if (state !== "closed") fatal(new RealtimeError("The real-time connection closed.", { code: "channel_closed", stage: state }));
        };
        pc.onconnectionstatechange = () => {
          if (pc && pc.connectionState === "failed" && state !== "closed") {
            fatal(new RealtimeError("The real-time connection failed.", { code: "connection_failed", stage: state }));
          }
        };

        // Audio first, then video: the server reads the first media section as audio
        // and the second as video. No microphone is used, so add an empty audio section.
        pc.addTransceiver("audio");
        pc.addTrack(videoTrack, stream);

        // Send the offer straight away; candidates found later follow with PATCH.
        pc.onicecandidate = (e) => {
          pendingCandidates.push(e.candidate || null); // null means gathering is done
          trickle();
        };
        await guard(Promise.resolve(pc.createOffer()).then((desc) => pc.setLocalDescription(desc)));
        if (state === "closed") throw canceled();

        offerAbort = Abort ? new Abort() : null;
        const offerInit = {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/sdp" }),
          body: pc.localDescription.sdp,
        };
        if (offerAbort) offerInit.signal = offerAbort.signal;
        offer = Promise.resolve().then(() => doFetch(creds.calls_url, offerInit));
        offer.catch(() => {}); // observed through guard(); also watched by reapLateCall()

        const res = await guard(offer);
        if (res.status !== 201) {
          offer = null; // no call was created
          let code = "http_" + res.status;
          let message = "Sign-Speak did not accept the call.";
          try {
            const body = await guard(Promise.resolve(res.json()));
            const errObj = (body && body.error) || body || {};
            code = errObj.code || code;
            message = errObj.message || message;
          } catch (_) { /* not JSON, or we stopped waiting */ }
          if (state === "closed") throw canceled();
          throw new RealtimeError(message + " (" + code + ")", { code, stage: "call" });
        }
        offer = null; // answered; from here the call URL is what needs cleaning up
        const url = trustedCallUrl(res.headers && res.headers.get ? res.headers.get("Location") : null, creds.calls_url);
        if (state === "closed") {
          // hangUp() ran while the offer was in flight, but the call was created anyway. End it.
          if (url) deleteCall(url);
          throw canceled();
        }
        callUrl = url;
        const answer = await guard(Promise.resolve(res.text()));
        if (state === "closed") throw canceled();
        await guard(Promise.resolve(pc.setRemoteDescription({ type: "answer", sdp: answer })));
        if (state === "closed") throw canceled();
        trickle();

        return await admitted;
      } catch (err) {
        const wrapped = err instanceof RealtimeError
          ? err
          : new RealtimeError("Could not open the real-time call.", { code: "connect_failed", stage: "connect" });
        if (offer) reapLateCall(offer, creds.calls_url);
        hangUp().catch(() => {}); // closes locally at once; the DELETE is not waited for
        throw wrapped;
      }
    }

    /**
     * The offer was abandoned (timeout or hang-up) before it answered. If Sign-Speak still
     * creates the call, end it so it does not hold one of the account's live session slots.
     * After the cleanup window the request itself is aborted.
     */
    function reapLateCall(offer, callsUrl) {
      const ctl = offerAbort;
      const timer = setT(() => { if (ctl) { try { ctl.abort(); } catch (_) { /* already settled */ } } }, opts.cleanupTimeoutMs);
      offer.then((res) => {
        clearT(timer);
        if (!res || res.status !== 201) return;
        const url = trustedCallUrl(res.headers && res.headers.get ? res.headers.get("Location") : null, callsUrl);
        if (url) deleteCall(url);
      }, () => { clearT(timer); });
    }

    /** Best-effort DELETE on a call URL. Never rejects, and never stays open past the cleanup window. */
    function deleteCall(url, fetchOptions) {
      return new Promise((resolve) => {
        const ctl = Abort ? new Abort() : null;
        let timer = setT(() => {
          timer = null;
          if (ctl) { try { ctl.abort(); } catch (_) { /* already settled */ } }
          resolve();
        }, opts.cleanupTimeoutMs);
        const finish = () => {
          if (timer !== null) { clearT(timer); timer = null; }
          resolve();
        };
        const init = Object.assign({ method: "DELETE", headers: authHeaders() }, fetchOptions || {});
        if (ctl) init.signal = ctl.signal;
        // Sent synchronously so it still goes out from a pagehide handler. Closing the peer
        // connection ends the session too, so a failed DELETE is not an error.
        let sent;
        try { sent = Promise.resolve(doFetch(url, init)); } catch (_) { sent = Promise.resolve(); }
        sent.then(finish, finish);
      });
    }

    /** Tell Sign-Speak the user started signing. Resolves on slr.started. */
    function start(extra) {
      if (state !== "ready") {
        return Promise.reject(new RealtimeError("Live recognition is not ready.", { code: "not_ready", stage: state }));
      }
      lastDelta = "";
      let eventId;
      try {
        eventId = send(Object.assign({ type: "slr.start" }, extra || {}));
      } catch (err) {
        return Promise.reject(err);
      }
      startedAt = now();
      setState("recognizing");
      const p = waitFor(
        (slot, expired) => { if (slot) { slot.eventId = eventId; startAck = slot; } else if (startAck === expired) startAck = null; },
        opts.startAckTimeoutMs,
        () => new RealtimeError("Live recognition did not start.", { code: "start_timeout", stage: "start" })
      );
      return p;
    }

    /**
     * Tell Sign-Speak the user is done. Resolves with the final transcript and the
     * measured time from sending slr.stop to receiving slr.transcript.done.
     */
    function stop() {
      if (state !== "recognizing") {
        return Promise.reject(new RealtimeError("Nothing is being recognized.", { code: "not_recognizing", stage: state }));
      }
      let eventId;
      try {
        eventId = send({ type: "slr.stop" });
      } catch (err) {
        return Promise.reject(err);
      }
      const sentAt = now();
      setState("finalizing");
      return waitFor(
        (slot, expired) => {
          if (slot) { slot.eventId = eventId; slot.sentAt = sentAt; final = slot; }
          else if (final === expired) { final = null; }
        },
        opts.finalTimeoutMs,
        () => new RealtimeError("The final result did not arrive in time.", { code: "final_timeout", stage: "final" })
      );
    }

    /** End the call: DELETE on the call URL, then close the peer connection. Safe to call twice. */
    async function hangUp(fetchOptions) {
      if (state === "closed" || state === "idle") {
        if (state === "idle") setState("closed");
        return;
      }
      failAll(new RealtimeError("Canceled.", { code: "hung_up", stage: state, fatal: false }));
      const url = callUrl;
      callUrl = null;
      closeLocal();
      if (url && doFetch) await deleteCall(url, fetchOptions);
    }

    return {
      connect,
      start,
      stop,
      hangUp,
      get state() { return state; },
      get sessionId() { return sessionId; },
      get endedReason() { return endedReason; },
      get interimText() { return lastDelta; },
      get inputSeconds() { return inputSeconds; },
    };
  }

  /**
   * A video track that carries a neutral placeholder until it is opened, and the camera
   * picture only while open. The call can be admitted early without sending the camera.
   *
   * A disabled camera track (black frames) does not work here: in live tests, recognition
   * that followed a stretch of black frames returned unrelated, low-confidence text. A
   * lightly moving grey placeholder followed by the camera picture was recognized normally.
   *
   * Returns null when the browser cannot capture a canvas.
   */
  function createVideoRelay(cameraStream, deps) {
    const d = deps || {};
    const doc = d.document || (typeof document !== "undefined" ? document : null);
    if (!doc || !cameraStream) return null;
    const every = d.setInterval || setInterval;
    const stopEvery = d.clearInterval || clearInterval;
    let canvas, ctx, source, stream, track;
    try {
      canvas = doc.createElement("canvas");
      if (typeof canvas.captureStream !== "function") return null;
      const camera = cameraStream.getVideoTracks()[0];
      const size = (camera && camera.getSettings && camera.getSettings()) || {};
      const w = size.width || 640;
      const h = size.height || 480;
      const scale = Math.min(1, 640 / Math.max(w, h));
      canvas.width = Math.max(2, Math.round((w * scale) / 2) * 2);
      canvas.height = Math.max(2, Math.round((h * scale) / 2) * 2);
      ctx = canvas.getContext("2d");
      if (!ctx) return null;
      source = doc.createElement("video");
      source.muted = true;
      source.playsInline = true;
      source.srcObject = cameraStream;
      const playing = source.play();
      if (playing && playing.catch) playing.catch(() => {});
    } catch (_) {
      return null;
    }
    let open = false;
    let stopped = false;
    let frame = 0;
    const draw = () => {
      frame += 1;
      const { width, height } = canvas;
      if (open && source.videoWidth) {
        ctx.drawImage(source, 0, 0, width, height);
        return;
      }
      ctx.fillStyle = "#777777";
      ctx.fillRect(0, 0, width, height);
      ctx.fillStyle = "#888888";
      ctx.fillRect((frame * 7) % Math.max(1, width - 40), Math.round(height / 3), 40, 40);
    };
    draw();
    try {
      stream = canvas.captureStream(30);
      track = stream.getVideoTracks()[0];
    } catch (_) {
      track = null;
    }
    if (!track) { source.srcObject = null; return null; }
    const timer = every(draw, 33);
    return {
      track,
      stream,
      get hasPicture() { return !stopped && Boolean(source.videoWidth); },
      get enabled() { return open; },
      set enabled(value) {
        if (stopped) return;
        open = Boolean(value);
        draw(); // switch the outgoing picture at once
      },
      stop() {
        if (stopped) return;
        open = false;
        draw();
        stopped = true;
        stopEvery(timer);
        source.srcObject = null;
        track.stop();
      },
    };
  }

  return { createRealtimeSession, createVideoRelay, buildTrickleFragment, trustedCallUrl, RealtimeError, EVENTS_CHANNEL, DEFAULTS };
});
