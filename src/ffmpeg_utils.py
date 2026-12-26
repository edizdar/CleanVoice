"""FFmpeg wrapper for media probing, extraction, jump-cut/mute, AutoZoom, AutoResize, Bleep, and Captions."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

try:
    import imageio_ffmpeg  # type: ignore
except Exception:
    imageio_ffmpeg = None


SUPPORTED_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"}
SUPPORTED_VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".m4v"}
SUPPORTED_EXTS = SUPPORTED_AUDIO_EXTS | SUPPORTED_VIDEO_EXTS
OUTPUT_AUDIO_FORMATS = {"wav", "mp3", "m4a", "flac", "ogg"}
OUTPUT_VIDEO_FORMATS = {"mp4", "mkv", "mov", "webm"}

ASPECT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "9:16": (720, 1280),
    "1:1": (720, 720),
    "4:5": (720, 900),
}


class MediaError(Exception):
    """Domain error carrying a localized error code."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def _subprocess_flags() -> int:
    if os.name == "nt":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def get_ffmpeg_exe() -> str | None:
    """Locate a working ffmpeg executable (system PATH first, then bundled imageio-ffmpeg)."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        try:
            proc = subprocess.run(
                [system_ffmpeg, "-version"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=8,
                creationflags=_subprocess_flags(),
            )
            if proc.returncode == 0:
                return system_ffmpeg
        except Exception:
            pass

    if imageio_ffmpeg is not None:
        try:
            bundled = imageio_ffmpeg.get_ffmpeg_exe()
            if bundled and Path(bundled).exists():
                return str(bundled)
        except Exception:
            pass

    return None


def _run_ffmpeg(args: list[str], timeout: int = 600) -> subprocess.CompletedProcess[str]:
    ffmpeg = get_ffmpeg_exe()
    if not ffmpeg:
        raise MediaError("FFMPEG_NOT_FOUND", "FFmpeg executable not found.")
    cmd = [ffmpeg, *args]
    return subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=_subprocess_flags(),
    )


def probe_media(file_path: Path) -> dict[str, Any]:
    """Probe media file using `ffmpeg -i` without requiring ffprobe.exe."""
    if not file_path.exists() or file_path.stat().st_size == 0:
        raise MediaError("EMPTY_OR_MISSING_FILE", "File is empty or missing.")

    proc = _run_ffmpeg(["-hide_banner", "-i", str(file_path)], timeout=30)
    info = proc.stderr or ""

    dur_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", info)
    if not dur_match:
        raise MediaError("INVALID_MEDIA", f"Could not read media duration. {info[:300]}")

    hours = int(dur_match.group(1))
    minutes = int(dur_match.group(2))
    seconds = float(dur_match.group(3))
    duration = hours * 3600.0 + minutes * 60.0 + seconds
    if duration <= 0.05:
        raise MediaError("INVALID_MEDIA", "Media duration is too short or zero.")

    has_audio = bool(re.search(r"Stream\s+#\d+:\d+.*?:\s*Audio:", info))
    has_video = bool(re.search(r"Stream\s+#\d+:\d+.*?:\s*Video:", info))

    if has_video:
        video_lines = re.findall(r"Stream\s+#\d+:\d+.*?:\s*Video:.*", info)
        real_video = any(
            "attached pic" not in line.lower() and ("mjpeg" not in line.lower() or "fps" in line.lower())
            for line in video_lines
        )
        if not real_video and file_path.suffix.lower() in SUPPORTED_AUDIO_EXTS:
            has_video = False

    if not has_audio:
        raise MediaError("NO_AUDIO_STREAM", "No audio stream found in file.")

    sr_match = re.search(r"Audio:.*?(\d+)\s*Hz", info)
    sample_rate = int(sr_match.group(1)) if sr_match else 44100

    ch_match = re.search(r"Audio:.*?(mono|stereo|5\.1|7\.1|\d+\s*channels)", info, re.IGNORECASE)
    channels_str = ch_match.group(1).lower() if ch_match else "stereo"
    channels = 1 if "mono" in channels_str else (2 if "stereo" in channels_str else 2)

    res_match = re.search(r"Video:.*?(\d{2,5}x\d{2,5})", info) if has_video else None
    resolution = res_match.group(1) if res_match else None

    return {
        "duration": round(duration, 4),
        "has_audio": has_audio,
        "has_video": has_video,
        "sample_rate": sample_rate,
        "channels": channels,
        "resolution": resolution,
        "file_size": file_path.stat().st_size,
    }


def parse_resolution(resolution: str | None) -> tuple[int, int]:
    """Parse '1280x720' into even (width, height), defaulting to (1280, 720)."""
    if resolution and "x" in resolution:
        parts = resolution.lower().split("x", 1)
        try:
            w = max(160, (int(parts[0]) // 2) * 2)
            h = max(160, (int(parts[1]) // 2) * 2)
            return w, h
        except ValueError:
            pass
    return 1280, 720


def extract_mono_pcm(file_path: Path, out_wav: Path, sample_rate: int = 16000) -> Path:
    """Extract mono 16-bit PCM WAV for analysis."""
    proc = _run_ffmpeg(
        [
            "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(file_path),
            "-vn", "-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_s16le",
            str(out_wav),
        ],
        timeout=300,
    )
    if proc.returncode != 0 or not out_wav.exists() or out_wav.stat().st_size <= 44:
        raise MediaError("AUDIO_EXTRACT_FAILED", proc.stderr[:400])
    return out_wav


def merge_intervals(intervals: list[tuple[float, float]], duration: float, min_gap: float = 0.0) -> list[tuple[float, float]]:
    """Sort, clamp, and merge overlapping or very close intervals."""
    cleaned: list[tuple[float, float]] = []
    for s, e in intervals:
        s_clamped = max(0.0, min(duration, float(s)))
        e_clamped = max(0.0, min(duration, float(e)))
        if e_clamped - s_clamped > 0.01:
            cleaned.append((s_clamped, e_clamped))
    if not cleaned:
        return []
    cleaned.sort(key=lambda x: x[0])
    merged = [cleaned[0]]
    for s, e in cleaned[1:]:
        prev_s, prev_e = merged[-1]
        if s <= prev_e + min_gap:
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))
    return merged


def compute_keep_intervals(
    remove_segments: list[dict[str, Any]],
    duration: float,
    padding_ms: float = 80.0,
    min_keep_gap_ms: float = 60.0,
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Compute (kept_intervals, effective_removed_intervals) after applying padding."""
    pad = max(0.0, float(padding_ms)) / 1000.0
    # AI word-level segments already have accurate edges; pre_padded silence segments are WYSIWYG.
    # Breaths are short (>= 0.14s) and must not be silently dropped by large speech padding.
    ai_pad = min(pad, 0.02)
    breath_pad = min(pad, 0.03)
    raw_remove: list[tuple[float, float]] = []
    for seg in remove_segments:
        if not seg.get("enabled", True):
            continue
        seg_start = float(seg["start"])
        seg_end = float(seg["end"])
        if seg.get("pre_padded", False) or seg.get("source") == "manual" or seg.get("type") == "manual":
            seg_pad = 0.0
        elif seg.get("type") == "breath":
            seg_pad = breath_pad
        elif seg.get("source") == "ai":
            seg_pad = ai_pad
        else:
            seg_pad = pad
        eff_s = seg_start + seg_pad
        eff_e = seg_end - seg_pad
        if eff_e - eff_s >= 0.04:
            raw_remove.append((eff_s, eff_e))

    removed = merge_intervals(raw_remove, duration, min_gap=min_keep_gap_ms / 1000.0)
    if not removed:
        return [(0.0, duration)], []

    kept: list[tuple[float, float]] = []
    cursor = 0.0
    for rs, re_ in removed:
        if rs - cursor >= 0.05:
            kept.append((cursor, rs))
        cursor = max(cursor, re_)
    if duration - cursor >= 0.05:
        kept.append((cursor, duration))

    return kept, removed


