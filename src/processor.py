"""Session management, presets, segment merging, AutoCut exports, and locked processing."""

from __future__ import annotations

import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from src.acoustic_engine import detect_trailing_steady_fillers, estimate_optimal_threshold, run_acoustic_analysis
from src.ai_engine import match_fillers_from_words, transcribe_words
from src.autocut_features import (
    detect_profanity,
    detect_repeated_takes,
    find_viral_clips,
    generate_ass,
    generate_chapters,
    generate_edl,
    generate_fcpxml,
    generate_srt,
    generate_vtt,
    remap_words_to_cleaned,
)
from src.ffmpeg_utils import (
    ASPECT_DIMENSIONS,
    OUTPUT_AUDIO_FORMATS,
    OUTPUT_VIDEO_FORMATS,
    MediaError,
    export_cleaned_media,
    export_viral_clip,
    extract_mono_pcm,
    parse_resolution,
    probe_media,
)
from src.paths import get_sessions_dir

PRESETS: dict[str, dict[str, Any]] = {
    "podcast": {
        "silence_threshold_db": -45,
        "auto_threshold": True,
        "min_silence_ms": 700,
        "min_speech_ms": 250,
        "padding_before_ms": 150,
        "padding_after_ms": 200,
        "detect_breaths": True,
        "breath_sensitivity": 0.45,
        "detect_hesitations": False,
        "hesitation_sensitivity": 0.4,
        "padding_ms": 160,
        "crossfade_ms": 25,
    },
    "youtube": {
        "silence_threshold_db": -42,
        "auto_threshold": True,
        "min_silence_ms": 500,
        "min_speech_ms": 250,
        "padding_before_ms": 120,
        "padding_after_ms": 160,
        "detect_breaths": True,
        "breath_sensitivity": 0.50,
        "detect_hesitations": False,
        "hesitation_sensitivity": 0.45,
        "padding_ms": 130,
        "crossfade_ms": 20,
    },
    "lecture": {
        "silence_threshold_db": -46,
        "auto_threshold": True,
        "min_silence_ms": 850,
        "min_speech_ms": 300,
        "padding_before_ms": 160,
        "padding_after_ms": 220,
        "detect_breaths": True,
        "breath_sensitivity": 0.35,
        "detect_hesitations": False,
        "hesitation_sensitivity": 0.35,
        "padding_ms": 180,
        "crossfade_ms": 30,
    },
    "aggressive": {
        "silence_threshold_db": -38,
        "auto_threshold": False,
        "min_silence_ms": 350,
        "min_speech_ms": 200,
        "padding_before_ms": 80,
        "padding_after_ms": 120,
        "detect_breaths": True,
        "breath_sensitivity": 0.70,
        "detect_hesitations": True,
        "hesitation_sensitivity": 0.70,
        "padding_ms": 90,
        "crossfade_ms": 15,
    },
    "gentle": {
        "silence_threshold_db": -50,
        "auto_threshold": True,
        "min_silence_ms": 1000,
        "min_speech_ms": 200,
        "padding_before_ms": 180,
        "padding_after_ms": 250,
        "detect_breaths": False,
        "breath_sensitivity": 0.25,
        "detect_hesitations": False,
        "hesitation_sensitivity": 0.25,
        "padding_ms": 200,
        "crossfade_ms": 35,
    },
}

_TYPE_PRIORITY = {"manual": 5, "profanity": 4, "repeat": 3, "filler": 2, "breath": 1, "silence": 0}


@dataclass
class Session:
    id: str
    directory: Path
    original_filename: str
    input_path: Path
    wav_path: Path
    media_info: dict[str, Any]
    peaks: list[float] = field(default_factory=list)
    segments: list[dict[str, Any]] = field(default_factory=list)
    transcript_words: list[dict[str, Any]] = field(default_factory=list)
    kept_intervals: list[tuple[float, float]] = field(default_factory=list)
    chapters: dict[str, Any] = field(default_factory=lambda: {"chapters": [], "text": ""})
    viral_clips: list[dict[str, Any]] = field(default_factory=list)
    srt_content: str = ""
    vtt_content: str = "WEBVTT\n"
    edl_content: str = ""
    fcpxml_content: str = ""
    output_path: Path | None = None
    output_filename: str | None = None
    created_at: float = field(default_factory=time.time)
    last_accessed: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock)
    busy: bool = False


