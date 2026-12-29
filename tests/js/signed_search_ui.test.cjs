// UI flow tests for static/signed_search.js on a fake page (see fake_page.cjs).
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { loadPage, fakeRealtime } = require("./fake_page.cjs");

const helpers = require(path.join(__dirname, "..", "..", "static", "signed_search.js"));

const EXAMPLE = {
  id: "deaf-culture-acquisition", label: "A signed clip about Deaf culture", model: "iris.5.glance",
  media_url: "/media/samples/deaf_culture_acquisition_query.mp4", duration_sec: 10.01, recorded_date: "2026-12-27",
};
const SEARCH = { query: "Deaf culture", total_matches: 1, matches: [{ video_id: "deaf-culture-intro", start_sec: 0.7 }] };
const SAVED = {
  recognized_text: "Deaf culture, in the past, came from Deaf schools and Deaf clubs.", model: "iris.5.glance",
  mode: "iris5_saved", latency_ms: 3.1, saved_recorded_at: "2026-12-27T13:53:44+00:00", saved_latency_ms: 24208.5,
  example_id: EXAMPLE.id, search: SEARCH,
};
const LIVE = { recognized_text: "Deaf culture", model: "iris.5.glance", mode: "iris5_live", latency_ms: 23500, search: SEARCH };
const SESSION = { client_secret: "s8k_cs_test", calls_url: "https://api.sign-speak.com/v1/realtime/calls", ice_servers: [], model: "iris.5.glance", max_utterance_sec: 20 };

const liveStatus = { live_api_configured: true };
const rtStatus = { live_api_configured: true, realtime_enabled: true, realtime_available: true };
const signRoute = (body, status = 200) => ({ "POST /api/search/sign": () => ({ status, body }) });

async function startRecording(page) {
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("startCamBtn").click();
  await page.flush();
  page.el("recordSignBtn").click();
  await page.flush();
  await page.advance(3000); // 3-2-1 countdown
}

// ------------------------------------------------------------------ labels
test("mode labels are exact, and a saved result is never called live", () => {
  assert.deepEqual({ ...helpers.MODE_LABELS }, { iris5_live: "Live IRIS 5", iris5_saved: "Saved IRIS 5 result" });
  const saved = helpers.describeResult({ mode: "iris5_saved", model: "iris.5.glance", via: "realtime", source: "camera", latencyMs: 5,
    savedRecordedAt: "2026-12-27T13:53:44+00:00", savedLatencyMs: 24208.5 });
  assert.equal(saved.badge, "Saved IRIS 5 result (iris.5.glance)");
  assert.equal(saved.cls, "badge-demo");
  assert.ok(!/live/i.test(saved.badge + saved.detail));
  assert.match(saved.detail, /Dec 27, 2026/);
  assert.match(saved.detail, /24\.2 s then/);
  assert.match(saved.detail, /Nothing new was sent/);

  const rest = helpers.describeResult({ mode: "iris5_live", via: "rest", model: "iris.5.glance", latencyMs: 24208.5 });
  assert.equal(rest.badge, "Live IRIS 5 (iris.5.glance)");
  assert.match(rest.detail, /24\.2 s/);
  assert.ok(!/real time/.test(rest.badge));

  const rt = helpers.describeResult({ mode: "iris5_live", via: "realtime", source: "camera", model: "iris.5.glance", latencyMs: 1910 });
  assert.equal(rt.badge, "Live IRIS 5 · real time (iris.5.glance)");
  assert.match(rt.detail, /1\.9 s after you stopped signing/);

  const clip = helpers.describeResult({ mode: "iris5_live", via: "realtime", source: "clip", model: "iris.5.glance", latencyMs: 2000 });
  assert.equal(clip.badge, "Live IRIS 5 · real time · chosen clip (iris.5.glance)");
  assert.match(clip.detail, /chosen video clip, not a camera/);

  // A saved result only says "nothing was sent" when that is true.
  const replayed = helpers.describeResult({ mode: "iris5_saved", model: "iris.5.glance", savedSource: "sign_speak", savedRecordedAt: "2026-12-27T13:53:44+00:00" });
  assert.equal(replayed.badge, "Saved IRIS 5 result (iris.5.glance)");
  assert.match(replayed.detail, /Dec 27, 2026.*sent to Sign-Speak, which returned that earlier result/);
  assert.ok(!/Nothing new was sent/.test(replayed.detail) && !/live/i.test(replayed.badge + replayed.detail));
  const afterLive = helpers.describeResult({ mode: "iris5_saved", model: "iris.5.glance", savedSource: "local", liveAttempted: true });
  assert.equal(afterLive.badge, "Saved IRIS 5 result (iris.5.glance)");
  assert.match(afterLive.detail, /saved result\. A real-time attempt was made first and did not finish.*may have been sent to Sign-Speak just now/);
  assert.ok(!/Nothing new was sent/.test(afterLive.detail) && !/live/i.test(afterLive.badge + afterLive.detail));

  for (const mode of [undefined, "demo_fallback", "cached"]) {
    const other = helpers.describeResult({ mode, model: "x" });
    assert.ok(!/live|saved/i.test(other.badge));
  }
});

test("small helpers", () => {
  assert.equal(helpers.formatSeconds(1910), "1.9 s");
  assert.equal(helpers.formatSeconds(undefined), "");
  assert.equal(helpers.formatDate("not a date"), "");
  assert.equal(helpers.clipTooLong(20.4), false);
  assert.equal(helpers.clipTooLong(21), true);
  assert.equal(helpers.clipTooLong(Infinity), false); // recordings often have no duration; the server decides
  assert.equal(helpers.failureReason({ name: "RealtimeError", code: "final_timeout", message: "x" }), "final timeout");
  assert.equal(helpers.failureReason(null), "not available");
  assert.equal(helpers.detailText({ detail: [{ msg: "bad" }] }, "fallback"), "fallback");
});

