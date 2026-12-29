(() => {
  /**
   * Inline transcript editor and revert-to-AI helpers for SignSeek.
   * Replaces window.prompt with an accessible in-card form.
   */
  function canRevert(seg) {
    if (!seg || seg.index_source !== "human_corrected") return false;
    return seg.original_transcript !== null && seg.original_transcript !== undefined;
  }

  async function revertSegment(videoId, segmentId, callbacks, options = {}) {
    try {
      const resp = await fetch(
        "/api/videos/" + encodeURIComponent(videoId) + "/segments/" + encodeURIComponent(segmentId) + "/revert",
        { method: "POST" }
      );
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        if (callbacks && callbacks.onError) {
          callbacks.onError(data.detail || "Could not revert transcript.");
        }
        return false;
      }
      if (callbacks && callbacks.onUpdated) {
        const msg = options && options.originalSource === "iris5_live"
          ? "Reverted to original AI transcript."
          : "Reverted to original transcript.";
        callbacks.onUpdated(data, msg, { focusSegmentId: segmentId });
      }
      return true;
    } catch (_) {
      if (callbacks && callbacks.onError) {
        callbacks.onError("Could not reach the local server to revert.");
      }
      return false;
    }
  }

  function openInlineEditor(card, videoId, seg, callbacks) {
    const existing = card.querySelector(".inline-editor-form");
    if (existing) {
      const ta = existing.querySelector("textarea");
      if (ta) ta.focus();
      return;
    }

    const textEl = card.querySelector(".card-text");
    const editBtn = card.querySelector(".edit-seg-btn");
    if (!textEl) return;

    card.classList.add("editing");
    textEl.classList.add("hidden");
    if (editBtn) editBtn.setAttribute("aria-expanded", "true");

    const form = document.createElement("form");
    form.className = "inline-editor-form";
    form.addEventListener("click", (e) => e.stopPropagation());

    const label = document.createElement("label");
    const inputId = "inline-edit-" + seg.segment_id;
    label.className = "sr-only";
    label.htmlFor = inputId;
    const ts = callbacks && callbacks.fmtTime ? callbacks.fmtTime(seg.start_sec) : String(seg.start_sec);
    label.textContent = "Edit transcript at " + ts;

    const textarea = document.createElement("textarea");
    textarea.id = inputId;
    textarea.className = "inline-edit-textarea";
    textarea.rows = 3;
    textarea.value = seg.transcript || "";
    textarea.placeholder = "Type the corrected English transcript for this signed passage…";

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

    let revertBtn = null;
    if (canRevert(seg)) {
      revertBtn = document.createElement("button");
      revertBtn.type = "button";
      revertBtn.className = "btn btn-secondary btn-sm";
      revertBtn.textContent = seg.original_index_source === "iris5_live" ? "Revert to AI" : "Revert";
      actions.append(revertBtn);
    }

    const hint = document.createElement("span");
    hint.className = "inline-edit-hint";
    hint.textContent = "Ctrl+Enter to save · Esc to cancel";
    actions.append(hint);

    form.append(label, textarea, errEl, actions);
    textEl.insertAdjacentElement("afterend", form);

    function showErr(msg) {
      errEl.textContent = msg;
      errEl.classList.remove("hidden");
    }

    function setBusy(busy, labelText) {
      saveBtn.disabled = busy;
      cancelBtn.disabled = busy;
      if (revertBtn) revertBtn.disabled = busy;
      saveBtn.textContent = busy ? (labelText || "Saving…") : "Save";
    }

    function closeEditor(restoreFocus) {
      form.remove();
      textEl.classList.remove("hidden");
      card.classList.remove("editing");
      if (editBtn) {
        editBtn.setAttribute("aria-expanded", "false");
        if (restoreFocus) editBtn.focus();
      }
      if (callbacks && callbacks.onCancel) callbacks.onCancel();
    }

    cancelBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      closeEditor(true);
    });

    textarea.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closeEditor(true);
      } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        form.requestSubmit();
      }
    });

    if (revertBtn) {
      revertBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        errEl.classList.add("hidden");
        setBusy(true, "Reverting…");
        const ok = await revertSegment(
          videoId,
          seg.segment_id,
          {
            onUpdated: (updatedVid, msg, opts) => {
              if (callbacks && callbacks.onUpdated) callbacks.onUpdated(updatedVid, msg, opts);
            },
            onError: (msg) => {
              showErr(msg);
              setBusy(false);
            },
          },
          { originalSource: seg.original_index_source }
        );
        if (!ok) setBusy(false);
      });
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      e.stopPropagation();
      errEl.classList.add("hidden");
      const cleaned = textarea.value.trim();
      if (!cleaned) {
        showErr("Transcript cannot be empty.");
        textarea.focus();
        return;
      }
      if (cleaned === (seg.transcript || "").trim() && seg.index_source === "human_corrected") {
        closeEditor(true);
        return;
      }
      setBusy(true, "Saving…");
      try {
        const resp = await fetch(
          "/api/videos/" + encodeURIComponent(videoId) + "/segments/" + encodeURIComponent(seg.segment_id),
          {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ transcript: cleaned }),
          }
        );
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          showErr(data.detail || "Could not save transcript.");
          setBusy(false);
          return;
        }
        if (callbacks && callbacks.onUpdated) {
          callbacks.onUpdated(data, "Saved transcript edit.", { focusSegmentId: seg.segment_id });
        }
      } catch (_) {
        showErr("Could not reach the local server to save.");
        setBusy(false);
      }
    });

    textarea.focus();
    textarea.setSelectionRange(textarea.value.length, textarea.value.length);
  }

  window.SignSeekEditor = {
    canRevert,
    openInlineEditor,
    revertSegment,
  };
})();
