"""AutoCut-style speech-first acoustic engine with Silero VAD neural protection."""

from __future__ import annotations

import wave
from pathlib import Path
from typing import Any

import numpy as np


def load_wav_mono(wav_path: Path) -> tuple[np.ndarray, int]:
    """Load a mono/multi-channel PCM WAV file (8/16/24/32-bit) into float32 samples in [-1, 1]."""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        raw = wf.readframes(n_frames)

    if len(raw) == 0:
        return np.zeros(0, dtype=np.float32), sr

    if sampwidth == 2:
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 4:
        samples = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    elif sampwidth == 3:
        arr = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        vals = (arr[:, 0].astype(np.int32) | (arr[:, 1].astype(np.int32) << 8) | (arr[:, 2].astype(np.int32) << 16))
        vals = np.where(vals >= 0x800000, vals - 0x1000000, vals)
        samples = vals.astype(np.float32) / 8388608.0
    elif sampwidth == 1:
        samples = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth} bytes")

    if n_channels > 1:
        samples = samples.reshape(-1, n_channels).mean(axis=1)
    return samples, sr


def compute_waveform_peaks(samples: np.ndarray, num_bars: int = 2400) -> list[float]:
    """Compute normalized peak amplitudes in [0.0, 1.0] for UI waveform canvas."""
    if samples.size == 0 or num_bars <= 0:
        return []
    count = min(int(num_bars), samples.size)
    edges = np.linspace(0, samples.size, count + 1, dtype=np.int64)
    peaks = np.empty(count, dtype=np.float32)
    for i in range(count):
        s = samples[edges[i] : edges[i + 1]]
        if s.size > 0:
            peaks[i] = max(abs(float(s.min())), abs(float(s.max())))
        else:
            peaks[i] = 0.0
    max_peak = float(peaks.max()) if peaks.size else 0.0
    if max_peak > 1e-6:
        peaks = peaks / max_peak
    return [round(float(v), 3) for v in peaks]


def _frame_features(
    samples: np.ndarray,
    sr: int,
    hop_ms: float = 10.0,
    win_ms: float = 25.0,
) -> dict[str, np.ndarray]:
    """Compute RMS dBFS, ZCR, spectral flatness, and spectral centroid per frame."""
    hop = max(1, int(sr * hop_ms / 1000.0))
    win = max(hop, int(sr * win_ms / 1000.0))
    if samples.size < win:
        return {
            "times": np.zeros(0, dtype=np.float32),
            "db": np.zeros(0, dtype=np.float32),
            "zcr": np.zeros(0, dtype=np.float32),
            "flatness": np.zeros(0, dtype=np.float32),
            "centroid": np.zeros(0, dtype=np.float32),
            "hop_sec": np.array([hop / sr], dtype=np.float32),
        }

    n_frames = 1 + (samples.size - win) // hop
    window = np.hanning(win).astype(np.float32)
    freqs = np.fft.rfftfreq(win, d=1.0 / sr).astype(np.float32)

    db = np.empty(n_frames, dtype=np.float32)
    zcr = np.empty(n_frames, dtype=np.float32)
    flatness = np.empty(n_frames, dtype=np.float32)
    centroid = np.empty(n_frames, dtype=np.float32)

    # Chunked processing avoids multi-GB allocations on 1-2 hour recordings
    chunk = 20000
    for c0 in range(0, n_frames, chunk):
        c1 = min(n_frames, c0 + chunk)
        n = c1 - c0
        base = samples[c0 * hop : c0 * hop + (n - 1) * hop + win]
        frames = np.lib.stride_tricks.as_strided(
            base, shape=(n, win), strides=(base.strides[0] * hop, base.strides[0])
        )

        rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
        db[c0:c1] = 20.0 * np.log10(np.maximum(rms, 1e-7))

        signs = np.signbit(frames)
        zcr[c0:c1] = np.mean(signs[:, 1:] != signs[:, :-1], axis=1)

        spec = (np.abs(np.fft.rfft(frames * window, axis=1)) + 1e-10).astype(np.float32)
        power = spec * spec
        geo_mean = np.exp(np.mean(np.log(power), axis=1))
        arith_mean = np.mean(power, axis=1) + 1e-12
        flatness[c0:c1] = np.clip(geo_mean / arith_mean, 0.0, 1.0)
        centroid[c0:c1] = np.sum(spec * freqs, axis=1) / (np.sum(spec, axis=1) + 1e-12)

    times = (np.arange(n_frames, dtype=np.float32) * hop + win * 0.5) / sr

    return {
        "times": times,
        "db": db,
        "zcr": zcr,
        "flatness": flatness,
        "centroid": centroid,
        "hop_sec": np.array([hop / sr], dtype=np.float32),
    }