// ------------------------------------------------------------------ no API key
test("without a key: clear notice, camera controls off, example offered", async () => {
  const page = await loadPage({ examples: [EXAMPLE] });
  assert.equal(page.el("trySignedExampleBtn").visible, true);
  page.el("openSignSearchBtn").click();
  await page.flush();
  assert.equal(page.el("signModal").visible, true);
  assert.equal(page.el("signModeNotice").visible, true);
  assert.match(page.el("signModeNotice").textContent, /no Sign-Speak API key/);
  assert.equal(page.el("startCamBtn").disabled, true);
  assert.equal(page.el("recordSignBtn").disabled, true);
  assert.equal(page.el("liveClipBtn").visible, false);
  assert.equal(page.el("modalSignedExampleBtn").visible, true);
  page.el("startCamBtn").click();
  await page.flush();
  assert.equal(page.cameraRequests.length, 0);
});

test("without examples the example buttons stay hidden", async () => {
  const page = await loadPage({ status: liveStatus, routes: { "GET /api/search/sign/examples": () => ({ status: 404, body: {} }) } });
  assert.equal(page.el("trySignedExampleBtn").visible, false);
  page.el("openSignSearchBtn").click();
  await page.flush();
  assert.equal(page.el("modalSignedExampleBtn").visible, false);
});

// ------------------------------------------------------------------ signed example
test("one click on the signed example plays the clip and shows the saved result, labeled as saved", async () => {
  const page = await loadPage({
    status: rtStatus, examples: [EXAMPLE], realtime: fakeRealtime(),
    routes: { "POST /api/search/sign/examples/*": () => ({ status: 200, body: SAVED }) },
  });
  page.el("trySignedExampleBtn").click();
  await page.flush();

  assert.equal(page.el("signModal").visible, true);
  assert.equal(page.el("webcamPreview").src, EXAMPLE.media_url);
  assert.ok(page.el("webcamPreview").plays >= 1);
  assert.equal(page.el("webcamPreview").classList.contains("mirrored"), false);
  assert.match(page.el("signStageLabel").textContent, /saved result/);
  assert.match(page.el("signInterimText").textContent, /Saved IRIS 5 result \(iris\.5\.glance\)/);
  assert.match(page.el("signInterimText").textContent, /Deaf schools and Deaf clubs/);
  assert.equal(page.el("exampleResultsBtn").visible, true);
  assert.equal(page.appCalls.filter((c) => c.fn === "showExternalResults").length, 0); // results wait for the clip

  page.el("webcamPreview").end(); // the clip finishes: results appear on their own
  await page.flush();
  assert.equal(page.el("signModal").visible, false);
  assert.equal(page.el("signedQueryBanner").visible, true);
  assert.equal(page.el("signedQueryMode").textContent, "Saved IRIS 5 result (iris.5.glance)");
  assert.equal(page.el("signedQueryMode").className, "badge badge-demo");
  assert.ok(!/live/i.test(page.el("signedQueryMode").textContent));
  assert.match(page.el("signedQueryNote").textContent, /Dec 27, 2026.*Nothing new was sent/);
  assert.equal(page.el("signedQueryEdit").value, SAVED.recognized_text);
  assert.equal(page.el("signedQueryClip").src, EXAMPLE.media_url);
  const shown = page.appCalls.filter((c) => c.fn === "showExternalResults");
  assert.equal(shown.length, 1);
  assert.equal(shown[0].query, SAVED.recognized_text);
  assert.equal(shown[0].search, SAVED.search);

  // Only the example endpoint was used: no recognition request, no real-time session, no camera.
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0);
  assert.equal(page.requestsTo("POST", "/api/realtime/session").length, 0);
  assert.equal(page.cameraRequests.length, 0);
  assert.equal(page.requests.filter((r) => r.method === "POST").length, 1);
});

test("See results skips the rest of the example clip; closing the example shows nothing", async () => {
  const routes = { "POST /api/search/sign/examples/*": () => ({ status: 200, body: SAVED }) };
  const a = await loadPage({ examples: [EXAMPLE], routes });
  a.el("trySignedExampleBtn").click();
  await a.flush();
  a.el("exampleResultsBtn").click();
  await a.flush();
  assert.equal(a.el("signModal").visible, false);
  assert.equal(a.appCalls.filter((c) => c.fn === "showExternalResults").length, 1);

  const b = await loadPage({ examples: [EXAMPLE], routes });
  b.el("trySignedExampleBtn").click();
  await b.flush();
  b.el("closeSignModalBtn").click();
  await b.advance(20000);
  assert.equal(b.el("signedQueryBanner").visible, false);
  assert.equal(b.appCalls.filter((c) => c.fn === "showExternalResults").length, 0);
});

test("a failed example request says so and shows no result", async () => {
  const page = await loadPage({ examples: [EXAMPLE], routes: { "POST /api/search/sign/examples/*": () => ({ status: 404, body: { detail: "That signed example is not available." } }) } });
  page.el("trySignedExampleBtn").click();
  await page.flush();
  assert.match(page.el("signModalStatus").textContent, /not available/);
  assert.equal(page.el("signedQueryBanner").visible, false);
  assert.equal(page.el("exampleResultsBtn").visible, false);
});

