(() => {
  const state = {
    status: null,
    videos: [],
    activeVideo: null,
    matches: [],
    activeMatchIndex: -1,
    activeSegmentIndex: -1,
    loopClip: false,
    loopBounds: null,
    mediaStream: null,
    recorder: null,
    recordedChunks: [],
    readinessTimer: null,
  };

  const els = {
    apiModeBadge: document.getElementById("apiModeBadge"),
    videoList: document.getElementById("videoList"),
    libraryCount: document.getElementById("libraryCount"),
    activeVideoTitle: document.getElementById("activeVideoTitle"),
    activeVideoMeta: document.getElementById("activeVideoMeta"),
    videoPlayer: document.getElementById("videoPlayer"),
    visualCaptionOverlay: document.getElementById("visualCaptionOverlay"),
    playPauseBtn: document.getElementById("playPauseBtn"),
    loopClipBtn: document.getElementById("loopClipBtn"),
    timeReadout: document.getElementById("timeReadout"),
    timelineTrack: document.getElementById("timelineTrack"),
    motionCanvas: document.getElementById("motionCanvas"),
    segmentBlocks: document.getElementById("segmentBlocks"),
    matchPins: document.getElementById("matchPins"),
    playhead: document.getElementById("playhead"),
    licenseBar: document.getElementById("licenseBar"),
    segmentsPane: document.getElementById("segmentsPane"),
    matchesPane: document.getElementById("matchesPane"),
    tabSegments: document.getElementById("tabSegments"),
    tabMatches: document.getElementById("tabMatches"),
    tabMatchCount: document.getElementById("tabMatchCount"),
    searchInput: document.getElementById("searchInput"),
    searchScope: document.getElementById("searchScope"),
    matchCounter: document.getElementById("matchCounter"),
    prevMatchBtn: document.getElementById("prevMatchBtn"),
    nextMatchBtn: document.getElementById("nextMatchBtn"),
    indexIrisBtn: document.getElementById("indexIrisBtn"),
    exportMd: document.getElementById("exportMd"),
    exportJson: document.getElementById("exportJson"),
    exportVtt: document.getElementById("exportVtt"),
    exportSrt: document.getElementById("exportSrt"),
    signedQueryBanner: document.getElementById("signedQueryBanner"),
    signedQueryMode: document.getElementById("signedQueryMode"),
    signedQueryEdit: document.getElementById("signedQueryEdit"),
    signedQueryNote: document.getElementById("signedQueryNote"),
    applySignedQueryBtn: document.getElementById("applySignedQueryBtn"),
    resignQueryBtn: document.getElementById("resignQueryBtn"),
    dismissSignedBannerBtn: document.getElementById("dismissSignedBannerBtn"),
    signModal: document.getElementById("signModal"),
    openSignSearchBtn: document.getElementById("openSignSearchBtn"),
    closeSignModalBtn: document.getElementById("closeSignModalBtn"),
    webcamPreview: document.getElementById("webcamPreview"),
    readinessCanvas: document.getElementById("readinessCanvas"),
    lightingBadge: document.getElementById("lightingBadge"),
    contrastBadge: document.getElementById("contrastBadge"),
    framingBadge: document.getElementById("framingBadge"),
    startCamBtn: document.getElementById("startCamBtn"),
    recordSignBtn: document.getElementById("recordSignBtn"),
    stopSignBtn: document.getElementById("stopSignBtn"),
    signUploadForm: document.getElementById("signUploadForm"),
    signClipInput: document.getElementById("signClipInput"),
    signModalStatus: document.getElementById("signModalStatus"),
    uploadModal: document.getElementById("uploadModal"),
    openUploadBtn: document.getElementById("openUploadBtn"),
    closeUploadModalBtn: document.getElementById("closeUploadModalBtn"),
    uploadForm: document.getElementById("uploadForm"),
    uploadStatus: document.getElementById("uploadStatus"),
    toast: document.getElementById("toast"),
  };

  function fmtTime(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return String(m).padStart(2, "0") + ":" + String(r).padStart(2, "0");
  }

  function showToast(msg) {
    els.toast.textContent = msg;
    els.toast.classList.remove("hidden");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => els.toast.classList.add("hidden"), 3600);
  }

  function sourceLabel(src) {
    if (src === "iris5_live") return { text: "Live IRIS 5", cls: "badge-live" };
    if (src === "human_corrected") return { text: "Human Corrected", cls: "badge-live" };
    if (src === "demo_sample") return { text: "Demo Sample", cls: "badge-demo" };
    return { text: "Unindexed", cls: "badge-neutral" };
  }

  function renderApiBadge(statusRes) {
    const st = statusRes.api_state || "unconfigured";
    els.apiModeBadge.title = statusRes.api_state_detail || "";
    if (st === "ready") {
      els.apiModeBadge.textContent = "IRIS 5 Live Verified (" + statusRes.default_model + ")";
      els.apiModeBadge.className = "badge badge-live";
    } else if (st === "credits_exhausted") {
      els.apiModeBadge.textContent = "IRIS 5 Auth OK · 0 Credits (HTTP 402)";
      els.apiModeBadge.className = "badge badge-demo";
    } else if (st === "unverified") {
      els.apiModeBadge.textContent = "IRIS 5 Key Set · Unverified";
      els.apiModeBadge.className = "badge badge-demo";
    } else {
      els.apiModeBadge.textContent = "Demo Mode (Set SIGN_SPEAK_API_KEY)";
      els.apiModeBadge.className = "badge badge-demo";
    }
  }

  async function init() {
    const [statusRes, videosRes] = await Promise.all([
      fetch("/api/status").then((r) => r.json()),
      fetch("/api/videos").then((r) => r.json()),
    ]);
    state.status = statusRes;
    state.videos = videosRes;
    renderApiBadge(statusRes);
    renderLibrary();
    if (state.videos.length > 0) {
      selectVideo(state.videos[0].video_id);
    }
  }

  function renderLibrary() {
    els.libraryCount.textContent = state.videos.length + " video" + (state.videos.length === 1 ? "" : "s");
    els.videoList.innerHTML = "";
    for (const v of state.videos) {
      const li = document.createElement("li");
      li.className = "video-item" + (state.activeVideo && state.activeVideo.video_id === v.video_id ? " active" : "");
      const badge = sourceLabel(v.index_source);
      li.innerHTML =
        '<div class="video-item-title"></div>' +
        '<div class="video-item-meta"><span>' + fmtTime(v.duration_sec) + " · " + v.segments.length + ' segs</span><span class="badge ' + badge.cls + '">' + badge.text + "</span></div>";
      li.querySelector(".video-item-title").textContent = v.title;
      li.addEventListener("click", () => selectVideo(v.video_id));
      els.videoList.appendChild(li);
    }
  }

  function selectVideo(videoId, seekToSec = null) {
    const vid = state.videos.find((v) => v.video_id === videoId);
    if (!vid) return;
    const changed = !state.activeVideo || state.activeVideo.video_id !== vid.video_id;
    state.activeVideo = vid;
    renderLibrary();

    els.activeVideoTitle.textContent = vid.title;
    const badge = sourceLabel(vid.index_source);
    els.activeVideoMeta.innerHTML =
      fmtTime(vid.duration_sec) + " · " + vid.width + "x" + vid.height + " · " + vid.segments.length +
      ' segments · <span class="badge ' + badge.cls + '">' + badge.text + "</span>";

    const cropInput = document.getElementById("signerCropInput");
    if (cropInput && (changed || cropInput.dataset.saved !== (vid.signer_crop || ""))) {
      cropInput.value = vid.signer_crop || "";
      cropInput.dataset.saved = vid.signer_crop || "";
    }
    els.exportMd.href = "/api/videos/" + vid.video_id + "/export/md";
    els.exportJson.href = "/api/videos/" + vid.video_id + "/export/json";
    els.exportVtt.href = "/api/videos/" + vid.video_id + "/export/vtt";
    els.exportSrt.href = "/api/videos/" + vid.video_id + "/export/srt";

    els.licenseBar.replaceChildren();
    const addLabel = (label, value) => {
      const strong = document.createElement("strong");
      strong.textContent = label;
      els.licenseBar.append(strong, document.createTextNode(" " + (value || "")));
    };
    addLabel("Media License:", vid.license_name);
    if (vid.attribution) {
      els.licenseBar.append(document.createTextNode(" · "));
      addLabel("Attribution:", vid.attribution);
    }
    if (vid.source_url) {
      try {
        const url = new URL(vid.source_url, window.location.href);
        if (url.protocol === "https:" || url.protocol === "http:") {
          const link = document.createElement("a");
          link.href = url.href;
          link.target = "_blank";
          link.rel = "noopener";
          link.textContent = "Source";
          els.licenseBar.append(document.createTextNode(" · "), link);
        }
      } catch (_) {
        // Ignore invalid source URLs.
      }
    }

    if (changed) {
      state.loopBounds = null;
      state.activeSegmentIndex = -1;
      els.visualCaptionOverlay.textContent = "";
      els.videoPlayer.src = vid.media_url;
      els.videoPlayer.load();
    }
    if (seekToSec !== null) {
      seekPlayer(seekToSec);
    }

    renderMotionSparkline(vid);
    renderTimelineSegments(vid);
    renderSegmentsList(vid);
    renderMatchPins();
  }

  function renderMotionSparkline(vid) {
    const canvas = els.motionCanvas;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    const pts = vid.motion_profile || [];
    if (pts.length < 2) return;

    ctx.beginPath();
    ctx.moveTo(0, h);
    for (let i = 0; i < pts.length; i++) {
      const x = (i / (pts.length - 1)) * w;
      const y = h - pts[i] * (h - 8) - 4;
      ctx.lineTo(x, y);
    }
    ctx.lineTo(w, h);
    ctx.closePath();
    ctx.fillStyle = "rgba(56, 189, 248, 0.25)";
    ctx.fill();

    ctx.beginPath();
    for (let i = 0; i < pts.length; i++) {
      const x = (i / (pts.length - 1)) * w;
      const y = h - pts[i] * (h - 8) - 4;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = "#38bdf8";
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }

  function renderTimelineSegments(vid) {
    els.segmentBlocks.innerHTML = "";
    const total = Math.max(vid.duration_sec, 0.1);
    for (const seg of vid.segments) {
      const div = document.createElement("div");
      div.className = "seg-block";
      div.style.left = (Math.max(0, seg.start_sec) / total * 100) + "%";
      div.style.width = (Math.max(0, Math.min(seg.end_sec, total) - seg.start_sec) / total * 100) + "%";
      div.title = "Segment " + (seg.segment_index + 1) + " (" + fmtTime(seg.start_sec) + " - " + fmtTime(seg.end_sec) + ")";
      div.innerHTML = '<span class="seg-block-label">' + fmtTime(seg.start_sec) + "</span>";
      div.addEventListener("click", (e) => {
        e.stopPropagation();
        jumpTo(vid.video_id, seg.start_sec, seg.end_sec);
      });
      els.segmentBlocks.appendChild(div);
    }
  }

  function renderSegmentsList(vid) {
    els.segmentsPane.innerHTML = "";
    for (const seg of vid.segments) {
      const card = document.createElement("div");
      card.className = "seg-card";
      card.dataset.segIndex = String(seg.segment_index);
      const badge = sourceLabel(seg.index_source);
      const conf = seg.confidence !== null && seg.confidence !== undefined ? " · conf " + seg.confidence.toFixed(2) : "";
      card.innerHTML =
        '<div class="card-top">' +
          '<span class="ts-chip">' + fmtTime(seg.start_sec) + " – " + fmtTime(seg.end_sec) + "</span>" +
          '<span class="badge ' + badge.cls + '">' + badge.text + conf + "</span>" +
          '<button class="btn btn-ghost btn-sm edit-seg-btn" type="button" title="Correct AI translation">Edit</button>' +
        "</div>" +
        '<div class="card-text"></div>';
      card.querySelector(".card-text").textContent = seg.transcript ||
        (seg.index_source === "iris5_live"
          ? "(IRIS 5 returned no transcript for this video — click Edit to add one)"
          : "(Unindexed — click Index with IRIS 5)");
      card.addEventListener("click", () => jumpTo(vid.video_id, seg.start_sec, seg.end_sec));
      card.querySelector(".edit-seg-btn").addEventListener("click", async (e) => {
        e.stopPropagation();
        const updatedText = window.prompt("Correct translation for segment " + fmtTime(seg.start_sec) + ":", seg.transcript || "");
        if (!updatedText || updatedText.trim() === seg.transcript) return;
        const resp = await fetch("/api/videos/" + vid.video_id + "/segments/" + seg.segment_id, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ transcript: updatedText.trim() }),
        });
        if (resp.ok) {
          const updatedVid = await resp.json();
          const i = state.videos.findIndex((v) => v.video_id === updatedVid.video_id);
          if (i >= 0) state.videos[i] = updatedVid;
          selectVideo(updatedVid.video_id);
          showToast("Saved human-corrected translation.");
        }
      });
      els.segmentsPane.appendChild(card);
    }
  }

  function renderMatchPins() {
    els.matchPins.innerHTML = "";
    if (!state.activeVideo) return;
    const total = Math.max(state.activeVideo.duration_sec, 0.1);
    state.matches.forEach((m, idx) => {
      if (m.video_id !== state.activeVideo.video_id) return;
      const pin = document.createElement("button");
      pin.type = "button";
      pin.className = "match-pin" + (idx === state.activeMatchIndex ? " active" : "");
      pin.style.left = ((m.start_sec / total) * 100) + "%";
      pin.title = "Match #" + (idx + 1) + " at " + fmtTime(m.start_sec) + ": " + m.transcript.slice(0, 80);
      pin.addEventListener("click", (e) => {
        e.stopPropagation();
        activateMatch(idx);
      });
      els.matchPins.appendChild(pin);
    });
  }

  function renderMatchesList() {
    els.matchesPane.innerHTML = "";
    els.tabMatchCount.textContent = String(state.matches.length);
    if (state.matches.length === 0) {
      els.matchesPane.innerHTML = '<p class="muted">No matching signed segments. Try another concept or click Sign to Search.</p>';
      return;
    }
    state.matches.forEach((m, idx) => {
      const card = document.createElement("div");
      card.className = "match-card" + (idx === state.activeMatchIndex ? " active" : "");
      const badge = sourceLabel(m.index_source);
      card.innerHTML =
        '<div class="card-top">' +
          '<span class="ts-chip">' + fmtTime(m.start_sec) + "</span>" +
          '<span class="muted match-video-title"></span>' +
          '<span class="badge ' + badge.cls + '">' + m.match_type + " · " + m.score.toFixed(2) + "</span>" +
        "</div>" +
        '<div class="card-text">' + m.snippet_html + "</div>";
      const titleEl = card.querySelector(".match-video-title");
      titleEl.textContent = m.video_title.slice(0, 22);
      titleEl.title = m.video_title;
      card.addEventListener("click", () => activateMatch(idx));
      els.matchesPane.appendChild(card);
    });
  }

  function updateMatchCounter() {
    const n = state.matches.length;
    els.prevMatchBtn.disabled = n === 0;
    els.nextMatchBtn.disabled = n === 0;
    els.matchCounter.textContent = n === 0 ? "0 matches" : ((state.activeMatchIndex + 1) + " / " + n);
  }

  function activateMatch(idx) {
    if (idx < 0 || idx >= state.matches.length) return;
    state.activeMatchIndex = idx;
    const m = state.matches[idx];
    updateMatchCounter();
    renderMatchesList();
    // 1.5s context pre-roll so signers see the natural lead-in
    const preRollStart = Math.max(0, m.start_sec - 1.5);
    jumpTo(m.video_id, preRollStart, m.end_sec + 1.0);
    renderMatchPins();
  }

  function jumpTo(videoId, startSec, endSec = null) {
    const target = state.videos.find((v) => v.video_id === videoId);
    if (!target) return;
    if (!state.activeVideo || state.activeVideo.video_id !== videoId) {
      selectVideo(videoId, startSec);
    } else {
      seekPlayer(startSec);
    }
    state.loopBounds = endSec !== null
      ? { start: Math.max(0, startSec), end: Math.min(endSec, target.duration_sec) }
      : null;
  }

  let pendingSeek = null;
  function seekPlayer(startSec) {
    if (pendingSeek) {
      els.videoPlayer.removeEventListener("loadedmetadata", pendingSeek);
      pendingSeek = null;
    }
    const seek = () => {
      pendingSeek = null;
      els.videoPlayer.currentTime = Math.max(0, startSec);
      els.videoPlayer.play().catch(() => {});
    };
    if (els.videoPlayer.readyState >= 1) seek();
    else {
      pendingSeek = seek;
      els.videoPlayer.addEventListener("loadedmetadata", seek, { once: true });
    }
  }

  let searchDebounce = null;
  let searchSeq = 0;
  let lastSearchKey = null;
  function searchKey(query) {
    const scope = els.searchScope.value === "current" && state.activeVideo ? state.activeVideo.video_id : "";
    return JSON.stringify([(query || "").trim(), scope]);
  }
  async function runSearch(query, autoJump = false) {
    clearTimeout(searchDebounce);
    searchDebounce = null;
    const seq = ++searchSeq;
    const q = (query || "").trim();
    lastSearchKey = searchKey(q);
    if (!q) {
      state.matches = [];
      state.activeMatchIndex = -1;
      updateMatchCounter();
      renderMatchPins();
      renderMatchesList();
      return;
    }
    const scope = els.searchScope.value;
    const params = new URLSearchParams({ q });
    if (scope === "current" && state.activeVideo) {
      params.set("video_id", state.activeVideo.video_id);
    }
    let res;
    try {
      const resp = await fetch("/api/search?" + params.toString());
      if (!resp.ok) throw new Error("Search failed");
      res = await resp.json();
    } catch (_) {
      if (seq === searchSeq) showToast("Search failed — check that the local server is running.");
      return;
    }
    if (seq !== searchSeq) return;
    state.matches = res.matches || [];
    state.activeMatchIndex = state.matches.length > 0 ? 0 : -1;
    updateMatchCounter();
    renderMatchPins();
    renderMatchesList();
    if (state.matches.length > 0) {
      switchTab("matches");
      if (autoJump) activateMatch(0);
    }
  }

  function switchTab(which) {
    const isSeg = which === "segments";
    els.tabSegments.classList.toggle("active", isSeg);
    els.tabMatches.classList.toggle("active", !isSeg);
    els.segmentsPane.classList.toggle("hidden", !isSeg);
    els.matchesPane.classList.toggle("hidden", isSeg);
  }

  els.videoPlayer.addEventListener("timeupdate", () => {
    const cur = els.videoPlayer.currentTime || 0;
    const dur = els.videoPlayer.duration || (state.activeVideo ? state.activeVideo.duration_sec : 0) || 1;
    if (state.loopClip && state.loopBounds && cur >= state.loopBounds.end) {
      els.videoPlayer.currentTime = state.loopBounds.start;
      return;
    }
    els.timeReadout.textContent = fmtTime(cur) + " / " + fmtTime(dur);
    els.playhead.style.left = Math.min(100, (cur / dur) * 100) + "%";

    if (state.activeVideo) {
      const idx = state.activeVideo.segments.findIndex((s) => cur >= s.start_sec && cur <= s.end_sec + 0.05);
      if (idx !== state.activeSegmentIndex) {
        state.activeSegmentIndex = idx;
        const seg = idx >= 0 ? state.activeVideo.segments[idx] : null;
        els.visualCaptionOverlay.textContent = seg ? ("[" + fmtTime(seg.start_sec) + "] " + (seg.transcript || "")) : "";
        document.querySelectorAll(".seg-card").forEach((el) => {
          el.classList.toggle("active", Number(el.dataset.segIndex) === idx);
        });
        document.querySelectorAll(".seg-block").forEach((el, i) => {
          el.classList.toggle("active", i === idx);
        });
      }
    }
  });

  els.videoPlayer.addEventListener("play", () => (els.playPauseBtn.textContent = "Pause"));
  els.videoPlayer.addEventListener("pause", () => (els.playPauseBtn.textContent = "Play"));
  els.playPauseBtn.addEventListener("click", () => {
    if (els.videoPlayer.paused) els.videoPlayer.play().catch(() => {});
    else els.videoPlayer.pause();
  });

  els.loopClipBtn.addEventListener("click", () => {
    state.loopClip = !state.loopClip;
    els.loopClipBtn.textContent = state.loopClip ? "Loop Clip: On" : "Loop Clip: Off";
    els.loopClipBtn.setAttribute("aria-pressed", state.loopClip ? "true" : "false");
    els.loopClipBtn.classList.toggle("btn-primary", state.loopClip);
  });

  els.timelineTrack.addEventListener("click", (e) => {
    if (!state.activeVideo) return;
    const rect = els.timelineTrack.getBoundingClientRect();
    const frac = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    els.videoPlayer.currentTime = frac * state.activeVideo.duration_sec;
  });

  document.querySelectorAll(".speed-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sp = Number(btn.dataset.speed);
      els.videoPlayer.playbackRate = sp;
      document.querySelectorAll(".speed-btn").forEach((b) => b.classList.toggle("active", b === btn));
      showToast("Playback speed: " + sp + "x");
    });
  });

  els.tabSegments.addEventListener("click", () => switchTab("segments"));
  els.tabMatches.addEventListener("click", () => switchTab("matches"));

  els.searchInput.addEventListener("input", () => {
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(() => runSearch(els.searchInput.value, false), 140);
  });
  els.searchScope.addEventListener("change", () => runSearch(els.searchInput.value, false));

  els.nextMatchBtn.addEventListener("click", () => {
    if (!state.matches.length) return;
    activateMatch((state.activeMatchIndex + 1) % state.matches.length);
  });
  els.prevMatchBtn.addEventListener("click", () => {
    if (!state.matches.length) return;
    activateMatch((state.activeMatchIndex - 1 + state.matches.length) % state.matches.length);
  });

  document.addEventListener("keydown", (e) => {
    const tag = (e.target && e.target.tagName || "").toLowerCase();
    const inInput = tag === "input" || tag === "textarea" || tag === "select";

    // Intercept Ctrl+F only when search input is not already focused (second press opens browser find).
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f" && document.activeElement !== els.searchInput) {
      e.preventDefault();
      els.searchInput.focus();
      els.searchInput.select();
      return;
    }
    if (!inInput && e.key === "/") {
      e.preventDefault();
      els.searchInput.focus();
      return;
    }
    if (e.target === els.searchInput && e.key === "Enter") {
      e.preventDefault();
      if (state.matches.length === 0 || lastSearchKey !== searchKey(els.searchInput.value)) runSearch(els.searchInput.value, true);
      else if (e.shiftKey) activateMatch((state.activeMatchIndex - 1 + state.matches.length) % state.matches.length);
      else activateMatch((state.activeMatchIndex + 1) % state.matches.length);
      return;
    }
    if (inInput) return;

    if (e.key === " ") {
      e.preventDefault();
      if (els.videoPlayer.paused) els.videoPlayer.play().catch(() => {});
      else els.videoPlayer.pause();
    } else if (e.key === "n" && state.matches.length) {
      activateMatch((state.activeMatchIndex + 1) % state.matches.length);
    } else if (e.key === "p" && state.matches.length) {
      activateMatch((state.activeMatchIndex - 1 + state.matches.length) % state.matches.length);
    } else if (e.key === "[" && state.activeVideo) {
      const prev = Math.max(0, state.activeSegmentIndex - 1);
      jumpTo(state.activeVideo.video_id, state.activeVideo.segments[prev].start_sec, state.activeVideo.segments[prev].end_sec);
    } else if (e.key === "]" && state.activeVideo) {
      const next = Math.min(state.activeVideo.segments.length - 1, state.activeSegmentIndex + 1);
      jumpTo(state.activeVideo.video_id, state.activeVideo.segments[next].start_sec, state.activeVideo.segments[next].end_sec);
    }
  });

  els.indexIrisBtn.addEventListener("click", async () => {
    if (!state.activeVideo) return;
    els.indexIrisBtn.disabled = true;
    els.indexIrisBtn.textContent = "Indexing via IRIS 5…";
    try {
      const cropInput = document.getElementById("signerCropInput");
      const cropValue = cropInput ? cropInput.value.trim() : "";
      const indexParams = new URLSearchParams();
      if (cropInput) indexParams.set("crop", cropValue || "none");
      const indexQuery = indexParams.toString();
      const resp = await fetch("/api/videos/" + state.activeVideo.video_id + "/index" + (indexQuery ? "?" + indexQuery : ""), { method: "POST" });
      const data = await resp.json();
      if (!resp.ok) {
        showToast(data.detail || "Live IRIS 5 indexing failed.");
        const st = await fetch("/api/status").then((r) => r.json());
        renderApiBadge(st);
      } else {
        const i = state.videos.findIndex((v) => v.video_id === data.video_id);
        if (i >= 0) state.videos[i] = data;
        selectVideo(data.video_id);
        showToast("Indexed " + data.segments.length + " segments live via IRIS 5!");
      }
    } finally {
      els.indexIrisBtn.disabled = false;
      els.indexIrisBtn.textContent = "Index with IRIS 5";
    }
  });

  function stopCamera() {
    clearInterval(state.readinessTimer);
    if (state.mediaStream) {
      state.mediaStream.getTracks().forEach((t) => t.stop());
      state.mediaStream = null;
    }
    els.webcamPreview.srcObject = null;
    els.recordSignBtn.disabled = true;
    els.stopSignBtn.disabled = true;
  }

  function startReadinessMonitor() {
    const canvas = els.readinessCanvas;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    clearInterval(state.readinessTimer);
    state.readinessTimer = setInterval(() => {
      if (!els.webcamPreview.videoWidth) return;
      ctx.drawImage(els.webcamPreview, 0, 0, canvas.width, canvas.height);
      const img = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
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
      const aspect = els.webcamPreview.videoWidth / els.webcamPreview.videoHeight;

      if (mean < 55) {
        els.lightingBadge.textContent = "Lighting: Too Dark";
        els.lightingBadge.className = "badge badge-demo";
      } else if (mean > 220) {
        els.lightingBadge.textContent = "Lighting: Overexposed";
        els.lightingBadge.className = "badge badge-demo";
      } else {
        els.lightingBadge.textContent = "Lighting: Good";
        els.lightingBadge.className = "badge badge-live";
      }

      if (std < 22) {
        els.contrastBadge.textContent = "Clarity: Low Contrast";
        els.contrastBadge.className = "badge badge-demo";
      } else {
        els.contrastBadge.textContent = "Clarity: Sharp";
        els.contrastBadge.className = "badge badge-live";
      }

      if (aspect >= 1.2) {
        els.framingBadge.textContent = "Framing: Landscape OK";
        els.framingBadge.className = "badge badge-live";
      } else {
        els.framingBadge.textContent = "Framing: Portrait (Landscape Recommended)";
        els.framingBadge.className = "badge badge-demo";
      }
    }, 500);
  }

  async function submitSignedQueryBlob(blob, filename) {
    els.signModalStatus.textContent = "Uploading → Translating signed query via IRIS 5…";
    const fd = new FormData();
    fd.append("file", blob, filename);
    if (els.searchScope.value === "current" && state.activeVideo) {
      fd.append("video_id", state.activeVideo.video_id);
    }
    const resp = await fetch("/api/search/sign", { method: "POST", body: fd });
    const data = await resp.json();
    if (!resp.ok) {
      els.signModalStatus.textContent = data.detail || "Signed search failed.";
      return;
    }

    clearTimeout(searchDebounce);
    searchDebounce = null;
    ++searchSeq;
    lastSearchKey = searchKey(data.recognized_text);
    stopCamera();
    els.signModal.classList.add("hidden");
    els.signedQueryBanner.classList.remove("hidden");
    els.signedQueryEdit.value = data.recognized_text;
    els.searchInput.value = data.recognized_text;
    els.signedQueryMode.textContent = data.mode === "iris5_live" ? "Live IRIS 5 Query (" + data.model + ")" : "Demo Fallback Query";
    els.signedQueryMode.className = "badge " + (data.mode === "iris5_live" ? "badge-live" : "badge-demo");
    if (data.note) {
      els.signedQueryNote.textContent = data.note;
      els.signedQueryNote.classList.remove("hidden");
    } else {
      els.signedQueryNote.classList.add("hidden");
    }

    state.matches = data.search.matches || [];
    state.activeMatchIndex = state.matches.length > 0 ? 0 : -1;
    updateMatchCounter();
    renderMatchPins();
    renderMatchesList();
    if (state.matches.length > 0) {
      switchTab("matches");
      activateMatch(0);
    }
  }

  els.openSignSearchBtn.addEventListener("click", () => {
    els.signModalStatus.textContent = "";
    els.signModal.classList.remove("hidden");
  });
  els.resignQueryBtn.addEventListener("click", () => {
    els.signModalStatus.textContent = "";
    els.signModal.classList.remove("hidden");
  });
  els.closeSignModalBtn.addEventListener("click", () => {
    stopCamera();
    els.signModal.classList.add("hidden");
  });

  els.startCamBtn.addEventListener("click", async () => {
    try {
      state.mediaStream = await navigator.mediaDevices.getUserMedia({ video: { width: 1280, height: 720 }, audio: false });
      els.webcamPreview.srcObject = state.mediaStream;
      els.recordSignBtn.disabled = false;
      els.signModalStatus.textContent = "Camera ready. Position hands in frame and click Start Recording.";
      startReadinessMonitor();
    } catch (err) {
      els.signModalStatus.textContent = "Camera unavailable: " + err.message + ". You can still upload a short signed clip below.";
    }
  });

  els.recordSignBtn.addEventListener("click", () => {
    if (!state.mediaStream) return;
    state.recordedChunks = [];
    state.recorder = new MediaRecorder(state.mediaStream);
    state.recorder.ondataavailable = (e) => { if (e.data.size > 0) state.recordedChunks.push(e.data); };
    state.recorder.onstop = () => {
      const blob = new Blob(state.recordedChunks, { type: state.recorder.mimeType || "video/webm" });
      submitSignedQueryBlob(blob, "signed_query.webm");
    };
    state.recorder.start();
    els.recordSignBtn.disabled = true;
    els.stopSignBtn.disabled = false;
    els.signModalStatus.textContent = "Recording ASL query… Sign clearly, then click Stop & Search.";
  });

  els.stopSignBtn.addEventListener("click", () => {
    if (state.recorder && state.recorder.state !== "inactive") {
      state.recorder.stop();
      els.stopSignBtn.disabled = true;
    }
  });

  els.signUploadForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const f = els.signClipInput.files && els.signClipInput.files[0];
    if (!f) return;
    submitSignedQueryBlob(f, f.name);
  });

  els.applySignedQueryBtn.addEventListener("click", () => {
    els.searchInput.value = els.signedQueryEdit.value;
    runSearch(els.signedQueryEdit.value, true);
  });
  els.dismissSignedBannerBtn.addEventListener("click", () => {
    els.signedQueryBanner.classList.add("hidden");
  });

  els.openUploadBtn.addEventListener("click", () => {
    els.uploadStatus.textContent = "";
    els.uploadModal.classList.remove("hidden");
  });
  els.closeUploadModalBtn.addEventListener("click", () => {
    els.uploadModal.classList.add("hidden");
  });
  els.uploadForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = document.getElementById("uploadFile").files[0];
    if (!file) return;
    els.uploadStatus.textContent = "Segmenting video at natural signing pauses…";
    const fd = new FormData();
    fd.append("file", file);
    fd.append("title", document.getElementById("uploadTitle").value);
    fd.append("description", document.getElementById("uploadDesc").value);
    fd.append("license_name", document.getElementById("uploadLicense").value);
    fd.append("consent_confirmed", document.getElementById("uploadConsent").checked ? "true" : "false");
    fd.append("min_segment_sec", document.getElementById("uploadMinSec").value);
    fd.append("max_segment_sec", document.getElementById("uploadMaxSec").value);
    fd.append("auto_index", document.getElementById("uploadAutoIndex").checked ? "true" : "false");

    const resp = await fetch("/api/videos/upload", { method: "POST", body: fd });
    const data = await resp.json();
    if (!resp.ok) {
      els.uploadStatus.textContent = data.detail || "Upload failed.";
      return;
    }
    state.videos.push(data);
    els.uploadModal.classList.add("hidden");
    selectVideo(data.video_id);
    showToast("Segmented '" + data.title + "' into " + data.segments.length + " chapters!");
  });

  init();
})();