class SessionManager:
    """Thread-safe in-memory registry backed by temporary session directories."""

    def __init__(self, max_sessions: int = 12, ttl_seconds: int = 7200) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, Session] = {}
        self._jobs: dict[str, dict[str, Any]] = {}
        self.max_sessions = max_sessions
        self.ttl_seconds = ttl_seconds

    def cleanup_old(self) -> int:
        now = time.time()
        removed = 0
        to_delete: list[Session] = []
        with self._lock:
            expired = [
                sid for sid, sess in self._sessions.items()
                if not sess.busy and (now - sess.last_accessed) > self.ttl_seconds
            ]
            for sid in expired:
                to_delete.append(self._sessions.pop(sid))

            if len(self._sessions) > self.max_sessions:
                candidates = sorted(
                    (s for s in self._sessions.values() if not s.busy),
                    key=lambda s: s.last_accessed,
                )
                overflow = len(self._sessions) - self.max_sessions
                for sess in candidates[:overflow]:
                    self._sessions.pop(sess.id, None)
                    to_delete.append(sess)

        for sess in to_delete:
            try:
                if sess.directory.exists():
                    shutil.rmtree(sess.directory, ignore_errors=True)
                removed += 1
            except Exception:
                pass
        return removed

    def create_session(self, original_filename: str, temp_upload_path: Path) -> Session:
        self.cleanup_old()
        sid = uuid.uuid4().hex[:12]
        sess_dir = get_sessions_dir() / sid
        sess_dir.mkdir(parents=True, exist_ok=True)
        ext = Path(original_filename).suffix.lower() or ".bin"
        input_path = sess_dir / f"input{ext}"
        wav_path = sess_dir / "analysis.wav"

        shutil.move(str(temp_upload_path), str(input_path))
        try:
            media_info = probe_media(input_path)
            extract_mono_pcm(input_path, wav_path, sample_rate=16000)
        except Exception:
            shutil.rmtree(sess_dir, ignore_errors=True)
            raise

        sess = Session(
            id=sid,
            directory=sess_dir,
            original_filename=original_filename,
            input_path=input_path,
            wav_path=wav_path,
            media_info=media_info,
        )
        with self._lock:
            self._sessions[sid] = sess
        return sess

    def get(self, session_id: str) -> Session | None:
        with self._lock:
            sess = self._sessions.get(session_id)
            if sess:
                sess.last_accessed = time.time()
            return sess

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def _update_job(self, job_id: str, **updates: Any) -> None:
        with self._lock:
            if job_id in self._jobs:
                self._jobs[job_id].update(updates)

    def create_job(self, session_id: str) -> str:
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            # Prune finished jobs so long sessions do not retain duplicate transcripts in RAM
            if len(self._jobs) > 40:
                finished = [k for k, v in self._jobs.items() if v.get("state") in {"done", "error"}]
                keep_finished = max(0, len(finished) - 25)
                for k in finished[:keep_finished]:
                    self._jobs.pop(k, None)
            self._jobs[job_id] = {
                "job_id": job_id,
                "session_id": session_id,
                "state": "queued",
                "progress": 0,
                "stage": "queued",
                "stats": None,
                "error_code": None,
                "error_detail": "",
            }
        return job_id

    def estimate_threshold(self, sess: Session) -> dict[str, Any]:
        """Estimate optimal dB threshold using Silero VAD / Otsu bimodal analysis."""
        return estimate_optimal_threshold(sess.wav_path)

    def _acquire_session_busy(self, sess: Session) -> bool:
        with self._lock:
            if not sess.lock.acquire(blocking=False):
                return False
            sess.busy = True
            return True

    def analyze(self, sess: Session, options: dict[str, Any]) -> dict[str, Any]:
        """Run analysis synchronously (used by tests and the legacy API path)."""
        if not self._acquire_session_busy(sess):
            raise MediaError("BUSY", "Session is already being analyzed or processed.")
        try:
            return self._analyze_impl(sess, options)
        finally:
            sess.busy = False
            sess.lock.release()

    def start_analyze(self, sess: Session, options: dict[str, Any]) -> str:
        """Run analysis on a background thread with progress reporting (long recordings)."""
        if not self._acquire_session_busy(sess):
            raise MediaError("BUSY", "Session is already being analyzed or processed.")
        job_id = self.create_job(sess.id)

        def _cb(pct: int, stage: str) -> None:
            self._update_job(job_id, progress=int(pct), stage=stage)

        def _worker() -> None:
            try:
                self._update_job(job_id, state="running", progress=2, stage="acoustic")
                result = self._analyze_impl(sess, options, on_progress=_cb)
                self._update_job(job_id, state="done", progress=100, stage="done", result=result)
            except MediaError as exc:
                self._update_job(job_id, state="error", progress=0, stage="error", error_code=exc.code, error_detail=exc.detail)
            except Exception as exc:
                self._update_job(job_id, state="error", progress=0, stage="error", error_code="ANALYZE_FAILED", error_detail=str(exc)[:400])
            finally:
                sess.busy = False
                sess.lock.release()

        threading.Thread(target=_worker, daemon=True).start()
        return job_id

    def _analyze_impl(
        self,
        sess: Session,
        options: dict[str, Any],
        on_progress: Callable[[int, str], None] | None = None,
    ) -> dict[str, Any]:
        """Run acoustic + single-pass AI analysis (fillers, repeats, profanity, chapters, viral clips)."""

        def report(pct: int, stage: str) -> None:
            if on_progress is not None:
                on_progress(pct, stage)

        duration = float(sess.media_info["duration"])
        min_silence_ms = float(options.get("min_silence_ms", 700.0))
        acoustic = run_acoustic_analysis(
            sess.wav_path,
            duration=duration,
            silence_threshold_db=float(options.get("silence_threshold_db", -45.0)),
            min_silence_ms=min_silence_ms,
            min_speech_ms=float(options.get("min_speech_ms", 250.0)),
            padding_before_ms=float(options.get("padding_before_ms", 150.0)),
            padding_after_ms=float(options.get("padding_after_ms", 200.0)),
            use_vad=bool(options.get("use_vad", True)),
            detect_breaths=bool(options.get("detect_breaths", True)),
            breath_sensitivity=float(options.get("breath_sensitivity", 0.45)),
            detect_hesitations=bool(options.get("detect_hesitations", False)),
            hesitation_sensitivity=float(options.get("hesitation_sensitivity", 0.4)),
            auto_threshold=bool(options.get("auto_threshold", True)),
        )

        acoustic_segments = list(acoustic["segments"])
        ai_segments: list[dict[str, Any]] = []
        ai_info: dict[str, Any] = {"used": False, "reason": "DISABLED"}
        words: list[dict[str, Any]] = []
        report(15, "acoustic_done")

        if bool(options.get("use_ai", False)):
            report(16, "loading_model")
            words, ai_info = transcribe_words(
                sess.wav_path,
                duration=duration,
                model_size=str(options.get("ai_model", "base")),
                language=str(options.get("ai_language", "auto")),
                on_progress=lambda frac: report(16 + int(frac * 78), "transcribing"),
                on_stage=lambda st: report(16, st),
            )
            if ai_info.get("used"):
                raw_custom = str(options.get("custom_fillers", "") or "")
                custom_list = [w.strip() for w in raw_custom.replace(";", ",").split(",") if w.strip()]
                filler_segs = match_fillers_from_words(words, custom_fillers=custom_list)
                tail_fillers = detect_trailing_steady_fillers(
                    sess.wav_path,
                    words,
                    acoustic.get("vad_segments") or [],
                    effective_silence_db=float(acoustic.get("effective_silence_db", -45.0)),
                )
                for tf in tail_fillers:
                    if not any(
                        tf["start"] <= f["end"] + 0.05 and tf["end"] >= f["start"] - 0.05
                        for f in filler_segs
                    ):
                        filler_segs.append(tf)
                ai_segments.extend(filler_segs)
                ai_info["filler_count"] = len(filler_segs)

                if bool(options.get("detect_repeats", True)):
                    ref_script = str(options.get("reference_script", "") or "")
                    rep_segs = detect_repeated_takes(words, reference_script=ref_script)
                    ai_segments.extend(rep_segs)
                    ai_info["repeat_count"] = len(rep_segs)

                if bool(options.get("detect_profanity", False)):
                    raw_prof = str(options.get("custom_profanity", "") or "")
                    custom_prof = [w.strip() for w in raw_prof.replace(";", ",").split(",") if w.strip()]
                    prof_segs = detect_profanity(words, custom_words=custom_prof)
                    ai_segments.extend(prof_segs)
                    ai_info["profanity_count"] = len(prof_segs)

                # Speech-protection guard: clamp acoustic cuts away from spoken words
                # Only exclude words inside ENABLED AI segments so unconfirmed repeats stay protected
                excluded_intervals = [
                    (float(s["start"]), float(s["end"]))
                    for s in ai_segments
                    if s.get("enabled", True)
                ]
                acoustic_segments = protect_speech_segments(
                    acoustic_segments,
                    words,
                    excluded_word_intervals=excluded_intervals,
                    min_silence_sec=max(0.15, min_silence_ms / 1000.0),
                    guard_margin=0.12,
                )

        all_segments = acoustic_segments + ai_segments
        report(95, "merging")

        merged = merge_detected_segments(all_segments)
        sess.peaks = acoustic["peaks"]
        sess.segments = merged
        sess.transcript_words = words

        # Generate initial chapters, viral clips, subtitles, and NLE exports
        sess.chapters = generate_chapters(words, total_duration=duration)
        sess.viral_clips = find_viral_clips(words, acoustic["peaks"], total_duration=duration)
        sess.srt_content = generate_srt(words)
        sess.vtt_content = generate_vtt(words)

        counts = {"silence": 0, "breath": 0, "filler": 0, "repeat": 0, "profanity": 0, "manual": 0}
        for s in merged:
            t = s.get("type", "silence")
            counts[t] = counts.get(t, 0) + 1

        return {
            "session_id": sess.id,
            "duration": duration,
            "peaks": acoustic["peaks"],
            "segments": merged,
            "counts": counts,
            "ai_info": ai_info,
            "acoustic_info": {
                "effective_silence_db": acoustic.get("effective_silence_db"),
                "noise_floor_db": acoustic.get("noise_floor_db"),
                "vad_used": bool(acoustic.get("vad_used", False)),
            },
            "transcript_words": [
                {"word": w["word"], "start": w["start"], "end": w["end"]}
                for w in words
            ],
            "chapters": sess.chapters,
            "viral_clips": sess.viral_clips,
            "has_captions": bool(words),
        }

    def start_export(self, sess: Session, options: dict[str, Any]) -> str:
        """Launch FFmpeg export with AutoCut features on a background thread."""
        if not self._acquire_session_busy(sess):
            raise MediaError("BUSY", "Session is already being processed.")

        job_id = self.create_job(sess.id)

        def _worker() -> None:
            ass_path: Path | None = None
            try:
                self._update_job(job_id, state="running", progress=10, stage="preparing")
                mode = str(options.get("mode", "cut")).lower()
                if mode not in {"cut", "mute"}:
                    mode = "cut"

                has_video = bool(sess.media_info.get("has_video", False))
                default_fmt = "mp4" if has_video else "mp3"
                out_fmt = str(options.get("output_format", default_fmt)).lower().lstrip(".")
                if has_video and out_fmt not in OUTPUT_VIDEO_FORMATS and out_fmt not in OUTPUT_AUDIO_FORMATS:
                    out_fmt = default_fmt
                elif not has_video and out_fmt not in OUTPUT_AUDIO_FORMATS:
                    out_fmt = default_fmt

                orig_stem = Path(sess.original_filename).stem or "output"
                output_filename = f"{orig_stem}_clean.{out_fmt}"
                output_path = sess.directory / f"output.{out_fmt}"
                if output_path.exists():
                    try:
                        output_path.unlink()
                    except Exception:
                        pass

                raw_segments = options.get("segments")
                if isinstance(raw_segments, list):
                    dur_total = float(sess.media_info["duration"])
                    sanitized: list[dict[str, Any]] = []
                    for item in raw_segments:
                        if not isinstance(item, dict):
                            continue
                        try:
                            st = max(0.0, min(dur_total, float(item.get("start", 0.0))))
                            en = max(0.0, min(dur_total, float(item.get("end", 0.0))))
                        except (TypeError, ValueError):
                            continue
                        if en - st < 0.04:
                            continue
                        stype = str(item.get("type", "silence"))
                        ssrc = str(item.get("source", "acoustic"))
                        is_manual = stype == "manual" or ssrc == "manual"
                        clean_seg = dict(item)
                        clean_seg["start"] = round(st, 3)
                        clean_seg["end"] = round(en, 3)
                        clean_seg["type"] = stype
                        clean_seg["label"] = str(item.get("label", stype))
                        clean_seg["source"] = ssrc
                        clean_seg["enabled"] = bool(item.get("enabled", True))
                        clean_seg["pre_padded"] = True if is_manual else bool(item.get("pre_padded", False))
                        sanitized.append(clean_seg)
                    all_segments = sanitized
                    sess.segments = sanitized
                else:
                    all_segments = sess.segments

                profanity_mode = str(options.get("profanity_mode", "bleep")).lower()
                if profanity_mode not in {"bleep", "mute", "cut"}:
                    profanity_mode = "bleep"

                prof_segs = [s for s in all_segments if s.get("type") == "profanity" and s.get("enabled", True)]
                non_prof_segs = [s for s in all_segments if s.get("type") != "profanity"]

                aspect_ratio = str(options.get("aspect_ratio", "original"))
                resize_mode = str(options.get("resize_mode", "crop")).lower()
                if resize_mode not in {"crop", "blur"}:
                    resize_mode = "crop"
                auto_zoom = bool(options.get("auto_zoom", False))
                zoom_factor = float(options.get("zoom_factor", 1.15))
                audio_polish = bool(options.get("audio_polish", False))
                denoise = bool(options.get("denoise", False))
                denoise_strength = float(options.get("denoise_strength", 0.5))
                declick = bool(options.get("declick", False))
                burn_captions = bool(options.get("burn_captions", False))
                caption_style = str(options.get("caption_style", "social")).lower()

                # Precompute kept intervals for accurate caption/EDL remapping
                from src.ffmpeg_utils import compute_keep_intervals

                cut_candidates = list(non_prof_segs) + (prof_segs if profanity_mode == "cut" else [])
                padding_val = float(options.get("padding_ms", 160.0))
                kept_est, _ = compute_keep_intervals(
                    cut_candidates,
                    duration=float(sess.media_info["duration"]),
                    padding_ms=padding_val,
                    min_keep_gap_ms=60.0,
                )

                remapped_words = remap_words_to_cleaned(sess.transcript_words, kept_est, mode=mode)
                sess.srt_content = generate_srt(remapped_words)
                sess.vtt_content = generate_vtt(remapped_words)

                if burn_captions and has_video and out_fmt in OUTPUT_VIDEO_FORMATS and remapped_words:
                    tw, th = ASPECT_DIMENSIONS[aspect_ratio] if aspect_ratio in ASPECT_DIMENSIONS else parse_resolution(sess.media_info.get("resolution"))
                    ass_text = generate_ass(remapped_words, style=caption_style, video_w=tw, video_h=th)
                    if ass_text:
                        ass_path = sess.directory / "captions.ass"
                        ass_path.write_text(ass_text, encoding="utf-8")

                def _cb(pct: int, stage: str) -> None:
                    self._update_job(job_id, progress=pct, stage=stage)

                stats = export_cleaned_media(
                    input_path=sess.input_path,
                    output_path=output_path,
                    media_info=sess.media_info,
                    segments=non_prof_segs,
                    mode=mode,
                    padding_ms=padding_val,
                    crossfade_ms=float(options.get("crossfade_ms", 25.0)),
                    mute_gain=float(options.get("mute_gain", 0.0)),
                    profanity_segments=prof_segs,
                    profanity_mode=profanity_mode,
                    auto_zoom=auto_zoom,
                    zoom_factor=zoom_factor,
                    aspect_ratio=aspect_ratio,
                    resize_mode=resize_mode,
                    audio_polish=audio_polish,
                    denoise=denoise,
                    denoise_strength=denoise_strength,
                    declick=declick,
                    ass_path=ass_path,
                    on_progress=_cb,
                )

                kept_final = stats.pop("kept_intervals", kept_est)
                stats["output_format"] = out_fmt
                if not kept_final:
                    kept_final = [(0.0, float(sess.media_info["duration"]))]
                sess.kept_intervals = kept_final
                sess.edl_content = generate_edl(kept_final, title=orig_stem)
                sess.fcpxml_content = generate_fcpxml(kept_final, sess.original_filename, float(sess.media_info["duration"]))
                sess.chapters = generate_chapters(remapped_words, total_duration=float(stats["cleaned_duration"]))
                sess.output_path = output_path
                sess.output_filename = output_filename

                self._update_job(
                    job_id,
                    state="done",
                    progress=100,
                    stage="done",
                    stats=stats,
                    output_filename=output_filename,
                    chapters=sess.chapters,
                    has_captions=bool(sess.srt_content),
                )
            except MediaError as exc:
                self._update_job(
                    job_id,
                    state="error",
                    progress=0,
                    stage="error",
                    error_code=exc.code,
                    error_detail=exc.detail,
                )
            except Exception as exc:
                self._update_job(
                    job_id,
                    state="error",
                    progress=0,
                    stage="error",
                    error_code="EXPORT_FAILED",
                    error_detail=str(exc)[:400],
                )
            finally:
                if ass_path and ass_path.exists():
                    try:
                        ass_path.unlink()
                    except Exception:
                        pass
                sess.busy = False
                sess.lock.release()

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        return job_id

    def export_clip(self, sess: Session, options: dict[str, Any]) -> dict[str, Any]:
        """Export a standalone viral highlight clip synchronously (short duration)."""
        if not self._acquire_session_busy(sess):
            raise MediaError("BUSY", "Session is already being processed.")
        ass_path: Path | None = None
        try:
            start = float(options.get("start", 0.0))
            end = float(options.get("end", min(float(sess.media_info["duration"]), start + 15.0)))
            aspect_ratio = str(options.get("aspect_ratio", "9:16"))
            resize_mode = str(options.get("resize_mode", "crop"))
            burn_captions = bool(options.get("burn_captions", False))
            caption_style = str(options.get("caption_style", "social"))
            has_video = bool(sess.media_info.get("has_video", False))
            ext = "mp4" if has_video else "mp3"
            clip_name = f"clip_{int(round(start * 10))}_{int(round(end * 10))}.{ext}"
            clip_path = sess.directory / clip_name

            if burn_captions and has_video and sess.transcript_words:
                clip_words = [
                    {
                        "word": w["word"],
                        "norm": w.get("norm", ""),
                        "start": max(0.0, float(w["start"]) - start),
                        "end": max(0.05, float(w["end"]) - start),
                        "probability": w.get("probability", 0.8),
                    }
                    for w in sess.transcript_words
                    if float(w["end"]) >= start and float(w["start"]) <= end
                ]
                if clip_words:
                    tw, th = ASPECT_DIMENSIONS[aspect_ratio] if aspect_ratio in ASPECT_DIMENSIONS else parse_resolution(sess.media_info.get("resolution"))
                    ass_text = generate_ass(clip_words, style=caption_style, video_w=tw, video_h=th)
                    if ass_text:
                        ass_path = sess.directory / f"{clip_name}.ass"
                        ass_path.write_text(ass_text, encoding="utf-8")

            result = export_viral_clip(
                input_path=sess.input_path,
                output_path=clip_path,
                media_info=sess.media_info,
                start=start,
                end=end,
                aspect_ratio=aspect_ratio,
                resize_mode=resize_mode,
                ass_path=ass_path,
            )
            result["download_url"] = f"/api/download-clip/{sess.id}/{clip_name}"
            return result
        finally:
            if ass_path and ass_path.exists():
                try:
                    ass_path.unlink()
                except Exception:
                    pass
            sess.busy = False
            sess.lock.release()


