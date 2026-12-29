(() => {
  /**
   * Saved moments (searchable bookmarks + notes at any timestamp) and
   * shareable deep links (?v=<video_id>&t=<seconds> or #v=<video_id>&t=<seconds>).
   */

  function parseTimestampInput(raw) {
    if (raw === null || raw === undefined) return null;
    const s = String(raw).trim().toLowerCase();
    if (!s) return null;

    // Plain numeric seconds (e.g. "14.5" or "83s")
    if (/^\d+(?:\.\d+)?s?$/.test(s)) {
      const val = parseFloat(s.replace(/s$/, ""));
      return Number.isFinite(val) && val >= 0 ? val : null;
    }

    // MM:SS or HH:MM:SS(.ms)
    if (/^\d+:\d{1,2}(?::\d{1,2})?(?:\.\d+)?$/.test(s)) {
      const parts = s.split(":").map(Number);
      if (parts.some((n) => !Number.isFinite(n) || n < 0)) return null;
      if (parts.length === 2) return parts[0] * 60 + parts[1];
      if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
    }

    // 1h2m3s / 2m14s style
    const hms = s.match(/^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s?)?$/);
    if (hms && (hms[1] || hms[2] || hms[3])) {
      const h = Number(hms[1] || 0);
      const m = Number(hms[2] || 0);
      const sec = Number(hms[3] || 0);
      if (Number.isFinite(h) && Number.isFinite(m) && Number.isFinite(sec)) {
        return h * 3600 + m * 60 + sec;
      }
    }
    return null;
  }

  function parseDeepLink(loc) {
    const locationObj = loc || window.location;
    const sources = [];
    if (locationObj.hash && locationObj.hash.length > 1) {
      sources.push(new URLSearchParams(locationObj.hash.slice(1)));
    }
    if (locationObj.search && locationObj.search.length > 1) {
      sources.push(new URLSearchParams(locationObj.search.slice(1)));
    }
    for (const params of sources) {
      const videoId = (params.get("v") || params.get("video") || "").trim();
      const tRaw = params.get("t") || params.get("time");
      const startSec = tRaw !== null ? parseTimestampInput(tRaw) : null;
      if (videoId || startSec !== null) {
        return { videoId: videoId || null, startSec };
      }
    }
    return null;
  }

  function formatTimestampPrecise(sec) {
    const safe = Math.max(0, Math.round((Number(sec) || 0) * 1000) / 1000);
    const whole = Math.floor(safe);
    const ms = Math.round((safe - whole) * 1000);
    const m = Math.floor(whole / 60);
    const s = whole % 60;
    const base = String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0");
    if (ms === 0) return base;
    const frac = String(ms).padStart(3, "0").replace(/0+$/, "");
    return base + "." + frac;
  }

  function buildDeepLink(videoId, startSec, loc) {
    const locationObj = loc || window.location;
    const base = locationObj.origin + locationObj.pathname;
    const params = new URLSearchParams();
    if (videoId) params.set("v", videoId);
    if (startSec !== null && startSec !== undefined && Number.isFinite(Number(startSec))) {
      const rounded = Math.max(0, Math.round(Number(startSec) * 1000) / 1000);
      params.set("t", String(rounded));
    }
    return base + "?" + params.toString();
  }

  async function copyDeepLink(videoId, startSec, showToast, fmtTime) {
    const url = buildDeepLink(videoId, startSec);
    try {
      window.history.replaceState(null, "", url);
    } catch (_) {
      // Ignore history restrictions in sandboxed frames.
    }
    let copied = false;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(url);
        copied = true;
      } catch (_) {
        copied = false;
      }
    }
    if (!copied) {
      try {
        const tmp = document.createElement("textarea");
        tmp.value = url;
        tmp.setAttribute("readonly", "");
        tmp.style.position = "fixed";
        tmp.style.opacity = "0";
        document.body.appendChild(tmp);
        tmp.select();
        copied = document.execCommand("copy");
        tmp.remove();
      } catch (_) {
        copied = false;
      }
    }
    const tsLabel = fmtTime ? fmtTime(startSec || 0) : String(Math.floor(startSec || 0)) + "s";
    if (showToast) {
      showToast(copied ? ("Link copied for " + tsLabel) : ("Shareable link ready in address bar (" + tsLabel + ")"));
    }
    return url;
  }

  async function fetchMoments() {
    try {
      const resp = await fetch("/api/moments");
      if (!resp.ok) return [];
      const data = await resp.json();
      return Array.isArray(data) ? data : [];
    } catch (_) {
      return [];
    }
  }

  async function createMoment(payload) {
    const resp = await fetch("/api/moments", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || "Could not save moment.");
    return data;
  }

  async function updateMoment(momentId, payload) {
    const resp = await fetch("/api/moments/" + encodeURIComponent(momentId), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || "Could not update moment.");
    return data;
  }

  async function deleteMoment(momentId) {
    const resp = await fetch("/api/moments/" + encodeURIComponent(momentId), {
      method: "DELETE",
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || "Could not delete moment.");
    return data;
  }

  function renderMomentPins(container, moments, activeVideo, onJump, fmtTime) {
    if (!container) return;
    container.replaceChildren();
    if (!activeVideo) return;
    const total = Math.max(activeVideo.duration_sec, 0.1);
    for (const m of moments) {
      if (m.video_id !== activeVideo.video_id) continue;
      const pin = document.createElement("button");
      pin.type = "button";
      pin.className = "moment-pin";
      pin.style.left = Math.min(100, Math.max(0, (m.start_sec / total) * 100)) + "%";
      const label = "Saved moment at " + fmtTime(m.start_sec) + ": " + m.note.slice(0, 80);
      pin.title = label;
      pin.setAttribute("aria-label", label);
      pin.addEventListener("click", (e) => {
        e.stopPropagation();
        onJump(m);
      });
      container.appendChild(pin);
    }
  }

  function openMomentInlineEditor(card, moment, handlers) {
    if (card.querySelector(".inline-editor-form")) return;
    const textEl = card.querySelector(".card-text");
    if (!textEl) return;

    card.classList.add("editing");
    textEl.classList.add("hidden");

    const form = document.createElement("form");
    form.className = "inline-editor-form";
    form.addEventListener("click", (e) => e.stopPropagation());

    const textarea = document.createElement("textarea");
    textarea.className = "inline-edit-textarea";
    textarea.rows = 2;
    textarea.value = moment.note || "";
    textarea.setAttribute("aria-label", "Edit saved moment note");

    const errEl = document.createElement("p");
    errEl.className = "inline-edit-error hidden";
    errEl.setAttribute("role", "alert");

    const actions = document.createElement("div");
    actions.className = "inline-edit-actions";

    const saveBtn = document.createElement("button");
    saveBtn.type = "submit";
    saveBtn.className = "btn btn-primary btn-sm";
    saveBtn.textContent = "Save";

    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn btn-ghost btn-sm";
    cancelBtn.textContent = "Cancel";

    actions.append(saveBtn, cancelBtn);
    form.append(textarea, errEl, actions);
    textEl.insertAdjacentElement("afterend", form);

    function close(restoreFocus) {
      form.remove();
      textEl.classList.remove("hidden");
      card.classList.remove("editing");
      if (restoreFocus) {
        const editBtn = card.querySelector(".edit-moment-btn");
        if (editBtn) editBtn.focus();
      }
    }

    cancelBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      close(true);
    });

    textarea.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        close(true);
      } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        form.requestSubmit();
      }
    });

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const cleaned = textarea.value.trim();
      if (!cleaned) {
        errEl.textContent = "Note cannot be empty.";
        errEl.classList.remove("hidden");
        textarea.focus();
        return;
      }
      saveBtn.disabled = true;
      try {
        const updated = await updateMoment(moment.moment_id, { note: cleaned });
        if (handlers && handlers.onUpdated) {
          handlers.onUpdated(updated, { focusMomentId: moment.moment_id });
        }
      } catch (err) {
        errEl.textContent = err.message || "Could not update moment.";
        errEl.classList.remove("hidden");
        saveBtn.disabled = false;
      }
    });

    textarea.focus();
  }

  function renderMomentsPane(container, moments, videos, activeVideo, handlers) {
    if (!container) return;
    container.replaceChildren();
    if (!moments || moments.length === 0) {
      const box = document.createElement("div");
      box.className = "empty-state-box";
      const empty = document.createElement("p");
      empty.className = "muted empty-state";
      empty.textContent =
        "No saved moments yet. Bookmark any timestamp — including passages the AI missed — so you can find and share them anytime.";
      box.appendChild(empty);
      if (handlers && handlers.onSaveNew) {
        const actions = document.createElement("div");
        actions.className = "empty-state-actions";
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-primary btn-sm";
        btn.textContent = "★ Save current moment";
        btn.addEventListener("click", () => handlers.onSaveNew());
        actions.appendChild(btn);
        box.appendChild(actions);
      }
      container.appendChild(box);
      return;
    }

    const videoTitles = new Map(videos.map((v) => [v.video_id, v.title]));
    // Put moments from the active video first, keeping chronological order inside each group.
    const sorted = [...moments].sort((a, b) => {
      const aActive = activeVideo && a.video_id === activeVideo.video_id ? 0 : 1;
      const bActive = activeVideo && b.video_id === activeVideo.video_id ? 0 : 1;
      if (aActive !== bActive) return aActive - bActive;
      if (a.video_id !== b.video_id) return a.video_id.localeCompare(b.video_id);
      return a.start_sec - b.start_sec;
    });

    for (const mom of sorted) {
      const card = document.createElement("div");
      card.className = "moment-card";
      card.dataset.momentId = mom.moment_id;
      const vTitle = videoTitles.get(mom.video_id) || mom.video_id;

      const top = document.createElement("div");
      top.className = "card-top";

      const tsChip = document.createElement("button");
      tsChip.type = "button";
      tsChip.className = "ts-chip ts-chip-moment moment-jump-btn";
      tsChip.textContent = handlers.fmtTime(mom.start_sec);
      tsChip.setAttribute(
        "aria-label",
        "Jump to saved moment at " + handlers.fmtTime(mom.start_sec) + " in " + vTitle + ": " + mom.note
      );
      tsChip.addEventListener("click", (e) => {
        e.stopPropagation();
        handlers.onJump(mom);
      });

      const vidLabel = document.createElement("span");
      vidLabel.className = "muted match-video-title";
      vidLabel.textContent = vTitle;
      vidLabel.title = vTitle;

      const btnGroup = document.createElement("div");
      btnGroup.className = "card-actions";

      const shareBtn = document.createElement("button");
      shareBtn.type = "button";
      shareBtn.className = "btn btn-ghost btn-sm";
      shareBtn.textContent = "Link";
      shareBtn.title = "Copy shareable link to this moment";
      shareBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        copyDeepLink(mom.video_id, mom.start_sec, handlers.showToast, handlers.fmtTime);
      });

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "btn btn-ghost btn-sm edit-moment-btn";
      editBtn.dataset.momentId = mom.moment_id;
      editBtn.textContent = "Edit";
      editBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        openMomentInlineEditor(card, mom, handlers);
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn btn-ghost btn-sm btn-danger-text";
      delBtn.textContent = "Remove";
      delBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        delBtn.disabled = true;
        try {
          await deleteMoment(mom.moment_id);
          if (handlers.onDeleted) handlers.onDeleted(mom.moment_id);
        } catch (err) {
          if (handlers.showToast) handlers.showToast(err.message || "Could not remove moment.");
          delBtn.disabled = false;
        }
      });

      btnGroup.append(shareBtn, editBtn, delBtn);
      top.append(tsChip, vidLabel, btnGroup);

      const noteEl = document.createElement("div");
      noteEl.className = "card-text";
      noteEl.textContent = mom.note;

      card.append(top, noteEl);
      card.addEventListener("click", (e) => {
        if (card.classList.contains("editing")) return;
        if (e.target && e.target.closest && e.target.closest("button, form, textarea, input, a")) return;
        handlers.onJump(mom);
      });

      container.appendChild(card);
    }
  }

  function setupSaveMomentDrawer(els, getContext, onSaved) {
    if (!els.saveMomentBtn || !els.saveMomentDrawer || !els.saveMomentForm) return null;
    let drawerTarget = null;

    function openDrawer() {
      const ctx = getContext();
      if (!ctx.activeVideo) return;
      if (ctx.videoPlayer && !ctx.videoPlayer.paused) {
        ctx.videoPlayer.pause();
      }
      drawerTarget = {
        videoId: ctx.activeVideo.video_id,
        durationSec: ctx.activeVideo.duration_sec,
      };
      const cur = ctx.videoPlayer ? ctx.videoPlayer.currentTime || 0 : 0;
      els.momentTimeInput.value = formatTimestampPrecise(cur);
      els.momentNoteInput.value = "";
      els.momentFormError.classList.add("hidden");
      els.saveMomentDrawer.classList.remove("hidden");
      els.saveMomentBtn.setAttribute("aria-expanded", "true");
      if (els.saveMomentDrawer.scrollIntoView) {
        els.saveMomentDrawer.scrollIntoView({ block: "nearest" });
      }
      els.momentNoteInput.focus();
    }

    function closeDrawer(restoreFocus) {
      drawerTarget = null;
      els.saveMomentDrawer.classList.add("hidden");
      els.saveMomentBtn.setAttribute("aria-expanded", "false");
      if (restoreFocus) els.saveMomentBtn.focus();
    }

    els.saveMomentBtn.addEventListener("click", () => {
      if (els.saveMomentDrawer.classList.contains("hidden")) openDrawer();
      else closeDrawer(false);
    });

    if (els.cancelMomentBtn) {
      els.cancelMomentBtn.addEventListener("click", () => closeDrawer(true));
    }

    els.saveMomentDrawer.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closeDrawer(true);
      }
    });

    els.saveMomentForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      els.momentFormError.classList.add("hidden");
      const target = drawerTarget;
      if (!target) return;

      const parsedSec = parseTimestampInput(els.momentTimeInput.value);
      if (parsedSec === null) {
        els.momentFormError.textContent = "Enter a valid timestamp (e.g. 00:14.5 or 14.5).";
        els.momentFormError.classList.remove("hidden");
        els.momentTimeInput.focus();
        return;
      }
      const note = els.momentNoteInput.value.trim();
      if (!note) {
        els.momentFormError.textContent = "Add a short note so you can search for this moment later.";
        els.momentFormError.classList.remove("hidden");
        els.momentNoteInput.focus();
        return;
      }

      const submitBtn = els.saveMomentForm.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      try {
        const created = await createMoment({
          video_id: target.videoId,
          start_sec: Math.min(parsedSec, target.durationSec),
          note,
        });
        closeDrawer(true);
        if (onSaved) onSaved(created);
      } catch (err) {
        els.momentFormError.textContent = err.message || "Could not save moment.";
        els.momentFormError.classList.remove("hidden");
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });

    return { close: () => closeDrawer(false) };
  }

  window.SignSeekMoments = {
    parseTimestampInput,
    formatTimestampPrecise,
    parseDeepLink,
    buildDeepLink,
    copyDeepLink,
    fetchMoments,
    createMoment,
    updateMoment,
    deleteMoment,
    renderMomentPins,
    renderMomentsPane,
    setupSaveMomentDrawer,
  };
})();