// ------------------------------------------------------------------ camera, regular (REST) path
test("camera take: 640x480, mirrored preview, countdown, progress, stop, live label", async () => {
  const page = await loadPage({ status: liveStatus, routes: signRoute(LIVE) });
  page.el("openSignSearchBtn").click();
  await page.flush();
  assert.equal(page.el("signModeNotice").visible, false);
  page.el("startCamBtn").click();
  await page.flush();

  assert.deepEqual(JSON.parse(JSON.stringify(page.cameraRequests[0])), {
    video: { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 30 } }, audio: false,
  });
  assert.equal(page.el("webcamPreview").classList.contains("mirrored"), true);
  assert.equal(page.el("realtimeBadge").visible, false);

  page.el("recordSignBtn").click();
  await page.flush();
  assert.equal(page.el("signCountdown").visible, true);
  assert.equal(page.el("signCountdown").textContent, "3");
  assert.equal(page.recorders.length, 0); // not recording during the countdown
  await page.advance(1000);
  assert.equal(page.el("signCountdown").textContent, "2");
  await page.advance(2000);
  assert.equal(page.el("signCountdown").visible, false);
  assert.equal(page.recorders.length, 1);
  assert.equal(page.recorders[0].state, "recording");
  assert.equal(page.el("stopSignBtn").disabled, false);
  assert.equal(page.el("cancelSignBtn").visible, true);

  await page.advance(4000);
  assert.equal(page.el("signProgress").visible, true);
  assert.equal(page.el("signProgress").getAttribute("aria-valuenow"), "4");
  assert.match(page.el("signProgressText").textContent, /4\.0 s of 12 s/);

  page.el("stopSignBtn").click();
  await page.flush();
  const [upload] = page.requestsTo("POST", "/api/search/sign");
  assert.equal(upload.body.entries[0].name, "file");
  assert.equal(upload.body.entries[0].filename, "signed_query.webm");
  assert.equal(page.el("signModal").visible, false);
  assert.equal(page.el("signedQueryMode").textContent, "Live IRIS 5 (iris.5.glance)");
  assert.equal(page.el("signedQueryMode").className, "badge badge-live");
  assert.match(page.el("signedQueryNote").textContent, /23\.5 s/);
  assert.equal(page.tracks[0].stopped, true); // camera released
  assert.equal(page.appCalls.filter((c) => c.fn === "showExternalResults").length, 1);
});

test("recording stops on its own after 12 seconds", async () => {
  const page = await loadPage({ status: liveStatus, routes: signRoute(LIVE) });
  await startRecording(page);
  await page.advance(11800);
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0);
  await page.advance(400);
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 1);
  assert.equal(page.recorders[0].state, "inactive");
});

test("the search scope is sent with the clip", async () => {
  const page = await loadPage({ status: liveStatus, routes: signRoute(LIVE) });
  page.scopeVideoId = "deaf-community";
  await startRecording(page);
  await page.advance(2000);
  page.el("stopSignBtn").click();
  await page.flush();
  const [upload] = page.requestsTo("POST", "/api/search/sign");
  assert.equal(upload.body.get("video_id"), "deaf-community");
});

test("a clip the server replays from its saved results is labeled saved", async () => {
  const page = await loadPage({ status: liveStatus, routes: signRoute(SAVED) });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("signClipInput").files = [page.file("clip.mp4", 10)];
  page.el("signUploadForm").dispatch("submit");
  await page.flush();
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 1);
  assert.equal(page.el("signedQueryMode").textContent, "Saved IRIS 5 result (iris.5.glance)");
  assert.ok(!/live/i.test(page.el("signedQueryMode").textContent));
});

test("clips longer than 20 seconds are refused before anything is sent", async () => {
  const page = await loadPage({ status: rtStatus, realtime: fakeRealtime(), routes: signRoute(LIVE) });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("signClipInput").files = [page.file("long.mp4", 45)];
  page.el("signUploadForm").dispatch("submit");
  await page.flush();
  assert.match(page.el("signModalStatus").textContent, /45 seconds long.*20 seconds or less/);
  page.el("liveClipBtn").click();
  await page.flush();
  assert.match(page.el("signModalStatus").textContent, /20 seconds or less/);
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0);
  assert.equal(page.requestsTo("POST", "/api/realtime/session").length, 0);
});

test("server refusals and network failures are shown, never replaced by a result", async () => {
  const refused = await loadPage({ routes: signRoute({ detail: "Signed search can't recognize a new clip right now: this server has no Sign-Speak API key." }, 503) });
  refused.el("openSignSearchBtn").click();
  await refused.flush();
  refused.el("signClipInput").files = [refused.file("clip.mp4")];
  refused.el("signUploadForm").dispatch("submit");
  await refused.flush();
  assert.match(refused.el("signModalStatus").textContent, /no Sign-Speak API key/);
  assert.equal(refused.el("signModal").visible, true);
  assert.equal(refused.el("signedQueryBanner").visible, false);
  assert.equal(refused.appCalls.filter((c) => c.fn === "showExternalResults").length, 0);

  const down = await loadPage({ status: liveStatus, routes: { "POST /api/search/sign": () => { throw new TypeError("Failed to fetch"); } } });
  down.el("openSignSearchBtn").click();
  await down.flush();
  down.el("signClipInput").files = [down.file("clip.mp4")];
  down.el("signUploadForm").dispatch("submit");
  await down.flush();
  assert.match(down.el("signModalStatus").textContent, /Could not reach the SignSeek server/);
  assert.equal(down.el("signedQueryBanner").visible, false);

  const empty = await loadPage({ status: liveStatus, routes: signRoute({ ...LIVE, recognized_text: "" }) });
  empty.el("openSignSearchBtn").click();
  await empty.flush();
  empty.el("signClipInput").files = [empty.file("clip.mp4")];
  empty.el("signUploadForm").dispatch("submit");
  await empty.flush();
  assert.match(empty.el("signModalStatus").textContent, /didn't recognize any signing/);
  assert.equal(empty.el("signedQueryBanner").visible, false);
});

// ------------------------------------------------------------------ cancel and close
for (const [name, closeIt] of [
  ["the Close button", (page) => page.el("closeSignModalBtn").click()],
  ["the Escape key", (page) => page.key("Escape")],
  ["another script hiding the dialog", (page) => page.el("signModal").classList.add("hidden")],
]) {
  test("closing the dialog mid-recording with " + name + " cancels and discards the clip", async () => {
    const page = await loadPage({ status: liveStatus, routes: signRoute(LIVE) });
    await startRecording(page);
    await page.advance(2000);
    assert.equal(page.recorders[0].state, "recording");

    closeIt(page);
    await page.flush();
    await page.advance(15000); // well past the auto-stop time

    assert.equal(page.recorders[0].state, "inactive");
    assert.equal(page.tracks[0].stopped, true);
    assert.equal(page.el("signModal").visible, false);
    assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0); // the clip was never uploaded
    assert.equal(page.el("signedQueryBanner").visible, false);
    assert.equal(page.appCalls.filter((c) => c.fn === "showExternalResults" || c.fn === "runSearch").length, 0);
  });
}