def _merge_raw_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if not intervals:
        return []
    ordered = sorted(intervals, key=lambda x: x[0])
    merged = [ordered[0]]
    for s, e in ordered[1:]:
        ps, pe = merged[-1]
        if s <= pe:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def _subtract_intervals(base: tuple[float, float], blocks: list[tuple[float, float]]) -> list[tuple[float, float]]:
    bs, be = base
    pieces: list[tuple[float, float]] = [(bs, be)]
    for qs, qe in blocks:
        next_pieces: list[tuple[float, float]] = []
        for ps, pe in pieces:
            if qe <= ps or qs >= pe:
                next_pieces.append((ps, pe))
            else:
                if qs > ps:
                    next_pieces.append((ps, qs))
                if qe < pe:
                    next_pieces.append((qe, pe))
        pieces = next_pieces
        if not pieces:
            break
    return pieces


def protect_speech_segments(
    acoustic_segments: list[dict[str, Any]],
    words: list[dict[str, Any]],
    excluded_word_intervals: list[tuple[float, float]] | None = None,
    min_silence_sec: float = 0.5,
    guard_margin: float = 0.12,
) -> list[dict[str, Any]]:
    """Trim/drop acoustic segments that overlap normal spoken Whisper words."""
    if not words:
        return acoustic_segments

    excluded = excluded_word_intervals or []
    protected_raw: list[tuple[float, float]] = []
    for w in words:
        ws = float(w["start"])
        we = float(w["end"])
        # Skip protection if word lies squarely inside an AI-flagged filler/repeat/profanity
        mid = (ws + we) * 0.5
        if any(es <= mid <= ee for es, ee in excluded):
            continue
        protected_raw.append((max(0.0, ws - guard_margin), we + guard_margin))

    protected = _merge_raw_intervals(protected_raw)
    result: list[dict[str, Any]] = []

    for seg in acoustic_segments:
        stype = str(seg.get("type", "silence"))
        # Drop heuristic acoustic hesitations when AI speech engine succeeded
        if stype == "filler" and seg.get("source") == "acoustic":
            continue

        min_keep = max(0.15, min_silence_sec) if stype == "silence" else 0.14
        sub_ranges = _subtract_intervals((float(seg["start"]), float(seg["end"])), protected)
        for rs, re_ in sub_ranges:
            if re_ - rs >= min_keep:
                cloned = dict(seg)
                cloned["start"] = round(rs, 3)
                cloned["end"] = round(re_, 3)
                result.append(cloned)

    return result