def remap_intervals_to_output(
    target_segments: list[dict[str, Any]],
    kept_intervals: list[tuple[float, float]],
    mode: str = "cut",
) -> list[tuple[float, float]]:
    """Map profanity/event intervals onto the final output timeline."""
    enabled = [(float(s["start"]), float(s["end"])) for s in target_segments if s.get("enabled", True)]
    if not enabled:
        return []
    if mode != "cut" or not kept_intervals:
        return sorted(enabled)

    offsets: list[tuple[float, float, float]] = []
    acc = 0.0
    for ks, ke in kept_intervals:
        offsets.append((ks, ke, acc))
        acc += max(0.0, ke - ks)

    remapped: list[tuple[float, float]] = []
    for s, e in enabled:
        for ks, ke, base in offsets:
            ov_s = max(s, ks)
            ov_e = min(e, ke)
            if ov_e - ov_s >= 0.03:
                remapped.append((base + (ov_s - ks), base + (ov_e - ks)))
    return remapped


def _audio_codec_args(out_ext: str) -> list[str]:
    ext = out_ext.lower().lstrip(".")
    if ext == "wav":
        return ["-c:a", "pcm_s16le"]
    if ext == "mp3":
        return ["-c:a", "libmp3lame", "-b:a", "192k"]
    if ext == "m4a":
        return ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    if ext == "flac":
        return ["-c:a", "flac"]
    if ext == "ogg":
        return ["-c:a", "libvorbis", "-q:a", "5"]
    return ["-c:a", "aac", "-b:a", "192k"]