def _runs_from_mask(
    mask: np.ndarray,
    hop_sec: float,
    min_sec: float,
    max_sec: float | None = None,
) -> list[tuple[float, float]]:
    """Extract contiguous (start, end) time intervals where mask is True."""
    if mask.size == 0:
        return []
    padded = np.concatenate(([False], mask, [False]))
    diffs = np.diff(padded.astype(np.int8))
    starts = np.where(diffs == 1)[0]
    ends = np.where(diffs == -1)[0]
    runs: list[tuple[float, float]] = []
    for s_idx, e_idx in zip(starts, ends):
        start = float(s_idx * hop_sec)
        end = float(e_idx * hop_sec)
        dur = end - start
        if dur >= min_sec and (max_sec is None or dur <= max_sec):
            runs.append((start, end))
    return runs


def _merge_tuples(intervals: list[tuple[float, float]], duration: float, min_gap: float = 0.0) -> list[tuple[float, float]]:
    if not intervals:
        return []
    cleaned = []
    for s, e in intervals:
        sc = max(0.0, min(duration, float(s)))
        ec = max(0.0, min(duration, float(e)))
        if ec > sc:
            cleaned.append((sc, ec))
    if not cleaned:
        return []
    cleaned.sort(key=lambda x: x[0])
    merged = [cleaned[0]]
    for s, e in cleaned[1:]:
        ps, pe = merged[-1]
        if s <= pe + min_gap:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def detect_vad_speech(
    samples: np.ndarray,
    sr: int,
    threshold: float = 0.30,
    min_speech_ms: int = 250,
    min_silence_ms: int = 600,
    pad_ms: int = 150,
) -> list[tuple[float, float]] | None:
    """Run bundled Silero VAD (via faster-whisper/onnxruntime) to find neural speech intervals."""
    if samples.size == 0 or sr != 16000:
        return None
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps  # type: ignore

        opts = VadOptions(
            threshold=float(threshold),
            min_speech_duration_ms=max(100, int(min_speech_ms)),
            min_silence_duration_ms=max(150, int(min_silence_ms)),
            speech_pad_ms=max(0, int(pad_ms)),
        )
        raw = get_speech_timestamps(samples.astype(np.float32, copy=False), opts, sampling_rate=sr)
        return [(float(seg["start"]) / sr, float(seg["end"]) / sr) for seg in raw]
    except Exception:
        return None


def _otsu_threshold(db: np.ndarray) -> float:
    clipped = np.clip(db, -75.0, -5.0)
    hist, edges = np.histogram(clipped, bins=70, range=(-75.0, -5.0))
    centers = 0.5 * (edges[:-1] + edges[1:])
    total = float(hist.sum())
    if total <= 0:
        return -45.0
    best_var = -1.0
    best_t = -45.0
    w0 = 0.0
    sum0 = 0.0
    sum_all = float(np.sum(hist * centers))
    for i in range(len(hist) - 1):
        w0 += float(hist[i])
        if w0 == 0:
            continue
        w1 = total - w0
        if w1 == 0:
            break
        sum0 += float(hist[i]) * float(centers[i])
        m0 = sum0 / w0
        m1 = (sum_all - sum0) / w1
        var = w0 * w1 * (m0 - m1) ** 2
        if var > best_var:
            best_var = var
            best_t = float(centers[i])
    return max(-56.0, min(-24.0, best_t))


