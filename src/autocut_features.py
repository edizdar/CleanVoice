"""AutoCut-inspired features: Repeat, Profanity, Captions (SRT/VTT/ASS), Chapters, Viral Clips, EDL/FCPXML."""

from __future__ import annotations

import difflib
import math
import urllib.parse
import xml.sax.saxutils as saxutils
from typing import Any

from src.ai_engine import DEFAULT_FILLERS, normalize_word

DEFAULT_PROFANITY_TR = [
    "amk", "aq", "siktir", "sik", "orospu", "piç", "göt", "yarrak", "yarak",
    "kahpe", "ibne", "puşt", "pezevenk", "bok", "sikerim", "gavat",
]
DEFAULT_PROFANITY_EN = [
    "fuck", "fucking", "fucked", "shit", "bullshit", "bitch", "asshole",
    "bastard", "damn", "dick", "motherfucker", "crap",
]
DEFAULT_PROFANITY = sorted(set(DEFAULT_PROFANITY_TR + DEFAULT_PROFANITY_EN))


def _mask_word(word: str) -> str:
    clean = word.strip(".,!?;:\"'")
    if len(clean) <= 2:
        return "*" * len(clean)
    return clean[0] + ("*" * (len(clean) - 2)) + clean[-1]


def detect_profanity(
    words: list[dict[str, Any]],
    custom_words: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Detect profane words from a word-timestamp list and return masked segments."""
    if not words:
        return []
    blocked = {normalize_word(w) for w in DEFAULT_PROFANITY if normalize_word(w)}
    if custom_words:
        blocked.update(normalize_word(w) for w in custom_words if normalize_word(w))

    results: list[dict[str, Any]] = []
    for w in words:
        norm = str(w.get("norm") or normalize_word(str(w.get("word", ""))))
        if norm and norm in blocked:
            results.append(
                {
                    "start": round(float(w["start"]), 3),
                    "end": round(float(w["end"]), 3),
                    "type": "profanity",
                    "label": _mask_word(str(w.get("word", norm))),
                    "confidence": round(float(w.get("probability", 0.85) or 0.85), 2),
                    "enabled": True,
                    "source": "ai",
                }
            )
    return results


def _group_phrases(words: list[dict[str, Any]], pause_split_sec: float = 0.45) -> list[list[dict[str, Any]]]:
    """Split word stream into phrases by pauses or sentence punctuation."""
    phrases: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for w in words:
        if current:
            gap = float(w["start"]) - float(current[-1]["end"])
            prev_text = str(current[-1].get("word", ""))
            if gap >= pause_split_sec or prev_text.endswith((".", "?", "!")):
                phrases.append(current)
                current = []
        current.append(w)
    if current:
        phrases.append(current)
    return phrases


def _split_script_lines(script: str) -> list[str]:
    if not script or not script.strip():
        return []
    import re as _re

    chunks = _re.split(r"[\n.!?]+", script)
    lines: list[str] = []
    for ch in chunks:
        tokens = [normalize_word(tok) for tok in ch.split()]
        tokens = [t for t in tokens if t]
        if len(tokens) >= 2:
            lines.append(" ".join(tokens))
    return lines


def detect_repeated_takes(
    words: list[dict[str, Any]],
    similarity_threshold: float = 0.82,
    max_gap_sec: float = 2.5,
    reference_script: str = "",
) -> list[dict[str, Any]]:
    """Detect false starts / retakes: the earlier phrase must be (nearly) a prefix of the next one.

    Optionally uses a user-provided reference script (AutoCut Repeat style) to boost
    confidence when the second phrase matches the script better than the first attempt.
    """
    if not words or len(words) < 4:
        return []

    script_lines = _split_script_lines(reference_script)
    phrases = _group_phrases(words)
    repeats: list[dict[str, Any]] = []

    for i in range(len(phrases) - 1):
        p1 = phrases[i]
        p2 = phrases[i + 1]
        if len(p1) < 2 or len(p2) < 2:
            continue
        gap = float(p2[0]["start"]) - float(p1[-1]["end"])
        if gap > max_gap_sec:
            continue

        t1 = [str(w.get("norm") or normalize_word(str(w.get("word", "")))) for w in p1]
        t2 = [str(w.get("norm") or normalize_word(str(w.get("word", "")))) for w in p2]
        t1 = [x for x in t1 if x]
        t2 = [x for x in t2 if x]

        # Strip leading filler words so filler-prefixed false starts (e.g. "ıı bugün...") still match
        filler_norms = {normalize_word(f) for f in DEFAULT_FILLERS if normalize_word(f)}
        while t1 and t1[0] in filler_norms and len(t1) > 2:
            t1.pop(0)
        while t2 and t2[0] in filler_norms and len(t2) > 2:
            t2.pop(0)
        if len(t1) < 2 or len(t2) < 2:
            continue

        # A retake repeats the first attempt; it is never shorter than the attempt
        if len(t1) > len(t2) + 1 or t1[0] != t2[0]:
            continue

        s1 = " ".join(t1)
        s2 = " ".join(t2)
        s2_head = " ".join(t2[: len(t1)])
        score = difflib.SequenceMatcher(None, s1, s2_head).ratio()
        is_retake = score >= similarity_threshold
        script_confirmed = False

        if script_lines and not is_retake and len(t1) >= 2 and len(t2) >= 2 and t1[:2] == t2[:2]:
            best_p1 = max(difflib.SequenceMatcher(None, s1, ln).ratio() for ln in script_lines)
            best_p2 = max(difflib.SequenceMatcher(None, s2, ln).ratio() for ln in script_lines)
            if best_p2 >= 0.72 and best_p2 > best_p1 + 0.08:
                is_retake = True
                script_confirmed = True
                score = max(score, best_p2)

        if is_retake:
            snippet = " ".join(str(w.get("word", "")).strip() for w in p1[:4])
            if len(p1) > 4:
                snippet += "..."
            repeats.append(
                {
                    "start": round(float(p1[0]["start"]), 3),
                    "end": round(float(p1[-1]["end"]), 3),
                    "type": "repeat",
                    "label": snippet,
                    "confidence": round(min(0.98, max(0.55, score)), 2),
                    # Only near-identical or script-confirmed retakes are pre-selected
                    "enabled": script_confirmed or score >= 0.92,
                    "source": "ai",
                }
            )

    return repeats


def remap_words_to_cleaned(
    words: list[dict[str, Any]],
    kept_intervals: list[tuple[float, float]],
    mode: str = "cut",
) -> list[dict[str, Any]]:
    """Remap word timestamps onto the cleaned output timeline."""
    if not words:
        return []
    if mode != "cut" or not kept_intervals:
        return [dict(w) for w in words]

    offsets: list[tuple[float, float, float]] = []
    acc = 0.0
    for ks, ke in kept_intervals:
        offsets.append((ks, ke, acc))
        acc += max(0.0, ke - ks)

    remapped: list[dict[str, Any]] = []
    for w in words:
        ws = float(w["start"])
        we = float(w["end"])
        mid = (ws + we) * 0.5
        for ks, ke, out_base in offsets:
            if ks <= mid <= ke:
                new_s = out_base + max(0.0, ws - ks)
                new_e = out_base + min(ke - ks, max(new_s - out_base + 0.04, we - ks))
                remapped.append(
                    {
                        "word": w["word"],
                        "norm": w.get("norm", ""),
                        "start": round(new_s, 3),
                        "end": round(new_e, 3),
                        "probability": w.get("probability", 0.8),
                    }
                )
                break
    return remapped


def _group_cues(words: list[dict[str, Any]], max_words: int = 6, max_chars: int = 42) -> list[list[dict[str, Any]]]:
    cues: list[list[dict[str, Any]]] = []
    buf: list[dict[str, Any]] = []
    buf_len = 0
    for w in words:
        txt = str(w.get("word", "")).strip()
        if not txt:
            continue
        gap = (float(w["start"]) - float(buf[-1]["end"])) if buf else 0.0
        added_len = len(txt) + (1 if buf else 0)
        if buf and (len(buf) >= max_words or buf_len + added_len > max_chars or gap > 1.2):
            cues.append(buf)
            buf = []
            buf_len = 0
        buf.append(w)
        buf_len += len(txt) + (1 if len(buf) > 1 else 0)
    if buf:
        cues.append(buf)
    return cues


def _fmt_srt_time(sec: float) -> str:
    ms_total = max(0, int(round(sec * 1000)))
    hh = ms_total // 3600000
    mm = (ms_total % 3600000) // 60000
    ss = (ms_total % 60000) // 1000
    ms = ms_total % 1000
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"


def _fmt_vtt_time(sec: float) -> str:
    return _fmt_srt_time(sec).replace(",", ".")


def _fmt_ass_time(sec: float) -> str:
    cs_total = max(0, int(round(sec * 100)))
    hh = cs_total // 360000
    mm = (cs_total % 360000) // 6000
    ss = (cs_total % 6000) // 100
    cs = cs_total % 100
    return f"{hh}:{mm:02d}:{ss:02d}.{cs:02d}"


def generate_srt(words: list[dict[str, Any]], max_words_per_cue: int = 6, max_chars: int = 42) -> str:
    cues = _group_cues(words, max_words=max_words_per_cue, max_chars=max_chars)
    if not cues:
        return ""
    blocks: list[str] = []
    for idx, cue in enumerate(cues, start=1):
        start_ms = max(0, int(round(float(cue[0]["start"]) * 1000)))
        end_ms = max(start_ms + 1, int(round(float(cue[-1]["end"]) * 1000)))
        start = _fmt_srt_time(start_ms / 1000.0)
        end = _fmt_srt_time(end_ms / 1000.0)
        text = " ".join(str(w["word"]).strip() for w in cue)
        blocks.append(f"{idx}\n{start} --> {end}\n{text}")
    return "\n\n".join(blocks) + "\n"


def generate_vtt(words: list[dict[str, Any]], max_words_per_cue: int = 6, max_chars: int = 42) -> str:
    cues = _group_cues(words, max_words=max_words_per_cue, max_chars=max_chars)
    if not cues:
        return "WEBVTT\n"
    blocks = ["WEBVTT"]
    for cue in cues:
        start = _fmt_vtt_time(float(cue[0]["start"]))
        end = _fmt_vtt_time(float(cue[-1]["end"]))
        text = " ".join(str(w["word"]).strip() for w in cue)
        blocks.append(f"{start} --> {end}\n{text}")
    return "\n\n".join(blocks) + "\n"


def generate_ass(
    words: list[dict[str, Any]],
    style: str = "social",
    video_w: int = 1280,
    video_h: int = 720,
) -> str:
    """Generate ASS subtitle script with Simple, Social (karaoke), or Box style."""
    if not words:
        return ""

    base_font = max(24, int(round(min(video_w, video_h) * 0.062)))
    margin_v = max(36, int(round(video_h * 0.10)))

    if style == "simple":
        style_line = (
            f"Style: Default,Arial,{base_font},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,"
            f"0,0,0,0,100,100,0,0,1,2.5,1,2,30,30,{margin_v},1"
        )
        max_w = 7
    elif style == "box":
        style_line = (
            f"Style: Default,Arial,{base_font},&H00FFFFFF,&H00FFFFFF,&HAA000000,&HAA000000,"
            f"1,0,0,0,100,100,0,0,3,8,0,2,30,30,{margin_v},1"
        )
        max_w = 6
    else:
        # social (TikTok/Reels/Shorts animated word highlight via karaoke \k)
        style_line = (
            f"Style: Default,Arial,{int(base_font * 1.1)},&H0000E5FF,&H00FFFFFF,&H00000000,&H80000000,"
            f"1,0,0,0,100,100,1,0,1,4,2,2,30,30,{margin_v},1"
        )
        max_w = 4

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {video_w}\n"
        f"PlayResY: {video_h}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"{style_line}\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    cues = _group_cues(words, max_words=max_w, max_chars=36)
    lines: list[str] = []
    for cue in cues:
        start_s = float(cue[0]["start"])
        end_s = float(cue[-1]["end"])
        if style == "social":
            total_cs = max(1, int(round((end_s - start_s) * 100)))
            raw_cs = [max(1, int(round((float(w["end"]) - float(w["start"])) * 100))) for w in cue]
            raw_sum = sum(raw_cs) or 1
            parts: list[str] = []
            used_cs = 0
            for wi, w in enumerate(cue):
                if wi == len(cue) - 1:
                    dur_cs = max(1, total_cs - used_cs)
                else:
                    dur_cs = max(1, int(round((raw_cs[wi] / raw_sum) * total_cs)))
                    used_cs += dur_cs
                txt = str(w["word"]).strip().upper().replace("{", "").replace("}", "")
                parts.append(f"{{\\k{dur_cs}}}{txt}")
            text = " ".join(parts)
        else:
            text = " ".join(str(w["word"]).strip().replace("{", "").replace("}", "") for w in cue)
        lines.append(f"Dialogue: 0,{_fmt_ass_time(start_s)},{_fmt_ass_time(end_s)},Default,,0,0,0,,{text}")

    return header + "\n".join(lines) + "\n"


def _fmt_chapter_ts(sec: float) -> str:
    total = max(0, int(sec))
    hh = total // 3600
    mm = (total % 3600) // 60
    ss = total % 60
    if hh > 0:
        return f"{hh}:{mm:02d}:{ss:02d}"
    return f"{mm:02d}:{ss:02d}"


def generate_chapters(
    words: list[dict[str, Any]],
    total_duration: float,
    min_chapter_sec: float = 20.0,
) -> dict[str, Any]:
    """Generate YouTube-ready chapters from pauses/words or even acoustic fallback windows."""
    dur = max(0.0, float(total_duration))
    if dur <= 0.1:
        return {"chapters": [], "text": ""}

    chapters: list[dict[str, Any]] = []
    if words:
        first_slice: list[dict[str, Any]] = [words[0]]
        for w in words[1:5]:
            if float(w["start"]) - float(first_slice[-1]["end"]) >= 0.75:
                break
            first_slice.append(w)
        first_title = " ".join(str(w["word"]).strip() for w in first_slice).strip(".,!?;:")
        chapters.append({"time_sec": 0.0, "timestamp_str": "00:00", "title": first_title or "Intro"})
        last_t = 0.0
        for idx in range(1, len(words)):
            gap = float(words[idx]["start"]) - float(words[idx - 1]["end"])
            curr_t = float(words[idx]["start"])
            if curr_t - last_t >= min_chapter_sec and gap >= 0.75 and dur - curr_t >= 5.0:
                snippet = " ".join(str(w["word"]).strip() for w in words[idx : idx + 5]).strip(".,!?;:")
                chapters.append(
                    {
                        "time_sec": round(curr_t, 2),
                        "timestamp_str": _fmt_chapter_ts(curr_t),
                        "title": snippet or f"Section {len(chapters) + 1}",
                    }
                )
                last_t = curr_t
    else:
        step = max(min_chapter_sec, dur / 4.0) if dur >= 30 else max(5.0, dur / 2.0)
        idx = 0
        t = 0.0
        while t < dur - 2.0 and idx < 10:
            idx += 1
            chapters.append(
                {
                    "time_sec": round(t, 2),
                    "timestamp_str": _fmt_chapter_ts(t),
                    "title": f"Section {idx}",
                }
            )
            t += step

    text = "\n".join(f"{c['timestamp_str']} {c['title']}" for c in chapters)
    return {"chapters": chapters, "text": text}


def find_viral_clips(
    words: list[dict[str, Any]],
    peaks: list[float],
    total_duration: float,
    min_sec: float = 15.0,
    max_sec: float = 45.0,
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """Score candidate highlight windows based on energy dynamics and speech density."""
    dur = max(0.0, float(total_duration))
    if dur < 3.0:
        return []

    win_len = min(max_sec, max(min_sec, dur * 0.35))
    if dur <= win_len:
        win_len = dur

    step = max(2.0, win_len * 0.5)
    candidates: list[dict[str, Any]] = []
    n_peaks = len(peaks)
    start = 0.0

    while start + min(3.0, win_len) <= dur:
        end = min(dur, start + win_len)
        clip_dur = end - start
        if clip_dur < min(3.0, dur):
            break

        # Energy score from waveform peaks
        energy_score = 50.0
        if n_peaks > 0:
            i1 = max(0, min(n_peaks - 1, int((start / dur) * n_peaks)))
            i2 = max(i1 + 1, min(n_peaks, int((end / dur) * n_peaks)))
            slice_p = peaks[i1:i2]
            avg_e = sum(slice_p) / len(slice_p)
            var_e = sum((p - avg_e) ** 2 for p in slice_p) / len(slice_p)
            energy_score = min(100.0, avg_e * 80.0 + math.sqrt(var_e) * 70.0)

        # Speech density score from transcript words (midpoint avoids dropping boundary words)
        clip_words = [
            w for w in words
            if start <= (float(w["start"]) + float(w["end"])) * 0.5 <= end
        ]
        if words:
            wps = len(clip_words) / max(0.1, clip_dur)
            density_score = min(100.0, wps * 35.0)
            score = int(round(min(99, max(25, energy_score * 0.55 + density_score * 0.45))))
            title = " ".join(str(w["word"]).strip() for w in clip_words[:5]).strip(".,!?;:") or f"Clip {len(candidates) + 1}"
            preview = " ".join(str(w["word"]).strip() for w in clip_words[:18])
        else:
            score = int(round(min(98, max(25, energy_score))))
            title = f"Highlight {len(candidates) + 1}"
            preview = ""

        candidates.append(
            {
                "id": f"clip_{len(candidates) + 1}",
                "start": round(start, 2),
                "end": round(end, 2),
                "duration": round(clip_dur, 2),
                "score": score,
                "title": title,
                "preview_text": preview,
            }
        )
        if end >= dur:
            break
        start += step

    candidates.sort(key=lambda c: c["score"], reverse=True)
    return candidates[:top_k]


def _nominal_fps(fps: float) -> int:
    if abs(fps - 23.976) < 0.05:
        return 24
    if abs(fps - 29.97) < 0.05:
        return 30
    if abs(fps - 59.94) < 0.05:
        return 60
    return max(1, int(round(fps)))


def _fmt_smpte(sec: float, fps: float = 25.0) -> str:
    # Non-drop-frame SMPTE counts at the nominal integer frame rate so 1h = 01:00:00:00
    fps_int = _nominal_fps(fps)
    total_frames = max(0, int(round(sec * fps_int)))
    ff = total_frames % fps_int
    rem = total_frames // fps_int
    ss = rem % 60
    mm = (rem // 60) % 60
    hh = rem // 3600
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def generate_edl(kept_intervals: list[tuple[float, float]], title: str = "CleanVoice", fps: float = 25.0) -> str:
    """Generate CMX 3600 EDL for Adobe Premiere Pro and DaVinci Resolve."""
    lines = [f"TITLE: {title}", "FCM: NON-DROP FRAME", ""]
    rec_cursor = 0.0
    for idx, (ks, ke) in enumerate(kept_intervals, start=1):
        dur = max(0.0, ke - ks)
        if dur < 0.02:
            continue
        src_in = _fmt_smpte(ks, fps)
        src_out = _fmt_smpte(ke, fps)
        rec_in = _fmt_smpte(rec_cursor, fps)
        rec_out = _fmt_smpte(rec_cursor + dur, fps)
        lines.append(f"{idx:03d}  AX       AA/V  C        {src_in} {src_out} {rec_in} {rec_out}")
        rec_cursor += dur
    return "\n".join(lines) + "\n"


def _fcpxml_rate(fps: float) -> tuple[int, int]:
    """Return (frame_num, time_den) for FCPXML rational time values."""
    if abs(fps - 23.976) < 0.05:
        return 1001, 24000
    if abs(fps - 29.97) < 0.05:
        return 1001, 30000
    if abs(fps - 59.94) < 0.05:
        return 1001, 60000
    return 1, max(1, int(round(fps)))


def generate_fcpxml(
    kept_intervals: list[tuple[float, float]],
    filename: str,
    total_duration: float,
    fps: float = 25.0,
) -> str:
    """Generate FCPXML timeline for DaVinci Resolve and Final Cut Pro."""
    esc_name = saxutils.escape(filename, {'"': "&quot;", "'": "&apos;"})
    src_uri = saxutils.escape(
        "file:///" + urllib.parse.quote(filename, safe="/:_-."),
        {'"': "&quot;", "'": "&apos;"},
    )
    frame_num, time_den = _fcpxml_rate(fps)
    actual_fps = time_den / frame_num
    asset_dur = f"{int(round(total_duration * actual_fps)) * frame_num}/{time_den}s"
    spine_items: list[str] = []
    offset_frames = 0
    for idx, (ks, ke) in enumerate(kept_intervals, start=1):
        dur_frames = max(1, int(round((ke - ks) * actual_fps)))
        start_frames = max(0, int(round(ks * actual_fps)))
        spine_items.append(
            f'            <asset-clip name="cut_{idx}" ref="r1" '
            f'offset="{offset_frames * frame_num}/{time_den}s" '
            f'start="{start_frames * frame_num}/{time_den}s" '
            f'duration="{dur_frames * frame_num}/{time_den}s" />'
        )
        offset_frames += dur_frames

    seq_dur = f"{offset_frames * frame_num}/{time_den}s"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE fcpxml>\n'
        '<fcpxml version="1.9">\n'
        '  <resources>\n'
        f'    <format id="f1" name="FFVideoFormatRateUndefined" frameDuration="{frame_num}/{time_den}s" />\n'
        f'    <asset id="r1" name="{esc_name}" start="0s" duration="{asset_dur}" hasVideo="1" hasAudio="1">\n'
        f'      <media-rep kind="original-media" src="{src_uri}" />\n'
        '    </asset>\n'
        '  </resources>\n'
        '  <library>\n'
        '    <event name="CleanVoice">\n'
        f'      <project name="{esc_name}_clean">\n'
        f'        <sequence duration="{seq_dur}" format="f1">\n'
        '          <spine>\n'
        + "\n".join(spine_items)
        + '\n          </spine>\n'
        '        </sequence>\n'
        '      </project>\n'
        '    </event>\n'
        '  </library>\n'
        '</fcpxml>\n'
    )