test("closing during the countdown never starts a recording", async () => {
  const page = await loadPage({ status: liveStatus, routes: signRoute(LIVE) });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("startCamBtn").click();
  await page.flush();
  page.el("recordSignBtn").click();
  await page.advance(1000);
  page.el("closeSignModalBtn").click();
  await page.advance(10000);
  assert.equal(page.recorders.length, 0);
  assert.equal(page.tracks[0].stopped, true);
});

test("Cancel while recording keeps the camera on and sends nothing", async () => {
  const page = await loadPage({ status: liveStatus, routes: signRoute(LIVE) });
  await startRecording(page);
  await page.advance(1500);
  page.el("cancelSignBtn").click();
  await page.advance(15000);
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0);
  assert.equal(page.tracks[0].stopped, false);
  assert.equal(page.el("signModal").visible, true);
  assert.equal(page.el("recordSignBtn").disabled, false);
  assert.match(page.el("signModalStatus").textContent, /thrown away and nothing was sent/);
});

test("Cancel while waiting aborts the request and ignores a late answer", async () => {
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const page = await loadPage({ status: liveStatus, routes: { "POST /api/search/sign": async () => { await gate; return { status: 200, body: LIVE }; } } });
  await startRecording(page);
  await page.advance(2000);
  page.el("stopSignBtn").click();
  await page.flush();
  await page.advance(5000);
  assert.match(page.el("signModalStatus").textContent, /Recognizing with IRIS 5… [45] s \(a new clip took/); // elapsed time is shown
  const [upload] = page.requestsTo("POST", "/api/search/sign");
  page.el("cancelSignBtn").click();
  await page.flush();
  assert.equal(upload.signal.aborted, true);
  assert.match(page.el("signModalStatus").textContent, /already been sent.*thrown away/);
  release();
  await page.flush();
  assert.equal(page.el("signedQueryBanner").visible, false);
  assert.equal(page.appCalls.filter((c) => c.fn === "showExternalResults").length, 0);
});

test("a take shorter than a second is not sent", async () => {
  const page = await loadPage({ status: liveStatus, routes: signRoute(LIVE) });
  await startRecording(page);
  await page.advance(300);
  page.el("stopSignBtn").click();
  await page.flush();
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0);
  assert.match(page.el("signModalStatus").textContent, /too short/);
});

test("a denied camera is explained", async () => {
  const page = await loadPage({ status: liveStatus, cameraError: "NotAllowedError" });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("startCamBtn").click();
  await page.flush();
  assert.match(page.el("signModalStatus").textContent, /camera isn't available \(NotAllowedError\)/);
  assert.equal(page.el("recordSignBtn").disabled, true);
});

// ------------------------------------------------------------------ real time
test("real-time take: session opens with the camera, interim text shows, latency is measured and labeled", async () => {
  const rt = fakeRealtime();
  const page = await loadPage({
    status: rtStatus, realtime: rt,
    routes: {
      "POST /api/realtime/session": () => ({ status: 200, body: SESSION }),
      "GET /api/search": () => ({ status: 200, body: SEARCH }),
      ...signRoute(LIVE),
    },
  });
  page.el("openSignSearchBtn").click();
  await page.flush();
  assert.equal(page.el("liveClipBtn").visible, true);
  page.el("startCamBtn").click();
  await page.flush();

  const [mint] = page.requestsTo("POST", "/api/realtime/session");
  assert.equal(mint.headers["X-SignSeek-Request"], "1");
  assert.equal(mint.body, undefined); // the page sends no session settings
  const session = rt.made[0];
  assert.deepEqual(session.calls, ["connect"]);
  assert.equal(session.creds.client_secret, SESSION.client_secret);
  // The session is opened early, but through a relay that holds the camera picture back:
  // the camera picture does not leave the device before a take is being recorded.
  const [copy] = page.clones;
  assert.equal(session.track, copy.track);
  assert.notEqual(session.track, page.tracks[0]);
  assert.equal(copy.cloneOf, page.tracks[0]);
  assert.equal(session.sendingAt.connect, false);
  assert.equal(copy.enabled, false);
  assert.equal(page.tracks[0].enabled, true); // the preview is not affected
  assert.match(page.el("signModalStatus").textContent, /camera picture is not sent until you record/);
  assert.equal(page.el("realtimeBadge").textContent, "Live recognition: ready");

  page.el("recordSignBtn").click();
  await page.flush();
  await page.advance(2900);
  assert.equal(copy.enabled, false); // still held back during the 3-2-1 countdown
  await page.advance(100);
  assert.deepEqual(session.calls, ["connect", "start"]);
  assert.equal(session.sendingAt.start, true); // switched on exactly when recording starts
  assert.equal(copy.enabled, true);
  assert.match(page.el("signStageLabel").textContent, /live recognition/);
  assert.equal(page.recorders.length, 1); // backup recording in case the live call fails
  assert.equal(page.recorders[0].stream.getVideoTracks()[0], page.tracks[0]);

  session.opts.onDelta({ text: "Deaf", itemId: "item_1", segments: [] });
  assert.match(page.el("signInterimText").textContent, /Live text so far.*Deaf/);
  await page.advance(3000);
  page.el("stopSignBtn").click();
  await page.flush();

  assert.deepEqual(session.calls, ["connect", "start", "stop", "hangUp"]);
  assert.deepEqual(copy.enabledLog, [false, true, false, false]); // off, on for the take, off at Stop, off at hang-up
  assert.equal(copy.stopped, true);
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0); // nothing uploaded when the live call works
  const [search] = page.requestsTo("GET", "/api/search");
  assert.match(search.url, /q=Deaf\+culture/);
  assert.equal(page.el("signedQueryMode").textContent, "Live IRIS 5 · real time (iris.5.glance)");
  assert.match(page.el("signedQueryNote").textContent, /1\.9 s after you stopped signing/);
  assert.equal(page.el("signedQueryEdit").value, "Deaf culture");
  assert.equal(page.tracks[0].stopped, true);
  assert.equal(page.el("signModal").visible, false);
});

