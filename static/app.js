(() => {
  const state = {
    status: null,
    videos: [],
    moments: [],
    activeVideo: null,
    matches: [],
    searchFallback: false,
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
    momentPins: document.getElementById("momentPins"),
    playhead: document.getElementById("playhead"),
    licenseBar: document.getElementById("licenseBar"),
    segmentsPane: document.getElementById("segmentsPane"),
    matchesPane: document.getElementById("matchesPane"),
    momentsPane: document.getElementById("momentsPane"),
    tabSegments: document.getElementById("tabSegments"),
    tabMatches: document.getElementById("tabMatches"),
    tabMoments: document.getElementById("tabMoments"),
    tabMatchCount: document.getElementById("tabMatchCount"),
    tabMomentCount: document.getElementById("tabMomentCount"),
    saveMomentBtn: document.getElementById("saveMomentBtn"),
    shareLinkBtn: document.getElementById("shareLinkBtn"),
    saveMomentDrawer: document.getElementById("saveMomentDrawer"),
    saveMomentForm: document.getElementById("saveMomentForm"),
    momentTimeInput: document.getElementById("momentTimeInput"),
    momentNoteInput: document.getElementById("momentNoteInput"),
    momentFormError: document.getElementById("momentFormError"),
    cancelMomentBtn: document.getElementById("cancelMomentBtn"),
    searchInput: document.getElementById("searchInput"),
    clearSearchBtn: document.getElementById("clearSearchBtn"),
    searchScope: document.getElementById("searchScope"),
    matchNav: document.getElementById("matchNav"),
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
    if (src === "iris5_live") return { text: "AI Transcript", cls: "badge-neutral" };
    if (src === "human_corrected") return { text: "Edited", cls: "badge-live" };
    if (src === "saved_moment") return { text: "Saved moment", cls: "badge-moment" };
    if (src === "demo_sample") return { text: "Sample", cls: "badge-demo" };
    return { text: "Not indexed", cls: "badge-neutral" };
  }

  async function refreshApiBadge() {
    try {
      const resp = await fetch("/api/status");
      if (resp.ok) renderApiBadge(await resp.json());
    } catch (_) { /* keep the last known status */ }
  }

  function renderApiBadge(statusRes) {
    const st = (statusRes && statusRes.api_state) || "unconfigured";
    els.apiModeBadge.title = (statusRes && statusRes.api_state_detail) || "";
    if (st === "ready") {
      els.apiModeBadge.textContent = "Live IRIS 5 Ready";
      els.apiModeBadge.className = "badge badge-live";
    } else if (st === "credits_exhausted") {
      els.apiModeBadge.textContent = "IRIS 5 Credits Exhausted";
      els.apiModeBadge.className = "badge badge-demo";
    } else if (st === "quota_exhausted") {
      els.apiModeBadge.textContent = "IRIS 5 Quota Reached";
      els.apiModeBadge.className = "badge badge-demo";
    } else if (st === "error") {
      els.apiModeBadge.textContent = "Last IRIS 5 Request Failed";
      els.apiModeBadge.className = "badge badge-error";
    } else if (st === "unverified") {
      els.apiModeBadge.textContent = "Live IRIS 5 Configured";
      els.apiModeBadge.className = "badge badge-neutral";
    } else {
      els.apiModeBadge.textContent = "Offline Library Mode";
      els.apiModeBadge.className = "badge badge-neutral";
    }
  }

  function applyDeepLink(loc) {
    if (!window.SignSeekMoments || !state.videos.length) return false;
    const link = window.SignSeekMoments.parseDeepLink(loc || window.location);
    if (!link) return false;
    const target = link.videoId
      ? state.videos.find((v) => v.video_id === link.videoId)
      : state.activeVideo || state.videos[0];
    if (!target) return false;
    const seekSec = link.startSec !== null
      ? Math.min(Math.max(0, link.startSec), target.duration_sec)
      : null;
    selectVideo(target.video_id, seekSec, { autoplay: false });
    return true;
  }

  async function init() {
    try {
      const momentsPromise = window.SignSeekMoments
        ? window.SignSeekMoments.fetchMoments()
        : Promise.resolve([]);
      const [statusResp, videosResp, moments] = await Promise.all([
        fetch("/api/status"),
        fetch("/api/videos"),
        momentsPromise,
      ]);
      if (!statusResp.ok || !videosResp.ok) {
        throw new Error("Could not load library from server.");
      }
      const [statusRes, videosRes] = await Promise.all([
        statusResp.json(),
        videosResp.json(),
      ]);
      state.status = statusRes;
      state.videos = videosRes;
      state.moments = moments || [];
      renderApiBadge(statusRes);
      renderLibrary();
      renderMomentsViews();
      renderMatchesList();
      syncSearchBarChrome();
      if (!applyDeepLink(window.location) && state.videos.length > 0) {
        selectVideo(state.videos[0].video_id);
      }
    } catch (_) {
      els.apiModeBadge.textContent = "Connection Error";
      els.apiModeBadge.className = "badge badge-error";
      showToast("Could not connect to the local SignSeek server.");
    }
  }

  function syncSearchBarChrome() {
    const hasQuery = Boolean(els.searchInput && els.searchInput.value && els.searchInput.value.trim());
    if (els.clearSearchBtn) {
      els.clearSearchBtn.classList.toggle("hidden", !els.searchInput.value);
    }
    if (els.matchNav) {
      els.matchNav.classList.toggle("is-idle", !hasQuery && state.matches.length === 0);
    }
    if (els.tabMatchCount) {
      els.tabMatchCount.classList.toggle("pill-zero", state.matches.length === 0);
    }
    if (els.tabMomentCount) {
      els.tabMomentCount.classList.toggle("pill-zero", state.moments.length === 0);
    }
  }

  function updateLibraryMatchCounts() {
    if (!els.videoList || !els.videoList.querySelectorAll) return;
    const counts = new Map();
    for (const m of state.matches) {
      counts.set(m.video_id, (counts.get(m.video_id) || 0) + 1);
    }
    const items = els.videoList.querySelectorAll(".video-item");
    for (const li of items) {
      const pill = li.querySelector ? li.querySelector(".video-match-pill") : null;
      if (!pill) continue;
      const vid = li.dataset ? li.dataset.videoId : "";
      const c = counts.get(vid) || 0;
      if (c > 0) {
        pill.textContent = c + (c === 1 ? " match" : " matches");
        pill.classList.remove("hidden");
      } else {
        pill.textContent = "";
        pill.classList.add("hidden");
      }
    }
  }

  function renderLibrary() {
    els.libraryCount.textContent = state.videos.length + " video" + (state.videos.length === 1 ? "" : "s");
    els.videoList.replaceChildren();
    for (const v of state.videos) {
      const li = document.createElement("li");
      const isActive = Boolean(state.activeVideo && state.activeVideo.video_id === v.video_id);
      li.className = "video-item" + (isActive ? " active" : "");
      li.dataset.videoId = v.video_id;
      li.tabIndex = 0;
      li.setAttribute("role", "button");
      if (isActive) li.setAttribute("aria-current", "true");

      const titleDiv = document.createElement("div");
      titleDiv.className = "video-item-title";
      titleDiv.textContent = v.title;

      const metaDiv = document.createElement("div");
      metaDiv.className = "video-item-meta";
      const countSpan = document.createElement("span");
      const n = v.segments.length;
      countSpan.textContent = fmtTime(v.duration_sec) + " · " + n + " passage" + (n === 1 ? "" : "s");
      metaDiv.appendChild(countSpan);

      const badgesWrap = document.createElement("span");
      badgesWrap.className = "video-item-badges";

      const matchPill = document.createElement("span");
      matchPill.className = "badge badge-match-count video-match-pill hidden";
      badgesWrap.appendChild(matchPill);

      const editedCount = v.segments.filter((s) => s.index_source === "human_corrected").length;
      const hasDemoSample = v.index_source === "demo_sample" || v.segments.some((s) => s.index_source === "demo_sample");
      if (editedCount > 0) {
        const lbl = sourceLabel("human_corrected");
        const badgeEl = document.createElement("span");
        badgeEl.className = "badge " + lbl.cls;
        badgeEl.textContent = lbl.text;
        badgesWrap.appendChild(badgeEl);
      } else if (hasDemoSample) {
        const lbl = sourceLabel("demo_sample");
        const badgeEl = document.createElement("span");
        badgeEl.className = "badge " + lbl.cls;
        badgeEl.textContent = lbl.text;
        badgesWrap.appendChild(badgeEl);
      } else if (v.index_source === "unindexed") {
        const lbl = sourceLabel("unindexed");
        const badgeEl = document.createElement("span");
        badgeEl.className = "badge " + lbl.cls;
        badgeEl.textContent = lbl.text;
        badgesWrap.appendChild(badgeEl);
      }
      metaDiv.appendChild(badgesWrap);

      li.append(titleDiv, metaDiv);
      li.addEventListener("click", () => selectVideo(v.video_id));
      li.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          selectVideo(v.video_id);
        }
      });
      els.videoList.appendChild(li);
    }
    updateLibraryMatchCounts();
  }

  function updateTimelineAria(cur, dur) {
    const safeDur = Math.max(0, Number(dur) || 0);
    const safeCur = Math.min(Math.max(0, Number(cur) || 0), safeDur);
    els.timelineTrack.setAttribute("aria-valuemin", "0");
    els.timelineTrack.setAttribute("aria-valuemax", String(Math.round(safeDur)));
    els.timelineTrack.setAttribute("aria-valuenow", String(Math.round(safeCur)));
    els.timelineTrack.setAttribute("aria-valuetext", fmtTime(safeCur) + " of " + fmtTime(safeDur));
  }

  function refreshActiveCaption() {
    if (!state.activeVideo) {
      els.visualCaptionOverlay.textContent = "";
      return;
    }
    const cur = els.videoPlayer.currentTime || 0;
    let idx = state.activeVideo.segments.findIndex(
      (s) => cur >= s.start_sec && cur <= s.end_sec + 0.05
    );
    if (idx < 0) {
      idx = state.activeVideo.segments.findIndex(
        (s) => cur >= s.start_sec - 0.002 && cur <= s.end_sec + 0.05
      );
    }
    state.activeSegmentIndex = idx;
    const seg = idx >= 0 ? state.activeVideo.segments[idx] : null;
    els.visualCaptionOverlay.textContent = seg
      ? ("[" + fmtTime(seg.start_sec) + "] " + (seg.transcript || ""))
      : "";
    document.querySelectorAll(".seg-card").forEach((el) => {
      el.classList.toggle("active", Number(el.dataset.segIndex) === idx);
    });
    document.querySelectorAll(".seg-block").forEach((el, i) => {
      el.classList.toggle("active", i === idx);
    });
  }

  let momentDrawerHandle = null;

  function selectVideo(videoId, seekToSec = null, options = {}) {
    const vid = state.videos.find((v) => v.video_id === videoId);
    if (!vid) return;
    const changed = !state.activeVideo || state.activeVideo.video_id !== vid.video_id;
    state.activeVideo = vid;
    renderLibrary();

    els.activeVideoTitle.textContent = vid.title;
    els.activeVideoMeta.replaceChildren();
    const nSegs = vid.segments.length;
    const parts = [fmtTime(vid.duration_sec), nSegs + " passage" + (nSegs === 1 ? "" : "s")];
    els.activeVideoMeta.append(document.createTextNode(parts.join(" · ")));
    const metaSrc = vid.index_source === "demo_sample" || vid.segments.some((s) => s.index_source === "demo_sample")
      ? "demo_sample"
      : vid.index_source;
    const metaLbl = sourceLabel(metaSrc);
    const metaBadge = document.createElement("span");
    metaBadge.className = "badge " + metaLbl.cls;
    metaBadge.textContent = metaLbl.text;
    els.activeVideoMeta.append(document.createTextNode(" · "), metaBadge);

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
      if (momentDrawerHandle) momentDrawerHandle.close();
      state.loopBounds = null;
      state.activeSegmentIndex = -1;
      els.visualCaptionOverlay.textContent = "";
      els.videoPlayer.src = vid.media_url;
      els.videoPlayer.load();
      els.timeReadout.textContent = fmtTime(0) + " / " + fmtTime(vid.duration_sec);
      els.playhead.style.left = "0%";
      updateTimelineAria(0, vid.duration_sec);
    }
    if (seekToSec !== null) {
      seekPlayer(seekToSec, options);
    }

    renderMotionSparkline(vid);
    renderTimelineSegments(vid);
    renderSegmentsList(vid);
    renderMatchPins();
    renderMomentsViews();
    refreshActiveCaption();
  }

  function renderMotionSparkline(vid) {
    const canvas = els.motionCanvas;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    const pts = vid.motion_profile || [];
    if (pts.length < 2) return;

    let sparkFill = "rgba(144, 182, 189, 0.36)";
    let sparkStroke = "#5986a5";
    if (
      typeof window !== "undefined" &&
      typeof window.getComputedStyle === "function" &&
      typeof document !== "undefined" &&
      document.documentElement
    ) {
      try {
        const styles = window.getComputedStyle(document.documentElement);
        if (styles && typeof styles.getPropertyValue === "function") {
          const cssFill = styles.getPropertyValue("--sparkline-fill").trim();
          const cssStroke = styles.getPropertyValue("--sparkline-stroke").trim();
          if (cssFill) sparkFill = cssFill;
          if (cssStroke) sparkStroke = cssStroke;
        }
      } catch (_) {
        // Keep pastel fallbacks when computed styles are unavailable.
      }
    }

    ctx.beginPath();
    ctx.moveTo(0, h);
    for (let i = 0; i < pts.length; i++) {
      const x = (i / (pts.length - 1)) * w;
      const y = h - pts[i] * (h - 8) - 4;
      ctx.lineTo(x, y);
    }
    ctx.lineTo(w, h);
    ctx.closePath();
    ctx.fillStyle = sparkFill;
    ctx.fill();

    ctx.beginPath();
    for (let i = 0; i < pts.length; i++) {
      const x = (i / (pts.length - 1)) * w;
      const y = h - pts[i] * (h - 8) - 4;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = sparkStroke;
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

  function handleTranscriptUpdated(updatedVid, toastMsg, options = {}) {
    const i = state.videos.findIndex((v) => v.video_id === updatedVid.video_id);
    if (i >= 0) state.videos[i] = updatedVid;
    const isActive = Boolean(state.activeVideo && state.activeVideo.video_id === updatedVid.video_id);
    if (isActive) {
      state.activeVideo = updatedVid;
    }
    renderLibrary();
    if (isActive) {
      renderTimelineSegments(updatedVid);
      renderSegmentsList(updatedVid);
      refreshActiveCaption();
      if (options.focusSegmentId) {
        for (const btn of els.segmentsPane.querySelectorAll(".edit-seg-btn")) {
          if (btn.dataset && btn.dataset.segmentId === options.focusSegmentId) {
            btn.focus();
            break;
          }
        }
      }
    }
    showToast(toastMsg || "Transcript updated.");
    if (els.searchInput.value.trim()) {
      runSearch(els.searchInput.value, false, { preserveTab: true });
    }
  }

  function renderSegmentsList(vid) {
    els.segmentsPane.replaceChildren();
    if (vid.segments.length > 0) {
      const guide = document.createElement("div");
      guide.className = "pane-guide";
      guide.textContent = "Click a timestamp to jump · Edit to correct a passage";
      els.segmentsPane.appendChild(guide);
    }
    for (const seg of vid.segments) {
      const card = document.createElement("div");
      card.className = "seg-card";
      card.dataset.segIndex = String(seg.segment_index);
      card.dataset.segmentId = seg.segment_id;

      const top = document.createElement("div");
      top.className = "card-top";

      const tsChip = document.createElement("button");
      tsChip.type = "button";
      tsChip.className = "ts-chip seg-jump-btn";
      tsChip.textContent = fmtTime(seg.start_sec) + " – " + fmtTime(seg.end_sec);
      tsChip.setAttribute(
        "aria-label",
        "Jump to passage " + fmtTime(seg.start_sec) + " to " + fmtTime(seg.end_sec) + ": " + (seg.transcript || "No transcript")
      );
      tsChip.addEventListener("click", (e) => {
        e.stopPropagation();
        jumpTo(vid.video_id, seg.start_sec, seg.end_sec);
      });
      top.appendChild(tsChip);

      if (
        seg.index_source === "human_corrected" ||
        seg.index_source === "demo_sample" ||
        seg.index_source === "unindexed"
      ) {
        const lbl = sourceLabel(seg.index_source);
        const badgeEl = document.createElement("span");
        badgeEl.className = "badge " + lbl.cls;
        badgeEl.textContent = lbl.text;
        top.appendChild(badgeEl);
      }

      const actions = document.createElement("div");
      actions.className = "card-actions";

      const linkBtn = document.createElement("button");
      linkBtn.type = "button";
      linkBtn.className = "btn btn-ghost btn-sm";
      linkBtn.textContent = "Link";
      linkBtn.title = "Copy shareable link to this timestamp";
      linkBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (window.SignSeekMoments) {
          window.SignSeekMoments.copyDeepLink(vid.video_id, seg.start_sec, showToast, fmtTime);
        }
      });
      actions.appendChild(linkBtn);

      if (window.SignSeekEditor && window.SignSeekEditor.canRevert(seg)) {
        const revertBtn = document.createElement("button");
        revertBtn.type = "button";
        revertBtn.className = "btn btn-ghost btn-sm revert-seg-btn";
        revertBtn.textContent = "Revert";
        revertBtn.title = seg.original_index_source === "iris5_live"
          ? "Revert to original AI transcript"
          : "Revert to original transcript";
        revertBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          revertBtn.disabled = true;
          window.SignSeekEditor.revertSegment(
            vid.video_id,
            seg.segment_id,
            {
              onUpdated: handleTranscriptUpdated,
              onError: (msg) => {
                showToast(msg);
                revertBtn.disabled = false;
              },
            },
            { originalSource: seg.original_index_source }
          );
        });
        actions.appendChild(revertBtn);
      }

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "btn btn-ghost btn-sm edit-seg-btn";
      editBtn.dataset.segmentId = seg.segment_id;
      editBtn.textContent = "Edit";
      editBtn.title = "Edit transcript inline";
      editBtn.setAttribute("aria-expanded", "false");
      editBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (window.SignSeekEditor) {
          window.SignSeekEditor.openInlineEditor(card, vid.video_id, seg, {
            fmtTime,
            onUpdated: handleTranscriptUpdated,
          });
        }
      });
      actions.appendChild(editBtn);

      top.appendChild(actions);

      const textEl = document.createElement("div");
      textEl.className = "card-text";
      textEl.textContent = seg.transcript ||
        (seg.index_source === "iris5_live"
          ? "(No transcript recognized here — click Edit to add one)"
          : "(Not indexed yet — click Edit to add notes, or index in Advanced Tools)");

      card.append(top, textEl);
      card.addEventListener("click", (e) => {
        if (card.classList.contains("editing")) return;
        if (e.target && e.target.closest && e.target.closest("button, form, textarea, input, a")) return;
        jumpTo(vid.video_id, seg.start_sec, seg.end_sec);
      });
      els.segmentsPane.appendChild(card);
    }
  }

  function renderMomentsViews() {
    if (!window.SignSeekMoments) return;
    if (els.tabMomentCount) {
      els.tabMomentCount.textContent = String(state.moments.length);
      els.tabMomentCount.classList.toggle("pill-zero", state.moments.length === 0);
    }
    window.SignSeekMoments.renderMomentPins(
      els.momentPins,
      state.moments,
      state.activeVideo,
      (mom) => {
        const endSec = mom.end_sec || (mom.start_sec + 6.0);
        jumpTo(mom.video_id, Math.max(0, mom.start_sec - 1.5), endSec);
      },
      fmtTime
    );
    window.SignSeekMoments.renderMomentsPane(
      els.momentsPane,
      state.moments,
      state.videos,
      state.activeVideo,
      {
        fmtTime,
        showToast,
        onSaveNew: () => {
          if (els.saveMomentBtn) els.saveMomentBtn.click();
        },
        onJump: (mom) => {
          const endSec = mom.end_sec || (mom.start_sec + 6.0);
          jumpTo(mom.video_id, Math.max(0, mom.start_sec - 1.5), endSec);
        },
        onUpdated: (updated, opts = {}) => {
          const i = state.moments.findIndex((m) => m.moment_id === updated.moment_id);
          if (i >= 0) state.moments[i] = updated;
          renderMomentsViews();
          if (opts && opts.focusMomentId) {
            for (const btn of els.momentsPane.querySelectorAll(".edit-moment-btn")) {
              if (btn.dataset && btn.dataset.momentId === opts.focusMomentId) {
                btn.focus();
                break;
              }
            }
          }
          showToast("Saved moment updated.");
          if (els.searchInput.value.trim()) {
            runSearch(els.searchInput.value, false, { preserveTab: true });
          }
        },
        onDeleted: (momentId) => {
          state.moments = state.moments.filter((m) => m.moment_id !== momentId);
          renderMomentsViews();
          showToast("Saved moment removed.");
          if (els.searchInput.value.trim()) {
            runSearch(els.searchInput.value, false, { preserveTab: true });
          }
        },
      }
    );
  }

  function renderMatchPins() {
    els.matchPins.replaceChildren();
    if (!state.activeVideo) return;
    const total = Math.max(state.activeVideo.duration_sec, 0.1);
    state.matches.forEach((m, idx) => {
      if (m.video_id !== state.activeVideo.video_id) return;
      const pin = document.createElement("button");
      pin.type = "button";
      pin.className = "match-pin" + (idx === state.activeMatchIndex ? " active" : "");
      pin.style.left = ((m.start_sec / total) * 100) + "%";
      const label = "Match " + (idx + 1) + " at " + fmtTime(m.start_sec) + ": " + m.transcript.slice(0, 80);
      pin.title = label;
      pin.setAttribute("aria-label", label);
      pin.addEventListener("click", (e) => {
        e.stopPropagation();
        activateMatch(idx);
      });
      els.matchPins.appendChild(pin);
    });
  }

  function renderMatchesList() {
    els.matchesPane.replaceChildren();
    els.tabMatchCount.textContent = String(state.matches.length);
    syncSearchBarChrome();
    updateLibraryMatchCounts();
    if (state.matches.length === 0) {
      const box = document.createElement("div");
      box.className = "empty-state-box";
      const p = document.createElement("p");
      p.className = "muted empty-state";
      const hasQuery = Boolean(els.searchInput.value.trim());
      p.textContent = hasQuery
        ? "No matching passages found. Try simpler words, widen your scope, or save a moment for something the AI missed."
        : "Type a topic or question in the search bar, or sign your query in ASL to jump straight to matching moments.";
      box.appendChild(p);

      const actions = document.createElement("div");
      actions.className = "empty-state-actions";
      if (hasQuery) {
        if (els.searchScope.value === "current") {
          const widenBtn = document.createElement("button");
          widenBtn.type = "button";
          widenBtn.className = "btn btn-primary btn-sm";
          widenBtn.textContent = "Search all library videos";
          widenBtn.addEventListener("click", () => {
            els.searchScope.value = "all";
            runSearch(els.searchInput.value, false);
          });
          actions.appendChild(widenBtn);
        }
        const clearBtn = document.createElement("button");
        clearBtn.type = "button";
        clearBtn.className = "btn btn-secondary btn-sm";
        clearBtn.textContent = "Clear search";
        clearBtn.addEventListener("click", () => clearCurrentSearch());
        actions.appendChild(clearBtn);

        if (els.saveMomentBtn) {
          const saveBtn = document.createElement("button");
          saveBtn.type = "button";
          saveBtn.className = "btn btn-ghost btn-sm";
          saveBtn.textContent = "★ Save a moment";
          saveBtn.addEventListener("click", () => els.saveMomentBtn.click());
          actions.appendChild(saveBtn);
        }
      } else {
        const focusBtn = document.createElement("button");
        focusBtn.type = "button";
        focusBtn.className = "btn btn-primary btn-sm";
        focusBtn.textContent = "Focus search";
        focusBtn.addEventListener("click", () => els.searchInput.focus());
        actions.appendChild(focusBtn);

        if (els.openSignSearchBtn) {
          const signBtn = document.createElement("button");
          signBtn.type = "button";
          signBtn.className = "btn btn-accent btn-sm";
          signBtn.textContent = "Sign to Search";
          signBtn.addEventListener("click", () => els.openSignSearchBtn.click());
          actions.appendChild(signBtn);
        }
      }
      box.appendChild(actions);
      els.matchesPane.appendChild(box);
      return;
    }

    const guide = document.createElement("div");
    guide.className = "pane-guide";
    const guideText = document.createElement("span");
    if (state.activeMatchIndex < 0) {
      guideText.textContent = "Click a match or press Enter to jump";
      guide.appendChild(guideText);
      const jumpFirstBtn = document.createElement("button");
      jumpFirstBtn.type = "button";
      jumpFirstBtn.className = "btn btn-ghost btn-sm pane-guide-action";
      jumpFirstBtn.textContent = "Jump to #1";
      jumpFirstBtn.addEventListener("click", () => activateMatch(0));
      guide.appendChild(jumpFirstBtn);
    } else {
      guideText.textContent =
        "Match " + (state.activeMatchIndex + 1) + " of " + state.matches.length + " · Click any match or use ↑ ↓";
      guide.appendChild(guideText);
    }
    els.matchesPane.appendChild(guide);

    if (state.searchFallback) {
      const banner = document.createElement("div");
      banner.className = "fallback-banner";
      banner.setAttribute("role", "status");
      const msg = document.createElement("span");
      msg.textContent = "No exact match — showing closest moments";
      banner.appendChild(msg);
      if (els.searchScope.value === "current") {
        const widenBtn = document.createElement("button");
        widenBtn.type = "button";
        widenBtn.className = "btn btn-ghost btn-sm";
        widenBtn.textContent = "Search all videos";
        widenBtn.addEventListener("click", () => {
          els.searchScope.value = "all";
          runSearch(els.searchInput.value, false);
        });
        banner.appendChild(widenBtn);
      }
      els.matchesPane.appendChild(banner);
    }

    state.matches.forEach((m, idx) => {
      const card = document.createElement("div");
      card.className = "match-card" + (idx === state.activeMatchIndex ? " active" : "");
      card.tabIndex = 0;
      card.setAttribute("role", "button");
      card.setAttribute(
        "aria-label",
        "Result " + (idx + 1) + " at " + fmtTime(m.start_sec) + " in " + m.video_title + ": " + m.transcript.slice(0, 120)
      );

      const top = document.createElement("div");
      top.className = "card-top";

      const tsChip = document.createElement("span");
      tsChip.className = "ts-chip" + (m.source_kind === "moment" ? " ts-chip-moment" : "");
      tsChip.textContent = fmtTime(m.start_sec);

      const titleEl = document.createElement("span");
      titleEl.className = "muted match-video-title";
      titleEl.textContent = m.video_title;
      titleEl.title = m.video_title;

      top.append(tsChip, titleEl);

      if (m.source_kind === "moment" || m.index_source === "saved_moment") {
        const lbl = sourceLabel("saved_moment");
        const badgeEl = document.createElement("span");
        badgeEl.className = "badge " + lbl.cls;
        badgeEl.textContent = lbl.text;
        top.appendChild(badgeEl);
      } else if (m.index_source === "human_corrected") {
        const lbl = sourceLabel("human_corrected");
        const badgeEl = document.createElement("span");
        badgeEl.className = "badge " + lbl.cls;
        badgeEl.textContent = lbl.text;
        top.appendChild(badgeEl);
      } else if (m.index_source === "demo_sample") {
        const lbl = sourceLabel("demo_sample");
        const badgeEl = document.createElement("span");
        badgeEl.className = "badge " + lbl.cls;
        badgeEl.textContent = lbl.text;
        top.appendChild(badgeEl);
      } else if (state.searchFallback) {
        const badgeEl = document.createElement("span");
        badgeEl.className = "badge badge-demo";
        badgeEl.textContent = "Closest";
        top.appendChild(badgeEl);
      }

      const textEl = document.createElement("div");
      textEl.className = "card-text";
      textEl.innerHTML = m.snippet_html;

      card.append(top, textEl);
      card.addEventListener("click", () => activateMatch(idx));
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          activateMatch(idx);
        }
      });
      els.matchesPane.appendChild(card);
    });

    if (state.activeMatchIndex >= 0) {
      const activeCard = els.matchesPane.querySelector(".match-card.active");
      if (activeCard && activeCard.scrollIntoView) {
        activeCard.scrollIntoView({ block: "nearest" });
      }
    }
  }

  function updateMatchCounter() {
    const n = state.matches.length;
    els.prevMatchBtn.disabled = n === 0;
    els.nextMatchBtn.disabled = n === 0;
    if (n === 0) {
      els.matchCounter.textContent = "0 matches";
    } else if (state.activeMatchIndex < 0) {
      const unit = state.searchFallback ? "closest" : (n === 1 ? "match" : "matches");
      els.matchCounter.textContent = n + " " + unit;
    } else {
      const suffix = state.searchFallback ? " closest" : "";
      els.matchCounter.textContent = (state.activeMatchIndex + 1) + " / " + n + suffix;
    }
    syncSearchBarChrome();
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

  function jumpTo(videoId, startSec, endSec = null, options = {}) {
    const target = state.videos.find((v) => v.video_id === videoId);
    if (!target) return;
    if (!state.activeVideo || state.activeVideo.video_id !== videoId) {
      selectVideo(videoId, startSec, options);
    } else {
      seekPlayer(startSec, options);
    }
    state.loopBounds = endSec !== null
      ? { start: Math.max(0, startSec), end: Math.min(endSec, target.duration_sec) }
      : null;
  }

  let pendingSeek = null;
  function seekPlayer(startSec, options = {}) {
    const autoplay = options.autoplay !== false;
    if (pendingSeek) {
      els.videoPlayer.removeEventListener("loadedmetadata", pendingSeek);
      pendingSeek = null;
    }
    const seek = () => {
      pendingSeek = null;
      const targetSec = Math.max(0, startSec);
      els.videoPlayer.currentTime = targetSec;
      const dur = els.videoPlayer.duration || (state.activeVideo ? state.activeVideo.duration_sec : 0) || 1;
      els.timeReadout.textContent = fmtTime(targetSec) + " / " + fmtTime(dur);
      els.playhead.style.left = Math.min(100, (targetSec / dur) * 100) + "%";
      updateTimelineAria(targetSec, dur);
      refreshActiveCaption();
      if (autoplay) {
        els.videoPlayer.play().catch(() => {});
      }
    };
    if (els.videoPlayer.readyState >= 1) seek();
    else {
      pendingSeek = seek;
      els.videoPlayer.addEventListener("loadedmetadata", seek, { once: true });
    }
  }

  let searchDebounce = null;
  let searchSeq = 0;
  let completedSearchKey = null;
  let inFlightSearchKey = null;
  let pendingSearchJump = null;
  function searchKey(query) {
    const scope = els.searchScope.value === "current" && state.activeVideo ? state.activeVideo.video_id : "";
    return JSON.stringify([(query || "").trim(), scope]);
  }
  async function runSearch(query, autoJump = false, options = {}) {
    clearTimeout(searchDebounce);
    searchDebounce = null;
    const seq = ++searchSeq;
    const q = (query || "").trim();
    const key = searchKey(q);
    pendingSearchJump = autoJump ? { seq, reverse: Boolean(options.reverse) } : null;
    if (!q) {
      inFlightSearchKey = null;
      completedSearchKey = key;
      state.matches = [];
      state.searchFallback = false;
      state.activeMatchIndex = -1;
      updateMatchCounter();
      renderMatchPins();
      renderMatchesList();
      return;
    }
    inFlightSearchKey = key;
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
      if (seq === searchSeq) {
        inFlightSearchKey = null;
        pendingSearchJump = null;
        showToast("Search failed — check that the local server is running.");
      }
      return;
    }
    if (seq !== searchSeq) return;
    inFlightSearchKey = null;
    completedSearchKey = key;
    const queuedJump = pendingSearchJump && pendingSearchJump.seq === seq ? pendingSearchJump : null;
    pendingSearchJump = null;
    state.matches = res.matches || [];
    state.searchFallback = Boolean(res.fallback);
    // Keep activeMatchIndex at -1 until the user activates a result (so first Enter picks #1).
    state.activeMatchIndex = -1;
    updateMatchCounter();
    renderMatchPins();
    renderMatchesList();
    if (state.matches.length > 0) {
      if (!options.preserveTab) switchTab("matches");
      if (queuedJump) activateMatch(queuedJump.reverse ? state.matches.length - 1 : 0);
    }
  }

  function switchTab(which) {
    const tabMap = {
      segments: { tab: els.tabSegments, pane: els.segmentsPane },
      matches: { tab: els.tabMatches, pane: els.matchesPane },
      moments: { tab: els.tabMoments, pane: els.momentsPane },
    };
    for (const [key, pair] of Object.entries(tabMap)) {
      if (!pair.tab || !pair.pane) continue;
      const active = key === which;
      pair.tab.classList.toggle("active", active);
      pair.tab.setAttribute("aria-selected", active ? "true" : "false");
      pair.pane.classList.toggle("hidden", !active);
    }
  }

  els.videoPlayer.addEventListener("loadedmetadata", () => {
    const cur = els.videoPlayer.currentTime || 0;
    const dur = els.videoPlayer.duration || (state.activeVideo ? state.activeVideo.duration_sec : 0) || 1;
    els.timeReadout.textContent = fmtTime(cur) + " / " + fmtTime(dur);
    updateTimelineAria(cur, dur);
    refreshActiveCaption();
  });

  els.videoPlayer.addEventListener("timeupdate", () => {
    const cur = els.videoPlayer.currentTime || 0;
    const dur = els.videoPlayer.duration || (state.activeVideo ? state.activeVideo.duration_sec : 0) || 1;
    if (state.loopClip && state.loopBounds && cur >= state.loopBounds.end) {
      els.videoPlayer.currentTime = state.loopBounds.start;
      return;
    }
    els.timeReadout.textContent = fmtTime(cur) + " / " + fmtTime(dur);
    els.playhead.style.left = Math.min(100, (cur / dur) * 100) + "%";
    updateTimelineAria(cur, dur);
    refreshActiveCaption();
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

  function scrubTo(targetSec) {
    if (!state.activeVideo) return;
    const dur = els.videoPlayer.duration || state.activeVideo.duration_sec || 0;
    const clamped = Math.min(Math.max(0, targetSec), dur);
    els.videoPlayer.currentTime = clamped;
    els.timeReadout.textContent = fmtTime(clamped) + " / " + fmtTime(dur);
    els.playhead.style.left = dur > 0 ? Math.min(100, (clamped / dur) * 100) + "%" : "0%";
    updateTimelineAria(clamped, dur);
    refreshActiveCaption();
  }

  els.timelineTrack.addEventListener("click", (e) => {
    if (!state.activeVideo) return;
    const rect = els.timelineTrack.getBoundingClientRect();
    const frac = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    scrubTo(frac * state.activeVideo.duration_sec);
  });

  els.timelineTrack.addEventListener("keydown", (e) => {
    if (e.target !== els.timelineTrack || !state.activeVideo) return;
    const cur = els.videoPlayer.currentTime || 0;
    const dur = els.videoPlayer.duration || state.activeVideo.duration_sec || 0;
    const step = e.shiftKey ? 1 : 5;
    if (e.key === "ArrowLeft" || e.key === "ArrowDown") {
      e.preventDefault();
      scrubTo(cur - step);
    } else if (e.key === "ArrowRight" || e.key === "ArrowUp") {
      e.preventDefault();
      scrubTo(cur + step);
    } else if (e.key === "PageDown") {
      e.preventDefault();
      scrubTo(cur - 15);
    } else if (e.key === "PageUp") {
      e.preventDefault();
      scrubTo(cur + 15);
    } else if (e.key === "Home") {
      e.preventDefault();
      scrubTo(0);
    } else if (e.key === "End") {
      e.preventDefault();
      scrubTo(dur);
    } else if (e.key === " " || e.key === "Enter") {
      e.preventDefault();
      if (els.videoPlayer.paused) els.videoPlayer.play().catch(() => {});
      else els.videoPlayer.pause();
    }
  });

  document.querySelectorAll(".speed-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sp = Number(btn.dataset.speed);
      els.videoPlayer.playbackRate = sp;
      document.querySelectorAll(".speed-btn").forEach((b) => b.classList.toggle("active", b === btn));
      showToast("Playback speed: " + sp + "x");
    });
  });

  const orderedTabs = [
    { key: "segments", el: els.tabSegments },
    { key: "matches", el: els.tabMatches },
    { key: "moments", el: els.tabMoments },
  ].filter((t) => Boolean(t.el));

  orderedTabs.forEach((entry, idx) => {
    entry.el.addEventListener("click", () => switchTab(entry.key));
    entry.el.addEventListener("keydown", (e) => {
      let nextIdx = null;
      if (e.key === "ArrowRight") nextIdx = (idx + 1) % orderedTabs.length;
      else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + orderedTabs.length) % orderedTabs.length;
      else if (e.key === "Home") nextIdx = 0;
      else if (e.key === "End") nextIdx = orderedTabs.length - 1;
      if (nextIdx !== null) {
        e.preventDefault();
        switchTab(orderedTabs[nextIdx].key);
        orderedTabs[nextIdx].el.focus();
      }
    });
  });

  function clearCurrentSearch() {
    els.searchInput.value = "";
    if (els.signedQueryBanner && !els.signedQueryBanner.classList.contains("hidden") && els.dismissSignedBannerBtn) {
      els.dismissSignedBannerBtn.click();
    }
    runSearch("", false);
    els.searchInput.focus();
  }

  els.searchInput.addEventListener("input", () => {
    syncSearchBarChrome();
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(() => runSearch(els.searchInput.value, false), 140);
  });
  if (els.clearSearchBtn) {
    els.clearSearchBtn.addEventListener("click", () => clearCurrentSearch());
  }
  els.searchScope.addEventListener("change", () => runSearch(els.searchInput.value, false));

  els.nextMatchBtn.addEventListener("click", () => {
    if (!state.matches.length) return;
    const next = state.activeMatchIndex < 0 ? 0 : (state.activeMatchIndex + 1) % state.matches.length;
    activateMatch(next);
  });
  els.prevMatchBtn.addEventListener("click", () => {
    if (!state.matches.length) return;
    const prev = state.activeMatchIndex < 0
      ? state.matches.length - 1
      : (state.activeMatchIndex - 1 + state.matches.length) % state.matches.length;
    activateMatch(prev);
  });

  function isTextInput(el) {
    if (!el) return false;
    const tag = (el.tagName || "").toLowerCase();
    return tag === "input" || tag === "textarea" || tag === "select" || Boolean(el.isContentEditable);
  }

  function isInteractiveControl(el) {
    if (!el) return false;
    if (isTextInput(el)) return true;
    const tag = (el.tagName || "").toLowerCase();
    if (tag === "button" || tag === "a" || tag === "summary" || tag === "details" || tag === "video") {
      return true;
    }
    return Boolean(
      el.closest && el.closest("button, a[href], summary, [role='button'], [role='tab'], [role='slider']")
    );
  }

  document.addEventListener("keydown", (e) => {
    // Do not run global shortcuts while a modal dialog is open.
    if (document.querySelector(".modal:not(.hidden)")) return;

    const inInput = isTextInput(e.target);

    // Intercept Ctrl+F only when search input is not already focused (second press opens browser find).
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f" && document.activeElement !== els.searchInput) {
      e.preventDefault();
      els.searchInput.focus();
      els.searchInput.select();
      return;
    }
    if (!inInput && !e.ctrlKey && !e.metaKey && !e.altKey && e.key === "/") {
      e.preventDefault();
      els.searchInput.focus();
      return;
    }
    if (e.target === els.searchInput && e.key === "Enter") {
      e.preventDefault();
      const val = els.searchInput.value;
      const key = searchKey(val);
      if (inFlightSearchKey === key) {
        pendingSearchJump = { seq: searchSeq, reverse: e.shiftKey };
      } else if (searchDebounce || inFlightSearchKey !== null || completedSearchKey !== key || state.matches.length === 0) {
        runSearch(val, true, { reverse: e.shiftKey });
      } else if (state.activeMatchIndex < 0) {
        activateMatch(e.shiftKey ? state.matches.length - 1 : 0);
      } else if (e.shiftKey) {
        activateMatch((state.activeMatchIndex - 1 + state.matches.length) % state.matches.length);
      } else {
        activateMatch((state.activeMatchIndex + 1) % state.matches.length);
      }
      return;
    }
    if (inInput || e.ctrlKey || e.metaKey || e.altKey) return;

    if (e.key === " ") {
      if (isInteractiveControl(e.target)) return;
      e.preventDefault();
      if (els.videoPlayer.paused) els.videoPlayer.play().catch(() => {});
      else els.videoPlayer.pause();
    } else if (e.key === "n" && state.matches.length) {
      const next = state.activeMatchIndex < 0 ? 0 : (state.activeMatchIndex + 1) % state.matches.length;
      activateMatch(next);
    } else if (e.key === "p" && state.matches.length) {
      const prev = state.activeMatchIndex < 0
        ? state.matches.length - 1
        : (state.activeMatchIndex - 1 + state.matches.length) % state.matches.length;
      activateMatch(prev);
    } else if (e.key === "[" && state.activeVideo && state.activeVideo.segments.length) {
      const prev = Math.max(0, state.activeSegmentIndex - 1);
      jumpTo(state.activeVideo.video_id, state.activeVideo.segments[prev].start_sec, state.activeVideo.segments[prev].end_sec);
    } else if (e.key === "]" && state.activeVideo && state.activeVideo.segments.length) {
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
        const header = (name) => (resp.headers && resp.headers.get ? resp.headers.get(name) : null);
        const omitted = Number(header("X-SignSeek-Omitted-Captions") || 0);
        if (header("X-SignSeek-Index-Skipped") === "true") {
          showToast("Nothing new was indexed. Your edited passages were kept.");
        } else {
          showToast("Indexed " + data.segments.length + " passages via IRIS 5." +
            (omitted ? " Kept your edits and left out " + omitted + " overlapping new passage" + (omitted === 1 ? "." : "s.") : ""));
        }
        refreshApiBadge();
      }
    } finally {
      els.indexIrisBtn.disabled = false;
      els.indexIrisBtn.textContent = "Index with IRIS 5";
    }
  });

  // --- Bridge for static/signed_search.js -------------------------------------
  // The camera dialog, signed-search banner, example chips and real-time client
  // live in signed_search.js. It reaches the search UI only through this object.
  function showExternalResults(query, searchRes, autoJump = true) {
    clearTimeout(searchDebounce);
    searchDebounce = null;
    ++searchSeq;
    inFlightSearchKey = null;
    pendingSearchJump = null;
    els.searchInput.value = query;
    completedSearchKey = searchKey(query);
    state.matches = (searchRes && searchRes.matches) || [];
    state.searchFallback = Boolean(searchRes && searchRes.fallback);
    state.activeMatchIndex = state.matches.length > 0 ? 0 : -1;
    updateMatchCounter();
    renderMatchPins();
    renderMatchesList();
    if (state.matches.length > 0) {
      switchTab("matches");
      if (autoJump) activateMatch(0);
    }
  }

  window.SignSeekApp = {
    showExternalResults,
    runSearch: (query, autoJump = true) => {
      els.searchInput.value = query;
      return runSearch(query, autoJump);
    },
    scopeVideoId: () => (els.searchScope.value === "current" && state.activeVideo ? state.activeVideo.video_id : null),
    searchWholeLibrary: () => { els.searchScope.value = "all"; },
    pausePlayer: () => els.videoPlayer.pause(),
    renderStatus: renderApiBadge,
    refreshStatus: refreshApiBadge,
    showToast,
  };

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
    els.uploadStatus.textContent = "Preparing video passages…";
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
    showToast("Added '" + data.title + "' (" + data.segments.length + " passages).");
  });

  if (window.SignSeekMoments) {
    momentDrawerHandle = window.SignSeekMoments.setupSaveMomentDrawer(
      els,
      () => ({
        activeVideo: state.activeVideo,
        videoPlayer: els.videoPlayer,
        fmtTime,
      }),
      (created) => {
        state.moments.push(created);
        renderMomentsViews();
        switchTab("moments");
        showToast("Saved moment at " + fmtTime(created.start_sec) + ".");
        if (els.searchInput.value.trim()) {
          runSearch(els.searchInput.value, false, { preserveTab: true });
        }
      }
    );

    if (els.shareLinkBtn) {
      els.shareLinkBtn.addEventListener("click", () => {
        if (!state.activeVideo) return;
        window.SignSeekMoments.copyDeepLink(
          state.activeVideo.video_id,
          els.videoPlayer.currentTime || 0,
          showToast,
          fmtTime
        );
      });
    }

    window.addEventListener("hashchange", () => applyDeepLink(window.location));
    window.addEventListener("popstate", () => applyDeepLink(window.location));
  }

  function setupModalAccessibility() {
    const focusableSelector =
      'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';
    const openers = new WeakMap();

    function isVisible(el) {
      if (el.closest(".hidden")) return false;
      const closedDetails = el.closest("details:not([open])");
      if (closedDetails && el.tagName.toLowerCase() !== "summary") return false;
      if (typeof el.getClientRects === "function" && el.getClientRects().length === 0) return false;
      return true;
    }

    function getFocusable(modal) {
      return Array.from(modal.querySelectorAll(focusableSelector)).filter(isVisible);
    }

    function openModalFocus(modal) {
      const prev = document.activeElement;
      if (prev && !modal.contains(prev)) {
        openers.set(modal, prev);
      }
      if (prev && modal.contains(prev)) return; // the dialog already chose its own starting focus
      const auto = modal.querySelector ? modal.querySelector("[data-autofocus]") : null;
      if (auto && !auto.disabled && isVisible(auto)) {
        auto.focus();
        return;
      }
      const focusables = getFocusable(modal);
      if (focusables.length > 0) {
        focusables[0].focus();
      } else {
        const card = modal.querySelector(".modal-card") || modal;
        card.setAttribute("tabindex", "-1");
        card.focus();
      }
    }

    function restoreModalFocus(modal) {
      const prev = openers.get(modal);
      openers.delete(modal);
      if (prev && document.contains(prev) && typeof prev.focus === "function") {
        prev.focus();
      }
    }

    document.querySelectorAll(".modal").forEach((modal) => {
      let wasHidden = modal.classList.contains("hidden");
      const observer = new MutationObserver(() => {
        const isHidden = modal.classList.contains("hidden");
        if (wasHidden && !isHidden) {
          openModalFocus(modal);
        } else if (!wasHidden && isHidden) {
          restoreModalFocus(modal);
        }
        wasHidden = isHidden;
      });
      observer.observe(modal, { attributes: true, attributeFilter: ["class"] });
    });

    document.addEventListener("keydown", (e) => {
      const openModal = document.querySelector(".modal:not(.hidden)");
      if (!openModal) return;

      if (e.key === "Escape") {
        e.preventDefault();
        const closeBtn = openModal.querySelector(
          "#closeSignModalBtn, #closeUploadModalBtn, [data-modal-close]"
        );
        if (closeBtn) closeBtn.click();
        else openModal.classList.add("hidden");
        return;
      }

      if (e.key === "Tab") {
        const focusables = getFocusable(openModal);
        if (focusables.length === 0) {
          e.preventDefault();
          return;
        }
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey) {
          if (document.activeElement === first || !openModal.contains(document.activeElement)) {
            e.preventDefault();
            last.focus();
          }
        } else if (document.activeElement === last || !openModal.contains(document.activeElement)) {
          e.preventDefault();
          first.focus();
        }
      }
    });
  }

  setupModalAccessibility();
  init();
})();
