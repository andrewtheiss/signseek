/*
 * Signed search UI: the camera dialog, the "Try a signed example" button, example
 * search chips, real-time (WebRTC) recognition with a recording fallback, and the
 * result banner.
 *
 * Honest labels: a result is "Live IRIS 5" only when IRIS 5 recognized it just now.
 * A replayed result is always "Saved IRIS 5 result". Nothing here ever makes up a query.
 *
 * Talks to the rest of the page only through window.SignSeekApp (see app.js).
 * The pure helpers at the top are also loaded by Node tests (tests/js).
 */
(function (root, factory) {
  const api = factory(root);
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.SignSeekSignedSearch = api;
})(typeof self !== "undefined" ? self : this, function (root) {
  "use strict";

  // ------------------------------------------------------------------ pure helpers
  const MAX_RECORD_SEC = 12; // camera takes stop on their own after this long
  const MAX_CLIP_SEC = 20; // longest clip accepted for signed search
  const MIN_RECORD_MS = 700;
  const COUNTDOWN_FROM = 3;
  const CLIP_STALL_MS = 3000; // a clip being recognized live that stops moving for this long has stalled
  const CLIP_GRACE_SEC = 5; // wall-clock allowance on top of the clip's length
  const RT_RETRY_MS = 20000; // after a live session fails, don't open another one for this long
  const RECORDER_WAIT_MS = 4000; // longest to wait for the recorder to hand over the recording

  // The exact label for each response mode. "iris5_live" is only ever a new job.
  const MODE_LABELS = Object.freeze({ iris5_live: "Live IRIS 5", iris5_saved: "Saved IRIS 5 result" });
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  function formatSeconds(ms) {
    if (typeof ms !== "number" || !isFinite(ms) || ms < 0) return "";
    return (ms / 1000).toFixed(1) + " s";
  }

  function formatDate(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    return MONTHS[d.getUTCMonth()] + " " + d.getUTCDate() + ", " + d.getUTCFullYear();
  }

  /**
   * Badge and explanation for a signed-search result.
   * info: { mode, model, via: "rest" | "realtime", source: "camera" | "clip" | "example",
   *         latencyMs, savedRecordedAt, savedLatencyMs,
   *         savedSource: "local" | "sign_speak",  // who replayed a saved result
   *         liveAttempted }                       // a real-time attempt was made first and did not finish
   */
  function describeResult(info) {
    const i = info || {};
    const model = i.model ? " (" + i.model + ")" : "";
    if (i.mode === "iris5_saved") {
      const when = formatDate(i.savedRecordedAt);
      const took = formatSeconds(i.savedLatencyMs);
      let detail = when ? "IRIS 5 recognized this clip on " + when : "IRIS 5 recognized this clip earlier";
      if (took) detail += " (it took " + took + " then)";
      // Only say "nothing was sent" when that is true.
      if (i.savedSource === "sign_speak") {
        detail += ". The clip was sent to Sign-Speak, which returned that earlier result instead of recognizing it again.";
      } else if (i.liveAttempted) {
        detail += ". This is that saved result. A real-time attempt was made first and did not finish, " +
          "so some of this clip may have been sent to Sign-Speak just now.";
      } else {
        detail += ". This is that saved result. Nothing new was sent to Sign-Speak.";
      }
      return { badge: MODE_LABELS.iris5_saved + model, cls: "badge-demo", detail };
    }
    if (i.mode === "iris5_live") {
      const took = formatSeconds(i.latencyMs);
      if (i.via === "realtime") {
        if (i.source === "clip") {
          return {
            badge: MODE_LABELS.iris5_live + " · real time · chosen clip" + model,
            cls: "badge-live",
            detail: "Live recognition of a chosen video clip, not a camera." +
              (took ? " The result arrived " + took + " after the clip ended." : ""),
          };
        }
        return {
          badge: MODE_LABELS.iris5_live + " · real time" + model,
          cls: "badge-live",
          detail: took ? "The result arrived " + took + " after you stopped signing." : "",
        };
      }
      return {
        badge: MODE_LABELS.iris5_live + model,
        cls: "badge-live",
        detail: took ? "IRIS 5 recognized this just now. It took " + took + "." : "IRIS 5 recognized this just now.",
      };
    }
    // Unknown mode: say nothing about live or saved.
    return { badge: "IRIS 5 result" + model, cls: "badge-neutral", detail: "" };
  }

  function clipTooLong(durationSec, maxSec) {
    const max = typeof maxSec === "number" ? maxSec : MAX_CLIP_SEC;
    return typeof durationSec === "number" && isFinite(durationSec) && durationSec > max + 0.5;
  }

  /** Short reason for a failure, safe to show. Never includes credentials. */
  function failureReason(err) {
    if (!err) return "not available";
    if (err.name === "RealtimeError" && err.code) return String(err.code).replace(/_/g, " ");
    const msg = typeof err.message === "string" ? err.message : "";
    return msg && msg.length <= 160 ? msg : "not available";
  }

  function detailText(data, fallback) {
    return data && typeof data.detail === "string" && data.detail ? data.detail : fallback;
  }

  const api = {
    MODE_LABELS, MAX_RECORD_SEC, MAX_CLIP_SEC,
    describeResult, formatSeconds, formatDate, clipTooLong, failureReason, detailText,
  };
  if (typeof document === "undefined") return api; // Node tests stop here.

  // ------------------------------------------------------------------ page wiring
  const $ = (id) => document.getElementById(id);
  const el = {
    modal: $("signModal"),
    notice: $("signModeNotice"),
    preview: $("webcamPreview"),
    stageLabel: $("signStageLabel"),
    countdown: $("signCountdown"),
    canvas: $("readinessCanvas"),
    progress: $("signProgress"),
    progressBar: $("signProgressBar"),
    progressText: $("signProgressText"),
    lighting: $("lightingBadge"),
    contrast: $("contrastBadge"),
    camera: $("framingBadge"),
    rtBadge: $("realtimeBadge"),
    interim: $("signInterimText"),
    startCam: $("startCamBtn"),
    record: $("recordSignBtn"),
    stop: $("stopSignBtn"),
    cancel: $("cancelSignBtn"),
    exampleResults: $("exampleResultsBtn"),
    form: $("signUploadForm"),
    clipInput: $("signClipInput"),
    searchClip: $("searchClipBtn"),
    liveClip: $("liveClipBtn"),
    modalExample: $("modalSignedExampleBtn"),
    modalExampleHelp: $("modalSignedExampleHelp"),
    status: $("signModalStatus"),
    close: $("closeSignModalBtn"),
    open: $("openSignSearchBtn"),
    tryExample: $("trySignedExampleBtn"),
    banner: $("signedQueryBanner"),
    bannerMode: $("signedQueryMode"),
    bannerEdit: $("signedQueryEdit"),
    bannerNote: $("signedQueryNote"),
    bannerClip: $("signedQueryClip"),
    bannerApply: $("applySignedQueryBtn"),
    bannerResign: $("resignQueryBtn"),
    bannerDismiss: $("dismissSignedBannerBtn"),
    maxSec: $("signMaxSec"),
  };
  if (!el.modal || !el.preview) return api;

  const Realtime = root.SignSeekRealtime || null;
  const app = () => root.SignSeekApp || {};
  const caps = { live: false, realtime: false, examples: [], loaded: false };
  const s = {
    runId: 0,
    phase: "idle", // idle | camera | preparing | recording | waiting | clip | example
    stream: null,
    take: null,
    rt: null,
    rtRetryAt: 0, // no new live session before this time (set when one fails)
    abort: null,
    readinessTimer: null,
    progressTimer: null,
    countdownTimer: null,
    waitTimer: null,
    exampleTimer: null,
    previewUrl: null,
    bannerUrl: null,
    pendingExample: null,
    exampleClipEnded: false,
    opener: null,
  };
  const BUSY = ["preparing", "recording", "waiting", "clip", "example"];

  function show(node, visible) { if (node) node.classList.toggle("hidden", !visible); }
  function status(msg) { el.status.textContent = msg || ""; }
  function modalOpen() { return !el.modal.classList.contains("hidden"); }

  function setPhase(phase) {
    s.phase = phase;
    el.modal.setAttribute("data-phase", phase);
    const busy = BUSY.includes(phase);
    el.startCam.disabled = !(phase === "idle" && caps.live);
    el.record.disabled = !(phase === "camera" && caps.live);
    el.stop.disabled = phase !== "recording";
    show(el.cancel, busy);
    show(el.exampleResults, phase === "example" && Boolean(s.pendingExample));
    el.clipInput.disabled = busy;
    el.searchClip.disabled = busy;
    el.liveClip.disabled = busy;
    el.modalExample.disabled = busy;
  }

  function setBadge(node, text, cls) {
    node.textContent = text;
    node.className = "badge " + cls;
  }

  function updateRtBadge() {
    if (!caps.realtime || !Realtime) { show(el.rtBadge, false); return; }
    const st = s.rt ? s.rt.status : "closed";
    if (st === "ready") setBadge(el.rtBadge, "Live recognition: ready", "badge-live");
    else if (st === "connecting") setBadge(el.rtBadge, "Live recognition: connecting…", "badge-neutral");
    else if (st === "failed") setBadge(el.rtBadge, "Live recognition: unavailable, will record a clip", "badge-demo");
    else setBadge(el.rtBadge, "Live recognition: starts when you record", "badge-neutral");
    show(el.rtBadge, true);
  }

  function applyCaps() {
    const hasExample = caps.examples.length > 0;
    el.modal.setAttribute("data-live", caps.live ? "true" : "false");
    el.modal.setAttribute("data-has-example", hasExample ? "true" : "false");
    show(el.tryExample, hasExample);
    show(el.modalExample, hasExample);
    show(el.modalExampleHelp, hasExample);
    show(el.liveClip, caps.realtime && Boolean(Realtime));
    if (!caps.loaded) {
      show(el.notice, false);
    } else if (!caps.live) {
      el.notice.textContent =
        "Live recognition is off on this server (no Sign-Speak API key), so new signing can't be recognized here. " +
        (hasExample ? "You can try the signed example, or use a clip that already has a saved result."
          : "A clip that already has a saved result will still work.");
      show(el.notice, true);
    } else {
      show(el.notice, false);
    }
    updateRtBadge();
    setPhase(s.phase);
  }

  async function refreshCaps() {
    try {
      const [st, ex] = await Promise.all([
        fetch("/api/status").then((r) => (r.ok ? r.json() : null)),
        caps.examples.length
          ? Promise.resolve(caps.examples)
          : fetch("/api/search/sign/examples").then((r) => (r.ok ? r.json() : [])).catch(() => []),
      ]);
      if (st) {
        caps.live = Boolean(st.live_api_configured);
        caps.realtime = Boolean(st.realtime_available);
        caps.loaded = true;
        if (app().renderStatus) app().renderStatus(st);
      }
      caps.examples = Array.isArray(ex) ? ex : [];
    } catch (_) {
      // Leave the last known capabilities in place; requests will report their own errors.
    }
    applyCaps();
  }

  // ------------------------------------------------------------------ preview helpers
  function clearPreviewClip() {
    el.preview.onended = null;
    el.preview.onerror = null;
    if (el.preview.getAttribute("src")) {
      el.preview.pause();
      el.preview.removeAttribute("src");
      el.preview.load();
    }
    if (s.previewUrl) { URL.revokeObjectURL(s.previewUrl); s.previewUrl = null; }
  }

  function showPreviewClip(source) {
    clearPreviewClip();
    el.preview.srcObject = null;
    el.preview.classList.remove("mirrored");
    el.preview.loop = false;
    el.preview.muted = true;
    if (typeof source === "string") {
      el.preview.src = source;
    } else {
      s.previewUrl = URL.createObjectURL(source);
      el.preview.src = s.previewUrl;
    }
  }

  function setStage(text, cls) {
    if (!text) { show(el.stageLabel, false); return; }
    el.stageLabel.textContent = text;
    el.stageLabel.className = "sign-stage-label" + (cls ? " " + cls : "");
  }

  function showInterim(text, label) {
    el.interim.replaceChildren();
    const tag = document.createElement("span");
    tag.className = "sign-interim-label";
    tag.textContent = label;
    el.interim.append(tag, document.createTextNode(text || "…"));
    show(el.interim, true);
  }

  function setProgress(elapsedSec, totalSec, clip) {
    const total = Math.max(totalSec || 1, 0.1);
    const shown = Math.min(elapsedSec, total);
    el.progress.classList.toggle("clip", Boolean(clip));
    el.progress.setAttribute("aria-valuemax", String(Math.round(total)));
    el.progress.setAttribute("aria-valuenow", String(Math.round(shown)));
    el.progressBar.style.width = Math.min(100, (shown / total) * 100) + "%";
    el.progressText.textContent = shown.toFixed(1) + " s of " + total.toFixed(0) + " s";
    show(el.progress, true);
  }

  function hideTransient() {
    clearInterval(s.progressTimer);
    clearTimeout(s.countdownTimer);
    clearInterval(s.waitTimer);
    clearTimeout(s.exampleTimer);
    s.progressTimer = s.countdownTimer = s.waitTimer = s.exampleTimer = null;
    show(el.countdown, false);
    show(el.progress, false);
    show(el.interim, false);
    setStage("");
  }

  function startWaitTicker(render) {
    clearInterval(s.waitTimer);
    const t0 = performance.now();
    const tick = () => status(render(Math.floor((performance.now() - t0) / 1000)));
    tick();
    s.waitTimer = setInterval(tick, 250);
  }

  // ------------------------------------------------------------------ camera
  function startReadinessMonitor() {
    const ctx = el.canvas.getContext("2d", { willReadFrequently: true });
    clearInterval(s.readinessTimer);
    s.readinessTimer = setInterval(() => {
      const w = el.preview.videoWidth;
      const h = el.preview.videoHeight;
      if (!w || !s.stream) return;
      ctx.drawImage(el.preview, 0, 0, el.canvas.width, el.canvas.height);
      const img = ctx.getImageData(0, 0, el.canvas.width, el.canvas.height).data;
      let sum = 0;
      let sumSq = 0;
      const n = img.length / 4;
      for (let i = 0; i < img.length; i += 4) {
        const lum = 0.299 * img[i] + 0.587 * img[i + 1] + 0.114 * img[i + 2];
        sum += lum;
        sumSq += lum * lum;
      }
      const mean = sum / n;
      const std = Math.sqrt(Math.max(0, sumSq / n - mean * mean));
      // These are simple brightness checks on the picture. They do not detect hands or framing.
      if (mean < 55) setBadge(el.lighting, "Lighting: too dark", "badge-demo");
      else if (mean > 220) setBadge(el.lighting, "Lighting: too bright", "badge-demo");
      else setBadge(el.lighting, "Lighting: good", "badge-live");
      if (std < 22) setBadge(el.contrast, "Contrast: low", "badge-demo");
      else setBadge(el.contrast, "Contrast: good", "badge-live");
      setBadge(el.camera, "Camera: " + w + "×" + h, "badge-neutral");
    }, 500);
  }

  function stopCamera() {
    clearInterval(s.readinessTimer);
    s.readinessTimer = null;
    if (s.rt) rtEnd(s.rt);
    if (s.stream) {
      s.stream.getTracks().forEach((t) => { t.onended = null; t.stop(); });
      s.stream = null;
    }
    el.preview.srcObject = null;
    el.preview.classList.remove("mirrored");
    setBadge(el.lighting, "Lighting: waiting", "badge-neutral");
    setBadge(el.contrast, "Contrast: waiting", "badge-neutral");
    setBadge(el.camera, "Camera: off", "badge-neutral");
    updateRtBadge();
  }

  async function enableCamera() {
    if (!caps.live || s.stream || s.phase !== "idle") return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      status("This browser can't use a camera on this page. Use a video clip instead.");
      return;
    }
    const run = ++s.runId;
    clearPreviewClip();
    status("Asking for permission to use the camera…");
    let stream;
    try {
      // About 640x480, as Sign-Speak recommends: smaller video is recognized faster.
      // The preview and the backup recording stay at the camera's 30 frames a second;
      // the frame rate recognition runs at is set on the server (SIGNSEEK_REALTIME_FPS).
      stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 30 } },
        audio: false,
      });
    } catch (err) {
      if (run === s.runId) {
        status("The camera isn't available (" + ((err && err.name) || "error") + "). You can use a video clip instead.");
      }
      return;
    }
    if (run !== s.runId || !modalOpen()) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }
    s.stream = stream;
    el.preview.srcObject = stream;
    el.preview.classList.add("mirrored");
    el.preview.play().catch(() => {});
    const track = stream.getVideoTracks()[0];
    if (track) {
      track.onended = () => {
        cancelActive(false);
        stopCamera();
        setPhase("idle");
        status("The camera stopped. Turn it on again to keep going.");
      };
    }
    startReadinessMonitor();
    setPhase("camera");
    status("The camera is on and the preview is mirrored. Your camera picture is not sent until you record. " +
      "Keep your face and both hands in view, then choose Start signing.");
    if (caps.realtime && Realtime && track) openCameraSession(track);
    el.record.focus();
  }

  // ------------------------------------------------------------------ real-time session
  function refreshStatus() { if (app().refreshStatus) app().refreshStatus(); }

  async function mintSession() {
    const resp = await fetch("/api/realtime/session", { method: "POST", headers: { "X-SignSeek-Request": "1" } });
    refreshStatus();
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(detailText(data, "Live recognition could not be started."));
    return data;
  }

  function rtMayOpen() { return performance.now() >= s.rtRetryAt; }
  function noteRtFailure() { s.rtRetryAt = performance.now() + RT_RETRY_MS; }

  /**
   * Open a live session for the camera without sending the camera picture yet.
   * The call gets a relay track that carries a neutral grey placeholder until a take is
   * being recorded (see gateVideo). Getting the session admitted early is what makes the
   * first take fast; the picture itself only leaves the device between "Recording" and "Stop".
   */
  function openCameraSession(track) {
    if (!track || !Realtime.createVideoRelay) return null; // can't gate it: record a clip instead
    const relay = Realtime.createVideoRelay(s.stream);
    if (!relay) return null;
    return rtBegin(relay.track, relay.stream, relay);
  }

  /** Let the camera picture through to the live session, or switch back to the placeholder. */
  function gateVideo(rt, open) {
    if (rt && rt.sendTrack) rt.sendTrack.enabled = Boolean(open);
  }

  /**
   * Mint a client secret and open one call. rt.ready resolves to true or false; it never rejects.
   * sendTrack is the gated camera relay this session owns (camera takes only).
   */
  function rtBegin(track, stream, sendTrack) {
    if (s.rt) rtEnd(s.rt);
    const rt = { status: "connecting", session: null, error: null, model: null, idleTimer: null, ready: null,
      sendTrack: sendTrack || null, connectStarted: false };
    rt.session = Realtime.createRealtimeSession({}, {
      admitTimeoutMs: 15000,
      onDelta: (d) => { if (s.rt === rt) showInterim(d.text, "Live text so far (may change)"); },
      onWaiting: (pos) => {
        if (s.rt === rt && rt.status === "connecting") {
          setBadge(el.rtBadge, "Live recognition: waiting in line" + (pos ? " (position " + pos + ")" : ""), "badge-neutral");
        }
      },
      onState: (state) => {
        if (state === "closed" && rt.status === "ready") {
          rt.status = "failed";
          gateVideo(rt, false);
          noteRtFailure();
          if (s.rt === rt) updateRtBadge();
        }
      },
      onError: (err) => { if (!rt.error) rt.error = err; },
    });
    rt.ready = (async () => {
      try {
        const creds = await mintSession();
        if (rt.status !== "connecting") return false;
        rt.model = creds.model || null;
        rt.connectStarted = true; // from here on, video may reach Sign-Speak
        await rt.session.connect(creds, track, stream);
        if (rt.status !== "connecting") {
          rt.session.hangUp().catch(() => {});
          return false;
        }
        rt.status = "ready";
        // Don't hold one of the account's live sessions while nobody is signing.
        rt.idleTimer = setTimeout(() => { if (s.rt === rt && s.phase === "camera") rtEnd(rt); }, 90000);
        return true;
      } catch (err) {
        if (rt.status === "connecting") {
          rt.status = "failed";
          rt.error = err;
          noteRtFailure();
        }
        return false;
      } finally {
        if (s.rt === rt) updateRtBadge();
      }
    })();
    s.rt = rt;
    updateRtBadge();
    return rt;
  }

  function rtEnd(rt) {
    if (!rt) return;
    clearTimeout(rt.idleTimer);
    if (rt.status !== "failed") rt.status = "closed";
    if (rt.sendTrack) {
      rt.sendTrack.enabled = false;
      try { rt.sendTrack.stop(); } catch (_) { /* already stopped */ }
    }
    if (rt.session) rt.session.hangUp().catch(() => {});
    if (s.rt === rt) s.rt = null;
    updateRtBadge();
  }

  // ------------------------------------------------------------------ recording a take
  function countdown(run) {
    return new Promise((resolve) => {
      let n = COUNTDOWN_FROM;
      const step = () => {
        if (run !== s.runId) { resolve(false); return; }
        if (n === 0) {
          show(el.countdown, false);
          resolve(true);
          return;
        }
        el.countdown.textContent = String(n);
        show(el.countdown, true);
        status("Get ready… " + n);
        n -= 1;
        s.countdownTimer = setTimeout(step, 1000);
      };
      step();
    });
  }

  async function onRecordClick() {
    if (s.phase !== "camera" || !s.stream) return;
    const run = ++s.runId;
    setPhase("preparing");
    let mode = "rest";
    let rt = null;
    const track = s.stream.getVideoTracks()[0];
    if (caps.realtime && Realtime && track) {
      // Open a session if there is none (an idle one was closed to free the slot), or if the
      // last one failed a while ago. Right after a failure, go straight to recording a clip.
      if (!s.rt || (s.rt.status === "failed" && rtMayOpen())) openCameraSession(track);
      rt = s.rt;
    }
    if (rt) {
      clearTimeout(rt.idleTimer);
      if (rt.status === "connecting") status("Connecting to live recognition…");
      const ok = await rt.ready;
      if (run !== s.runId) return;
      if (ok && rt.status === "ready") {
        mode = "realtime";
      } else {
        status("Live recognition isn't available right now (" + failureReason(rt.error) + "). Recording a clip instead.");
        await new Promise((r) => setTimeout(r, 1200));
        if (run !== s.runId) return;
      }
    }
    if (!(await countdown(run))) return;
    if (mode === "realtime" && !rt.sendTrack.hasPicture) {
      // The relay has no camera frame to send. Use the recording instead of streaming the placeholder.
      rtEnd(rt);
      noteRtFailure();
      mode = "rest";
    }
    beginRecording(run, mode, mode === "realtime" ? rt : null);
  }

  function beginRecording(run, mode, rt) {
    const take = { run, mode, rt, chunks: [], discard: false, recorder: null, blob: Promise.resolve(null),
      dropRecording: () => {}, startedAt: performance.now(), rtStart: null, rtError: null };
    let recorder = null;
    try {
      recorder = new MediaRecorder(s.stream, { videoBitsPerSecond: 1500000 });
    } catch (_) {
      recorder = null;
    }
    if (recorder) {
      // In real-time mode the recording is only a backup, used if the live call fails.
      take.blob = new Promise((resolve) => {
        take.dropRecording = () => { take.chunks = []; resolve(null); };
        recorder.ondataavailable = (e) => { if (e.data && e.data.size > 0 && !take.discard) take.chunks.push(e.data); };
        recorder.onstop = () => {
          resolve(take.discard ? null : new Blob(take.chunks, { type: recorder.mimeType || "video/webm" }));
          take.chunks = [];
        };
        // A recorder that fails may never fire "stop"; don't let the take wait for it.
        recorder.onerror = () => take.dropRecording();
      });
      try {
        recorder.start();
      } catch (_) {
        take.dropRecording();
        recorder = null;
      }
    }
    take.recorder = recorder;
    if (!recorder && mode === "rest") {
      setPhase("camera");
      status("This browser can't record video. Use a video clip instead.");
      return;
    }
    if (mode === "realtime") {
      gateVideo(rt, true); // recording starts: the camera picture now goes to the live session
      take.rtStart = rt.session.start().then(() => true, (err) => {
        take.rtError = err;
        gateVideo(rt, false); // live recognition did not start, so stop sending the picture
        if (s.take === take && s.phase === "recording") {
          // Live recognition did not start; the recording will be sent when the user stops.
          setStage("Recording", "recording");
          show(el.interim, false);
        }
        return false;
      });
      showInterim("", "Live text so far (may change)");
    }
    s.take = take;
    setPhase("recording");
    setStage(mode === "realtime" ? "Recording · live recognition" : "Recording", "recording");
    status("Recording. Sign your question, then choose Stop and search. It stops on its own after " + MAX_RECORD_SEC + " seconds.");
    setProgress(0, MAX_RECORD_SEC, false);
    s.progressTimer = setInterval(() => {
      const elapsed = (performance.now() - take.startedAt) / 1000;
      setProgress(elapsed, MAX_RECORD_SEC, false);
      if (elapsed >= MAX_RECORD_SEC) finishTake();
    }, 100);
    el.stop.focus();
  }

  function backToReady(message) {
    hideTransient();
    if (s.abort) s.abort = null;
    s.take = null;
    if (s.stream) {
      clearPreviewClip();
      el.preview.srcObject = s.stream;
      el.preview.classList.add("mirrored");
      el.preview.play().catch(() => {});
      setPhase("camera");
      // Get a session ready for the next take, unless one just failed: then wait for the
      // user's next take instead of spending another session start straight away.
      const track = s.stream.getVideoTracks()[0];
      if (caps.realtime && Realtime && track && !s.rt && rtMayOpen()) openCameraSession(track);
    } else {
      setPhase("idle");
    }
    if (message) status(message);
  }

  async function finishTake() {
    const take = s.take;
    if (!take || s.phase !== "recording") return;
    const run = take.run;
    clearInterval(s.progressTimer);
    const durationMs = performance.now() - take.startedAt;
    setPhase("waiting");
    show(el.progress, false);
    setStage("");
    if (durationMs < MIN_RECORD_MS) take.discard = true;
    if (take.recorder && take.recorder.state !== "inactive") {
      try { take.recorder.stop(); } catch (_) { take.dropRecording(); }
    }

    if (take.discard) {
      if (take.rt) rtEnd(take.rt);
      backToReady("That was too short to recognize. Sign for at least a second, then stop.");
      return;
    }

    let result = null;
    let rtFailure = null;
    if (take.rt) {
      startWaitTicker((sec) => "Stopped. Waiting for the final text… " + sec + " s");
      // Tell Sign-Speak the take is over, then stop sending the camera picture at once.
      const session = take.rt.session;
      const pending = session.state === "recognizing" ? session.stop() : null;
      if (pending) pending.catch(() => {});
      gateVideo(take.rt, false);
      try {
        const started = await take.rtStart;
        if (!started) throw take.rtError || new Error("not available");
        result = await (pending || session.stop());
      } catch (err) {
        rtFailure = err;
        noteRtFailure();
      }
      rtEnd(take.rt); // one call per take
      if (run !== s.runId) return;
    }

    // With a live result in hand the recording is only shown back to the user, so don't wait long for it.
    const blob = await withTimeout(take.blob, result ? 1500 : RECORDER_WAIT_MS, null);
    if (run !== s.runId) return;

    if (result) {
      if (!result.text) {
        backToReady("IRIS 5 didn't recognize any signing in that take. Check that your face and both hands are in view, then try again.");
        return;
      }
      await finishWithLiveText(run, result, { source: "camera", blob, model: take.rt.model });
      return;
    }
    if (!blob || !blob.size) {
      backToReady(rtFailure
        ? "Live recognition failed (" + failureReason(rtFailure) + ") and there was no recording to send. Try again."
        : "Nothing was recorded. Try again.");
      return;
    }
    await submitClip(run, blob, "signed_query.webm", {
      source: "camera",
      prefix: rtFailure ? "Live recognition failed (" + failureReason(rtFailure) + "). Sending the recording instead. " : "",
      liveAttempted: Boolean(take.rt),
    });
  }

  /** Resolve with the promise's value, or with `fallback` if it takes longer than `ms`. */
  function withTimeout(promise, ms, fallback) {
    return new Promise((resolve) => {
      const timer = setTimeout(() => resolve(fallback), ms);
      Promise.resolve(promise).then(
        (value) => { clearTimeout(timer); resolve(value); },
        () => { clearTimeout(timer); resolve(fallback); }
      );
    });
  }

  // ------------------------------------------------------------------ results
  async function finishWithLiveText(run, result, opts) {
    clearInterval(s.waitTimer);
    status("Recognized. Searching the library…");
    const params = new URLSearchParams({ q: result.text });
    const scope = app().scopeVideoId ? app().scopeVideoId() : null;
    if (scope) params.set("video_id", scope);
    let search = null;
    try {
      const resp = await fetch("/api/search?" + params.toString());
      if (resp.ok) search = await resp.json();
    } catch (_) {
      search = null;
    }
    if (run !== s.runId) return;
    present({
      text: result.text,
      search,
      info: { mode: "iris5_live", via: "realtime", source: opts.source, model: result.model || opts.model, latencyMs: result.latencyMs },
      clip: opts.blob || null,
    });
  }

  /** POST a clip to the server (regular IRIS 5 job, or a saved result for the same clip). */
  async function submitClip(run, blob, filename, opts) {
    const o = opts || {};
    setPhase("waiting");
    const prefix = o.prefix || "";
    startWaitTicker((sec) => prefix + "Recognizing with IRIS 5… " + sec + " s" +
      (sec >= 3 ? " (a new clip took 22 to 24 seconds in our tests)" : ""));
    const fd = new FormData();
    fd.append("file", blob, filename);
    const scope = app().scopeVideoId ? app().scopeVideoId() : null;
    if (scope) fd.append("video_id", scope);
    const controller = new AbortController();
    s.abort = controller;
    let resp;
    let data;
    try {
      resp = await fetch("/api/search/sign", { method: "POST", body: fd, signal: controller.signal });
      data = await resp.json().catch(() => ({}));
    } catch (_) {
      if (run !== s.runId) return;
      backToReady("Could not reach the SignSeek server. Check that it is still running, then try again.");
      return;
    }
    refreshStatus();
    if (run !== s.runId) return;
    s.abort = null;
    if (!resp.ok) {
      backToReady(detailText(data, "Signed search failed (error " + resp.status + ")."));
      return;
    }
    if (!data.recognized_text) {
      backToReady(data.mode === "iris5_live"
        ? "IRIS 5 didn't recognize any signing in that clip. Check that the signer's face and both hands are in view, then try again."
        : "The saved result for this clip has no text.");
      return;
    }
    present({
      text: data.recognized_text,
      search: data.search,
      info: {
        mode: data.mode, via: "rest", source: o.source, model: data.model, latencyMs: data.latency_ms,
        savedRecordedAt: data.saved_recorded_at, savedLatencyMs: data.saved_latency_ms,
        savedSource: data.saved_source, liveAttempted: Boolean(o.liveAttempted),
      },
      clip: o.clip === undefined ? blob : o.clip,
    });
  }

  function clearBannerClip() {
    el.bannerClip.pause();
    el.bannerClip.removeAttribute("src");
    el.bannerClip.load();
    show(el.bannerClip, false);
    if (s.bannerUrl) { URL.revokeObjectURL(s.bannerUrl); s.bannerUrl = null; }
  }

  /** Close the dialog and show the recognized text, its honest label, and the matches. */
  function present(payload) {
    closeModal();
    const d = describeResult(payload.info);
    setBadge(el.bannerMode, d.badge, d.cls);
    el.bannerEdit.value = payload.text;
    el.bannerNote.textContent = d.detail;
    show(el.bannerNote, Boolean(d.detail));

    clearBannerClip();
    if (payload.clip) {
      if (typeof payload.clip === "string") {
        el.bannerClip.src = payload.clip;
      } else {
        s.bannerUrl = URL.createObjectURL(payload.clip);
        el.bannerClip.src = s.bannerUrl;
      }
      show(el.bannerClip, true);
      el.bannerClip.play().catch(() => {});
    }
    show(el.banner, true);

    const a = app();
    if (payload.search && a.showExternalResults) {
      a.showExternalResults(payload.text, payload.search, true);
      if (!(payload.search.matches || []).length && a.showToast) {
        a.showToast("Recognized your signing, but found no matching moments. You can edit the text and search again.");
      }
    } else if (a.runSearch) {
      a.runSearch(payload.text, true); // the search request failed earlier; try once more through the page
    }
  }

  // ------------------------------------------------------------------ clips
  function probeDuration(file) {
    return new Promise((resolve) => {
      const v = document.createElement("video");
      const url = URL.createObjectURL(file);
      let done = false;
      const finish = (value) => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        v.removeAttribute("src");
        URL.revokeObjectURL(url);
        resolve(value);
      };
      const timer = setTimeout(() => finish(null), 3000);
      v.preload = "metadata";
      v.muted = true;
      v.onloadedmetadata = () => finish(isFinite(v.duration) ? v.duration : null);
      v.onerror = () => finish(null);
      v.src = url;
    });
  }

  function tooLongMessage(durationSec) {
    return "That clip is " + Math.round(durationSec) + " seconds long. Choose a clip of " + MAX_CLIP_SEC + " seconds or less.";
  }

  function chosenClip() {
    const f = el.clipInput.files && el.clipInput.files[0];
    if (!f) status("Choose a video clip first.");
    return f || null;
  }

  async function onClipSubmit(e) {
    e.preventDefault();
    if (BUSY.includes(s.phase)) return;
    const file = chosenClip();
    if (!file) return;
    const run = ++s.runId;
    const duration = await probeDuration(file);
    if (run !== s.runId) return;
    if (clipTooLong(duration)) { status(tooLongMessage(duration)); return; }
    stopCamera();
    showPreviewClip(file);
    el.preview.loop = true;
    el.preview.play().catch(() => {});
    setStage("Your clip", "");
    await submitClip(run, file, file.name, { source: "clip" });
  }

  /** Wait for an event. Rejects on timeout, or at once if `failName` (for example "error") fires first. */
  function waitForEvent(target, name, ms, failName) {
    return new Promise((resolve, reject) => {
      const done = (fn, value) => {
        clearTimeout(timer);
        target.removeEventListener(name, on);
        if (failName) target.removeEventListener(failName, onFail);
        fn(value);
      };
      const on = () => done(resolve);
      const onFail = () => done(reject, new Error(failName));
      const timer = setTimeout(() => done(reject, new Error("timeout")), ms);
      target.addEventListener(name, on);
      if (failName) target.addEventListener(failName, onFail);
    });
  }

  /** Play a chosen clip into a live IRIS 5 session, the same way a camera is sent. */
  async function onLiveClip() {
    if (BUSY.includes(s.phase) || !caps.realtime || !Realtime) return;
    const file = chosenClip();
    if (!file) return;
    const run = ++s.runId;
    stopCamera();
    setPhase("clip");
    showPreviewClip(file);
    try {
      // A file the browser can't read fires "error"; don't sit out the whole timeout for it.
      if (el.preview.readyState < 1) await waitForEvent(el.preview, "loadedmetadata", 5000, "error");
    } catch (_) {
      if (run !== s.runId) return;
      backToReady("This browser can't play that clip. Try an .mp4 or .webm file.");
      return;
    }
    if (run !== s.runId) return;
    const duration = el.preview.duration;
    if (clipTooLong(duration)) { backToReady(tooLongMessage(duration)); return; }

    let rt = null;
    // The regular request. It must not keep the "live" stage label, and the result banner
    // must know if a live attempt already sent some of this clip.
    const sendRegular = (why) => {
      clearInterval(s.progressTimer);
      el.preview.onended = null;
      el.preview.onerror = null;
      el.preview.pause();
      show(el.progress, false);
      show(el.interim, false);
      setStage("Your clip", "");
      return submitClip(run, file, file.name, { source: "clip", prefix: why, liveAttempted: Boolean(rt && rt.connectStarted) });
    };
    let capture = null;
    try {
      capture = el.preview.captureStream ? el.preview.captureStream()
        : (el.preview.mozCaptureStream ? el.preview.mozCaptureStream() : null);
    } catch (_) {
      capture = null;
    }
    let track = capture ? capture.getVideoTracks()[0] : null;
    if (capture && !track) {
      try { await waitForEvent(capture, "addtrack", 2000); } catch (_) { /* no track */ }
      if (run !== s.runId) return;
      track = capture.getVideoTracks()[0] || null;
    }
    if (!track) {
      await sendRegular("This browser can't send a clip to live recognition. Sending it the regular way. ");
      return;
    }

    setStage("Live recognition of a chosen clip", "live");
    status("Connecting to live recognition…");
    rt = rtBegin(track, capture);
    const ok = await rt.ready;
    if (run !== s.runId) return;
    if (!ok || rt.status !== "ready") {
      const why = failureReason(rt.error);
      rtEnd(rt);
      await sendRegular("Live recognition isn't available (" + why + "). Sending the clip the regular way. ");
      return;
    }
    clearTimeout(rt.idleTimer);

    try {
      el.preview.currentTime = 0;
      await rt.session.start();
      if (run !== s.runId) return;
      showInterim("", "Live text so far (may change)");
      const total = isFinite(duration) ? Math.min(duration, MAX_CLIP_SEC) : MAX_CLIP_SEC;
      // The session is held open only while the clip is really playing: it ends when the
      // clip ends, when playback fails or stops moving, or when the wall clock says it
      // should have finished. A stuck video can't keep a live session open.
      const playback = new Promise((resolve) => {
        const t0 = performance.now();
        let lastTime = -1;
        let lastMoveAt = t0;
        el.preview.onended = () => resolve("ended");
        el.preview.onerror = () => resolve("failed");
        s.progressTimer = setInterval(() => {
          const t = el.preview.currentTime || 0;
          const nowMs = performance.now();
          setProgress(t, total, true);
          if (t >= MAX_CLIP_SEC) { resolve("ended"); return; }
          if (t !== lastTime) { lastTime = t; lastMoveAt = nowMs; }
          if (nowMs - lastMoveAt >= CLIP_STALL_MS || nowMs - t0 >= (total + CLIP_GRACE_SEC) * 1000) resolve("stalled");
        }, 100);
      });
      status("IRIS 5 is recognizing this clip live while it plays.");
      // play() can stay pending on a clip that never starts; the playback watch covers that.
      await Promise.race([Promise.resolve(el.preview.play()), playback]);
      const how = await playback;
      clearInterval(s.progressTimer);
      if (run !== s.runId) return;
      el.preview.onended = null;
      el.preview.onerror = null;
      el.preview.pause();
      show(el.progress, false);
      if (how !== "ended") {
        rtEnd(rt);
        await sendRegular("The clip stopped playing before it finished, so live recognition was stopped. Sending the clip the regular way. ");
        return;
      }
      startWaitTicker((sec) => "The clip ended. Waiting for the final text… " + sec + " s");
      const result = await rt.session.stop();
      rtEnd(rt);
      if (run !== s.runId) return;
      if (!result.text) {
        backToReady("IRIS 5 didn't recognize any signing in that clip.");
        return;
      }
      await finishWithLiveText(run, result, { source: "clip", blob: file, model: rt.model });
    } catch (err) {
      clearInterval(s.progressTimer);
      if (run !== s.runId) return;
      rtEnd(rt);
      noteRtFailure();
      await sendRegular("Live recognition failed (" + failureReason(err) + "). Sending the clip the regular way. ");
    }
  }

  // ------------------------------------------------------------------ signed example
  function finishExample(run) {
    if (run !== s.runId || !s.pendingExample) return;
    const { data, ex } = s.pendingExample;
    present({
      text: data.recognized_text,
      search: data.search,
      info: {
        mode: data.mode, via: "rest", source: "example", model: data.model,
        savedRecordedAt: data.saved_recorded_at, savedLatencyMs: data.saved_latency_ms,
      },
      clip: ex.media_url,
    });
  }

  /** One click: play the bundled sample clip and show its saved IRIS 5 result. Sends nothing to Sign-Speak. */
  async function runExample(opener) {
    const ex = caps.examples[0];
    if (!ex) return;
    if (!modalOpen()) openModal(opener);
    cancelActive(false);
    stopCamera();
    const run = ++s.runId;
    s.pendingExample = null;
    s.exampleClipEnded = false;
    setPhase("example");
    showPreviewClip(ex.media_url);
    setStage("Signed example · saved result", "saved");
    showInterim("", "Saved IRIS 5 result");
    status("Playing a sample signed clip. IRIS 5 recognized it earlier and the result was saved, so nothing is sent now.");
    if (app().searchWholeLibrary) app().searchWholeLibrary();

    const clipDone = () => {
      s.exampleClipEnded = true;
      finishExample(run);
    };
    el.preview.onended = clipDone;
    el.preview.onerror = clipDone;
    el.preview.play().catch(() => {});
    s.exampleTimer = setTimeout(clipDone, ((ex.duration_sec || 10) + 4) * 1000);

    let data = null;
    let problem = null;
    try {
      const resp = await fetch("/api/search/sign/examples/" + encodeURIComponent(ex.id), { method: "POST" });
      data = await resp.json().catch(() => ({}));
      if (!resp.ok) problem = detailText(data, "The signed example isn't available.");
      else if (!data.recognized_text) problem = "The signed example has no saved text.";
    } catch (_) {
      problem = "Could not reach the SignSeek server, so the signed example couldn't be loaded.";
    }
    if (run !== s.runId) return;
    if (problem) {
      clearPreviewClip();
      backToReady(problem);
      return;
    }
    s.pendingExample = { data, ex };
    const d = describeResult({ mode: data.mode, model: data.model });
    showInterim(data.recognized_text, d.badge);
    setPhase("example");
    el.exampleResults.focus();
    if (s.exampleClipEnded) finishExample(run);
  }

  // ------------------------------------------------------------------ open, cancel, close
  function cancelActive(announce) {
    const wasBusy = BUSY.includes(s.phase);
    const wasExample = s.phase === "example";
    const alreadySent = s.phase === "waiting" && Boolean(s.abort);
    const wasLive = Boolean((s.take && s.take.rt) || (s.phase === "clip" && s.rt));
    const beforeRecording = s.phase === "preparing"; // connecting or counting down: the camera picture is still held back
    s.runId += 1;
    hideTransient();
    if (s.take) {
      s.take.discard = true; // the recording is dropped, never uploaded
      s.take.chunks = [];
      s.take.dropRecording();
      const rec = s.take.recorder;
      if (rec && rec.state !== "inactive") { try { rec.stop(); } catch (_) { /* already stopped */ } }
      s.take = null;
    }
    if (s.abort) { s.abort.abort(); s.abort = null; }
    if (s.rt) rtEnd(s.rt);
    s.pendingExample = null;
    clearPreviewClip();
    if (s.stream) {
      el.preview.srcObject = s.stream;
      el.preview.classList.add("mirrored");
      el.preview.play().catch(() => {});
    }
    setPhase(s.stream ? "camera" : "idle");
    if (wasBusy && announce !== false) {
      if (wasExample) status("Example closed.");
      else if (alreadySent) status("Canceled. The clip had already been sent for recognition; its result was thrown away.");
      else if (wasLive) status("Canceled. Live recognition was stopped and nothing was searched.");
      else if (beforeRecording) status("Canceled before recording started. Your camera picture was not sent.");
      else status("Canceled. The recording was thrown away and nothing was sent.");
    }
    return wasBusy;
  }

  function cleanup() {
    cancelActive(false);
    stopCamera();
    setPhase("idle");
  }

  function openModal(opener) {
    s.opener = opener || document.activeElement;
    status("");
    if (app().pausePlayer) app().pausePlayer();
    show(el.modal, true);
    applyCaps();
    refreshCaps();
    const first = [el.startCam, el.modalExample, el.clipInput, el.close].find((b) => b && !b.disabled && !b.classList.contains("hidden"));
    if (first) first.focus();
  }

  /** Closing the dialog always cancels: a clip being recorded is discarded, never searched. */
  function closeModal(restoreFocus) {
    cleanup();
    show(el.modal, false);
    if (restoreFocus !== false && s.opener && typeof s.opener.focus === "function") s.opener.focus();
    s.opener = null;
  }

  // If anything else hides the dialog (another script, a future Escape handler), still cancel and release the camera.
  new MutationObserver(() => {
    if (!modalOpen() && (s.phase !== "idle" || s.stream || s.rt)) cleanup();
  }).observe(el.modal, { attributes: true, attributeFilter: ["class"] });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && modalOpen()) {
      e.preventDefault();
      closeModal();
    }
  });
  window.addEventListener("pagehide", () => {
    if (s.rt && s.rt.session) s.rt.session.hangUp({ keepalive: true }).catch(() => {});
    if (s.rt && s.rt.sendTrack) { try { s.rt.sendTrack.stop(); } catch (_) { /* already stopped */ } }
    if (s.stream) s.stream.getTracks().forEach((t) => t.stop());
  });

  el.open.addEventListener("click", () => openModal(el.open));
  el.close.addEventListener("click", () => closeModal());
  el.startCam.addEventListener("click", enableCamera);
  el.record.addEventListener("click", onRecordClick);
  el.stop.addEventListener("click", finishTake);
  el.cancel.addEventListener("click", () => cancelActive(true));
  function syncClipButtonEmphasis() {
    const hasFile = Boolean(el.clipInput && el.clipInput.files && el.clipInput.files.length);
    if (el.searchClip) {
      el.searchClip.classList.toggle("btn-primary", hasFile);
      el.searchClip.classList.toggle("btn-secondary", !hasFile);
    }
  }

  el.form.addEventListener("submit", onClipSubmit);
  el.clipInput.addEventListener("change", syncClipButtonEmphasis);
  el.liveClip.addEventListener("click", onLiveClip);
  el.modalExample.addEventListener("click", () => runExample(el.modalExample));
  el.tryExample.addEventListener("click", () => runExample(el.tryExample));
  el.exampleResults.addEventListener("click", () => finishExample(s.runId));

  el.bannerApply.addEventListener("click", () => {
    const text = el.bannerEdit.value.trim();
    if (text && app().runSearch) app().runSearch(text, true);
  });
  el.bannerEdit.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); el.bannerApply.click(); }
  });
  el.bannerResign.addEventListener("click", () => openModal(el.bannerResign));
  el.bannerDismiss.addEventListener("click", () => {
    clearBannerClip();
    show(el.banner, false);
  });

  // Example search chips: each one is checked against the bundled library by tests/test_signed_search.py.
  document.querySelectorAll("[data-example-query]").forEach((chip) => {
    chip.addEventListener("click", () => {
      clearBannerClip();
      show(el.banner, false);
      if (app().runSearch) app().runSearch(chip.dataset.exampleQuery, true);
    });
  });

  if (el.maxSec) el.maxSec.textContent = String(MAX_RECORD_SEC);
  el.progress.setAttribute("aria-valuemax", String(MAX_RECORD_SEC));
  setPhase("idle");
  refreshCaps();

  return api;
});