test("if the live result never arrives, the backup recording is sent and labeled as a regular live job", async () => {
  const rt = fakeRealtime({ stop: async () => { const e = new Error("The final result did not arrive in time."); e.name = "RealtimeError"; e.code = "final_timeout"; throw e; } });
  const page = await loadPage({ status: rtStatus, realtime: rt, routes: { "POST /api/realtime/session": () => ({ status: 200, body: SESSION }), ...signRoute(LIVE) } });
  await startRecording(page);
  await page.advance(2500);
  page.el("stopSignBtn").click();
  await page.flush();
  assert.deepEqual(rt.made[0].calls, ["connect", "start", "stop", "hangUp"]);
  const [upload] = page.requestsTo("POST", "/api/search/sign");
  assert.equal(upload.body.entries[0].filename, "signed_query.webm");
  assert.equal(page.el("signedQueryMode").textContent, "Live IRIS 5 (iris.5.glance)");
  assert.ok(!/real time/.test(page.el("signedQueryMode").textContent));
});

test("if a session can't be started, the take is recorded and sent the regular way", async () => {
  const rt = fakeRealtime();
  const page = await loadPage({
    status: rtStatus, realtime: rt,
    routes: { "POST /api/realtime/session": () => ({ status: 429, body: { detail: "Too many real-time sessions were started. Wait a moment, or record a clip instead." } }), ...signRoute(LIVE) },
  });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("startCamBtn").click();
  await page.flush();
  assert.match(page.el("realtimeBadge").textContent, /unavailable, will record a clip/);
  page.el("recordSignBtn").click();
  await page.flush();
  assert.match(page.el("signModalStatus").textContent, /Too many real-time sessions.*Recording a clip instead/);
  await page.advance(1200 + 3000);
  assert.equal(page.recorders.length, 1);
  assert.equal(rt.made[0].calls.includes("connect"), false);
  await page.advance(2000);
  page.el("stopSignBtn").click();
  await page.flush();
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 1);
  assert.equal(page.el("signedQueryMode").textContent, "Live IRIS 5 (iris.5.glance)");
});

test("closing mid-recording in real-time mode hangs up, and nothing is searched", async () => {
  const rt = fakeRealtime();
  const page = await loadPage({ status: rtStatus, realtime: rt, routes: { "POST /api/realtime/session": () => ({ status: 200, body: SESSION }), "GET /api/search": () => ({ status: 200, body: SEARCH }), ...signRoute(LIVE) } });
  await startRecording(page);
  await page.advance(2000);
  page.el("closeSignModalBtn").click();
  await page.advance(15000);
  assert.deepEqual(rt.made[0].calls, ["connect", "start", "hangUp"]);
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0);
  assert.equal(page.requestsTo("GET", "/api/search").length, 0);
  assert.equal(page.el("signedQueryBanner").visible, false);
  assert.equal(page.tracks[0].stopped, true);
  assert.equal(page.clones[0].enabled, false);
  assert.equal(page.clones[0].stopped, true);
});

// ------------------------------------------------------------------ the camera picture is only sent while recording
const rtRoutes = (extra = {}) => ({
  "POST /api/realtime/session": () => ({ status: 200, body: SESSION }),
  "GET /api/search": () => ({ status: 200, body: SEARCH }),
  ...signRoute(LIVE), ...extra,
});

test("Cancel during the countdown: the camera picture was never sent, and the message is true", async () => {
  const rt = fakeRealtime();
  const page = await loadPage({ status: rtStatus, realtime: rt, routes: rtRoutes() });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("startCamBtn").click();
  await page.flush();
  page.el("recordSignBtn").click();
  await page.advance(1500); // mid-countdown
  page.el("cancelSignBtn").click();
  await page.advance(15000);

  const [copy] = page.clones;
  assert.ok(!copy.enabledLog.includes(true)); // never switched on
  assert.equal(copy.stopped, true);
  assert.deepEqual(rt.made[0].calls, ["connect", "hangUp"]); // slr.start was never sent
  assert.equal(page.recorders.length, 0);
  assert.equal(page.el("signModalStatus").textContent, "Canceled before recording started. Your camera picture was not sent.");
  assert.equal(page.tracks[0].stopped, false); // camera stays on for another try
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0);
});

test("an idle camera never sends its picture, however long it stays on", async () => {
  const rt = fakeRealtime();
  const page = await loadPage({ status: rtStatus, realtime: rt, routes: rtRoutes() });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("startCamBtn").click();
  await page.advance(120000, 1000);
  assert.ok(page.clones.length >= 1);
  for (const copy of page.clones) assert.ok(!copy.enabledLog.includes(true));
  for (const session of rt.made) assert.equal(session.sendingAt.connect, false);
  assert.ok(rt.made.every((session) => session.track !== page.tracks[0]));
});