def _video_codec_args(out_ext: str) -> list[str]:
    ext = out_ext.lower().lstrip(".")
    if ext == "webm":
        return ["-c:v", "libvpx-vp9", "-crf", "30", "-b:v", "0", "-c:a", "libopus", "-b:a", "128k"]
    if ext in {"mp4", "mov"}:
        return [
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
        ]
    return ["-c:v", "libx264", "-preset", "fast", "-crf", "20", "-c:a", "aac", "-b:a", "192k"]


def _escape_ass_path(path: Path) -> str:
    """Escape a Windows/POSIX path for FFmpeg's libass `ass='...'` filter option."""
    s = str(path.resolve()).replace("\\", "/")
    s = s.replace(":", r"\:")
    s = s.replace("'", r"'\\\''")
    return s


def _write_filter_script(content: str, work_dir: Path) -> Path:
    fd, path_str = tempfile.mkstemp(prefix="cv_filter_", suffix=".txt", dir=str(work_dir))
    os.close(fd)
    script_path = Path(path_str)
    script_path.write_text(content, encoding="utf-8", newline="\n")
    return script_path


def _append_resize_and_captions(
    filter_parts: list[str],
    in_label: str,
    out_label: str,
    aspect_ratio: str = "original",
    resize_mode: str = "crop",
    ass_path: Path | None = None,
) -> bool:
    """Append AutoResize and/or ASS caption burn-in filters. Returns True if any video filter added."""
    changed = False
    curr = in_label

    if aspect_ratio in ASPECT_DIMENSIONS:
        tw, th = ASPECT_DIMENSIONS[aspect_ratio]
        changed = True
        if resize_mode == "blur":
            bg_lbl = f"{out_label}_bg"
            fg_lbl = f"{out_label}_fg"
            s1 = f"{out_label}_s1"
            s2 = f"{out_label}_s2"
            rs_lbl = f"{out_label}_rs"
            filter_parts.append(f"[{curr}]split=2[{s1}][{s2}]")
            filter_parts.append(
                f"[{s1}]scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},boxblur=20:5[{bg_lbl}]"
            )
            filter_parts.append(
                f"[{s2}]scale={tw}:{th}:force_original_aspect_ratio=decrease[{fg_lbl}]"
            )
            filter_parts.append(f"[{bg_lbl}][{fg_lbl}]overlay=(W-w)/2:(H-h)/2,setsar=1[{rs_lbl}]")
            curr = rs_lbl
        else:
            rs_lbl = f"{out_label}_rs"
            filter_parts.append(
                f"[{curr}]scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},setsar=1[{rs_lbl}]"
            )
            curr = rs_lbl

    if ass_path is not None and ass_path.exists() and ass_path.stat().st_size > 10:
        changed = True
        esc = _escape_ass_path(ass_path)
        filter_parts.append(f"[{curr}]ass='{esc}'[{out_label}]")
    elif changed and curr != out_label:
        filter_parts.append(f"[{curr}]null[{out_label}]")

    return changed


def _volume_enable_chain(intervals: list[tuple[float, float]], gain: float, batch_size: int = 25) -> str:
    """Build chained volume filters with at most `batch_size` between() terms per expression."""
    if not intervals:
        return ""
    filters: list[str] = []
    for i in range(0, len(intervals), batch_size):
        batch = intervals[i : i + batch_size]
        expr = "+".join(f"between(t,{s:.4f},{e:.4f})" for s, e in batch)
        filters.append(f"volume=enable='{expr}':volume={gain:.4f}")
    return ",".join(filters)


def _complement_intervals(intervals: list[tuple[float, float]], total_duration: float) -> list[tuple[float, float]]:
    """Return sorted intervals in [0, total_duration] NOT covered by `intervals`."""
    merged = merge_intervals(intervals, duration=total_duration, min_gap=0.0)
    if not merged:
        return [(0.0, total_duration)] if total_duration > 0 else []
    comp: list[tuple[float, float]] = []
    cursor = 0.0
    for s, e in merged:
        if s - cursor > 0.005:
            comp.append((cursor, s))
        cursor = max(cursor, e)
    if total_duration - cursor > 0.005:
        comp.append((cursor, total_duration))
    return comp


