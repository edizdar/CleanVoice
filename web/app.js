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
  };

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

    el("modeHint").textContent = state.mode === "cut" ? t("mode_cut_hint") : t("mode_mute_hint");
    el("statSavedLabel").textContent = state.lastResultMode === "mute" ? t("stat_muted") : t("stat_saved");
    el("aiHint").textContent = (state.info && !state.info.ai_available) ? t("ai_unavailable") : t("ai_first_run_hint");

    updateFileMeta();
    renderSegments();
    renderTranscript();
    renderViralClips();
    drawWaveform();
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
  }

  function setMode(mode) {
    state.mode = mode === "mute" ? "mute" : "cut";
    el("modeCutBtn").classList.toggle("active", state.mode === "cut");
    el("modeMuteBtn").classList.toggle("active", state.mode === "mute");
    el("modeHint").textContent = state.mode === "cut" ? t("mode_cut_hint") : t("mode_mute_hint");
    el("muteGainField").classList.toggle("hidden", state.mode !== "mute");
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
    const audioEl = el("previewAudio");
    if (audioEl) {
      audioEl.pause();
      audioEl.removeAttribute("src");
      audioEl.classList.add("hidden");
    }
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

      el("previewAudio").src = `/api/media/${state.sessionId}/original`;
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
        el("analyzeStatus").textContent = `${t("analyzing")} ${Math.min(100, Number(job.progress) || 0)}%`;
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

      el("reviewCard").classList.remove("hidden");
      el("progressWrap").classList.add("hidden");

      if (data.ai_info && data.ai_info.reason === "AI_FALLBACK") {
        showBanner(t("ai_fallback_notice"), "info");
      }

      updateCounts();
      renderSegments();
      renderTranscript();
      renderChapters();
      renderViralClips();
      drawWaveform();
    } catch (_) {
      showBanner(t("err_NETWORK"), "error");
    } finally {
      el("analyzeStatus").textContent = "";
      setBusy(false);
    }
  }

  function updateCounts() {
    const counts = { silence: 0, breath: 0, filler: 0, repeat: 0, profanity: 0 };
    state.segments.forEach((s) => {
      if (counts[s.type] !== undefined) counts[s.type] += 1;
    });
    el("countSilence").textContent = String(counts.silence);
    el("countBreath").textContent = String(counts.breath);
    el("countFiller").textContent = String(counts.filler);
    el("countRepeat").textContent = String(counts.repeat);
    el("countProfanity").textContent = String(counts.profanity);
  }

  function drawWaveform() {
    const canvas = el("waveformCanvas");
    if (!canvas) return;
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const width = Math.max(300, Math.floor(rect.width));
    const height = 150;
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    const ctx = canvas.getContext("2d");
    ctx.scale(dpr, dpr);

    ctx.fillStyle = "#08101c";
    ctx.fillRect(0, 0, width, height);

    const dur = (state.mediaInfo && state.mediaInfo.duration) || 1;

    state.segments.forEach((seg) => {
      const x1 = (seg.start / dur) * width;
      const x2 = Math.max(x1 + 2, (seg.end / dur) * width);
      if (!seg.enabled) {
        ctx.fillStyle = "rgba(148, 163, 184, 0.12)";
      } else if (seg.type === "profanity") {
        ctx.fillStyle = "rgba(236, 72, 153, 0.36)";
      } else if (seg.type === "repeat") {
        ctx.fillStyle = "rgba(168, 85, 247, 0.34)";
      } else if (seg.type === "filler") {
        ctx.fillStyle = "rgba(239, 68, 68, 0.34)";
      } else if (seg.type === "breath") {
        ctx.fillStyle = "rgba(249, 115, 22, 0.32)";
      } else {
        ctx.fillStyle = "rgba(234, 179, 8, 0.25)";
      }
      ctx.fillRect(x1, 0, x2 - x1, height);
    });

    ctx.strokeStyle = "rgba(148, 163, 184, 0.22)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, height / 2);
    ctx.lineTo(width, height / 2);
    ctx.stroke();

    const peaks = state.peaks;
    if (peaks.length > 0) {
      const barW = width / peaks.length;
      ctx.fillStyle = "#06b6d4";
      for (let i = 0; i < peaks.length; i += 1) {
        const amp = Math.max(0.02, peaks[i]) * (height * 0.42);
        ctx.fillRect(i * barW, height / 2 - amp, Math.max(1, barW - 0.5), amp * 2);
      }
    }
  }

  function localizedSegmentLabel(seg) {
    if (seg.label === "silence") return t("label_silence");
    if (seg.label === "breath") return t("label_breath");
    if (seg.label === "hesitation") return t("label_hesitation");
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
      row.className = `seg-item${seg.enabled ? "" : " disabled"}`;

      const left = document.createElement("div");
      left.className = "seg-left";

      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = Boolean(seg.enabled);
      chk.addEventListener("change", () => {
        seg.enabled = chk.checked;
        row.classList.toggle("disabled", !seg.enabled);
        renderTranscript();
        drawWaveform();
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
      srcTag.textContent = seg.source === "ai" ? t("segment_source_ai") : t("segment_source_acoustic");

      const playBtn = document.createElement("button");
      playBtn.type = "button";
      playBtn.className = "btn btn-secondary btn-sm";
      playBtn.textContent = t("segment_preview");
      playBtn.addEventListener("click", () => previewSegment(seg));

      right.appendChild(srcTag);
      right.appendChild(playBtn);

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
      .filter((s) => s.type === "filler" || s.type === "repeat" || s.type === "profanity")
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
          matchSeg.enabled = !matchSeg.enabled;
          renderSegments();
          renderTranscript();
          drawWaveform();
        });
      } else {
        span.addEventListener("click", () => {
          const audio = el("previewAudio");
          if (state.previewTimer) {
            clearInterval(state.previewTimer);
            state.previewTimer = null;
          }
          if (audio && audio.src) {
            audio.classList.remove("hidden");
            audio.currentTime = Math.max(0, Number(w.start) - 0.08);
            audio.play().catch(() => {});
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
    const audio = el("previewAudio");
    if (!audio || !audio.src) return;
    if (state.previewTimer) {
      clearInterval(state.previewTimer);
      state.previewTimer = null;
    }
    const start = Math.max(0, seg.start - 0.12);
    const stopAt = seg.end + 0.12;
    audio.classList.remove("hidden");
    audio.currentTime = start;
    audio.play().catch(() => {});
    state.previewTimer = setInterval(() => {
      if (audio.currentTime >= stopAt || audio.paused) {
        audio.pause();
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
      if (e.key === "Escape" && !el("aboutModal").classList.contains("hidden")) {
        el("aboutModal").classList.add("hidden");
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

    ["silenceDb", "minSilenceMs", "minSpeechMs", "breathSens", "paddingBeforeMs", "paddingAfterMs", "crossfadeMs", "muteGain", "zoomFactor"].forEach((id) => {
      el(id).addEventListener("input", () => {
        updateSliderLabels();
        if (id !== "muteGain" && id !== "zoomFactor") {
          document.querySelectorAll(".preset-btn").forEach((btn) => btn.classList.remove("active"));
        }
      });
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
      state.segments.forEach((s) => { s.enabled = true; });
      renderSegments();
      renderTranscript();
      drawWaveform();
    });
    el("deselectAllBtn").addEventListener("click", () => {
      if (state.busy) return;
      state.segments.forEach((s) => { s.enabled = false; });
      renderSegments();
      renderTranscript();
      drawWaveform();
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

    el("waveformCanvas").addEventListener("click", (e) => {
      if (!state.mediaInfo || !state.mediaInfo.duration) return;
      if (state.previewTimer) {
        clearInterval(state.previewTimer);
        state.previewTimer = null;
      }
      const rect = el("waveformCanvas").getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      const audio = el("previewAudio");
      if (audio && audio.src) {
        audio.classList.remove("hidden");
        audio.currentTime = ratio * state.mediaInfo.duration;
        audio.play().catch(() => {});
      }
    });

    window.addEventListener("resize", () => {
      if (state.peaks.length > 0) drawWaveform();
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