test("if live recognition does not start, the picture is switched off again and the recording is used", async () => {
  const rt = fakeRealtime({ start: async () => { const e = new Error("no"); e.name = "RealtimeError"; e.code = "start_timeout"; throw e; } });
  const page = await loadPage({ status: rtStatus, realtime: rt, routes: rtRoutes() });
  await startRecording(page);
  await page.flush();
  assert.equal(page.clones[0].enabled, false);
  assert.equal(page.el("signStageLabel").textContent, "Recording");
  await page.advance(2000);
  page.el("stopSignBtn").click();
  await page.flush();
  assert.ok(!rt.made[0].calls.includes("stop"));
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 1);
  assert.equal(page.el("signedQueryMode").textContent, "Live IRIS 5 (iris.5.glance)");
});

test("a camera that can't be relayed is never handed to a live session", async () => {
  const rt = fakeRealtime();
  const page = await loadPage({ status: rtStatus, realtime: rt, noTrackClone: true, routes: rtRoutes() });
  await startRecording(page);
  await page.advance(2000);
  page.el("stopSignBtn").click();
  await page.flush();
  assert.equal(rt.made.length, 0);
  assert.equal(page.requestsTo("POST", "/api/realtime/session").length, 0);
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 1); // recorded and sent the regular way
});

test("a relay with no camera picture falls back to the recording", async () => {
  const rt = fakeRealtime({ noPicture: true });
  const page = await loadPage({ status: rtStatus, realtime: rt, routes: rtRoutes() });
  await startRecording(page);
  await page.advance(2000);
  page.el("stopSignBtn").click();
  await page.flush();
  assert.deepEqual(rt.made[0].calls, ["connect", "hangUp"]);
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 1);
  assert.ok(page.statusRefreshes >= 2); // after the mint and after the upload
});

// ------------------------------------------------------------------ retries after a live failure
test("after a live take fails, another session is not started straight away; a later take tries again", async () => {
  const fail = async () => { const e = new Error("gone"); e.name = "RealtimeError"; e.code = "insufficient_credits"; throw e; };
  const rt = fakeRealtime({ stop: fail });
  const page = await loadPage({
    status: rtStatus, realtime: rt,
    routes: rtRoutes(signRoute({ detail: "Sign-Speak API HTTP 402 (insufficient_credits)" }, 402)),
  });
  await startRecording(page);
  await page.advance(2000);
  page.el("stopSignBtn").click();
  await page.flush();
  assert.match(page.el("signModalStatus").textContent, /insufficient_credits/);
  assert.equal(page.el("signModal").visible, true);
  assert.equal(page.requestsTo("POST", "/api/realtime/session").length, 1); // no eager second start
  assert.equal(page.el("realtimeBadge").textContent, "Live recognition: starts when you record");

  await page.advance(21000, 1000);
  assert.equal(page.requestsTo("POST", "/api/realtime/session").length, 1); // still waiting for the user
  page.el("recordSignBtn").click();
  await page.flush();
  assert.equal(page.requestsTo("POST", "/api/realtime/session").length, 2); // the next take tries live again
});

test("a session that could not start is retried on a later take, not on every take", async () => {
  let mints = 0;
  const rt = fakeRealtime();
  const page = await loadPage({
    status: rtStatus, realtime: rt,
    routes: rtRoutes({
      "POST /api/realtime/session": () => (++mints === 1 ? { status: 502, body: { detail: "Could not reach Sign-Speak to start a real-time session." } } : { status: 200, body: SESSION }),
      ...signRoute({ detail: "busy" }, 503),
    }),
  });
  await startRecording(page); // within the wait: records a clip, no second start
  assert.equal(mints, 1);
  await page.advance(2000);
  page.el("stopSignBtn").click();
  await page.flush();
  assert.equal(page.el("signModal").visible, true);
  assert.equal(mints, 1);

  await page.advance(20000, 1000);
  page.el("recordSignBtn").click();
  await page.flush();
  await page.advance(3000);
  assert.equal(mints, 2);
  assert.deepEqual(rt.made.at(-1).calls, ["connect", "start"]); // real time is back without reopening the dialog
});

// ------------------------------------------------------------------ a broken recorder
test("a recorder that won't start: the regular path says so and the controls still work", async () => {
  const page = await loadPage({ status: liveStatus, recorderFault: "start", routes: signRoute(LIVE) });
  await startRecording(page);
  assert.match(page.el("signModalStatus").textContent, /can't record video/);
  assert.equal(page.el("recordSignBtn").disabled, false); // not stuck in "preparing"
  assert.equal(page.el("stopSignBtn").disabled, true);
  assert.equal(page.el("cancelSignBtn").visible, false);
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0);
});

for (const fault of ["start", "stop", "silent"]) {
  test("a broken backup recorder (" + fault + ") does not hold back a finished live result", async () => {
    const rt = fakeRealtime();
    const page = await loadPage({ status: rtStatus, realtime: rt, recorderFault: fault, routes: rtRoutes() });
    await startRecording(page);
    assert.deepEqual(rt.made[0].calls, ["connect", "start"]);
    await page.advance(2000);
    page.el("stopSignBtn").click();
    await page.flush();
    await page.advance(1500); // at most a short wait for the recording, which is only shown back
    assert.equal(page.el("signedQueryMode").textContent, "Live IRIS 5 · real time (iris.5.glance)");
    assert.equal(page.el("signModal").visible, false);
    assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0);
  });
}