def estimate_optimal_threshold(wav_path: Path) -> dict[str, Any]:
    """AutoCut-style 'Calculate by AI' optimal silence threshold estimator."""
    samples, sr = load_wav_mono(wav_path)
    if samples.size == 0:
        return {"recommended_db": -45.0, "noise_floor_db": -90.0, "speech_db": -20.0, "method": "default"}

    # Analyze up to the first 5 minutes for fast, representative estimation
    slice_samples = samples[: min(samples.size, sr * 300)]
    feats = _frame_features(slice_samples, sr)
    db = feats["db"]
    if db.size == 0:
        return {"recommended_db": -45.0, "noise_floor_db": -90.0, "speech_db": -20.0, "method": "default"}

    hop_sec = float(feats["hop_sec"][0])
    vad_segs = detect_vad_speech(slice_samples, sr, threshold=0.35, min_speech_ms=250, min_silence_ms=400, pad_ms=60)
    if vad_segs:
        vad_mask = np.zeros(db.size, dtype=bool)
        for s, e in vad_segs:
            i0 = max(0, int(s / hop_sec))
            i1 = min(db.size, int(e / hop_sec))
            vad_mask[i0:i1] = True
        speech_db_vals = db[vad_mask]
        noise_db_vals = db[~vad_mask]
        if speech_db_vals.size > 10 and noise_db_vals.size > 10:
            speech_p10 = float(np.percentile(speech_db_vals, 10))
            noise_p25 = float(np.percentile(noise_db_vals, 25))
            # Avoid treating loud non-speech music/SFX intros as the silence noise floor
            if noise_p25 >= speech_p10 - 2.0:
                noise_floor = float(np.percentile(db, 10))
            else:
                noise_floor = min(noise_p25, speech_p10 - 6.0)
            rec = min(speech_p10 - 6.0, max(noise_floor + 4.0, -56.0))
            rec = max(-56.0, min(-24.0, rec))
            return {
                "recommended_db": round(rec, 1),
                "noise_floor_db": round(noise_floor, 1),
                "speech_db": round(float(np.percentile(speech_db_vals, 50)), 1),
                "method": "silero_vad",
            }

    otsu = _otsu_threshold(db)
    return {
        "recommended_db": round(otsu, 1),
        "noise_floor_db": round(float(np.percentile(db, 10)), 1),
        "speech_db": round(float(np.percentile(db, 75)), 1),
        "method": "otsu",
    }