def _append_audio_post(
    filter_parts: list[str],
    in_label: str,
    out_label: str,
    bleep_intervals: list[tuple[float, float]],
    mute_profanity_intervals: list[tuple[float, float]],
    audio_polish: bool = False,
    denoise: bool = False,
    denoise_strength: float = 0.5,
    declick: bool = False,
    out_duration: float = 0.0,
    sample_rate: int = 44100,
    channels: int = 2,
) -> bool:
    """Apply profanity bleep/mute, declick, background denoise, and optional loudness normalization."""
    curr = in_label
    changed = False

    if mute_profanity_intervals:
        chain = _volume_enable_chain(mute_profanity_intervals, 0.0, batch_size=25)
        next_lbl = f"{out_label}_mp"
        filter_parts.append(f"[{curr}]{chain}[{next_lbl}]")
        curr = next_lbl
        changed = True

    if bleep_intervals:
        dur = max(0.1, float(out_duration)) if out_duration > 0 else max(e for _, e in bleep_intervals) + 0.5
        sr = max(8000, int(sample_rate))
        layout = "mono" if int(channels) == 1 else "stereo"
        mute_chain = _volume_enable_chain(bleep_intervals, 0.0, batch_size=25)
        comp = _complement_intervals(bleep_intervals, total_duration=dur)
        beep_gate = _volume_enable_chain(comp, 0.0, batch_size=25)
        beep_fx = f"volume=0.28,{beep_gate}" if beep_gate else "volume=0.28"

        muted_lbl = f"{out_label}_bm"
        beep_lbl = f"{out_label}_bp"
        mixed_lbl = f"{out_label}_bx"
        filter_parts.append(f"[{curr}]{mute_chain}[{muted_lbl}]")
        filter_parts.append(
            f"sine=f=1000:r={sr}:d={dur:.4f},aformat=channel_layouts={layout},{beep_fx}[{beep_lbl}]"
        )
        filter_parts.append(
            f"[{muted_lbl}][{beep_lbl}]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[{mixed_lbl}]"
        )
        curr = mixed_lbl
        changed = True

    if declick:
        next_lbl = f"{out_label}_dc"
        filter_parts.append(f"[{curr}]adeclick[{next_lbl}]")
        curr = next_lbl
        changed = True

    if denoise:
        strength = max(0.0, min(1.0, float(denoise_strength)))
        nr = round(6.0 + strength * 22.0, 1)
        nf = round(-50.0 + strength * 25.0, 1)
        next_lbl = f"{out_label}_dn"
        filter_parts.append(f"[{curr}]afftdn=nr={nr}:nf={nf}:tn=1[{next_lbl}]")
        curr = next_lbl
        changed = True

    if audio_polish:
        sr = max(8000, int(sample_rate))
        next_lbl = f"{out_label}_pl"
        filter_parts.append(f"[{curr}]highpass=f=80,loudnorm=I=-14:TP=-1.5:LRA=11,aresample={sr}[{next_lbl}]")
        curr = next_lbl
        changed = True

    if changed and curr != out_label:
        filter_parts.append(f"[{curr}]anull[{out_label}]")
    return changed