def merge_detected_segments(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort and deduplicate overlapping segments (profanity > repeat > filler > breath > silence)."""
    valid: list[dict[str, Any]] = []
    for s in segments:
        start = float(s.get("start", 0.0))
        end = float(s.get("end", 0.0))
        if end - start >= 0.05:
            valid.append(dict(s))

    valid.sort(key=lambda x: (float(x["start"]), -_TYPE_PRIORITY.get(str(x.get("type")), 0)))

    # Track the last merged segment per (is_profanity, enabled, pre_padded) bucket so:
    # - profanity never merges with non-profanity (avoids bleeping adjacent silence)
    # - enabled=False never merges with enabled=True (avoids auto-enabling unconfirmed repeats)
    # - pre_padded=True never merges with unpadded segments (avoids losing pre_padded or double-padding)
    # - interleaved silence -> profanity -> silence still merges overlapping silences properly
    merged: list[dict[str, Any]] = []
    last_by_bucket: dict[tuple[bool, bool, bool], dict[str, Any]] = {}
    for seg in valid:
        curr_type = str(seg.get("type"))
        curr_enabled = bool(seg.get("enabled", True))
        curr_pre_padded = bool(seg.get("pre_padded", False))
        bucket = (curr_type == "profanity", curr_enabled, curr_pre_padded)
        prev = last_by_bucket.get(bucket)

        if prev is not None and float(seg["start"]) <= float(prev["end"]) + 0.04:
            prev_type = str(prev.get("type"))
            p_prev = _TYPE_PRIORITY.get(prev_type, 0)
            p_curr = _TYPE_PRIORITY.get(curr_type, 0)
            if p_curr > p_prev or (p_curr == p_prev and seg.get("source") == "ai" and prev.get("source") != "ai"):
                prev["type"] = seg["type"]
                prev["label"] = seg["label"]
                prev["source"] = seg["source"]
                prev["confidence"] = max(float(prev.get("confidence", 0.5)), float(seg.get("confidence", 0.5)))
            prev["end"] = round(max(float(prev["end"]), float(seg["end"])), 3)
        else:
            merged.append(seg)
            last_by_bucket[bucket] = seg

    merged.sort(key=lambda x: (float(x["start"]), -_TYPE_PRIORITY.get(str(x.get("type")), 0)))

    for idx, seg in enumerate(merged):
        seg["id"] = f"seg_{idx + 1}"
        seg.setdefault("enabled", True)
    return merged