def run_acoustic_analysis(
    wav_path: Path,
    duration: float,
    silence_threshold_db: float = -45.0,
    min_silence_ms: float = 700.0,
    min_speech_ms: float = 250.0,
    padding_before_ms: float = 150.0,
    padding_after_ms: float = 200.0,
    use_vad: bool = True,
    detect_breaths: bool = True,
    breath_sensitivity: float = 0.45,
    detect_hesitations: bool = False,
    hesitation_sensitivity: float = 0.4,
    auto_threshold: bool = True,
) -> dict[str, Any]:
    """AutoCut speech-first pipeline: threshold/VAD -> bridge short gaps -> drop blips -> pad -> invert."""
    samples, sr = load_wav_mono(wav_path)
    peak_bars = min(3600, max(1200, int(duration * 20)))
    peaks = compute_waveform_peaks(samples, num_bars=peak_bars)

    if samples.size == 0:
        return {
            "peaks": peaks,
            "segments": [],
            "effective_silence_db": silence_threshold_db,
            "noise_floor_db": -90.0,
            "vad_used": False,
            "vad_segments": [],
        }

    feats = _frame_features(samples, sr)
    db = feats["db"]
    if db.size == 0:
        return {
            "peaks": peaks,
            "segments": [],
            "effective_silence_db": silence_threshold_db,
            "noise_floor_db": -90.0,
            "vad_used": False,
            "vad_segments": [],
        }

    hop_sec = float(feats["hop_sec"][0])
    zcr = feats["zcr"]
    flatness = feats["flatness"]
    centroid = feats["centroid"]

    # Adaptive noise floor prevents quiet speech and word tails from being clipped
    noise_floor_db = float(np.percentile(db, 8))
    if auto_threshold:
        effective_silence_db = min(float(silence_threshold_db), max(-58.0, noise_floor_db + 9.0))
    else:
        effective_silence_db = float(silence_threshold_db)

    # Step 1: Build speech mask (acoustic dB OR neural Silero VAD)
    speech_mask = db >= effective_silence_db
    vad_mask = np.zeros(db.size, dtype=bool)
    vad_used = False
    vad_segs: list[tuple[float, float]] | None = None
    if use_vad:
        vad_segs = detect_vad_speech(
            samples,
            sr,
            threshold=0.30,
            min_speech_ms=max(150, int(min_speech_ms)),
            min_silence_ms=max(200, int(min_silence_ms * 0.7)),
            pad_ms=0,
        )
        if vad_segs is not None:
            vad_used = True
            for vs, ve in vad_segs:
                i0 = max(0, int(vs / hop_sec))
                i1 = min(db.size, int(ve / hop_sec))
                vad_mask[i0:i1] = True
                speech_mask[i0:i1] = True

    # Step 2: AutoCut speech-first interval logic
    min_sil_sec = max(0.12, float(min_silence_ms) / 1000.0)
    min_sp_sec = max(0.0, float(min_speech_ms) / 1000.0)
    pad_before = max(0.0, float(padding_before_ms) / 1000.0)
    pad_after = max(0.0, float(padding_after_ms) / 1000.0)

    raw_speech = _runs_from_mask(speech_mask, hop_sec, min_sec=0.02)
    # Drop stray blips/clicks shorter than "Keep talks longer than" (min_speech_ms)
    filtered_speech = [(s, e) for s, e in raw_speech if (e - s) >= min_sp_sec]
    # Bridge short pauses (< min_silence_ms) so natural rhythm stays intact
    bridged_speech = _merge_tuples(filtered_speech, duration=duration, min_gap=min_sil_sec)
    # Expand each kept speech block by padding_before and padding_after
    expanded_speech = _merge_tuples(
        [(s - pad_before, e + pad_after) for s, e in bridged_speech],
        duration=duration,
        min_gap=0.05,
    )

    segments: list[dict[str, Any]] = []

    # Step 3: Invert expanded speech intervals -> exact WYSIWYG silence cuts
    if not expanded_speech:
        if duration >= min_sil_sec:
            segments.append(
                {
                    "start": 0.0,
                    "end": round(duration, 3),
                    "type": "silence",
                    "label": "silence",
                    "confidence": 0.94,
                    "enabled": True,
                    "source": "acoustic",
                    "pre_padded": True,
                }
            )
    else:
        cursor = 0.0
        for ss, se in expanded_speech:
            if ss - cursor >= 0.08:
                segments.append(
                    {
                        "start": round(cursor, 3),
                        "end": round(ss, 3),
                        "type": "silence",
                        "label": "silence",
                        "confidence": 0.94,
                        "enabled": True,
                        "source": "acoustic",
                        "pre_padded": True,
                    }
                )
            cursor = max(cursor, se)
        if duration - cursor >= 0.08:
            segments.append(
                {
                    "start": round(cursor, 3),
                    "end": round(duration, 3),
                    "type": "silence",
                    "label": "silence",
                    "confidence": 0.94,
                    "enabled": True,
                    "source": "acoustic",
                    "pre_padded": True,
                }
            )

    # Step 4: Optional breath detection (strictly below main speech energy)
    if detect_breaths and breath_sensitivity > 0.01:
        sens = max(0.0, min(1.0, float(breath_sensitivity)))
        active_db = db[speech_mask]
        if active_db.size > 10:
            speech_p75 = float(np.percentile(active_db, 75))
            breath_db_high = min(speech_p75 - 10.0, effective_silence_db + 16.0)
            breath_db_low = effective_silence_db - 4.0
            flat_thresh = 0.24 - sens * 0.14
            zcr_thresh = 0.16 - sens * 0.06
            breath_mask = (
                (db >= breath_db_low)
                & (db <= breath_db_high)
                & (flatness >= max(0.08, flat_thresh))
                & (zcr >= max(0.06, zcr_thresh))
            )
            if vad_used:
                # Never tag neural speech frames as breath cuts
                breath_mask &= ~vad_mask
            bridge = max(1, int(0.03 / hop_sec))
            if bridge > 1:
                kernel = np.ones(bridge, dtype=np.int8)
                breath_mask = np.convolve(breath_mask.astype(np.int8), kernel, mode="same") > 0
            if vad_used:
                breath_mask &= ~vad_mask

            for bs, be in _runs_from_mask(breath_mask, hop_sec, min_sec=0.14, max_sec=1.1):
                segments.append(
                    {
                        "start": round(max(0.0, bs), 3),
                        "end": round(min(duration, be), 3),
                        "type": "breath",
                        "label": "breath",
                        "confidence": round(0.60 + sens * 0.25, 2),
                        "enabled": True,
                        "source": "acoustic",
                    }
                )

    # Step 5: Optional acoustic hesitation hum detection (off by default)
    if detect_hesitations and hesitation_sensitivity > 0.01:
        sens = max(0.0, min(1.0, float(hesitation_sensitivity)))
        voiced_mask = speech_mask & (flatness < 0.08) & (centroid > 180.0) & (centroid < 1900.0)
        win_frames = max(6, int(0.18 / hop_sec))
        candidate_runs = _runs_from_mask(voiced_mask, hop_sec, min_sec=0.22, max_sec=1.35)
        for hs, he in candidate_runs:
            s_idx = max(0, int(hs / hop_sec))
            e_idx = min(db.size, int(he / hop_sec))
            if e_idx - s_idx < win_frames:
                continue
            seg_c = centroid[s_idx:e_idx]
            seg_db = db[s_idx:e_idx]
            c_cv = float(np.std(seg_c) / (np.mean(seg_c) + 1e-6))
            db_std = float(np.std(seg_db))
            margin = max(2, int(0.08 / hop_sec))
            left_slice = db[max(0, s_idx - margin) : s_idx]
            right_slice = db[e_idx : min(db.size, e_idx + margin)]
            seg_mean_db = float(np.mean(seg_db))
            left_drop = (seg_mean_db - float(np.mean(left_slice))) if left_slice.size else 8.0
            right_drop = (seg_mean_db - float(np.mean(right_slice))) if right_slice.size else 8.0

            cv_limit = 0.14 + sens * 0.10
            db_limit = 4.5 + sens * 3.0
            drop_limit = 6.0 - sens * 3.0
            if c_cv < cv_limit and db_std < db_limit and left_drop >= drop_limit and right_drop >= drop_limit:
                segments.append(
                    {
                        "start": round(max(0.0, hs), 3),
                        "end": round(min(duration, he), 3),
                        "type": "filler",
                        "label": "hesitation",
                        "confidence": round(0.50 + sens * 0.25, 2),
                        "enabled": True,
                        "source": "acoustic",
                    }
                )

    return {
        "peaks": peaks,
        "segments": segments,
        "effective_silence_db": round(effective_silence_db, 1),
        "noise_floor_db": round(noise_floor_db, 1),
        "vad_used": vad_used,
        "vad_segments": vad_segs or [],
    }


