(() => {
  "use strict";

  const state = {
    lang: localStorage.getItem("cv_lang") === "en" ? "en" : "tr",
    info: null,
    sessionId: null,
    filename: "",
    mediaInfo: null,
    mode: "cut",
    lastResultMode: "cut",
    lastOutputFormat: "",
    peaks: [],
    segments: [],
    transcriptWords: [],
    viralClips: [],
    chapters: { chapters: [], text: "" },
    filter: "all",
    busy: false,
    pollTimer: null,
    previewTimer: null,
    searchDebounce: null,
    selectedSegId: null,
    selection: null,
    tool: "select",
    skipCuts: false,
    zoom: 1,
    viewStart: 0,
    undoStack: [],
    nextManualId: 1,
    rafId: null,
    hoverTime: null,
    seamPreview: null,
    drag: null,
    lastSkipTarget: -1,
  };

  const TL_RULER_H = 26;
  const TL_ORIG_Y = 26;
  const TL_ORIG_H = 132;
  const TL_DIV_H = 6;
  const TL_CLEAN_Y = TL_ORIG_Y + TL_ORIG_H + TL_DIV_H;
  const TL_CLEAN_H = 72;
  const TL_TOTAL_H = TL_CLEAN_Y + TL_CLEAN_H;

  const el = (id) => document.getElementById(id);

  function t(key) {
    const dict = window.I18N[state.lang] || window.I18N.tr;
    return dict[key] ?? window.I18N.tr[key] ?? key;
  }

  function errMsg(code, detail) {
    const translated = t(`err_${code}`);
    if (translated !== `err_${code}`) {
      return detail ? `${translated} (${detail})` : translated;
    }
    return detail || code || t("err_NETWORK");
  }

  function fmtTime(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const m = Math.floor(s / 60);
    const rem = (s - m * 60).toFixed(2).padStart(5, "0");
    return `${String(m).padStart(2, "0")}:${rem}`;
  }

  function fmtDurationShort(sec) {
    const s = Math.max(0, Number(sec) || 0);
    if (s >= 60) {
      const m = Math.floor(s / 60);
      const r = Math.round(s - m * 60);
      return `${m}${t("dur_min")} ${r}${t("dur_sec")}`;
    }
    return `${s.toFixed(1)}${t("dur_sec")}`;
  }

  function showBanner(text, type = "info", linkUrl = null, linkText = null) {
    const banner = el("statusBanner");
    const textEl = el("statusBannerText");
    const linkEl = el("statusBannerLink");
    banner.className = `banner ${type}`;
    textEl.textContent = text;
    if (linkUrl && linkText) {
      linkEl.href = linkUrl;
      linkEl.textContent = linkText;
      linkEl.classList.remove("hidden");
    } else {
      linkEl.classList.add("hidden");
    }
  }

  function hideBanner() {
    el("statusBanner").classList.add("hidden");
  }

  function setBusy(flag) {
    state.busy = flag;
    el("analyzeBtn").disabled = flag || !state.sessionId;
    el("processBtn").disabled = flag || !state.sessionId;
    el("browseBtn").disabled = flag;
    el("changeFileBtn").disabled = flag;
    if (el("autoCalcDbBtn")) el("autoCalcDbBtn").disabled = flag || !state.sessionId;
    if (el("selectAllBtn")) el("selectAllBtn").disabled = flag;
    if (el("deselectAllBtn")) el("deselectAllBtn").disabled = flag;
    if (el("outputFormat")) el("outputFormat").disabled = flag;
    if (el("modeCutBtn")) el("modeCutBtn").disabled = flag;
    if (el("modeMuteBtn")) el("modeMuteBtn").disabled = flag;
    if (el("tlUndoBtn")) el("tlUndoBtn").disabled = flag || state.undoStack.length === 0;
    if (el("tlQuickAddBtn")) el("tlQuickAddBtn").disabled = flag || !state.sessionId;
    if (el("tlToolAdd")) el("tlToolAdd").disabled = flag;
    if (el("inspType")) el("inspType").disabled = flag;
    if (el("inspStart")) el("inspStart").disabled = flag;
    if (el("inspEnd")) el("inspEnd").disabled = flag;
    if (el("inspToggleBtn")) el("inspToggleBtn").disabled = flag;
    if (el("inspDeleteBtn")) el("inspDeleteBtn").disabled = flag;
    if (el("selStart")) el("selStart").disabled = flag;
    if (el("selEnd")) el("selEnd").disabled = flag;
    if (el("selCutBtn")) el("selCutBtn").disabled = flag;
    if (el("selClearBtn")) el("selClearBtn").disabled = flag;
    document.querySelectorAll(".preset-btn").forEach((btn) => { btn.disabled = flag; });
    document.querySelectorAll(".viral-card button").forEach((btn) => { btn.disabled = flag; });
  }

  function applyLanguage(lang) {
    state.lang = lang === "en" ? "en" : "tr";
    localStorage.setItem("cv_lang", state.lang);
    document.documentElement.lang = state.lang;
    document.title = t("page_title");
    el("langTrBtn").classList.toggle("active", state.lang === "tr");
    el("langEnBtn").classList.toggle("active", state.lang === "en");

    document.querySelectorAll("[data-i18n]").forEach((node) => {
      node.textContent = t(node.getAttribute("data-i18n"));
    });
    document.querySelectorAll("[data-i18n-placeholder]").forEach((node) => {
      node.setAttribute("placeholder", t(node.getAttribute("data-i18n-placeholder")));
    });
    document.querySelectorAll("[data-i18n-title]").forEach((node) => {
      node.setAttribute("title", t(node.getAttribute("data-i18n-title")));
    });

    el("modeHint").textContent = state.mode === "cut" ? t("mode_cut_hint") : t("mode_mute_hint");
    el("statSavedLabel").textContent = state.lastResultMode === "mute" ? t("stat_muted") : t("stat_saved");
    el("aiHint").textContent = (state.info && !state.info.ai_available) ? t("ai_unavailable") : t("ai_first_run_hint");

    updateFileMeta();
    updateAiModelLabels();
    updatePlayPauseBtn();
    renderInspector();
    renderSegments();
    renderTranscript();
    renderViralClips();
    updateTimeReadout();
    drawWaveform();
    drawMinimap();
  }

  function updateSliderLabels() {
    el("silenceDbVal").textContent = `${el("silenceDb").value} dB`;
    el("minSilenceMsVal").textContent = `${el("minSilenceMs").value} ms`;
    el("minSpeechMsVal").textContent = `${el("minSpeechMs").value} ms`;
    el("breathSensVal").textContent = `${Math.round(Number(el("breathSens").value) * 100)}%`;
    el("paddingBeforeMsVal").textContent = `${el("paddingBeforeMs").value} ms`;
    el("paddingAfterMsVal").textContent = `${el("paddingAfterMs").value} ms`;
    el("crossfadeMsVal").textContent = `${el("crossfadeMs").value} ms`;
    el("muteGainVal").textContent = `${Math.round(Number(el("muteGain").value) * 100)}%`;
    el("zoomFactorVal").textContent = `${Number(el("zoomFactor").value).toFixed(2)}x`;
    if (el("denoiseStrengthVal")) {
      el("denoiseStrengthVal").textContent = `${Math.round(Number(el("denoiseStrength").value) * 100)}%`;
    }
  }

  function setMode(mode) {
    state.mode = mode === "mute" ? "mute" : "cut";
    el("modeCutBtn").classList.toggle("active", state.mode === "cut");
    el("modeMuteBtn").classList.toggle("active", state.mode === "mute");
    el("modeHint").textContent = state.mode === "cut" ? t("mode_cut_hint") : t("mode_mute_hint");
    el("muteGainField").classList.toggle("hidden", state.mode !== "mute");
    const media = getPreviewMedia();
    if (media && state.mode !== "mute") media.volume = 1.0;
    if (state.peaks.length > 0) {
      updateTimeReadout();
      drawWaveform();
      drawMinimap();
    }
  }

  function applyPreset(name) {
    if (!state.info || !state.info.presets || !state.info.presets[name]) return;
    const p = state.info.presets[name];
    el("silenceDb").value = p.silence_threshold_db;
    if (el("autoThreshold")) {
      el("autoThreshold").checked = p.auto_threshold !== undefined ? Boolean(p.auto_threshold) : true;
    }
    el("minSilenceMs").value = p.min_silence_ms;
    if (p.min_speech_ms !== undefined) el("minSpeechMs").value = p.min_speech_ms;
    if (p.padding_before_ms !== undefined) el("paddingBeforeMs").value = p.padding_before_ms;
    if (p.padding_after_ms !== undefined) el("paddingAfterMs").value = p.padding_after_ms;
    el("detectBreaths").checked = Boolean(p.detect_breaths);
    el("breathSens").value = p.breath_sensitivity;
    el("detectHesitations").checked = Boolean(p.detect_hesitations);
    el("crossfadeMs").value = p.crossfade_ms;
    updateSliderLabels();
    document.querySelectorAll(".preset-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.preset === name);
    });
  }

  function populateOutputFormats(hasVideo) {
    const sel = el("outputFormat");
    sel.innerHTML = "";
    const videoFmts = (state.info && state.info.output_video_formats) || ["mp4", "mkv", "mov", "webm"];
    const audioFmts = (state.info && state.info.output_audio_formats) || ["mp3", "wav", "m4a", "flac", "ogg"];
    const list = hasVideo ? [...videoFmts, ...audioFmts] : audioFmts;
    list.forEach((fmt) => {
      const opt = document.createElement("option");
      opt.value = fmt;
      opt.textContent = fmt.toUpperCase();
      sel.appendChild(opt);
    });
    sel.value = hasVideo ? "mp4" : "mp3";
  }

  function updateFileMeta() {
    if (!state.mediaInfo) return;
    el("fileName").textContent = state.filename;
    const kindLabel = state.mediaInfo.has_video ? t("file_type_video") : t("file_type_audio");
    const extra = state.mediaInfo.resolution ? ` · ${state.mediaInfo.resolution}` : "";
    el("fileMeta").textContent = `${kindLabel}${extra} · ${t("file_duration")}: ${fmtDurationShort(state.mediaInfo.duration)} · ${state.mediaInfo.sample_rate} Hz`;
  }

  function updateAiModelLabels() {
    const sel = el("aiModel");
    if (!sel || !state.info) return;
    const cached = new Set(Array.isArray(state.info.cached_models) ? state.info.cached_models : []);
    Array.from(sel.options).forEach((opt) => {
      const baseKey = `ai_model_${opt.value}`;
      const baseText = t(baseKey);
      const tag = cached.has(opt.value) ? t("model_cached_tag") : t("model_download_tag");
      opt.textContent = `${baseText} ${tag}`;
    });
  }

  async function loadInfo() {
    try {
      const res = await fetch("/api/info");
      if (!res.ok) return;
      const info = await res.json();
      state.info = info;
      el("versionBadge").textContent = info.version_label;
      el("footerVersion").textContent = info.version_label;
      el("aboutVersion").textContent = info.version_label;
      el("aboutVersionText").textContent = info.version_label;
      el("footerAuthor").textContent = info.author;
      el("footerUrl").textContent = info.author_url;
      el("footerUrl").href = info.author_url;

      if (!info.ai_available) {
        el("useAi").checked = false;
        el("useAi").disabled = true;
        el("aiModel").disabled = true;
        el("aiLanguage").disabled = true;
        el("detectRepeats").checked = false;
        el("detectRepeats").disabled = true;
        el("detectProfanity").checked = false;
        el("detectProfanity").disabled = true;
        el("aiHint").textContent = t("ai_unavailable");
      } else {
        updateAiModelLabels();
      }
      if (!info.ffmpeg_available) {
        showBanner(errMsg("FFMPEG_NOT_FOUND"), "error");
      }
    } catch (_) {
      showBanner(t("err_NETWORK"), "error");
    }
  }

  async function checkUpdates(silentIfOk = false) {
    if (!silentIfOk) showBanner(t("update_checking"), "info");
    try {
      const res = await fetch("/api/check-update");
      const data = await res.json();
      if (data.update_available && data.latest_version) {
        showBanner(
          `${t("update_available")} ${data.latest_version}`,
          "info",
          data.download_url || data.release_url,
          t("update_download")
        );
      } else if (!silentIfOk) {
        showBanner(data.status === "ok" ? t("update_up_to_date") : t("update_offline"), data.status === "ok" ? "success" : "info");
      }
    } catch (_) {
      if (!silentIfOk) showBanner(t("update_offline"), "info");
    }
  }

  function getPreviewMedia() {
    if (state.mediaInfo && state.mediaInfo.has_video) return el("previewVideo");
    return el("previewAudio");
  }

  function resetTimelineState() {
    stopPlayheadLoop();
    state.selectedSegId = null;
    state.selection = null;
    state.tool = "select";
    state.skipCuts = false;
    state.zoom = 1;
    state.viewStart = 0;
    state.undoStack = [];
    state.hoverTime = null;
    state.seamPreview = null;
    state.drag = null;
    state.lastSkipTarget = -1;
    if (el("tlSkipCuts")) el("tlSkipCuts").checked = false;
    if (el("tlZoomRange")) el("tlZoomRange").value = "1";
    if (el("tlZoomVal")) el("tlZoomVal").textContent = "1.0x";
    if (el("tlHoverTime")) el("tlHoverTime").textContent = "";
    if (el("tlUndoBtn")) el("tlUndoBtn").disabled = true;
    setTimelineTool("select");
  }

  function setTimelineTool(tool) {
    state.tool = tool === "add" ? "add" : "select";
    if (el("tlToolSelect")) el("tlToolSelect").classList.toggle("active", state.tool === "select");
    if (el("tlToolAdd")) el("tlToolAdd").classList.toggle("active", state.tool === "add");
    const canvas = el("waveformCanvas");
    if (canvas) canvas.style.cursor = state.tool === "add" ? "crosshair" : "pointer";
  }

  function updatePlayPauseBtn() {
    const btn = el("tlPlayPauseBtn");
    if (!btn) return;
    const media = getPreviewMedia();
    btn.textContent = (media && !media.paused && !media.ended) ? t("tl_pause") : t("tl_play");
  }

  function stopPlayheadLoop() {
    if (state.rafId !== null) {
      cancelAnimationFrame(state.rafId);
      state.rafId = null;
    }
  }

  function enforceSkipCuts(media, dur) {
    const skipOn = Boolean(el("tlSkipCuts") && el("tlSkipCuts").checked);
    state.skipCuts = skipOn;
    if (!skipOn || state.seamPreview || dur <= 0 || !media) {
      if (media && media.muted) media.muted = false;
      return;
    }
    const cur = Number(media.currentTime) || 0;
    const tl = computeEffectiveTimeline();
    if (state.mode === "cut") {
      // Look slightly ahead (45ms) so audio never bleeds before MP4 keyframe seek completes
      let hit = null;
      for (let i = 0; i < tl.removed.length; i += 1) {
        const r = tl.removed[i];
        if (cur >= r.start - 0.045 && cur < r.end - 0.01) {
          hit = r;
          break;
        }
      }
      if (hit) {
        media.muted = true;
        if (hit.end >= dur - 0.04) {
          media.pause();
          media.currentTime = dur;
          media.muted = false;
          return;
        }
        if (!media.seeking && (Math.abs(state.lastSkipTarget - hit.end) > 0.02 || cur < hit.end - 0.04)) {
          state.lastSkipTarget = hit.end;
          media.currentTime = Math.min(dur, hit.end + 0.01);
        }
      } else {
        if (!media.seeking) {
          media.muted = false;
          state.lastSkipTarget = -1;
        }
      }
    } else {
      media.muted = false;
      let inCut = false;
      for (let i = 0; i < tl.removed.length; i += 1) {
        const r = tl.removed[i];
        if (cur >= r.start - 0.02 && cur <= r.end) {
          inCut = true;
          break;
        }
      }
      const mg = Math.max(0, Math.min(1, Number(el("muteGain").value) || 0));
      media.volume = inCut ? mg : 1.0;
    }
  }

  function startPlayheadLoop() {
    stopPlayheadLoop();
    const tick = () => {
      const media = getPreviewMedia();
      if (!media || media.paused || media.ended) {
        stopPlayheadLoop();
        if (media) media.muted = false;
        updatePlayPauseBtn();
        return;
      }
      const dur = (state.mediaInfo && Number(state.mediaInfo.duration)) || 0;
      const cur = Number(media.currentTime) || 0;

      if (state.seamPreview) {
        const sp = state.seamPreview;
        if (!sp.jumped && cur >= sp.jumpFrom - 0.03) {
          sp.jumped = true;
          media.muted = true;
          media.currentTime = Math.min(dur, sp.jumpTo + 0.01);
        } else if (sp.jumped && !media.seeking && cur >= sp.jumpTo - 0.01) {
          media.muted = false;
        }
        if (cur >= sp.stopAt) {
          media.pause();
          media.muted = false;
          state.seamPreview = null;
          updatePlayPauseBtn();
          updateTimeReadout(media.currentTime);
          drawWaveform();
          drawMinimap();
          return;
        }
      } else {
        enforceSkipCuts(media, dur);
      }

      if (state.zoom > 1 && dur > 0) {
        const win = getVisibleWindow();
        if (cur < win.viewStart || cur > win.viewEnd) {
          state.viewStart = Math.max(0, Math.min(dur - win.visDur, cur - win.visDur * 0.15));
        }
      }

      updateTimeReadout(media.currentTime);
      drawWaveform();
      drawMinimap();
      state.rafId = requestAnimationFrame(tick);
    };
    state.rafId = requestAnimationFrame(tick);
  }

  function pushUndo() {
    state.undoStack.push({
      segments: JSON.parse(JSON.stringify(state.segments)),
      selectedSegId: state.selectedSegId,
    });
    if (state.undoStack.length > 50) state.undoStack.shift();
    if (el("tlUndoBtn")) el("tlUndoBtn").disabled = state.busy || state.undoStack.length === 0;
  }

  function undoLastEdit() {
    if (state.busy || state.undoStack.length === 0) return;
    const snap = state.undoStack.pop();
    state.segments = Array.isArray(snap.segments) ? snap.segments : [];
    state.selectedSegId = snap.selectedSegId || null;
    if (el("tlUndoBtn")) el("tlUndoBtn").disabled = state.busy || state.undoStack.length === 0;
    refreshTimelineUI();
    showBanner(t("tl_undone_notice"), "info");
  }

  function findSelectedSeg() {
    if (!state.selectedSegId) return null;
    return state.segments.find((s) => s.id === state.selectedSegId) || null;
  }

  function selectSegment(segId, scrollIntoView = false) {
    state.selectedSegId = segId || null;
    state.selection = null;
    renderInspector();
    if (scrollIntoView && segId) {
      const seg = findSelectedSeg();
      if (seg) ensureTimeVisible((seg.start + seg.end) * 0.5);
    }
    renderSegments();
    drawWaveform();
    drawMinimap();
  }

  function refreshTimelineUI() {
    updateCounts();
    renderInspector();
    renderSegments();
    renderTranscript();
    updateTimeReadout();
    drawWaveform();
    drawMinimap();
    if (el("tlUndoBtn")) el("tlUndoBtn").disabled = state.busy || state.undoStack.length === 0;
  }

  function computeEffectiveTimeline() {
    const dur = Math.max(0, Number(state.mediaInfo && state.mediaInfo.duration) || 0);
    if (dur <= 0) {
      return { dur: 0, kept: [], removed: [], totalCleanDuration: 0 };
    }
    const padBefore = Number(el("paddingBeforeMs")?.value || 150);
    const padAfter = Number(el("paddingAfterMs")?.value || 200);
    const pad = Math.max(0, (padBefore + padAfter) / 2) / 1000;
    const aiPad = Math.min(pad, 0.02);
    const breathPad = Math.min(pad, 0.03);
    const profMode = el("profanityMode")?.value || "bleep";

    const raw = [];
    for (let i = 0; i < state.segments.length; i += 1) {
      const seg = state.segments[i];
      if (!seg.enabled) continue;
      if (seg.type === "profanity" && profMode !== "cut") continue;
      let segPad = pad;
      if (seg.pre_padded || seg.source === "manual" || seg.type === "manual") {
        segPad = 0;
      } else if (seg.type === "breath") {
        segPad = breathPad;
      } else if (seg.source === "ai") {
        segPad = aiPad;
      }
      const s = Number(seg.start) + segPad;
      const e = Number(seg.end) - segPad;
      if (e - s >= 0.04) {
        raw.push([Math.max(0, Math.min(dur, s)), Math.max(0, Math.min(dur, e))]);
      }
    }

    raw.sort((a, b) => a[0] - b[0]);
    const removed = [];
    for (let i = 0; i < raw.length; i += 1) {
      const [s, e] = raw[i];
      if (e - s <= 0.01) continue;
      if (removed.length === 0 || s > removed[removed.length - 1].end + 0.06) {
        removed.push({ start: s, end: e });
      } else {
        removed[removed.length - 1].end = Math.max(removed[removed.length - 1].end, e);
      }
    }

    const kept = [];
    let cursor = 0;
    let cleanAcc = 0;
    for (let i = 0; i < removed.length; i += 1) {
      const r = removed[i];
      if (r.start - cursor >= 0.05) {
        const len = r.start - cursor;
        kept.push({ origStart: cursor, origEnd: r.start, cleanStart: cleanAcc, cleanEnd: cleanAcc + len });
        cleanAcc += len;
      }
      cursor = Math.max(cursor, r.end);
    }
    if (dur - cursor >= 0.05) {
      const len = dur - cursor;
      kept.push({ origStart: cursor, origEnd: dur, cleanStart: cleanAcc, cleanEnd: cleanAcc + len });
      cleanAcc += len;
    }

    const totalCleanDuration = state.mode === "mute" ? dur : cleanAcc;
    return { dur, kept, removed, totalCleanDuration };
  }

  function origToCleanTime(origT, tl) {
    if (!tl || tl.dur <= 0) return 0;
    if (state.mode === "mute") return Math.max(0, Math.min(tl.dur, origT));
    const tVal = Math.max(0, Math.min(tl.dur, Number(origT) || 0));
    for (let i = 0; i < tl.kept.length; i += 1) {
      const k = tl.kept[i];
      if (tVal < k.origStart) return k.cleanStart;
      if (tVal <= k.origEnd) return k.cleanStart + (tVal - k.origStart);
    }
    return tl.totalCleanDuration;
  }

  function cleanToOrigTime(cleanT, tl) {
    if (!tl || tl.dur <= 0) return 0;
    if (state.mode === "mute") return Math.max(0, Math.min(tl.dur, cleanT));
    if (tl.kept.length === 0) return 0;
    const cVal = Math.max(0, Math.min(tl.totalCleanDuration, Number(cleanT) || 0));
    for (let i = 0; i < tl.kept.length; i += 1) {
      const k = tl.kept[i];
      if (cVal <= k.cleanEnd) return k.origStart + (cVal - k.cleanStart);
    }
    return tl.kept[tl.kept.length - 1].origEnd;
  }

  function getVisibleWindow() {
    const dur = Math.max(0.001, Number(state.mediaInfo && state.mediaInfo.duration) || 1);
    const zoom = Math.max(1, Math.min(40, Number(state.zoom) || 1));
    const visDur = dur / zoom;
    const maxStart = Math.max(0, dur - visDur);
    const viewStart = Math.max(0, Math.min(maxStart, Number(state.viewStart) || 0));
    state.viewStart = viewStart;
    return { dur, visDur, viewStart, viewEnd: viewStart + visDur, zoom };
  }

  function setZoom(newZoom, anchorRatio = 0.5) {
    const dur = Math.max(0.001, Number(state.mediaInfo && state.mediaInfo.duration) || 1);
    const prev = getVisibleWindow();
    const anchorTime = prev.viewStart + Math.max(0, Math.min(1, anchorRatio)) * prev.visDur;
    const z = Math.max(1, Math.min(40, Math.round(newZoom * 2) / 2));
    state.zoom = z;
    const visDur = dur / z;
    state.viewStart = Math.max(0, Math.min(Math.max(0, dur - visDur), anchorTime - anchorRatio * visDur));
    if (el("tlZoomRange")) el("tlZoomRange").value = String(z);
    if (el("tlZoomVal")) el("tlZoomVal").textContent = `${z.toFixed(1)}x`;
    drawWaveform();
    drawMinimap();
  }

  function ensureTimeVisible(timeSec) {
    if (state.zoom <= 1) return;
    const win = getVisibleWindow();
    if (timeSec < win.viewStart + win.visDur * 0.08 || timeSec > win.viewEnd - win.visDur * 0.08) {
      state.viewStart = Math.max(0, Math.min(Math.max(0, win.dur - win.visDur), timeSec - win.visDur * 0.5));
    }
  }

  function updateTimeReadout(overrideOrigTime = null) {
    const out = el("tlTimeReadout");
    if (!out) return;
    const tl = computeEffectiveTimeline();
    const media = getPreviewMedia();
    const cur = overrideOrigTime !== null ? Number(overrideOrigTime) || 0 : (media ? Number(media.currentTime) || 0 : 0);
    if (state.mode === "mute") {
      out.textContent = `${t("tl_time_orig")}: ${fmtTime(cur)} / ${fmtTime(tl.dur)} · ${t("tl_muted_mode")}`;
    } else {
      const cCur = origToCleanTime(cur, tl);
      out.textContent = `${t("tl_time_orig")}: ${fmtTime(cur)} / ${fmtTime(tl.dur)} · ${t("tl_time_clean")}: ${fmtTime(cCur)} / ${fmtTime(tl.totalCleanDuration)}`;
    }
  }

  function renderInspector() {
    const empty = el("inspEmpty");
    const fields = el("inspFields");
    const selFields = el("selFields");
    if (!empty || !fields) return;
    if (state.selection) {
      empty.classList.add("hidden");
      fields.classList.add("hidden");
      if (selFields) {
        selFields.classList.remove("hidden");
        const s = Math.max(0, Number(state.selection.start) || 0);
        const e = Math.max(s, Number(state.selection.end) || 0);
        if (document.activeElement !== el("selStart")) el("selStart").value = s.toFixed(2);
        if (document.activeElement !== el("selEnd")) el("selEnd").value = e.toFixed(2);
        el("selDur").textContent = `${Math.round((e - s) * 1000)} ms`;
      }
      return;
    }
    if (selFields) selFields.classList.add("hidden");
    const seg = findSelectedSeg();
    if (!seg) {
      empty.classList.remove("hidden");
      fields.classList.add("hidden");
      return;
    }
    empty.classList.add("hidden");
    fields.classList.remove("hidden");
    el("inspBadge").className = `seg-badge ${seg.type}`;
    el("inspBadge").textContent = t(`type_${seg.type}`);
    el("inspType").value = seg.type;
    if (document.activeElement !== el("inspStart")) el("inspStart").value = Number(seg.start).toFixed(2);
    if (document.activeElement !== el("inspEnd")) el("inspEnd").value = Number(seg.end).toFixed(2);
    const durMs = Math.round((Number(seg.end) - Number(seg.start)) * 1000);
    el("inspDur").textContent = `${durMs} ms`;
    const toggleBtn = el("inspToggleBtn");
    if (seg.enabled) {
      toggleBtn.className = "btn btn-secondary btn-sm";
      toggleBtn.textContent = t("tl_undo_cut");
    } else {
      toggleBtn.className = "btn btn-cut btn-sm";
      toggleBtn.textContent = t("tl_cut_btn");
    }
  }

  function segmentFillColor(seg, alpha = 0.28) {
    if (!seg.enabled) return "rgba(148, 163, 184, 0.12)";
    if (seg.type === "manual") return `rgba(244, 63, 94, ${alpha + 0.08})`;
    if (seg.type === "profanity") return `rgba(236, 72, 153, ${alpha + 0.08})`;
    if (seg.type === "repeat") return `rgba(168, 85, 247, ${alpha + 0.06})`;
    if (seg.type === "filler") return `rgba(239, 68, 68, ${alpha + 0.06})`;
    if (seg.type === "breath") return `rgba(249, 115, 22, ${alpha + 0.04})`;
    return `rgba(234, 179, 8, ${alpha})`;
  }

  function segmentStrokeColor(seg) {
    if (!seg.enabled) return "rgba(148, 163, 184, 0.45)";
    if (seg.type === "manual") return "#fb7185";
    if (seg.type === "profanity") return "#f472b6";
    if (seg.type === "repeat") return "#c084fc";
    if (seg.type === "filler") return "#f87171";
    if (seg.type === "breath") return "#fb923c";
    return "#facc15";
  }

  function fmtRulerTime(sec, step) {
    const s = Math.max(0, sec);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(Math.floor(rem)).padStart(2, "0")}`;
    if (step < 1) return `${String(m).padStart(2, "0")}:${rem.toFixed(1).padStart(4, "0")}`;
    return `${String(m).padStart(2, "0")}:${String(Math.floor(rem)).padStart(2, "0")}`;
  }

  async function uploadFile(file) {
    if (!file || state.busy) return;
    if (state.previewTimer) {
      clearInterval(state.previewTimer);
      state.previewTimer = null;
    }
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
    resetTimelineState();
    const audioEl = el("previewAudio");
    const videoEl = el("previewVideo");
    if (audioEl) {
      audioEl.pause();
      audioEl.removeAttribute("src");
      audioEl.classList.add("hidden");
    }
    if (videoEl) {
      videoEl.pause();
      videoEl.removeAttribute("src");
    }
    if (el("previewVideoWrap")) el("previewVideoWrap").classList.add("hidden");
    state.filter = "all";
    document.querySelectorAll("#filterPills .pill").forEach((b) => b.classList.toggle("active", b.dataset.filter === "all"));
    if (el("transcriptSearch")) el("transcriptSearch").value = "";
    if (el("transcriptFlaggedOnly")) el("transcriptFlaggedOnly").checked = false;
    if (el("referenceScript")) el("referenceScript").value = "";
    if (el("autoThreshold")) el("autoThreshold").checked = true;
    hideBanner();
    setBusy(true);
    showBanner(t("uploading"), "info");
    el("reviewCard").classList.add("hidden");
    el("transcriptCard").classList.add("hidden");
    el("resultsCard").classList.add("hidden");
    el("chaptersCard").classList.add("hidden");
    el("viralCard").classList.add("hidden");

    const formData = new FormData();
    formData.append("file", file);

    try {
      const res = await fetch("/api/upload", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) {
        showBanner(errMsg(data.error_code, data.detail), "error");
        return;
      }

      state.sessionId = data.session_id;
      state.filename = data.filename;
      state.mediaInfo = data.media_info;
      state.peaks = [];
      state.segments = [];
      state.transcriptWords = [];
      state.viralClips = [];
      state.chapters = { chapters: [], text: "" };

      el("dropzone").classList.add("hidden");
      el("fileBar").classList.remove("hidden");
      el("settingsCard").classList.remove("hidden");
      el("videoStudioBox").classList.toggle("hidden", !data.media_info.has_video);
      updateFileMeta();
      populateOutputFormats(Boolean(data.media_info.has_video));

      const mediaUrl = `/api/media/${state.sessionId}/original`;
      if (data.media_info.has_video) {
        el("previewVideo").src = mediaUrl;
        el("previewVideoWrap").classList.remove("hidden");
        el("previewAudio").classList.add("hidden");
      } else {
        el("previewAudio").src = mediaUrl;
        el("previewVideoWrap").classList.add("hidden");
        el("previewAudio").classList.add("hidden");
      }
      hideBanner();
    } catch (_) {
      showBanner(t("err_NETWORK"), "error");
    } finally {
      setBusy(false);
    }
  }

  async function runAnalyze() {
    if (!state.sessionId || state.busy) return;
    hideBanner();
    setBusy(true);
    el("analyzeStatus").textContent = t("analyzing");
    el("reviewCard").classList.add("hidden");
    el("transcriptCard").classList.add("hidden");
    el("resultsCard").classList.add("hidden");
    el("chaptersCard").classList.add("hidden");
    el("viralCard").classList.add("hidden");

    const payload = {
      silence_threshold_db: Number(el("silenceDb").value),
      auto_threshold: el("autoThreshold").checked,
      use_vad: el("useVad").checked,
      min_silence_ms: Number(el("minSilenceMs").value),
      min_speech_ms: Number(el("minSpeechMs").value),
      padding_before_ms: Number(el("paddingBeforeMs").value),
      padding_after_ms: Number(el("paddingAfterMs").value),
      detect_breaths: el("detectBreaths").checked,
      breath_sensitivity: Number(el("breathSens").value),
      detect_hesitations: el("detectHesitations").checked,
      hesitation_sensitivity: Number(el("breathSens").value) * 0.9,
      use_ai: el("useAi").checked && !el("useAi").disabled,
      ai_model: el("aiModel").value,
      ai_language: el("aiLanguage").value,
      custom_fillers: el("customFillers").value,
      detect_repeats: el("detectRepeats").checked,
      reference_script: el("referenceScript").value,
      detect_profanity: el("detectProfanity").checked,
      custom_profanity: el("customProfanity").value,
    };

    try {
      const res = await fetch(`/api/analyze/${state.sessionId}?background=1`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const started = await res.json();
      if (!res.ok) {
        showBanner(errMsg(started.error_code, started.detail), "error");
        return;
      }

      // Long recordings can take minutes; poll the background job with progress
      let data = null;
      while (true) {
        await new Promise((r) => setTimeout(r, 700));
        const sres = await fetch(`/api/status/${started.job_id}`);
        const job = await sres.json();
        if (!sres.ok) {
          showBanner(errMsg(job.error_code, job.error_detail), "error");
          return;
        }
        const pct = Math.min(100, Number(job.progress) || 0);
        const stageKey = job.stage ? `stage_${job.stage}` : "";
        const stageLabel = stageKey && t(stageKey) !== stageKey ? t(stageKey) : t("analyzing");
        el("analyzeStatus").textContent = `${stageLabel} ${pct}%`;
        if (job.state === "done") {
          data = job.result || {};
          break;
        }
        if (job.state === "error") {
          showBanner(errMsg(job.error_code, job.error_detail), "error");
          return;
        }
      }

      state.peaks = data.peaks || [];
      state.segments = data.segments || [];
      state.transcriptWords = data.transcript_words || [];
      state.chapters = data.chapters || { chapters: [], text: "" };
      state.viralClips = data.viral_clips || [];
      resetTimelineState();

      el("reviewCard").classList.remove("hidden");
      el("progressWrap").classList.add("hidden");

      if (data.ai_info && data.ai_info.reason === "AI_FALLBACK") {
        showBanner(t("ai_fallback_notice"), "info");
      }

      refreshTimelineUI();
      renderChapters();
      renderViralClips();
    } catch (_) {
      showBanner(t("err_NETWORK"), "error");
    } finally {
      el("analyzeStatus").textContent = "";
      setBusy(false);
    }
  }

  function updateCounts() {
    const counts = { silence: 0, breath: 0, filler: 0, repeat: 0, profanity: 0, manual: 0 };
    state.segments.forEach((s) => {
      if (counts[s.type] !== undefined) counts[s.type] += 1;
    });
    el("countSilence").textContent = String(counts.silence);
    el("countBreath").textContent = String(counts.breath);
    el("countFiller").textContent = String(counts.filler);
    el("countRepeat").textContent = String(counts.repeat);
    el("countProfanity").textContent = String(counts.profanity);
    if (el("countManual")) el("countManual").textContent = String(counts.manual);
  }

  function drawMinimap() {
    const canvas = el("timelineMinimapCanvas");
    if (!canvas) return;
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const width = Math.max(200, Math.floor(rect.width));
    const height = 28;
    if (canvas.width !== width * dpr || canvas.height !== height * dpr) {
      canvas.width = width * dpr;
      canvas.height = height * dpr;
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = "#060c16";
    ctx.fillRect(0, 0, width, height);

    const win = getVisibleWindow();
    const dur = win.dur;
    const peaks = state.peaks;
    if (peaks.length > 0) {
      ctx.fillStyle = "rgba(6, 182, 212, 0.35)";
      const bins = Math.min(width, peaks.length);
      const binW = width / bins;
      for (let i = 0; i < bins; i += 1) {
        const idx = Math.floor((i / bins) * peaks.length);
        const amp = Math.max(0.05, peaks[idx]) * (height * 0.42);
        ctx.fillRect(i * binW, height / 2 - amp, Math.max(1, binW), amp * 2);
      }
    }

    state.segments.forEach((seg) => {
      if (!seg.enabled) return;
      const x1 = (seg.start / dur) * width;
      const x2 = Math.max(x1 + 1.5, (seg.end / dur) * width);
      ctx.fillStyle = segmentFillColor(seg, 0.55);
      ctx.fillRect(x1, 2, x2 - x1, height - 4);
    });

    const vx1 = (win.viewStart / dur) * width;
    const vw = Math.max(8, (win.visDur / dur) * width);
    ctx.fillStyle = "rgba(6, 182, 212, 0.16)";
    ctx.fillRect(vx1, 0, vw, height);
    ctx.strokeStyle = "#22d3ee";
    ctx.lineWidth = 1.5;
    ctx.strokeRect(vx1 + 0.75, 0.75, Math.max(4, vw - 1.5), height - 1.5);

    const media = getPreviewMedia();
    const cur = media ? Number(media.currentTime) || 0 : 0;
    const px = Math.max(0, Math.min(width, (cur / dur) * width));
    ctx.fillStyle = "#f8fafc";
    ctx.fillRect(px - 1, 0, 2, height);
  }

  function drawWaveform() {
    const canvas = el("waveformCanvas");
    if (!canvas) return;
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const width = Math.max(300, Math.floor(rect.width));
    const height = TL_TOTAL_H;
    if (canvas.width !== width * dpr || canvas.height !== height * dpr) {
      canvas.width = width * dpr;
      canvas.height = height * dpr;
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = "#08101c";
    ctx.fillRect(0, 0, width, height);

    const win = getVisibleWindow();
    const { dur, visDur, viewStart, viewEnd } = win;
    const toX = (sec) => ((sec - viewStart) / visDur) * width;
    const tl = computeEffectiveTimeline();

    // 1. Time Ruler
    ctx.fillStyle = "#0b1526";
    ctx.fillRect(0, 0, width, TL_RULER_H);
    ctx.strokeStyle = "rgba(148, 163, 184, 0.2)";
    ctx.beginPath();
    ctx.moveTo(0, TL_RULER_H);
    ctx.lineTo(width, TL_RULER_H);
    ctx.stroke();

    const steps = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600];
    let tickStep = 600;
    for (let i = 0; i < steps.length; i += 1) {
      if ((steps[i] / visDur) * width >= 85) {
        tickStep = steps[i];
        break;
      }
    }
    const firstTick = Math.ceil(viewStart / tickStep) * tickStep;
    ctx.font = "11px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";
    ctx.fillStyle = "#94a3b8";
    ctx.textBaseline = "middle";
    for (let tTick = firstTick; tTick <= viewEnd + 0.0001; tTick += tickStep) {
      const tx = toX(tTick);
      ctx.strokeStyle = "rgba(148, 163, 184, 0.28)";
      ctx.beginPath();
      ctx.moveTo(tx, TL_RULER_H - 7);
      ctx.lineTo(tx, TL_RULER_H);
      ctx.stroke();
      ctx.fillText(fmtRulerTime(tTick, tickStep), Math.min(width - 44, tx + 4), TL_RULER_H / 2);
    }

    // 2. Track 1 — Original Waveform & Cut Regions
    ctx.fillStyle = "#08101c";
    ctx.fillRect(0, TL_ORIG_Y, width, TL_ORIG_H);
    const origMid = TL_ORIG_Y + TL_ORIG_H / 2;

    const peaks = state.peaks;
    if (peaks.length > 0) {
      const i0 = Math.max(0, Math.floor((viewStart / dur) * peaks.length));
      const i1 = Math.min(peaks.length, Math.ceil((viewEnd / dur) * peaks.length));
      const span = Math.max(1, i1 - i0);
      const maxDraw = Math.min(width, span);
      ctx.fillStyle = "#06b6d4";
      for (let k = 0; k < maxDraw; k += 1) {
        const idxA = i0 + Math.floor((k / maxDraw) * span);
        const idxB = i0 + Math.max(1, Math.floor(((k + 1) / maxDraw) * span));
        let p = 0;
        for (let m = idxA; m < idxB && m < peaks.length; m += 1) {
          if (peaks[m] > p) p = peaks[m];
        }
        const tBar = (idxA / peaks.length) * dur;
        const xBar = toX(tBar);
        const wBar = Math.max(1, width / maxDraw - 0.5);
        const amp = Math.max(0.02, p) * (TL_ORIG_H * 0.42);
        ctx.fillRect(xBar, origMid - amp, wBar, amp * 2);
      }
    }

    ctx.strokeStyle = "rgba(148, 163, 184, 0.2)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, origMid);
    ctx.lineTo(width, origMid);
    ctx.stroke();

    state.segments.forEach((seg) => {
      if (seg.end < viewStart || seg.start > viewEnd) return;
      const x1 = Math.max(-2, toX(seg.start));
      const x2 = Math.min(width + 2, toX(seg.end));
      const segW = Math.max(3, x2 - x1);
      const isSelected = seg.id === state.selectedSegId;

      ctx.fillStyle = segmentFillColor(seg, 0.26);
      ctx.fillRect(x1, TL_ORIG_Y, segW, TL_ORIG_H);

      if (seg.enabled && segW >= 6) {
        ctx.save();
        ctx.beginPath();
        ctx.rect(x1, TL_ORIG_Y, segW, TL_ORIG_H);
        ctx.clip();
        ctx.strokeStyle = "rgba(244, 63, 94, 0.22)";
        ctx.lineWidth = 1;
        for (let hx = x1 - TL_ORIG_H; hx < x1 + segW; hx += 10) {
          ctx.beginPath();
          ctx.moveTo(hx, TL_ORIG_Y + TL_ORIG_H);
          ctx.lineTo(hx + TL_ORIG_H, TL_ORIG_Y);
          ctx.stroke();
        }
        ctx.restore();
      }

      ctx.fillStyle = segmentStrokeColor(seg);
      ctx.fillRect(x1, TL_ORIG_Y, segW, 3);

      if (isSelected) {
        ctx.strokeStyle = "#22d3ee";
        ctx.lineWidth = 2;
        ctx.strokeRect(x1 + 1, TL_ORIG_Y + 1, Math.max(2, segW - 2), TL_ORIG_H - 2);
        // Edge trim handles
        ctx.fillStyle = "rgba(34, 211, 238, 0.9)";
        ctx.fillRect(x1 - 3, TL_ORIG_Y + 26, 6, TL_ORIG_H - 52);
        ctx.fillRect(x2 - 3, TL_ORIG_Y + 26, 6, TL_ORIG_H - 52);
      } else if (!seg.enabled) {
        ctx.save();
        ctx.setLineDash([4, 3]);
        ctx.strokeStyle = "rgba(148, 163, 184, 0.45)";
        ctx.lineWidth = 1;
        ctx.strokeRect(x1, TL_ORIG_Y + 1, segW, TL_ORIG_H - 2);
        ctx.restore();
      }
    });

    if (state.selection && state.selection.end >= viewStart && state.selection.start <= viewEnd) {
      const sx1 = Math.max(-2, toX(state.selection.start));
      const sx2 = Math.min(width + 2, toX(state.selection.end));
      const sw = Math.max(3, sx2 - sx1);
      ctx.fillStyle = "rgba(56, 189, 248, 0.26)";
      ctx.fillRect(sx1, TL_ORIG_Y, sw, TL_ORIG_H);
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 2;
      ctx.strokeRect(sx1 + 1, TL_ORIG_Y + 1, Math.max(2, sw - 2), TL_ORIG_H - 2);
      ctx.fillStyle = "rgba(56, 189, 248, 0.95)";
      ctx.fillRect(sx1 - 3, TL_ORIG_Y + 24, 6, TL_ORIG_H - 48);
      ctx.fillRect(sx2 - 3, TL_ORIG_Y + 24, 6, TL_ORIG_H - 48);
      const selLbl = `${fmtTime(state.selection.start)} → ${fmtTime(state.selection.end)} (${(state.selection.end - state.selection.start).toFixed(2)}s)`;
      ctx.font = "bold 10px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";
      const tagW = Math.min(width - 10, selLbl.length * 6.5 + 12);
      const tagX = Math.max(4, Math.min(width - tagW - 4, sx1));
      ctx.fillStyle = "rgba(8, 22, 42, 0.9)";
      ctx.fillRect(tagX, TL_ORIG_Y + 6, tagW, 17);
      ctx.fillStyle = "#bae6fd";
      ctx.fillText(selLbl, tagX + 6, TL_ORIG_Y + 14.5);
      ctx.font = "11px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";
    }

    if (state.drag && state.drag.kind === "add-cut") {
      const a = Math.min(state.drag.startTime, state.drag.currentTime);
      const b = Math.max(state.drag.startTime, state.drag.currentTime);
      const dx1 = toX(a);
      const dx2 = toX(b);
      ctx.fillStyle = "rgba(244, 63, 94, 0.35)";
      ctx.fillRect(dx1, TL_ORIG_Y, Math.max(2, dx2 - dx1), TL_ORIG_H);
      ctx.strokeStyle = "#fb7185";
      ctx.lineWidth = 2;
      ctx.strokeRect(dx1, TL_ORIG_Y + 1, Math.max(2, dx2 - dx1), TL_ORIG_H - 2);
      const lbl = `${(b - a).toFixed(2)}s`;
      ctx.fillStyle = "#ffe4e6";
      ctx.fillText(lbl, Math.min(width - 48, Math.max(4, dx1 + 4)), TL_ORIG_Y + 18);
    }

    // Track 1 badge
    ctx.fillStyle = "rgba(8, 16, 28, 0.8)";
    ctx.fillRect(6, TL_ORIG_Y + 6, 72, 16);
    ctx.fillStyle = "#67e8f9";
    ctx.font = "bold 9px -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif";
    ctx.fillText(t("tl_track_orig"), 11, TL_ORIG_Y + 14);

    // Divider
    ctx.fillStyle = "#111e33";
    ctx.fillRect(0, TL_ORIG_Y + TL_ORIG_H, width, TL_DIV_H);

    // 3. Track 2 — Proportional Post-Cut Output Timeline (same scale as Track 1)
    ctx.fillStyle = "#060d18";
    ctx.fillRect(0, TL_CLEAN_Y, width, TL_CLEAN_H);
    const cleanMid = TL_CLEAN_Y + TL_CLEAN_H / 2;

    ctx.strokeStyle = "rgba(20, 184, 166, 0.22)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, cleanMid);
    ctx.lineTo(width, cleanMid);
    ctx.stroke();

    const cToX = (ct) => (ct / dur) * width;

    if (state.mode === "mute") {
      if (peaks.length > 0) {
        const bins = Math.min(width, peaks.length);
        const binW = width / bins;
        ctx.fillStyle = "#14b8a6";
        for (let i = 0; i < bins; i += 1) {
          const idx = Math.floor((i / bins) * peaks.length);
          const amp = Math.max(0.02, peaks[idx]) * (TL_CLEAN_H * 0.4);
          ctx.fillRect(i * binW, cleanMid - amp, Math.max(1, binW - 0.5), amp * 2);
        }
      }
      tl.removed.forEach((r) => {
        const rx1 = (r.start / dur) * width;
        const rx2 = Math.max(rx1 + 2, (r.end / dur) * width);
        ctx.fillStyle = "rgba(8, 16, 28, 0.72)";
        ctx.fillRect(rx1, TL_CLEAN_Y, rx2 - rx1, TL_CLEAN_H);
      });
    } else {
      for (let i = 0; i < tl.kept.length; i += 1) {
        const k = tl.kept[i];
        const kx1 = cToX(k.cleanStart);
        const kx2 = cToX(k.cleanEnd);
        const kw = Math.max(1, kx2 - kx1);
        ctx.fillStyle = "rgba(20, 184, 166, 0.14)";
        ctx.fillRect(kx1, TL_CLEAN_Y + 4, kw, TL_CLEAN_H - 8);

        if (peaks.length > 0 && kw >= 2) {
          const drawCols = Math.max(1, Math.floor(kw / 2));
          ctx.fillStyle = "#14b8a6";
          for (let c = 0; c < drawCols; c += 1) {
            const frac = (c + 0.5) / drawCols;
            const origT = k.origStart + frac * (k.origEnd - k.origStart);
            const idx = Math.min(peaks.length - 1, Math.max(0, Math.floor((origT / dur) * peaks.length)));
            const amp = Math.max(0.02, peaks[idx]) * (TL_CLEAN_H * 0.36);
            ctx.fillRect(kx1 + c * 2, cleanMid - amp, 1.4, amp * 2);
          }
        }
        if (i > 0) {
          ctx.fillStyle = "rgba(244, 63, 94, 0.85)";
          ctx.fillRect(kx1 - 0.75, TL_CLEAN_Y + 2, 1.5, TL_CLEAN_H - 4);
        }
      }
      // Reclaimed cut-out zone on the right (shows exact visual duration shrink)
      const cleanEndX = cToX(tl.totalCleanDuration);
      if (cleanEndX < width - 2) {
        const cutW = width - cleanEndX;
        ctx.fillStyle = "rgba(244, 63, 94, 0.10)";
        ctx.fillRect(cleanEndX, TL_CLEAN_Y, cutW, TL_CLEAN_H);
        ctx.save();
        ctx.beginPath();
        ctx.rect(cleanEndX, TL_CLEAN_Y, cutW, TL_CLEAN_H);
        ctx.clip();
        ctx.strokeStyle = "rgba(244, 63, 94, 0.22)";
        ctx.lineWidth = 1;
        for (let hx = cleanEndX - TL_CLEAN_H; hx < width; hx += 12) {
          ctx.beginPath();
          ctx.moveTo(hx, TL_CLEAN_Y + TL_CLEAN_H);
          ctx.lineTo(hx + TL_CLEAN_H, TL_CLEAN_Y);
          ctx.stroke();
        }
        ctx.restore();
        ctx.fillStyle = "#fb7185";
        ctx.fillRect(cleanEndX - 1, TL_CLEAN_Y, 2, TL_CLEAN_H);
        if (cutW >= 90) {
          const cutSec = Math.max(0, dur - tl.totalCleanDuration);
          const cutPct = dur > 0 ? Math.round((cutSec / dur) * 100) : 0;
          const cutLbl = `-${cutSec.toFixed(1)}s (-${cutPct}%) ${t("tl_saved_zone")}`;
          ctx.fillStyle = "#fda4af";
          ctx.font = "bold 10px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";
          ctx.textAlign = "center";
          ctx.fillText(cutLbl, cleanEndX + cutW / 2, cleanMid);
          ctx.textAlign = "left";
        }
      }
      // Subtle viewport highlight mapped to clean coordinates
      const vc1 = cToX(origToCleanTime(viewStart, tl));
      const vc2 = cToX(origToCleanTime(viewEnd, tl));
      if (state.zoom > 1 && vc2 > vc1) {
        ctx.strokeStyle = "rgba(34, 211, 238, 0.55)";
        ctx.lineWidth = 1;
        ctx.strokeRect(vc1, TL_CLEAN_Y + 1, Math.max(4, vc2 - vc1), TL_CLEAN_H - 2);
      }
    }

    // Track 2 badge + saved readout
    ctx.fillStyle = "rgba(6, 13, 24, 0.85)";
    ctx.fillRect(6, TL_CLEAN_Y + 6, 84, 16);
    ctx.fillStyle = "#5eead4";
    ctx.font = "bold 9px -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif";
    ctx.fillText(t("tl_track_clean"), 11, TL_CLEAN_Y + 14);

    const savedPct = dur > 0 ? Math.max(0, Math.round(((dur - tl.totalCleanDuration) / dur) * 100)) : 0;
    const summaryText = state.mode === "mute" ? fmtTime(dur) : `${fmtTime(tl.totalCleanDuration)} (-${savedPct}%)`;
    const sumW = Math.max(84, summaryText.length * 6.5 + 12);
    ctx.fillStyle = "rgba(6, 13, 24, 0.85)";
    ctx.fillRect(width - sumW - 6, TL_CLEAN_Y + 6, sumW, 16);
    ctx.fillStyle = "#99f6e4";
    ctx.font = "10px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";
    ctx.fillText(summaryText, width - sumW, TL_CLEAN_Y + 14);

    // 4. Hover guide
    if (state.hoverTime !== null && state.hoverTime >= viewStart && state.hoverTime <= viewEnd) {
      const hx = toX(state.hoverTime);
      ctx.strokeStyle = "rgba(226, 232, 240, 0.35)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(hx, TL_RULER_H);
      ctx.lineTo(hx, TL_ORIG_Y + TL_ORIG_H);
      ctx.stroke();
    }

    // 5. Synced Live Playheads
    const media = getPreviewMedia();
    const cur = media ? Number(media.currentTime) || 0 : 0;
    if (cur >= viewStart && cur <= viewEnd) {
      const px = toX(cur);
      ctx.strokeStyle = "#f8fafc";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(px, 0);
      ctx.lineTo(px, TL_ORIG_Y + TL_ORIG_H);
      ctx.stroke();

      ctx.fillStyle = "#f8fafc";
      ctx.beginPath();
      ctx.moveTo(px - 5, 0);
      ctx.lineTo(px + 5, 0);
      ctx.lineTo(px, 8);
      ctx.closePath();
      ctx.fill();
    }

    const cPx = state.mode === "mute" ? (cur / dur) * width : cToX(origToCleanTime(cur, tl));
    ctx.strokeStyle = "#f8fafc";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(Math.max(1, Math.min(width - 1, cPx)), TL_CLEAN_Y);
    ctx.lineTo(Math.max(1, Math.min(width - 1, cPx)), TL_CLEAN_Y + TL_CLEAN_H);
    ctx.stroke();
  }

  function localizedSegmentLabel(seg) {
    if (seg.label === "silence") return t("label_silence");
    if (seg.label === "breath") return t("label_breath");
    if (seg.label === "hesitation") return t("label_hesitation");
    if (seg.label === "manual") return t("label_manual");
    return seg.label || t(`type_${seg.type}`);
  }

  function renderSegments() {
    const listEl = el("segmentList");
    listEl.innerHTML = "";

    const filtered = state.segments.filter((s) => state.filter === "all" || s.type === state.filter);
    if (filtered.length === 0) {
      const empty = document.createElement("div");
      empty.className = "hint";
      empty.textContent = t("no_segments");
      listEl.appendChild(empty);
      return;
    }

    filtered.forEach((seg) => {
      const row = document.createElement("div");
      row.className = `seg-item${seg.enabled ? "" : " disabled"}${seg.id === state.selectedSegId ? " selected" : ""}`;

      const left = document.createElement("div");
      left.className = "seg-left";
      left.style.cursor = "pointer";
      left.addEventListener("click", (e) => {
        if (e.target === chk) return;
        selectSegment(seg.id, true);
      });

      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = Boolean(seg.enabled);
      chk.addEventListener("change", () => {
        if (state.busy) {
          chk.checked = Boolean(seg.enabled);
          return;
        }
        pushUndo();
        seg.enabled = chk.checked;
        refreshTimelineUI();
      });

      const badge = document.createElement("span");
      badge.className = `seg-badge ${seg.type}`;
      badge.textContent = t(`type_${seg.type}`);

      const label = document.createElement("strong");
      label.textContent = localizedSegmentLabel(seg);

      const time = document.createElement("span");
      time.className = "seg-time";
      const durMs = Math.round((seg.end - seg.start) * 1000);
      time.textContent = `${fmtTime(seg.start)} → ${fmtTime(seg.end)} (${durMs} ms)`;

      left.appendChild(chk);
      left.appendChild(badge);
      left.appendChild(label);
      left.appendChild(time);

      const right = document.createElement("div");
      right.style.display = "flex";
      right.style.gap = "6px";
      right.style.alignItems = "center";

      const srcTag = document.createElement("span");
      srcTag.className = "seg-time";
      srcTag.textContent = seg.source === "ai"
        ? t("segment_source_ai")
        : (seg.source === "manual" ? t("segment_source_manual") : t("segment_source_acoustic"));

      const playBtn = document.createElement("button");
      playBtn.type = "button";
      playBtn.className = "btn btn-secondary btn-sm";
      playBtn.textContent = t("segment_preview");
      playBtn.addEventListener("click", () => {
        selectSegment(seg.id, true);
        previewSegment(seg);
      });

      const cutToggleBtn = document.createElement("button");
      cutToggleBtn.type = "button";
      cutToggleBtn.className = seg.enabled ? "btn btn-secondary btn-sm" : "btn btn-cut btn-sm";
      cutToggleBtn.textContent = seg.enabled ? t("tl_undo_cut") : t("tl_cut_btn");
      cutToggleBtn.addEventListener("click", () => {
        if (state.busy) return;
        pushUndo();
        seg.enabled = !seg.enabled;
        selectSegment(seg.id, true);
        refreshTimelineUI();
        showBanner(seg.enabled ? t("tl_cut_applied") : t("tl_cut_restored"), "info");
      });

      right.appendChild(srcTag);
      right.appendChild(playBtn);
      right.appendChild(cutToggleBtn);

      row.appendChild(left);
      row.appendChild(right);
      listEl.appendChild(row);
    });
  }

  function renderTranscript() {
    const card = el("transcriptCard");
    const body = el("transcriptBody");
    if (!card || !body) return;
    const words = state.transcriptWords || [];
    if (words.length === 0) {
      card.classList.add("hidden");
      body.innerHTML = "";
      return;
    }
    card.classList.remove("hidden");
    body.innerHTML = "";
    const query = (el("transcriptSearch").value || "").trim().toLowerCase();
    const flaggedOnly = Boolean(el("transcriptFlaggedOnly").checked);
    const aiSegs = state.segments
      .filter((s) => s.type === "filler" || s.type === "repeat" || s.type === "profanity" || s.type === "manual")
      .sort((a, b) => Number(a.start) - Number(b.start));
    const frag = document.createDocumentFragment();
    const limit = 1500;
    let rendered = 0;
    let totalMatched = 0;
    let segIdx = 0;

    for (let i = 0; i < words.length; i += 1) {
      const w = words[i];
      const text = String(w.word || "");
      const mid = (Number(w.start) + Number(w.end)) * 0.5;
      while (segIdx < aiSegs.length && Number(aiSegs[segIdx].end) < mid) {
        segIdx += 1;
      }
      let matchSeg = null;
      for (let j = segIdx; j < aiSegs.length && Number(aiSegs[j].start) <= mid; j += 1) {
        if (mid >= Number(aiSegs[j].start) && mid <= Number(aiSegs[j].end)) {
          matchSeg = aiSegs[j];
          break;
        }
      }
      if (flaggedOnly && !matchSeg) continue;
      if (query && !text.toLowerCase().includes(query)) continue;
      totalMatched += 1;
      if (rendered >= limit) continue;

      const span = document.createElement("span");
      span.className = "tr-word";
      span.textContent = text;
      span.title = `${fmtTime(w.start)} → ${fmtTime(w.end)}`;

      if (matchSeg) {
        if (matchSeg.enabled) {
          span.classList.add("flagged", `flagged-${matchSeg.type}`);
        } else {
          span.classList.add("kept-flag");
        }
        span.addEventListener("click", () => {
          pushUndo();
          matchSeg.enabled = !matchSeg.enabled;
          refreshTimelineUI();
        });
      } else {
        span.addEventListener("click", () => {
          const media = getPreviewMedia();
          if (state.previewTimer) {
            clearInterval(state.previewTimer);
            state.previewTimer = null;
          }
          state.seamPreview = null;
          if (media && media.src) {
            const seekT = Math.max(0, Number(w.start) - 0.08);
            media.currentTime = seekT;
            ensureTimeVisible(seekT);
            media.play().catch(() => {});
          }
        });
      }
      frag.appendChild(span);
      rendered += 1;
    }
    body.appendChild(frag);
    if (totalMatched > rendered) {
      const notice = document.createElement("div");
      notice.className = "hint";
      notice.style.marginTop = "10px";
      notice.textContent = t("transcript_truncated")
        .replace("{shown}", String(rendered))
        .replace("{total}", String(totalMatched));
      body.appendChild(notice);
    }
  }

  async function runAutoThreshold() {
    if (!state.sessionId || state.busy) return;
    setBusy(true);
    showBanner(t("calc_ai_running"), "info");
    try {
      const res = await fetch(`/api/auto-threshold/${state.sessionId}`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) {
        showBanner(errMsg(data.error_code, data.detail), "error");
        return;
      }
      const rec = Math.round(Number(data.recommended_db));
      el("silenceDb").value = Math.max(-60, Math.min(-18, rec));
      el("autoThreshold").checked = false;
      updateSliderLabels();
      const methodKey = `method_${data.method}`;
      const methodLabel = t(methodKey) !== methodKey ? t(methodKey) : data.method;
      showBanner(`${t("calc_ai_done")} ${rec} dB (${methodLabel})`, "success");
    } catch (_) {
      showBanner(t("err_NETWORK"), "error");
    } finally {
      setBusy(false);
    }
  }

  function renderChapters() {
    const text = (state.chapters && state.chapters.text) || "";
    if (!text) {
      el("chaptersCard").classList.add("hidden");
      return;
    }
    el("chaptersText").value = text;
    el("chaptersCard").classList.remove("hidden");
  }

  function renderViralClips() {
    const list = el("viralList");
    list.innerHTML = "";
    if (!state.viralClips || state.viralClips.length === 0) {
      el("viralCard").classList.add("hidden");
      return;
    }
    el("viralCard").classList.remove("hidden");
    state.viralClips.forEach((clip) => {
      const card = document.createElement("div");
      card.className = "viral-card";

      const head = document.createElement("div");
      head.className = "viral-card-head";

      const title = document.createElement("strong");
      title.textContent = clip.title || clip.id;

      const score = document.createElement("span");
      score.className = "score-badge";
      score.textContent = `${t("viral_score")}: ${clip.score}`;

      head.appendChild(title);
      head.appendChild(score);

      const meta = document.createElement("div");
      meta.className = "seg-time";
      meta.textContent = `${fmtTime(clip.start)} → ${fmtTime(clip.end)} (${fmtDurationShort(clip.duration)})`;

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-secondary btn-sm";
      btn.textContent = t("btn_export_clip");
      btn.addEventListener("click", () => exportViralClip(clip, btn));

      card.appendChild(head);
      card.appendChild(meta);
      if (clip.preview_text) {
        const pv = document.createElement("div");
        pv.className = "hint";
        pv.textContent = clip.preview_text;
        card.appendChild(pv);
      }
      card.appendChild(btn);
      list.appendChild(card);
    });
  }

  async function exportViralClip(clip, btn) {
    if (!state.sessionId || state.busy) return;
    setBusy(true);
    const oldText = btn.textContent;
    btn.textContent = t("clip_exporting");
    try {
      const res = await fetch(`/api/viral-clip/${state.sessionId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          start: clip.start,
          end: clip.end,
          aspect_ratio: state.mediaInfo && state.mediaInfo.has_video ? "9:16" : "original",
          resize_mode: el("resizeMode").value,
          burn_captions: el("burnCaptions").checked,
          caption_style: el("captionStyle").value,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        showBanner(errMsg(data.error_code, data.detail), "error");
        return;
      }
      showBanner(`${t("clip_ready")} ${data.filename}`, "success", data.download_url, t("clip_download"));
    } catch (_) {
      showBanner(t("err_NETWORK"), "error");
    } finally {
      btn.textContent = oldText;
      setBusy(false);
    }
  }

  function previewSegment(seg) {
    const media = getPreviewMedia();
    if (!media || !media.src) return;
    if (state.previewTimer) {
      clearInterval(state.previewTimer);
      state.previewTimer = null;
    }
    state.seamPreview = null;
    const start = Math.max(0, seg.start - 0.2);
    const stopAt = Math.min((state.mediaInfo && state.mediaInfo.duration) || seg.end + 0.2, seg.end + 0.2);
    media.volume = 1.0;
    media.currentTime = start;
    ensureTimeVisible(start);
    media.play().catch(() => {});
    state.previewTimer = setInterval(() => {
      if (media.currentTime >= stopAt || media.paused) {
        media.pause();
        clearInterval(state.previewTimer);
        state.previewTimer = null;
      }
    }, 40);
  }

  async function startProcess() {
    if (!state.sessionId || state.busy) return;
    hideBanner();

    if (state.segments.filter((s) => s.enabled).length === 0) {
      showBanner(t("all_disabled_notice"), "info");
    }

    setBusy(true);
    state.lastOutputFormat = (el("outputFormat").value || "").toLowerCase();
    el("progressWrap").classList.remove("hidden");
    el("progressFill").style.width = "10%";
    el("progressText").textContent = `${t("processing")} 10%`;
    el("resultsCard").classList.add("hidden");

    const payload = {
      mode: state.mode,
      output_format: el("outputFormat").value,
      padding_ms: Math.round((Number(el("paddingBeforeMs").value) + Number(el("paddingAfterMs").value)) / 2),
      crossfade_ms: Number(el("crossfadeMs").value),
      mute_gain: Number(el("muteGain").value),
      profanity_mode: el("profanityMode").value,
      audio_polish: el("audioPolish").checked,
      denoise: el("denoiseToggle").checked,
      denoise_strength: Number(el("denoiseStrength").value),
      declick: el("declickToggle").checked,
      auto_zoom: el("autoZoom").checked,
      zoom_factor: Number(el("zoomFactor").value),
      aspect_ratio: el("aspectRatio").value,
      resize_mode: el("resizeMode").value,
      burn_captions: el("burnCaptions").checked,
      caption_style: el("captionStyle").value,
      segments: state.segments,
    };

    try {
      const res = await fetch(`/api/process/${state.sessionId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) {
        showBanner(errMsg(data.error_code, data.detail), "error");
        setBusy(false);
        return;
      }
      pollJob(data.job_id);
    } catch (_) {
      showBanner(t("err_NETWORK"), "error");
      setBusy(false);
    }
  }

  function pollJob(jobId) {
    if (state.pollTimer) clearInterval(state.pollTimer);
    state.pollTimer = setInterval(async () => {
      try {
        const res = await fetch(`/api/status/${jobId}`);
        const job = await res.json();
        if (!res.ok) {
          clearInterval(state.pollTimer);
          showBanner(errMsg(job.error_code, job.error_detail), "error");
          setBusy(false);
          return;
        }
        const pct = Math.min(100, Math.max(0, Number(job.progress) || 0));
        el("progressFill").style.width = `${pct}%`;
        el("progressText").textContent = `${t("processing")} ${pct}%`;

        if (job.state === "done") {
          clearInterval(state.pollTimer);
          setBusy(false);
          if (job.chapters) {
            state.chapters = job.chapters;
            renderChapters();
          }
          showResults(job.stats || {}, Boolean(job.has_captions));
        } else if (job.state === "error") {
          clearInterval(state.pollTimer);
          setBusy(false);
          showBanner(errMsg(job.error_code, job.error_detail), "error");
        }
      } catch (_) {
        clearInterval(state.pollTimer);
        setBusy(false);
        showBanner(t("err_NETWORK"), "error");
      }
    }, 350);
  }

  function showResults(stats, hasCaptions) {
    state.lastResultMode = stats.mode === "mute" ? "mute" : "cut";
    el("resultsCard").classList.remove("hidden");
    el("statOriginal").textContent = fmtDurationShort(stats.original_duration);
    el("statCleaned").textContent = fmtDurationShort(stats.cleaned_duration);
    el("statSavedLabel").textContent = state.lastResultMode === "mute" ? t("stat_muted") : t("stat_saved");
    el("statSaved").textContent = `${fmtDurationShort(stats.saved_seconds)} (${stats.saved_percent || 0}%)`;
    el("statRemovedCount").textContent = String(stats.removed_count || 0);

    const compare = el("compareGrid");
    compare.innerHTML = "";

    const outFmt = (stats.output_format || state.lastOutputFormat || el("outputFormat").value || "").toLowerCase();
    const isVideoOut = Boolean(state.mediaInfo && state.mediaInfo.has_video && ["mp4", "mkv", "mov", "webm"].includes(outFmt));
    const ts = Date.now();

    const makePlayerBox = (titleKey, src, isVideo) => {
      const box = document.createElement("div");
      box.className = "player-box";
      const h = document.createElement("h4");
      h.setAttribute("data-i18n", titleKey);
      h.textContent = t(titleKey);
      const media = document.createElement(isVideo ? "video" : "audio");
      media.controls = true;
      media.preload = "metadata";
      media.src = src;
      box.appendChild(h);
      box.appendChild(media);
      return box;
    };

    compare.appendChild(makePlayerBox("before_label", `/api/media/${state.sessionId}/original?t=${ts}`, Boolean(state.mediaInfo && state.mediaInfo.has_video)));
    compare.appendChild(makePlayerBox("after_label", `/api/media/${state.sessionId}/output?t=${ts}`, isVideoOut));

    el("downloadLink").href = `/api/download/${state.sessionId}?t=${ts}`;
    el("exportSrtLink").href = `/api/export/${state.sessionId}/srt?t=${ts}`;
    el("exportVttLink").href = `/api/export/${state.sessionId}/vtt?t=${ts}`;
    el("exportEdlLink").href = `/api/export/${state.sessionId}/edl?t=${ts}`;
    el("exportFcpxmlLink").href = `/api/export/${state.sessionId}/fcpxml?t=${ts}`;

    el("exportSrtLink").classList.toggle("hidden", !hasCaptions);
    el("exportVttLink").classList.toggle("hidden", !hasCaptions);
  }

  function bindEvents() {
    el("langTrBtn").addEventListener("click", () => applyLanguage("tr"));
    el("langEnBtn").addEventListener("click", () => applyLanguage("en"));

    el("updateBtn").addEventListener("click", () => checkUpdates(false));
    el("modalUpdateBtn").addEventListener("click", () => checkUpdates(false));

    el("aboutBtn").addEventListener("click", () => el("aboutModal").classList.remove("hidden"));
    el("closeAboutBtn").addEventListener("click", () => el("aboutModal").classList.add("hidden"));
    el("aboutModal").addEventListener("click", (e) => {
      if (e.target === el("aboutModal")) el("aboutModal").classList.add("hidden");
    });
    document.addEventListener("keydown", (e) => {
      const tag = (e.target && e.target.tagName) || "";
      const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(e.target && e.target.isContentEditable);
      if (e.key === "Escape") {
        if (!el("aboutModal").classList.contains("hidden")) {
          el("aboutModal").classList.add("hidden");
        } else if (state.selection) {
          state.selection = null;
          renderInspector();
          drawWaveform();
        } else if (state.tool !== "select") {
          setTimelineTool("select");
        }
        return;
      }
      if (!typing && e.key === "Enter" && state.selection && !state.busy && !el("reviewCard").classList.contains("hidden")) {
        e.preventDefault();
        el("selCutBtn").click();
        return;
      }
      if (!typing && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        if (!el("reviewCard").classList.contains("hidden")) {
          e.preventDefault();
          undoLastEdit();
        }
        return;
      }
      if (!typing && e.code === "Space" && el("aboutModal").classList.contains("hidden") && !el("reviewCard").classList.contains("hidden")) {
        const media = getPreviewMedia();
        if (media && media.src) {
          e.preventDefault();
          if (media.paused || media.ended) media.play().catch(() => {});
          else media.pause();
        }
      }
    });

    el("exitBtn").addEventListener("click", async () => {
      if (!window.confirm(t("confirm_exit"))) return;
      try {
        await fetch("/api/shutdown", { method: "POST" });
      } catch (_) {}
      showBanner(t("exiting"), "info");
    });

    const fileInput = el("fileInput");
    const dropzone = el("dropzone");
    el("browseBtn").addEventListener("click", (e) => {
      e.stopPropagation();
      fileInput.click();
    });
    el("changeFileBtn").addEventListener("click", () => fileInput.click());
    dropzone.addEventListener("click", () => fileInput.click());
    dropzone.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        fileInput.click();
      }
    });
    fileInput.addEventListener("change", () => {
      if (fileInput.files && fileInput.files[0]) uploadFile(fileInput.files[0]);
      fileInput.value = "";
    });

    ["dragenter", "dragover"].forEach((evt) => {
      dropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        dropzone.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach((evt) => {
      dropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        dropzone.classList.remove("dragover");
      });
    });
    dropzone.addEventListener("drop", (e) => {
      const files = e.dataTransfer && e.dataTransfer.files;
      if (files && files[0]) uploadFile(files[0]);
    });

    document.querySelectorAll(".preset-btn").forEach((btn) => {
      btn.addEventListener("click", () => applyPreset(btn.dataset.preset));
    });

    el("modeCutBtn").addEventListener("click", () => setMode("cut"));
    el("modeMuteBtn").addEventListener("click", () => setMode("mute"));

    ["silenceDb", "minSilenceMs", "minSpeechMs", "breathSens", "paddingBeforeMs", "paddingAfterMs", "crossfadeMs", "muteGain", "zoomFactor", "denoiseStrength"].forEach((id) => {
      el(id).addEventListener("input", () => {
        updateSliderLabels();
        if (id !== "muteGain" && id !== "zoomFactor" && id !== "denoiseStrength") {
          document.querySelectorAll(".preset-btn").forEach((btn) => btn.classList.remove("active"));
        }
        if ((id === "paddingBeforeMs" || id === "paddingAfterMs" || id === "muteGain") && state.peaks.length > 0) {
          updateTimeReadout();
          drawWaveform();
          drawMinimap();
        }
      });
    });
    el("denoiseToggle").addEventListener("change", () => {
      el("denoiseStrengthWrap").classList.toggle("hidden", !el("denoiseToggle").checked);
    });
    el("profanityMode").addEventListener("change", () => {
      if (state.peaks.length > 0) {
        updateTimeReadout();
        drawWaveform();
        drawMinimap();
      }
    });

    el("autoCalcDbBtn").addEventListener("click", runAutoThreshold);
    el("transcriptSearch").addEventListener("input", () => {
      if (state.searchDebounce) clearTimeout(state.searchDebounce);
      state.searchDebounce = setTimeout(renderTranscript, 120);
    });
    el("transcriptFlaggedOnly").addEventListener("change", renderTranscript);

    el("analyzeBtn").addEventListener("click", runAnalyze);
    el("processBtn").addEventListener("click", startProcess);

    el("selectAllBtn").addEventListener("click", () => {
      if (state.busy) return;
      pushUndo();
      state.segments.forEach((s) => { s.enabled = true; });
      refreshTimelineUI();
    });
    el("deselectAllBtn").addEventListener("click", () => {
      if (state.busy) return;
      pushUndo();
      state.segments.forEach((s) => { s.enabled = false; });
      refreshTimelineUI();
    });

    el("copyChaptersBtn").addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(el("chaptersText").value);
        showBanner(t("copied_notice"), "success");
      } catch (_) {
        el("chaptersText").select();
      }
    });

    document.querySelectorAll("#filterPills .pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.filter = btn.dataset.filter;
        document.querySelectorAll("#filterPills .pill").forEach((b) => b.classList.toggle("active", b === btn));
        renderSegments();
      });
    });

    // Unified media playback events
    ["previewVideo", "previewAudio"].forEach((id) => {
      const m = el(id);
      if (!m) return;
      m.addEventListener("play", () => {
        if (m !== getPreviewMedia()) return;
        updatePlayPauseBtn();
        startPlayheadLoop();
      });
      const onStop = () => {
        if (m !== getPreviewMedia()) return;
        stopPlayheadLoop();
        m.volume = 1.0;
        m.muted = false;
        state.seamPreview = null;
        updatePlayPauseBtn();
        updateTimeReadout(m.currentTime);
        drawWaveform();
        drawMinimap();
      };
      m.addEventListener("pause", onStop);
      m.addEventListener("ended", onStop);
      m.addEventListener("timeupdate", () => {
        if (m !== getPreviewMedia() || m.paused) return;
        const dur = (state.mediaInfo && Number(state.mediaInfo.duration)) || 0;
        enforceSkipCuts(m, dur);
      });
      m.addEventListener("seeked", () => {
        if (m !== getPreviewMedia()) return;
        const dur = (state.mediaInfo && Number(state.mediaInfo.duration)) || 0;
        if (!m.paused) enforceSkipCuts(m, dur);
        else m.muted = false;
        updateTimeReadout(m.currentTime);
        drawWaveform();
        drawMinimap();
      });
      m.addEventListener("loadedmetadata", () => {
        if (m !== getPreviewMedia()) return;
        updateTimeReadout(m.currentTime);
        drawWaveform();
        drawMinimap();
      });
    });

    el("previewVideo").addEventListener("click", () => {
      const v = el("previewVideo");
      if (!v || !v.src) return;
      if (v.paused || v.ended) v.play().catch(() => {});
      else v.pause();
    });

    // Transport buttons
    el("tlPlayPauseBtn").addEventListener("click", () => {
      const media = getPreviewMedia();
      if (!media || !media.src) return;
      if (state.previewTimer) {
        clearInterval(state.previewTimer);
        state.previewTimer = null;
      }
      state.seamPreview = null;
      if (media.paused || media.ended) media.play().catch(() => {});
      else media.pause();
    });
    el("tlBack5Btn").addEventListener("click", () => {
      const media = getPreviewMedia();
      if (!media || !media.src) return;
      const tNew = Math.max(0, (Number(media.currentTime) || 0) - 5);
      media.currentTime = tNew;
      ensureTimeVisible(tNew);
      updateTimeReadout(tNew);
      drawWaveform();
      drawMinimap();
    });
    el("tlFwd5Btn").addEventListener("click", () => {
      const media = getPreviewMedia();
      if (!media || !media.src) return;
      const dur = (state.mediaInfo && Number(state.mediaInfo.duration)) || 0;
      const tNew = Math.min(dur, (Number(media.currentTime) || 0) + 5);
      media.currentTime = tNew;
      ensureTimeVisible(tNew);
      updateTimeReadout(tNew);
      drawWaveform();
      drawMinimap();
    });
    el("tlPrevCutBtn").addEventListener("click", () => {
      if (state.segments.length === 0) return;
      const media = getPreviewMedia();
      const cur = media ? Number(media.currentTime) || 0 : 0;
      const sorted = [...state.segments].sort((a, b) => a.start - b.start);
      let target = null;
      for (let i = sorted.length - 1; i >= 0; i -= 1) {
        if (sorted[i].start < cur - 0.6) {
          target = sorted[i];
          break;
        }
      }
      if (!target) target = sorted[sorted.length - 1];
      selectSegment(target.id, true);
      if (media && media.src) {
        const seekT = Math.max(0, target.start - 0.5);
        media.currentTime = seekT;
        ensureTimeVisible(seekT);
      }
      updateTimeReadout();
      drawWaveform();
      drawMinimap();
    });
    el("tlNextCutBtn").addEventListener("click", () => {
      if (state.segments.length === 0) return;
      const media = getPreviewMedia();
      const cur = media ? Number(media.currentTime) || 0 : 0;
      const sorted = [...state.segments].sort((a, b) => a.start - b.start);
      let target = sorted.find((s) => s.start > cur + 0.6) || sorted[0];
      selectSegment(target.id, true);
      if (media && media.src) {
        const seekT = Math.max(0, target.start - 0.5);
        media.currentTime = seekT;
        ensureTimeVisible(seekT);
      }
      updateTimeReadout();
      drawWaveform();
      drawMinimap();
    });
    el("tlSkipCuts").addEventListener("change", () => {
      state.skipCuts = Boolean(el("tlSkipCuts").checked);
      state.lastSkipTarget = -1;
      const media = getPreviewMedia();
      if (media) {
        if (!state.skipCuts) {
          media.volume = 1.0;
          media.muted = false;
        } else if (!media.paused && state.mediaInfo) {
          enforceSkipCuts(media, Number(state.mediaInfo.duration) || 0);
        }
      }
    });

    // Tools, Quick Add, Undo
    el("tlToolSelect").addEventListener("click", () => setTimelineTool("select"));
    el("tlToolAdd").addEventListener("click", () => {
      if (state.busy) return;
      setTimelineTool(state.tool === "add" ? "select" : "add");
    });
    el("tlQuickAddBtn").addEventListener("click", () => {
      if (state.busy || !state.mediaInfo || !state.mediaInfo.duration) return;
      const dur = Number(state.mediaInfo.duration);
      const media = getPreviewMedia();
      const cur = media ? Number(media.currentTime) || 0 : 0;
      const start = Math.max(0, Math.min(dur - 0.1, cur - 0.5));
      const end = Math.min(dur, start + 1.0);
      pushUndo();
      const seg = {
        id: `manual_${state.nextManualId++}`,
        start: Number(start.toFixed(3)),
        end: Number(end.toFixed(3)),
        type: "manual",
        label: "manual",
        confidence: 1.0,
        enabled: true,
        source: "manual",
        pre_padded: true,
      };
      state.segments.push(seg);
      state.segments.sort((a, b) => a.start - b.start);
      state.selectedSegId = seg.id;
      ensureTimeVisible((start + end) * 0.5);
      refreshTimelineUI();
      showBanner(t("tl_added_notice"), "success");
      if (el("inspStart")) el("inspStart").focus();
    });
    el("tlUndoBtn").addEventListener("click", undoLastEdit);

    // Zoom controls
    el("tlZoomRange").addEventListener("input", () => setZoom(Number(el("tlZoomRange").value), 0.5));
    el("tlZoomInBtn").addEventListener("click", () => setZoom(state.zoom < 4 ? state.zoom * 1.5 : state.zoom + 3, 0.5));
    el("tlZoomOutBtn").addEventListener("click", () => setZoom(state.zoom <= 4 ? state.zoom / 1.5 : state.zoom - 3, 0.5));
    el("tlZoomFitBtn").addEventListener("click", () => setZoom(1, 0.5));

    // Segment Inspector
    el("inspType").addEventListener("change", () => {
      const seg = findSelectedSeg();
      if (!seg || state.busy) return;
      const nextType = el("inspType").value;
      const oldType = seg.type;
      pushUndo();
      seg.type = nextType;
      if (seg.label === oldType || seg.label === "silence" || seg.label === "breath" || seg.label === "manual") {
        seg.label = nextType;
      }
      refreshTimelineUI();
    });
    const applyInspTime = (which) => {
      const seg = findSelectedSeg();
      if (!seg || state.busy || !state.mediaInfo) return;
      const dur = Number(state.mediaInfo.duration) || 0;
      const val = Number(which === "start" ? el("inspStart").value : el("inspEnd").value);
      if (!Number.isFinite(val)) {
        renderInspector();
        return;
      }
      pushUndo();
      if (which === "start") {
        seg.start = Number(Math.max(0, Math.min(seg.end - 0.05, val)).toFixed(3));
      } else {
        seg.end = Number(Math.max(seg.start + 0.05, Math.min(dur, val)).toFixed(3));
      }
      seg.pre_padded = true;
      state.segments.sort((a, b) => a.start - b.start);
      refreshTimelineUI();
    };
    el("inspStart").addEventListener("change", () => applyInspTime("start"));
    el("inspEnd").addEventListener("change", () => applyInspTime("end"));
    el("inspPlayBtn").addEventListener("click", () => {
      const seg = findSelectedSeg();
      if (seg) previewSegment(seg);
    });
    el("inspSeamBtn").addEventListener("click", () => {
      const seg = findSelectedSeg();
      const media = getPreviewMedia();
      if (!seg || !media || !media.src || !state.mediaInfo) return;
      if (state.previewTimer) {
        clearInterval(state.previewTimer);
        state.previewTimer = null;
      }
      const dur = Number(state.mediaInfo.duration) || seg.end;
      state.seamPreview = {
        jumpFrom: seg.start,
        jumpTo: seg.end,
        stopAt: Math.min(dur, seg.end + 0.8),
        jumped: false,
      };
      const seekT = Math.max(0, seg.start - 0.8);
      media.volume = 1.0;
      media.currentTime = seekT;
      ensureTimeVisible(seekT);
      media.play().catch(() => {});
    });
    el("inspToggleBtn").addEventListener("click", () => {
      const seg = findSelectedSeg();
      if (!seg || state.busy) return;
      pushUndo();
      seg.enabled = !seg.enabled;
      refreshTimelineUI();
      showBanner(seg.enabled ? t("tl_cut_applied") : t("tl_cut_restored"), "info");
    });
    el("inspDeleteBtn").addEventListener("click", () => {
      const seg = findSelectedSeg();
      if (!seg || state.busy) return;
      pushUndo();
      state.segments = state.segments.filter((s) => s.id !== seg.id);
      state.selectedSegId = null;
      refreshTimelineUI();
    });

    // Range selection bar actions
    const applySelTime = (which) => {
      if (!state.selection || state.busy || !state.mediaInfo) return;
      const dur = Number(state.mediaInfo.duration) || 0;
      const val = Number(which === "start" ? el("selStart").value : el("selEnd").value);
      if (!Number.isFinite(val)) {
        renderInspector();
        return;
      }
      if (which === "start") {
        state.selection.start = Number(Math.max(0, Math.min(state.selection.end - 0.05, val)).toFixed(3));
      } else {
        state.selection.end = Number(Math.max(state.selection.start + 0.05, Math.min(dur, val)).toFixed(3));
      }
      renderInspector();
      drawWaveform();
    };
    el("selStart").addEventListener("change", () => applySelTime("start"));
    el("selEnd").addEventListener("change", () => applySelTime("end"));
    el("selPlayBtn").addEventListener("click", () => {
      if (state.selection) previewSegment(state.selection);
    });
    el("selSeamBtn").addEventListener("click", () => {
      const sel = state.selection;
      const media = getPreviewMedia();
      if (!sel || !media || !media.src || !state.mediaInfo) return;
      if (state.previewTimer) {
        clearInterval(state.previewTimer);
        state.previewTimer = null;
      }
      const dur = Number(state.mediaInfo.duration) || sel.end;
      state.seamPreview = {
        jumpFrom: sel.start,
        jumpTo: sel.end,
        stopAt: Math.min(dur, sel.end + 0.8),
        jumped: false,
      };
      const seekT = Math.max(0, sel.start - 0.8);
      media.volume = 1.0;
      media.currentTime = seekT;
      ensureTimeVisible(seekT);
      media.play().catch(() => {});
    });
    el("selCutBtn").addEventListener("click", () => {
      if (!state.selection || state.busy) return;
      const s = Number(state.selection.start);
      const en = Number(state.selection.end);
      if (en - s < 0.05) return;
      pushUndo();
      const newSeg = {
        id: `manual_${state.nextManualId++}`,
        start: Number(s.toFixed(3)),
        end: Number(en.toFixed(3)),
        type: "manual",
        label: "manual",
        confidence: 1.0,
        enabled: true,
        source: "manual",
        pre_padded: true,
      };
      state.segments.push(newSeg);
      state.segments.sort((a, b) => a.start - b.start);
      state.selection = null;
      state.selectedSegId = newSeg.id;
      refreshTimelineUI();
      showBanner(t("tl_cut_applied"), "success");
    });
    el("selClearBtn").addEventListener("click", () => {
      state.selection = null;
      renderInspector();
      drawWaveform();
    });

    // Dual Timeline Canvas pointer interactions
    const wfCanvas = el("waveformCanvas");
    const hitTestSeg = (x, width) => {
      const win = getVisibleWindow();
      const toX = (sec) => ((sec - win.viewStart) / win.visDur) * width;
      if (state.selection && state.selection.end >= win.viewStart && state.selection.start <= win.viewEnd) {
        const sx1 = toX(state.selection.start);
        const sx2 = toX(state.selection.end);
        if (Math.abs(x - sx1) <= 10) return { kind: "selection", edge: "left" };
        if (Math.abs(x - sx2) <= 10) return { kind: "selection", edge: "right" };
      }
      const sel = findSelectedSeg();
      if (sel && sel.end >= win.viewStart && sel.start <= win.viewEnd) {
        const sx1 = toX(sel.start);
        const sx2 = toX(sel.end);
        if (Math.abs(x - sx1) <= 10) return { seg: sel, edge: "left" };
        if (Math.abs(x - sx2) <= 10) return { seg: sel, edge: "right" };
      }
      for (let i = 0; i < state.segments.length; i += 1) {
        const seg = state.segments[i];
        if (seg.end < win.viewStart || seg.start > win.viewEnd) continue;
        const x1 = toX(seg.start);
        const x2 = toX(seg.end);
        if (x2 - x1 >= 14) {
          if (Math.abs(x - x1) <= 7) return { seg, edge: "left" };
          if (Math.abs(x - x2) <= 7) return { seg, edge: "right" };
        }
      }
      let best = null;
      let bestDur = Infinity;
      for (let i = 0; i < state.segments.length; i += 1) {
        const seg = state.segments[i];
        if (seg.end < win.viewStart || seg.start > win.viewEnd) continue;
        const x1 = toX(seg.start);
        const x2 = toX(seg.end);
        if (x >= x1 && x <= x2) {
          const d = seg.end - seg.start;
          if (d < bestDur) {
            best = seg;
            bestDur = d;
          }
        }
      }
      return best ? { seg: best, edge: null } : null;
    };

    const seekOrig = (tSec) => {
      const media = getPreviewMedia();
      if (!media || !media.src || !state.mediaInfo) return;
      const dur = Number(state.mediaInfo.duration) || 0;
      const tVal = Math.max(0, Math.min(dur, tSec));
      media.currentTime = tVal;
      updateTimeReadout(tVal);
      drawWaveform();
      drawMinimap();
    };

    const seekFromCleanX = (px, width) => {
      const win = getVisibleWindow();
      const tl = computeEffectiveTimeline();
      const frac = Math.max(0, Math.min(1, px / Math.max(1, width)));
      const origT = state.mode === "mute"
        ? frac * win.dur
        : cleanToOrigTime(Math.min(tl.totalCleanDuration, frac * win.dur), tl);
      ensureTimeVisible(origT);
      seekOrig(origT);
    };

    wfCanvas.addEventListener("pointerdown", (e) => {
      if (!state.mediaInfo || !state.mediaInfo.duration) return;
      if (state.previewTimer) {
        clearInterval(state.previewTimer);
        state.previewTimer = null;
      }
      state.seamPreview = null;
      const rect = wfCanvas.getBoundingClientRect();
      const x = Math.max(0, Math.min(rect.width, e.clientX - rect.left));
      const y = e.clientY - rect.top;
      const win = getVisibleWindow();
      const xToTime = (px) => Math.max(0, Math.min(win.dur, win.viewStart + (px / rect.width) * win.visDur));

      wfCanvas.setPointerCapture(e.pointerId);

      if (y < TL_RULER_H) {
        state.drag = { kind: "scrub-orig" };
        seekOrig(xToTime(x));
        return;
      }
      if (y >= TL_CLEAN_Y) {
        state.drag = { kind: "scrub-clean" };
        seekFromCleanX(x, rect.width);
        return;
      }

      if (!state.busy && (state.tool === "add" || e.shiftKey)) {
        const st = xToTime(x);
        state.drag = { kind: "add-cut", startTime: st, currentTime: st };
        drawWaveform();
        return;
      }

      const hit = hitTestSeg(x, rect.width);
      if (hit && !state.busy && hit.kind === "selection") {
        state.drag = { kind: hit.edge === "left" ? "sel-left" : "sel-right" };
        return;
      }
      if (hit && !state.busy && (hit.edge === "left" || hit.edge === "right")) {
        selectSegment(hit.seg.id, false);
        state.drag = {
          kind: hit.edge === "left" ? "edge-left" : "edge-right",
          seg: hit.seg,
          undoPushed: false,
          changed: false,
        };
        return;
      }
      const st = xToTime(x);
      state.drag = {
        kind: "maybe-select",
        startX: x,
        startTime: st,
        currentTime: st,
        hitSeg: hit ? hit.seg : null,
        dragged: false,
      };
    });

    wfCanvas.addEventListener("pointermove", (e) => {
      if (!state.mediaInfo || !state.mediaInfo.duration) return;
      const rect = wfCanvas.getBoundingClientRect();
      const x = Math.max(0, Math.min(rect.width, e.clientX - rect.left));
      const y = e.clientY - rect.top;
      const win = getVisibleWindow();
      const xToTime = (px) => Math.max(0, Math.min(win.dur, win.viewStart + (px / rect.width) * win.visDur));
      const tHover = xToTime(x);
      state.hoverTime = y < TL_CLEAN_Y ? tHover : null;
      if (el("tlHoverTime")) {
        el("tlHoverTime").textContent = state.hoverTime !== null ? fmtTime(state.hoverTime) : "";
      }

      if (!state.drag) {
        if (y >= TL_ORIG_Y && y < TL_ORIG_Y + TL_ORIG_H) {
          if (state.tool === "add" || e.shiftKey) {
            wfCanvas.style.cursor = "crosshair";
          } else {
            const hit = hitTestSeg(x, rect.width);
            wfCanvas.style.cursor = (hit && (hit.edge === "left" || hit.edge === "right")) ? "ew-resize" : "crosshair";
          }
        } else {
          wfCanvas.style.cursor = "pointer";
        }
        drawWaveform();
        return;
      }

      if (state.drag.kind === "scrub-orig") {
        seekOrig(tHover);
        return;
      }
      if (state.drag.kind === "scrub-clean") {
        seekFromCleanX(x, rect.width);
        return;
      }
      if (state.drag.kind === "add-cut") {
        state.drag.currentTime = tHover;
        drawWaveform();
        return;
      }
      if (state.drag.kind === "sel-left" || state.drag.kind === "sel-right") {
        if (!state.selection) return;
        if (state.drag.kind === "sel-left") {
          state.selection.start = Number(Math.max(0, Math.min(state.selection.end - 0.05, tHover)).toFixed(3));
        } else {
          state.selection.end = Number(Math.max(state.selection.start + 0.05, Math.min(win.dur, tHover)).toFixed(3));
        }
        renderInspector();
        drawWaveform();
        return;
      }
      if (state.drag.kind === "maybe-select") {
        if (!state.drag.dragged && Math.abs(x - state.drag.startX) >= 5) {
          state.drag.dragged = true;
          state.selectedSegId = null;
        }
        if (state.drag.dragged) {
          state.drag.currentTime = tHover;
          const a = Math.min(state.drag.startTime, tHover);
          const b = Math.max(state.drag.startTime, tHover);
          state.selection = { start: Number(a.toFixed(3)), end: Number(b.toFixed(3)) };
          renderInspector();
          drawWaveform();
        }
        return;
      }
      if (state.drag.kind === "edge-left" || state.drag.kind === "edge-right") {
        const seg = state.drag.seg;
        if (!state.drag.undoPushed) {
          pushUndo();
          state.drag.undoPushed = true;
        }
        if (state.drag.kind === "edge-left") {
          seg.start = Number(Math.max(0, Math.min(seg.end - 0.05, tHover)).toFixed(3));
        } else {
          seg.end = Number(Math.max(seg.start + 0.05, Math.min(win.dur, tHover)).toFixed(3));
        }
        seg.pre_padded = true;
        state.drag.changed = true;
        renderInspector();
        updateTimeReadout();
        drawWaveform();
        drawMinimap();
      }
    });

    const endCanvasDrag = () => {
      const drag = state.drag;
      state.drag = null;
      if (!drag) return;
      if (drag.kind === "sel-left" || drag.kind === "sel-right") {
        renderInspector();
        drawWaveform();
        return;
      }
      if (drag.kind === "maybe-select") {
        if (drag.dragged) {
          if (state.selection && state.selection.end - state.selection.start < 0.05) {
            state.selection = null;
          }
          renderInspector();
          renderSegments();
          drawWaveform();
          drawMinimap();
          return;
        }
        state.selection = null;
        if (drag.hitSeg) {
          selectSegment(drag.hitSeg.id, false);
          seekOrig(drag.startTime);
        } else {
          state.selectedSegId = null;
          renderInspector();
          renderSegments();
          seekOrig(drag.startTime);
        }
        return;
      }
      if ((drag.kind === "edge-left" || drag.kind === "edge-right") && drag.changed) {
        state.segments.sort((a, b) => a.start - b.start);
        refreshTimelineUI();
        return;
      }
      if (drag.kind === "add-cut") {
        const s = Math.min(drag.startTime, drag.currentTime);
        const en = Math.max(drag.startTime, drag.currentTime);
        if (en - s >= 0.05) {
          pushUndo();
          const newSeg = {
            id: `manual_${state.nextManualId++}`,
            start: Number(s.toFixed(3)),
            end: Number(en.toFixed(3)),
            type: "manual",
            label: "manual",
            confidence: 1.0,
            enabled: true,
            source: "manual",
            pre_padded: true,
          };
          state.segments.push(newSeg);
          state.segments.sort((a, b) => a.start - b.start);
          state.selectedSegId = newSeg.id;
          refreshTimelineUI();
          showBanner(t("tl_cut_applied"), "success");
        } else {
          drawWaveform();
        }
      }
    };
    wfCanvas.addEventListener("pointerup", endCanvasDrag);
    wfCanvas.addEventListener("pointercancel", endCanvasDrag);
    wfCanvas.addEventListener("pointerleave", () => {
      state.hoverTime = null;
      if (el("tlHoverTime")) el("tlHoverTime").textContent = "";
      if (!state.drag) drawWaveform();
    });

    wfCanvas.addEventListener("wheel", (e) => {
      if (!state.mediaInfo || !state.mediaInfo.duration) return;
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        const rect = wfCanvas.getBoundingClientRect();
        const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
        setZoom(state.zoom * (e.deltaY < 0 ? 1.25 : 0.8), ratio);
      } else if (e.shiftKey && state.zoom > 1) {
        e.preventDefault();
        const rect = wfCanvas.getBoundingClientRect();
        const win = getVisibleWindow();
        state.viewStart = Math.max(0, Math.min(Math.max(0, win.dur - win.visDur), win.viewStart + (e.deltaY / rect.width) * win.visDur));
        drawWaveform();
        drawMinimap();
      }
    }, { passive: false });

    // Minimap panning
    const miniCanvas = el("timelineMinimapCanvas");
    const panMini = (e) => {
      if (!state.mediaInfo || !state.mediaInfo.duration) return;
      const rect = miniCanvas.getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      const win = getVisibleWindow();
      const centerT = ratio * win.dur;
      state.viewStart = Math.max(0, Math.min(Math.max(0, win.dur - win.visDur), centerT - win.visDur * 0.5));
      drawWaveform();
      drawMinimap();
    };
    miniCanvas.addEventListener("pointerdown", (e) => {
      miniCanvas.setPointerCapture(e.pointerId);
      state.drag = { kind: "pan-minimap" };
      panMini(e);
    });
    miniCanvas.addEventListener("pointermove", (e) => {
      if (state.drag && state.drag.kind === "pan-minimap") panMini(e);
    });
    const endMini = () => {
      if (state.drag && state.drag.kind === "pan-minimap") state.drag = null;
    };
    miniCanvas.addEventListener("pointerup", endMini);
    miniCanvas.addEventListener("pointercancel", endMini);

    window.addEventListener("resize", () => {
      if (state.peaks.length > 0) {
        drawWaveform();
        drawMinimap();
      }
    });
  }

  async function init() {
    updateSliderLabels();
    bindEvents();
    applyLanguage(state.lang);
    await loadInfo();
    applyLanguage(state.lang);
    setTimeout(() => checkUpdates(true), 1200);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