test("a recorder that never hands over the recording ends with a clear message, not a hang", async () => {
  const page = await loadPage({ status: liveStatus, recorderFault: "silent", routes: signRoute(LIVE) });
  await startRecording(page);
  await page.advance(2000);
  page.el("stopSignBtn").click();
  await page.advance(4000);
  assert.match(page.el("signModalStatus").textContent, /Nothing was recorded/);
  assert.equal(page.el("recordSignBtn").disabled, false);
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0);
});

test("an idle live session is closed after 90 seconds and reopened on the next take", async () => {
  const rt = fakeRealtime();
  const page = await loadPage({ status: rtStatus, realtime: rt, routes: { "POST /api/realtime/session": () => ({ status: 200, body: SESSION }), "GET /api/search": () => ({ status: 200, body: SEARCH }) } });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("startCamBtn").click();
  await page.flush();
  await page.advance(90000, 1000);
  assert.deepEqual(rt.made[0].calls, ["connect", "hangUp"]);
  assert.equal(page.el("realtimeBadge").textContent, "Live recognition: starts when you record");
  page.el("recordSignBtn").click();
  await page.flush();
  await page.advance(3000);
  assert.equal(rt.made.length, 2);
  assert.deepEqual(rt.made[1].calls, ["connect", "start"]);
});

test("a chosen clip can be recognized live, and is labeled as a chosen clip", async () => {
  const rt = fakeRealtime();
  const page = await loadPage({ status: rtStatus, realtime: rt, routes: { "POST /api/realtime/session": () => ({ status: 200, body: SESSION }), "GET /api/search": () => ({ status: 200, body: SEARCH }), ...signRoute(LIVE) } });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("signClipInput").files = [page.file("query.mp4", 8)];
  page.el("liveClipBtn").click();
  await page.flush();

  const session = rt.made[0];
  assert.equal(session.track.id, "clip-track"); // video captured from the playing clip, not a camera
  assert.equal(page.cameraRequests.length, 0);
  assert.deepEqual(session.calls, ["connect", "start"]);
  assert.match(page.el("signStageLabel").textContent, /Live recognition of a chosen clip/);
  assert.ok(page.el("webcamPreview").plays >= 1);
  assert.equal(page.el("webcamPreview").classList.contains("mirrored"), false);

  page.el("webcamPreview").currentTime = 8;
  page.el("webcamPreview").end();
  await page.flush();
  assert.deepEqual(session.calls, ["connect", "start", "stop", "hangUp"]);
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 0);
  assert.equal(page.el("signedQueryMode").textContent, "Live IRIS 5 · real time · chosen clip (iris.5.glance)");
  assert.match(page.el("signedQueryNote").textContent, /chosen video clip, not a camera.*1\.9 s after the clip ended/);
});

test("live clip recognition falls back to a regular request when the call fails", async () => {
  const rt = fakeRealtime({ connect: async () => { const e = new Error("no"); e.name = "RealtimeError"; e.code = "admit_timeout"; throw e; } });
  const page = await loadPage({ status: rtStatus, realtime: rt, routes: { "POST /api/realtime/session": () => ({ status: 200, body: SESSION }), ...signRoute(LIVE) } });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("signClipInput").files = [page.file("query.mp4", 8)];
  page.el("liveClipBtn").click();
  await page.flush();
  const [upload] = page.requestsTo("POST", "/api/search/sign");
  assert.equal(upload.body.entries[0].filename, "query.mp4");
  assert.equal(page.el("signedQueryMode").textContent, "Live IRIS 5 (iris.5.glance)");
});

async function liveClipPage(rt, extra = {}, sign = LIVE) {
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const page = await loadPage({
    status: rtStatus, realtime: rt,
    routes: rtRoutes({ "POST /api/search/sign": async () => { await gate; return { status: 200, body: sign }; }, ...extra }),
  });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("signClipInput").files = [page.file("query.mp4", 8)];
  return { page, release };
}

test("while a failed live clip is sent the regular way, the stage no longer says live", async () => {
  const rt = fakeRealtime({ connect: async () => { const e = new Error("no"); e.name = "RealtimeError"; e.code = "admit_timeout"; throw e; } });
  const { page, release } = await liveClipPage(rt);
  page.el("liveClipBtn").click();
  await page.flush();
  await page.advance(5000);
  // The regular request is in flight (about 24 s in real use). Nothing on screen may call it live.
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 1);
  assert.equal(page.el("signStageLabel").textContent, "Your clip");
  assert.ok(!/live/i.test(page.el("signStageLabel").textContent));
  assert.ok(!page.el("signStageLabel").classList.contains("live"));
  assert.equal(page.el("signInterimText").visible, false);
  assert.match(page.el("signModalStatus").textContent, /Live recognition isn't available \(admit timeout\)\. Sending the clip the regular way\. Recognizing with IRIS 5/);
  release();
  await page.flush();
  assert.equal(page.el("signedQueryMode").textContent, "Live IRIS 5 (iris.5.glance)");
});

test("a saved result shown after a failed live attempt does not claim nothing was sent", async () => {
  const rt = fakeRealtime({ stop: async () => { const e = new Error("late"); e.name = "RealtimeError"; e.code = "final_timeout"; throw e; } });
  const { page, release } = await liveClipPage(rt, {}, { ...SAVED, saved_source: "local" });
  page.el("liveClipBtn").click();
  await page.flush();
  page.el("webcamPreview").currentTime = 8;
  page.el("webcamPreview").end(); // the whole clip was streamed, then the final text never came
  await page.flush();
  assert.deepEqual(rt.made[0].calls, ["connect", "start", "stop", "hangUp"]);
  assert.equal(page.el("signStageLabel").textContent, "Your clip");
  release();
  await page.flush();
  assert.equal(page.el("signedQueryMode").textContent, "Saved IRIS 5 result (iris.5.glance)");
  const note = page.el("signedQueryNote").textContent;
  assert.ok(!/Nothing new was sent/.test(note), note);
  assert.match(note, /real-time attempt was made first and did not finish.*may have been sent to Sign-Speak just now/);
});