def detect_trailing_steady_fillers(
    wav_path: Path,
    words: list[dict[str, Any]],
    vad_segments: list[tuple[float, float]],
    effective_silence_db: float = -45.0,
) -> list[dict[str, Any]]:
    """Detect untranscribed steady-vowel filler tails right after the last word in a VAD block."""
    samples, sr = load_wav_mono(wav_path)
    if samples.size == 0 or not words or not vad_segments:
        return []

    found: list[dict[str, Any]] = []
    db_floor = max(float(effective_silence_db) + 8.0, -38.0)

    for vs, ve in vad_segments:
        in_block = [w for w in words if float(w["end"]) > vs and float(w["start"]) < ve]
        if not in_block:
            continue
        last_w = max(in_block, key=lambda w: float(w["end"]))
        tail_start = float(last_w["end"])
        if ve - tail_start < 0.30:
            continue
        s0 = max(0, int(tail_start * sr))
        s1 = min(samples.size, int(ve * sr))
        if s1 - s0 < int(0.28 * sr):
            continue

        feats = _frame_features(samples[s0:s1], sr)
        db = feats["db"]
        if db.size < 20:
            continue
        flat = feats["flatness"]
        cent = feats["centroid"]
        hop_sec = float(feats["hop_sec"][0])

        vowel_mask = (db >= db_floor) & (flat < 0.02) & (cent >= 200.0) & (cent <= 2200.0)
        if int(vowel_mask.sum()) < 20:
            continue
        med_db = float(np.median(db[vowel_mask]))
        med_c = float(np.median(cent[vowel_mask]))
        steady_mask = (
            vowel_mask
            & (db <= med_db + 8.0)
            & (np.abs(cent - med_c) <= max(250.0, med_c * 0.30))
        )

        for rs, re_ in _runs_from_mask(steady_mask, hop_sec, min_sec=0.25, max_sec=2.5):
            si = max(0, int(rs / hop_sec))
            ei = min(db.size, int(re_ / hop_sec))
            if ei <= si:
                continue
            sc = cent[si:ei]
            sd = db[si:ei]
            core_c = sc[2:-2] if sc.size > 8 else sc
            core_d = sd[2:-2] if sd.size > 8 else sd
            cv = float(np.std(core_c) / (np.mean(core_c) + 1e-6))
            dstd = float(np.std(core_d))
            if cv < 0.16 and dstd < 4.5:
                found.append(
                    {
                        "start": round(tail_start + rs, 3),
                        "end": round(tail_start + re_, 3),
                        "type": "filler",
                        "label": "hesitation",
                        "confidence": 0.78,
                        "enabled": True,
                        "source": "ai",
                        "pre_padded": True,
                    }
                )
    return found