def export_cleaned_media(
    input_path: Path,
    output_path: Path,
    media_info: dict[str, Any],
    segments: list[dict[str, Any]],
    mode: str = "cut",
    padding_ms: float = 80.0,
    crossfade_ms: float = 25.0,
    mute_gain: float = 0.0,
    profanity_segments: list[dict[str, Any]] | None = None,
    profanity_mode: str = "bleep",
    auto_zoom: bool = False,
    zoom_factor: float = 1.15,
    aspect_ratio: str = "original",
    resize_mode: str = "crop",
    audio_polish: bool = False,
    denoise: bool = False,
    denoise_strength: float = 0.5,
    declick: bool = False,
    ass_path: Path | None = None,
    on_progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """Export cleaned audio/video with optional AutoZoom, AutoResize, Bleep, Audio Polish, and Captions."""
    duration = float(media_info["duration"])
    has_video = bool(media_info.get("has_video", False))
    out_ext = output_path.suffix.lower().lstrip(".")
    is_video_output = has_video and out_ext in OUTPUT_VIDEO_FORMATS

    prof_segs = profanity_segments or []
    cut_candidates = list(segments)
    if profanity_mode == "cut" and prof_segs:
        cut_candidates.extend(prof_segs)

    if on_progress:
        on_progress(15, "preparing_filter")

    kept, effective_removed = compute_keep_intervals(
        cut_candidates,
        duration=duration,
        padding_ms=padding_ms,
        min_keep_gap_ms=60.0,
    )

    if mode == "cut" and not kept:
        raise MediaError("NO_REMAINING_AUDIO", "All audio would be removed with current selection.")

    remapped_prof = remap_intervals_to_output(prof_segs, kept, mode=mode)
    bleep_list = remapped_prof if profanity_mode == "bleep" else []
    mute_prof_list = remapped_prof if profanity_mode == "mute" else []

    need_video_post = is_video_output and (
        aspect_ratio in ASPECT_DIMENSIONS
        or (ass_path is not None and ass_path.exists() and ass_path.stat().st_size > 10)
    )
    need_audio_post = bool(bleep_list or mute_prof_list or audio_polish or denoise or declick)

    script_path: Path | None = None
    temp_files: list[Path] = []
    src_sr = int(media_info.get("sample_rate") or 44100)
    src_ch = int(media_info.get("channels") or 2)
    est_cut_dur = sum(ke - ks for ks, ke in kept)
    same_container = input_path.suffix.lower().lstrip(".") == out_ext
    try:
        # Case 1: Nothing to cut/mute and no post-filters -> clean remux/convert
        if not effective_removed and not need_video_post and not need_audio_post:
            if on_progress:
                on_progress(60, "encoding")
            if is_video_output:
                codec_args = _video_codec_args(out_ext) if not same_container else ["-c", "copy"]
                proc = _run_ffmpeg(["-y", "-hide_banner", "-loglevel", "error", "-i", str(input_path), *codec_args, str(output_path)])
            else:
                proc = _run_ffmpeg(["-y", "-hide_banner", "-loglevel", "error", "-i", str(input_path), "-vn", *_audio_codec_args(out_ext), str(output_path)])
            if proc.returncode != 0 or not output_path.exists():
                raise MediaError("EXPORT_FAILED", proc.stderr[:500])
            return {
                "original_duration": round(duration, 3),
                "cleaned_duration": round(duration, 3),
                "saved_seconds": 0.0,
                "saved_percent": 0.0,
                "removed_count": 0,
                "kept_segments": len(kept),
                "kept_intervals": kept,
                "mode": mode,
            }

        filter_parts: list[str] = []

        # Case 2: Mute / Attenuate mode (or no cuts but post-filters active)
        if mode == "mute" or not effective_removed:
            if effective_removed and mode == "mute":
                gain = max(0.0, min(0.5, float(mute_gain)))
                mute_chain = _volume_enable_chain(effective_removed, gain, batch_size=25)
                filter_parts.append(f"[0:a]{mute_chain}[basea]")
                a_curr = "basea"
            else:
                a_curr = "0:a"

            a_changed = _append_audio_post(
                filter_parts, a_curr, "outa",
                bleep_intervals=bleep_list,
                mute_profanity_intervals=mute_prof_list,
                audio_polish=audio_polish,
                denoise=denoise,
                denoise_strength=denoise_strength,
                declick=declick,
                out_duration=duration,
                sample_rate=src_sr,
                channels=src_ch,
            )
            final_a = "[outa]" if a_changed else (f"[{a_curr}]" if a_curr != "0:a" else "0:a")

            if is_video_output:
                v_changed = _append_resize_and_captions(
                    filter_parts, "0:v", "outv",
                    aspect_ratio=aspect_ratio,
                    resize_mode=resize_mode,
                    ass_path=ass_path,
                )
                map_args = ["-map", "[outv]" if v_changed else "0:v:0", "-map", final_a]
                if v_changed or not same_container:
                    map_args.extend(_video_codec_args(out_ext))
                else:
                    if out_ext == "webm":
                        map_args.extend(["-c:v", "copy", "-c:a", "libopus", "-b:a", "128k"])
                    else:
                        map_args.extend(["-c:v", "copy", "-c:a", "aac", "-b:a", "192k"])
                        if out_ext in {"mp4", "mov"}:
                            map_args.extend(["-movflags", "+faststart"])
            else:
                map_args = ["-map", final_a, "-vn", *_audio_codec_args(out_ext)]

            script_path = _write_filter_script(";\n".join(filter_parts), output_path.parent) if filter_parts else None
            if on_progress:
                on_progress(50, "encoding")

            args = ["-y", "-hide_banner", "-loglevel", "error", "-i", str(input_path)]
            if script_path:
                args.extend(["-/filter_complex", str(script_path)])
            args.extend([*map_args, str(output_path)])

            proc = _run_ffmpeg(args, timeout=900)
            if proc.returncode != 0 or not output_path.exists():
                raise MediaError("EXPORT_FAILED", proc.stderr[:500])

            muted_total = sum(e - s for s, e in effective_removed) if mode == "mute" else 0.0
            return {
                "original_duration": round(duration, 3),
                "cleaned_duration": round(duration, 3),
                "muted_seconds": round(muted_total, 3),
                "saved_seconds": round(muted_total, 3),
                "saved_percent": round((muted_total / duration) * 100.0, 1) if duration > 0 else 0.0,
                "removed_count": len(effective_removed),
                "kept_segments": len(kept),
                "kept_intervals": kept,
                "mode": mode,
            }

        # Case 3: Jump Cut (Trim & Concat) mode
        # Cap micro-fade at 12ms so seams stay click-free without audible volume dips
        fade_sec = max(0.0, min(0.012, float(crossfade_ms) / 1000.0))
        src_w, src_h = parse_resolution(media_info.get("resolution"))
        zf = max(1.05, min(1.4, float(zoom_factor)))

        # Case 3a: Batched chunked cut for long videos (> 25 kept segments)
        if len(kept) > 25:
            chunk_size = 20
            chunk_files: list[Path] = []
            total_batches = (len(kept) + chunk_size - 1) // chunk_size
            global_idx = 0

            for b_idx in range(total_batches):
                batch = kept[b_idx * chunk_size : (b_idx + 1) * chunk_size]
                seek = max(0.0, batch[0][0] - 3.0)
                c_parts: list[str] = []
                c_inputs: list[str] = []

                for local_idx, (ks, ke) in enumerate(batch):
                    seg_len = max(0.02, ke - ks)
                    local_fade = min(fade_sec, seg_len * 0.25)
                    afade_chain = ""
                    if local_fade >= 0.004:
                        fade_out_start = max(0.0, seg_len - local_fade)
                        afade_chain = f",afade=t=in:st=0:d={local_fade:.4f}:curve=qsin,afade=t=out:st={fade_out_start:.4f}:d={local_fade:.4f}:curve=qsin"

                    if is_video_output:
                        if auto_zoom and global_idx % 2 == 1:
                            crop_w = max(64, (int(src_w / zf) // 2) * 2)
                            crop_h = max(64, (int(src_h / zf) // 2) * 2)
                            v_fx = f",crop={crop_w}:{crop_h}:(iw-{crop_w})/2:(ih-{crop_h})/2,scale={src_w}:{src_h}:flags=lanczos,setsar=1"
                        else:
                            v_fx = f",scale={src_w}:{src_h},setsar=1" if auto_zoom else ""
                        c_parts.append(f"[0:v]trim=start={ks:.4f}:end={ke:.4f},setpts=PTS-STARTPTS{v_fx}[v{local_idx}]")
                        c_parts.append(f"[0:a]atrim=start={ks:.4f}:end={ke:.4f},asetpts=PTS-STARTPTS{afade_chain}[a{local_idx}]")
                        c_inputs.append(f"[v{local_idx}][a{local_idx}]")
                    else:
                        c_parts.append(f"[0:a]atrim=start={ks:.4f}:end={ke:.4f},asetpts=PTS-STARTPTS{afade_chain}[a{local_idx}]")
                        c_inputs.append(f"[a{local_idx}]")
                    global_idx += 1

                if is_video_output:
                    c_parts.append(f"{''.join(c_inputs)}concat=n={len(batch)}:v=1:a=1[cv][ca]")
                    c_map = ["-map", "[cv]", "-map", "[ca]", *_video_codec_args(out_ext)]
                else:
                    c_parts.append(f"{''.join(c_inputs)}concat=n={len(batch)}:v=0:a=1[ca]")
                    c_map = ["-map", "[ca]", "-vn", *_audio_codec_args(out_ext)]

                cf_script = _write_filter_script(";\n".join(c_parts), output_path.parent)
                temp_files.append(cf_script)
                chunk_out = output_path.parent / f"cv_chunk_{b_idx}.{out_ext}"
                temp_files.append(chunk_out)

                c_args = ["-y", "-hide_banner", "-loglevel", "error"]
                if seek > 0.5:
                    c_args.extend(["-ss", f"{seek:.3f}", "-copyts"])
                c_args.extend(["-i", str(input_path), "-/filter_complex", str(cf_script), *c_map, str(chunk_out)])

                proc = _run_ffmpeg(c_args, timeout=600)
                if proc.returncode != 0 or not chunk_out.exists():
                    raise MediaError("EXPORT_FAILED", proc.stderr[:500])
                chunk_files.append(chunk_out)

                if on_progress:
                    on_progress(20 + int(((b_idx + 1) / total_batches) * 55), "encoding")

            concat_list = output_path.parent / "cv_concat_list.txt"
            temp_files.append(concat_list)
            lines = [f"file '{str(cf).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for cf in chunk_files]
            concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

            joined_target = (output_path.parent / f"cv_joined.{out_ext}") if (need_video_post or need_audio_post) else output_path
            if joined_target != output_path:
                temp_files.append(joined_target)

            if on_progress:
                on_progress(80, "joining")
            join_proc = _run_ffmpeg(
                ["-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(joined_target)],
                timeout=300,
            )
            if join_proc.returncode != 0 or not joined_target.exists():
                raise MediaError("EXPORT_FAILED", join_proc.stderr[:500])

            if need_video_post or need_audio_post:
                post_parts: list[str] = []
                if is_video_output:
                    vp = _append_resize_and_captions(post_parts, "0:v", "outv", aspect_ratio=aspect_ratio, resize_mode=resize_mode, ass_path=ass_path)
                    ap = _append_audio_post(
                        post_parts, "0:a", "outa",
                        bleep_intervals=bleep_list,
                        mute_profanity_intervals=mute_prof_list,
                        audio_polish=audio_polish,
                        denoise=denoise,
                        denoise_strength=denoise_strength,
                        declick=declick,
                        out_duration=est_cut_dur,
                        sample_rate=src_sr,
                        channels=src_ch,
                    )
                    if vp:
                        p_codec = _video_codec_args(out_ext)
                    elif out_ext == "webm":
                        p_codec = ["-c:v", "copy", "-c:a", "libopus", "-b:a", "128k"]
                    else:
                        p_codec = ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k"]
                        if out_ext in {"mp4", "mov"}:
                            p_codec.extend(["-movflags", "+faststart"])
                    p_map = [
                        "-map", "[outv]" if vp else "0:v:0",
                        "-map", "[outa]" if ap else "0:a:0",
                        *p_codec,
                    ]
                else:
                    ap = _append_audio_post(
                        post_parts, "0:a", "outa",
                        bleep_intervals=bleep_list,
                        mute_profanity_intervals=mute_prof_list,
                        audio_polish=audio_polish,
                        denoise=denoise,
                        denoise_strength=denoise_strength,
                        declick=declick,
                        out_duration=est_cut_dur,
                        sample_rate=src_sr,
                        channels=src_ch,
                    )
                    p_map = ["-map", "[outa]" if ap else "0:a:0", "-vn", *_audio_codec_args(out_ext)]

                post_script = _write_filter_script(";\n".join(post_parts), output_path.parent)
                temp_files.append(post_script)
                if on_progress:
                    on_progress(90, "postprocessing")
                post_proc = _run_ffmpeg(
                    ["-y", "-hide_banner", "-loglevel", "error", "-i", str(joined_target), "-/filter_complex", str(post_script), *p_map, str(output_path)],
                    timeout=900,
                )
                if post_proc.returncode != 0 or not output_path.exists():
                    raise MediaError("EXPORT_FAILED", post_proc.stderr[:500])

            cleaned_duration = est_cut_dur
            try:
                out_info = probe_media(output_path)
                cleaned_duration = float(out_info["duration"])
            except Exception:
                pass
            saved = max(0.0, duration - cleaned_duration)
            return {
                "original_duration": round(duration, 3),
                "cleaned_duration": round(cleaned_duration, 3),
                "saved_seconds": round(saved, 3),
                "saved_percent": round((saved / duration) * 100.0, 1) if duration > 0 else 0.0,
                "removed_count": len(effective_removed),
                "kept_segments": len(kept),
                "kept_intervals": kept,
                "mode": "cut",
            }

        # Case 3b: Single-pass Jump Cut for short/medium files (<= 25 kept segments)
        concat_inputs: list[str] = []
        for idx, (ks, ke) in enumerate(kept):
            seg_len = max(0.02, ke - ks)
            local_fade = min(fade_sec, seg_len * 0.25)
            afade_chain = ""
            if local_fade >= 0.004:
                fade_out_start = max(0.0, seg_len - local_fade)
                afade_chain = f",afade=t=in:st=0:d={local_fade:.4f}:curve=qsin,afade=t=out:st={fade_out_start:.4f}:d={local_fade:.4f}:curve=qsin"

            if is_video_output:
                if auto_zoom and idx % 2 == 1:
                    crop_w = max(64, (int(src_w / zf) // 2) * 2)
                    crop_h = max(64, (int(src_h / zf) // 2) * 2)
                    v_fx = f",crop={crop_w}:{crop_h}:(iw-{crop_w})/2:(ih-{crop_h})/2,scale={src_w}:{src_h}:flags=lanczos,setsar=1"
                else:
                    v_fx = f",scale={src_w}:{src_h},setsar=1" if auto_zoom else ""
                filter_parts.append(f"[0:v]trim=start={ks:.4f}:end={ke:.4f},setpts=PTS-STARTPTS{v_fx}[v{idx}]")
                filter_parts.append(f"[0:a]atrim=start={ks:.4f}:end={ke:.4f},asetpts=PTS-STARTPTS{afade_chain}[a{idx}]")
                concat_inputs.append(f"[v{idx}][a{idx}]")
            else:
                filter_parts.append(f"[0:a]atrim=start={ks:.4f}:end={ke:.4f},asetpts=PTS-STARTPTS{afade_chain}[a{idx}]")
                concat_inputs.append(f"[a{idx}]")

        if is_video_output:
            filter_parts.append(f"{''.join(concat_inputs)}concat=n={len(kept)}:v=1:a=1[concatv][concata]")
            v_post = _append_resize_and_captions(
                filter_parts, "concatv", "outv",
                aspect_ratio=aspect_ratio,
                resize_mode=resize_mode,
                ass_path=ass_path,
            )
            a_post = _append_audio_post(
                filter_parts, "concata", "outa",
                bleep_intervals=bleep_list,
                mute_profanity_intervals=mute_prof_list,
                audio_polish=audio_polish,
                denoise=denoise,
                denoise_strength=denoise_strength,
                declick=declick,
                out_duration=est_cut_dur,
                sample_rate=src_sr,
                channels=src_ch,
            )
            map_args = [
                "-map", "[outv]" if v_post else "[concatv]",
                "-map", "[outa]" if a_post else "[concata]",
                *_video_codec_args(out_ext),
            ]
        else:
            filter_parts.append(f"{''.join(concat_inputs)}concat=n={len(kept)}:v=0:a=1[concata]")
            a_post = _append_audio_post(
                filter_parts, "concata", "outa",
                bleep_intervals=bleep_list,
                mute_profanity_intervals=mute_prof_list,
                audio_polish=audio_polish,
                denoise=denoise,
                denoise_strength=denoise_strength,
                declick=declick,
                out_duration=est_cut_dur,
                sample_rate=src_sr,
                channels=src_ch,
            )
            map_args = ["-map", "[outa]" if a_post else "[concata]", "-vn", *_audio_codec_args(out_ext)]

        script_path = _write_filter_script(";\n".join(filter_parts), output_path.parent)
        if on_progress:
            on_progress(50, "encoding")

        args = [
            "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(input_path),
            "-/filter_complex", str(script_path),
            *map_args,
            str(output_path),
        ]
        proc = _run_ffmpeg(args, timeout=1200)
        if proc.returncode != 0 or not output_path.exists():
            raise MediaError("EXPORT_FAILED", proc.stderr[:500])

        cleaned_duration = est_cut_dur
        try:
            out_info = probe_media(output_path)
            cleaned_duration = float(out_info["duration"])
        except Exception:
            pass

        saved = max(0.0, duration - cleaned_duration)
        return {
            "original_duration": round(duration, 3),
            "cleaned_duration": round(cleaned_duration, 3),
            "saved_seconds": round(saved, 3),
            "saved_percent": round((saved / duration) * 100.0, 1) if duration > 0 else 0.0,
            "removed_count": len(effective_removed),
            "kept_segments": len(kept),
            "kept_intervals": kept,
            "mode": "cut",
        }
    finally:
        if script_path and script_path.exists():
            try:
                script_path.unlink()
            except Exception:
                pass
        for tf in temp_files:
            if tf.exists():
                try:
                    tf.unlink()
                except Exception:
                    pass


def export_viral_clip(
    input_path: Path,
    output_path: Path,
    media_info: dict[str, Any],
    start: float,
    end: float,
    aspect_ratio: str = "9:16",
    resize_mode: str = "crop",
    ass_path: Path | None = None,
) -> dict[str, Any]:
    """Export a standalone short highlight clip with optional AutoResize and burned-in captions."""
    duration = float(media_info["duration"])
    has_video = bool(media_info.get("has_video", False))
    s = max(0.0, min(duration - 0.5, float(start)))
    e = max(s + 0.5, min(duration, float(end)))
    out_ext = output_path.suffix.lower().lstrip(".")
    script_path: Path | None = None

    try:
        filter_parts: list[str] = []
        if has_video and out_ext in OUTPUT_VIDEO_FORMATS:
            filter_parts.append(f"[0:v]trim=start={s:.4f}:end={e:.4f},setpts=PTS-STARTPTS[cv]")
            filter_parts.append(f"[0:a]atrim=start={s:.4f}:end={e:.4f},asetpts=PTS-STARTPTS[ca]")
            v_post = _append_resize_and_captions(
                filter_parts, "cv", "outv",
                aspect_ratio=aspect_ratio,
                resize_mode=resize_mode,
                ass_path=ass_path,
            )
            map_args = ["-map", "[outv]" if v_post else "[cv]", "-map", "[ca]", *_video_codec_args(out_ext)]
        else:
            filter_parts.append(f"[0:a]atrim=start={s:.4f}:end={e:.4f},asetpts=PTS-STARTPTS[ca]")
            map_args = ["-map", "[ca]", "-vn", *_audio_codec_args(out_ext)]

        script_path = _write_filter_script(";\n".join(filter_parts), output_path.parent)
        proc = _run_ffmpeg(
            [
                "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(input_path),
                "-/filter_complex", str(script_path),
                *map_args,
                str(output_path),
            ],
            timeout=300,
        )
        if proc.returncode != 0 or not output_path.exists():
            raise MediaError("EXPORT_FAILED", proc.stderr[:500])

        return {
            "start": round(s, 2),
            "end": round(e, 2),
            "duration": round(e - s, 2),
            "filename": output_path.name,
        }
    finally:
        if script_path and script_path.exists():
            try:
                script_path.unlink()
            except Exception:
                pass