test("a saved result with no live attempt still says nothing was sent; a Sign-Speak replay says it was", async () => {
  // The session could not even be minted, so no video went anywhere.
  const rt = fakeRealtime();
  const { page, release } = await liveClipPage(rt, { "POST /api/realtime/session": () => ({ status: 429, body: { detail: "Too many real-time sessions were started." } }) }, { ...SAVED, saved_source: "local" });
  page.el("liveClipBtn").click();
  await page.flush();
  release();
  await page.flush();
  assert.match(page.el("signedQueryNote").textContent, /Nothing new was sent to Sign-Speak/);

  const b = await loadPage({ status: liveStatus, routes: signRoute({ ...SAVED, saved_source: "sign_speak", example_id: null }) });
  b.el("openSignSearchBtn").click();
  await b.flush();
  b.el("signClipInput").files = [b.file("clip.mp4", 10)];
  b.el("signUploadForm").dispatch("submit");
  await b.flush();
  assert.equal(b.el("signedQueryMode").textContent, "Saved IRIS 5 result (iris.5.glance)");
  assert.match(b.el("signedQueryNote").textContent, /sent to Sign-Speak, which returned that earlier result/);
  assert.ok(!/Nothing new was sent/.test(b.el("signedQueryNote").textContent));
});

for (const [name, breakIt, waitMs] of [
  ["stops moving", () => {}, 3000],
  ["reports a playback error", (page) => page.el("webcamPreview").fail(), 0],
  ["never starts playing", (page) => { page.playHangs = true; }, 3000],
]) {
  test("a clip that " + name + " cannot hold a live session open", async () => {
    const rt = fakeRealtime();
    const { page, release } = await liveClipPage(rt);
    if (name === "never starts playing") breakIt(page);
    page.el("liveClipBtn").click();
    await page.flush();
    assert.deepEqual(rt.made[0].calls, ["connect", "start"]);
    if (name !== "never starts playing") breakIt(page);
    await page.advance(waitMs + 100);
    await page.flush();
    // Hung up within seconds, not held for as long as the video stays stuck.
    assert.deepEqual(rt.made[0].calls, ["connect", "start", "hangUp"]);
    assert.equal(page.requestsTo("POST", "/api/search/sign").length, 1);
    assert.equal(page.el("signStageLabel").textContent, "Your clip");
    assert.match(page.el("signModalStatus").textContent, /stopped playing before it finished.*Sending the clip the regular way/);
    await page.advance(100000, 1000);
    assert.deepEqual(rt.made[0].calls, ["connect", "start", "hangUp"]);
    release();
    await page.flush();
    assert.equal(page.el("signedQueryMode").textContent, "Live IRIS 5 (iris.5.glance)");
  });
}

test("a slowly playing clip is cut off by the wall clock, even though it keeps moving", async () => {
  const rt = fakeRealtime();
  const { page } = await liveClipPage(rt);
  page.el("liveClipBtn").click();
  await page.flush();
  const video = page.el("webcamPreview");
  for (let i = 0; i < 125; i++) { video.currentTime += 0.01; await page.advance(100); } // 12.5 s of wall clock for an 8 s clip
  assert.deepEqual(rt.made[0].calls, ["connect", "start"]);
  for (let i = 0; i < 10; i++) { video.currentTime += 0.01; await page.advance(100); } // past 8 s + 5 s
  assert.deepEqual(rt.made[0].calls, ["connect", "start", "hangUp"]);
  assert.equal(page.requestsTo("POST", "/api/search/sign").length, 1);
});

test("a clip the browser can't read is refused at once, without waiting out a timeout", async () => {
  const page = await loadPage({ status: rtStatus, realtime: fakeRealtime(), routes: rtRoutes() });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("signClipInput").files = [page.file("broken.mp4", "unreadable")];
  page.el("liveClipBtn").click();
  await page.flush(); // no timers advanced
  assert.match(page.el("signModalStatus").textContent, /can't play that clip/);
  assert.equal(page.el("liveClipBtn").disabled, false);
  assert.equal(page.requestsTo("POST", "/api/realtime/session").length, 0);
});

// ------------------------------------------------------------------ chips and banner
test("example chips run a typed search and clear an old signed banner", async () => {
  const page = await loadPage({ examples: [EXAMPLE], routes: { "POST /api/search/sign/examples/*": () => ({ status: 200, body: SAVED }) } });
  assert.ok(page.chips.length >= 4);
  page.el("trySignedExampleBtn").click();
  await page.flush();
  page.el("exampleResultsBtn").click();
  await page.flush();
  assert.equal(page.el("signedQueryBanner").visible, true);

  page.chips[1].click();
  assert.deepEqual(page.appCalls.at(-1), { fn: "runSearch", query: page.chips[1].dataset.exampleQuery, autoJump: true });
  assert.equal(page.el("signedQueryBanner").visible, false);
});

test("the recognized text can be edited and searched again; Dismiss hides the banner", async () => {
  const page = await loadPage({ status: liveStatus, routes: signRoute(SAVED) });
  page.el("openSignSearchBtn").click();
  await page.flush();
  page.el("signClipInput").files = [page.file("clip.mp4")];
  page.el("signUploadForm").dispatch("submit");
  await page.flush();
  page.el("signedQueryEdit").value = "Deaf clubs";
  page.el("applySignedQueryBtn").click();
  assert.deepEqual(page.appCalls.at(-1), { fn: "runSearch", query: "Deaf clubs", autoJump: true });
  page.el("dismissSignedBannerBtn").click();
  assert.equal(page.el("signedQueryBanner").visible, false);
});
