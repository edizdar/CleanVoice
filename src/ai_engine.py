"""Embedded faster-whisper engine for word-level transcription & filler detection."""

from __future__ import annotations

import ctypes
import os
import re
import threading
from pathlib import Path
from typing import Any, Callable

from src.paths import get_models_dir

DEFAULT_FILLERS_TR = [
    "ha", "hı", "hıı", "hııı", "he", "ıı", "ııı", "ee", "eee", "aa", "aaa",
    "öö", "ööö", "uu", "uuu", "hmm", "hmmm", "hm", "hım", "hımm", "ıhm", "ıh",
    "mmm", "mm", "eh", "ehe", "ah", "oh",
]
DEFAULT_FILLERS_EN = [
    "um", "uh", "er", "erm", "uhm", "ah", "eh", "hmm", "hm", "mm", "mmm",
]
DEFAULT_FILLERS = sorted(set(DEFAULT_FILLERS_TR + DEFAULT_FILLERS_EN))

_AVAILABLE_MODELS = {"tiny", "base", "small"}
_MODEL_LOCK = threading.Lock()
_LOADED_MODELS: dict[str, Any] = {}

_STATUS_LOCK = threading.Lock()
_MODEL_STATUS: dict[str, Any] = {
    "state": "idle",  # idle | downloading | ready | error
    "model": None,
    "device": None,
    "message": "",
}


def is_ai_available() -> bool:
    """Return True if faster-whisper is importable in this runtime."""
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


def is_model_cached(model_size: str) -> bool:
    """Return True if the requested faster-whisper model is already downloaded locally."""
    size = model_size if model_size in _AVAILABLE_MODELS else "base"
    repo_dir = get_models_dir() / f"models--Systran--faster-whisper-{size}"
    snaps_dir = repo_dir / "snapshots"
    if not snaps_dir.exists():
        return False
    for snap in snaps_dir.iterdir():
        model_bin = snap / "model.bin"
        if model_bin.exists() and model_bin.stat().st_size > 1_000_000:
            return True
    return False


def get_cached_models() -> list[str]:
    """Return list of faster-whisper model sizes already present on disk."""
    return [m for m in ("tiny", "base", "small") if is_model_cached(m)]


def get_ai_status() -> dict[str, Any]:
    with _STATUS_LOCK:
        return dict(_MODEL_STATUS, available=is_ai_available(), cached_models=get_cached_models())


def _set_status(state: str, model: str | None = None, device: str | None = None, message: str = "") -> None:
    with _STATUS_LOCK:
        _MODEL_STATUS.update(
            {
                "state": state,
                "model": model,
                "device": device,
                "message": message,
            }
        )


def collapse_repeats(word: str) -> str:
    """Collapse 2+ consecutive identical letters: 'ıııı' -> 'ı', 'hmmm' -> 'hm'."""
    return re.sub(r"(.)\1+", r"\1", word)


def normalize_word(raw: str) -> str:
    """Normalize a word for filler/repeat/profanity matching (keeps Turkish letters)."""
    cleaned = raw.strip().lower()
    cleaned = re.sub(r"[^a-z0-9çğıöşüâîû]", "", cleaned)
    return cleaned


def _detect_device() -> tuple[str, str]:
    """Choose CUDA only if ctranslate2 AND cublas64_12.dll are usable; otherwise CPU int8."""
    try:
        import ctranslate2  # type: ignore

        if ctranslate2.get_cuda_device_count() > 0:
            if os.name == "nt":
                ctypes.WinDLL("cublas64_12.dll")
            return "cuda", "float16"
    except Exception:
        pass
    return "cpu", "int8"


def _load_model(
    model_size: str,
    force_cpu: bool = False,
    on_stage: Callable[[str], None] | None = None,
) -> tuple[Any, str]:
    size = model_size if model_size in _AVAILABLE_MODELS else "base"
    with _MODEL_LOCK:
        if force_cpu and size in _LOADED_MODELS:
            _, cached_dev = _LOADED_MODELS[size]
            if cached_dev == "cuda":
                _LOADED_MODELS.pop(size, None)

        if size in _LOADED_MODELS:
            model_obj, dev = _LOADED_MODELS[size]
            _set_status("ready", size, dev)
            return model_obj, dev

        from faster_whisper import WhisperModel  # type: ignore

        models_dir = str(get_models_dir())
        device, compute_type = ("cpu", "int8") if force_cpu else _detect_device()
        cached = is_model_cached(size)
        if cached:
            _set_status("loading", size, device)
            if on_stage is not None:
                on_stage("loading_model")
        else:
            _set_status("downloading", size, device)
            if on_stage is not None:
                on_stage("downloading_model")

        try:
            model = WhisperModel(
                size,
                device=device,
                compute_type=compute_type,
                download_root=models_dir,
            )
            _LOADED_MODELS[size] = (model, device)
            _set_status("ready", size, device)
            return model, device
        except Exception as exc:
            if device == "cuda":
                try:
                    model = WhisperModel(
                        size,
                        device="cpu",
                        compute_type="int8",
                        download_root=models_dir,
                    )
                    _LOADED_MODELS[size] = (model, "cpu")
                    _set_status("ready", size, "cpu")
                    return model, "cpu"
                except Exception as cpu_exc:
                    _set_status("error", size, "cpu", str(cpu_exc)[:250])
                    raise
            _set_status("error", size, device, str(exc)[:250])
            raise


def _run_transcribe(
    model: Any,
    wav_path: Path,
    duration: float,
    language: str,
    on_progress: Callable[[float], None] | None = None,
) -> tuple[list[dict[str, Any]], Any]:
    lang_arg = None if (not language or language == "auto") else language
    prompt = "ha, hı, hıı, hııı, he, ıı, ııı, ee, eee, aa, aaa, öö, hım, hımm, hmm, hmmm, mmm, ıhm, ıh, um, uh, er, ah, erm"

    segments_iter, info = model.transcribe(
        str(wav_path),
        language=lang_arg,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={
            "threshold": 0.25,
            "min_speech_duration_ms": 100,
            "min_silence_duration_ms": 400,
            "speech_pad_ms": 250,
        },
        initial_prompt=prompt,
        condition_on_previous_text=False,
    )

    words: list[dict[str, Any]] = []
    for tr_seg in segments_iter:
        if on_progress is not None and duration > 0:
            try:
                on_progress(min(1.0, max(0.0, float(getattr(tr_seg, "end", 0.0)) / duration)))
            except Exception:
                pass
        seg_words = getattr(tr_seg, "words", None) or []
        for w in seg_words:
            raw_word = str(getattr(w, "word", "") or "").strip()
            norm = normalize_word(raw_word)
            if not raw_word or not norm:
                continue
            ws = max(0.0, float(getattr(w, "start", 0.0)))
            if duration > 0 and ws >= duration:
                continue
            we = min(duration, max(ws + 0.05, float(getattr(w, "end", ws + 0.15)))) if duration > 0 else max(ws + 0.05, float(getattr(w, "end", ws + 0.15)))
            if we <= ws:
                continue
            prob = float(getattr(w, "probability", 0.75) or 0.75)
            words.append(
                {
                    "word": raw_word,
                    "norm": norm,
                    "start": round(ws, 3),
                    "end": round(we, 3),
                    "probability": round(min(0.99, max(0.1, prob)), 2),
                }
            )
    return words, info


def transcribe_words(
    wav_path: Path,
    duration: float,
    model_size: str = "base",
    language: str = "auto",
    on_progress: Callable[[float], None] | None = None,
    on_stage: Callable[[str], None] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run faster-whisper once with automatic CPU fallback if CUDA fails at runtime."""
    if not is_ai_available():
        return [], {"used": False, "reason": "AI_NOT_INSTALLED"}

    lang_arg = None if (not language or language == "auto") else language
    device = "cpu"
    try:
        model, device = _load_model(model_size, on_stage=on_stage)
        if on_stage is not None:
            on_stage("transcribing")
        try:
            words, info = _run_transcribe(model, wav_path, duration, language, on_progress)
        except Exception:
            if device == "cuda":
                model, device = _load_model(model_size, force_cpu=True, on_stage=on_stage)
                if on_stage is not None:
                    on_stage("transcribing")
                words, info = _run_transcribe(model, wav_path, duration, language, on_progress)
            else:
                raise

        return words, {
            "used": True,
            "model": model_size if model_size in _AVAILABLE_MODELS else "base",
            "device": device,
            "detected_language": getattr(info, "language", lang_arg or "unknown"),
            "word_count": len(words),
        }
    except Exception as exc:
        return [], {
            "used": False,
            "reason": "AI_FALLBACK",
            "detail": str(exc)[:250],
        }


def match_fillers_from_words(
    words: list[dict[str, Any]],
    custom_fillers: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Match filler/hesitation words against a pre-transcribed word list."""
    if not words:
        return []

    exact_fillers: set[str] = set()
    collapsed_fillers: set[str] = set()
    custom_exact: set[str] = set()

    combined_list = list(DEFAULT_FILLERS)
    if custom_fillers:
        for c in custom_fillers:
            cn = normalize_word(c)
            if cn:
                custom_exact.add(cn)
        combined_list.extend(custom_fillers)

    for item in combined_list:
        norm = normalize_word(item)
        if not norm:
            continue
        exact_fillers.add(norm)
        if len(norm) <= 5:
            collapsed_fillers.add(collapse_repeats(norm))

    found: list[dict[str, Any]] = []
    for w in words:
        raw_text = str(w.get("word", "") or "").strip()
        # Skip Turkish case suffixes split by Whisper (e.g. "'a", "'ı")
        if raw_text.startswith(("'", "\u2019")):
            continue
        norm = str(w.get("norm") or normalize_word(raw_text))
        if not norm:
            continue
        # Skip single-character tokens unless explicitly provided by user
        if len(norm) == 1 and norm not in custom_exact:
            continue
        is_match = norm in exact_fillers
        if not is_match and len(norm) <= 6:
            is_match = collapse_repeats(norm) in collapsed_fillers and len(norm) >= 2
        if is_match:
            ws = float(w["start"])
            we = float(w["end"])
            if we - ws >= 0.05:
                prob = float(w.get("probability", 0.75) or 0.75)
                found.append(
                    {
                        "start": round(ws, 3),
                        "end": round(we, 3),
                        "type": "filler",
                        "label": str(w.get("word", norm)).strip(".,!?;:\"'") or norm,
                        "confidence": round(min(0.99, max(0.45, prob)), 2),
                        "enabled": True,
                        "source": "ai",
                    }
                )
    return found


def detect_ai_fillers(
    wav_path: Path,
    duration: float,
    model_size: str = "base",
    language: str = "auto",
    custom_fillers: list[str] | None = None,
    words: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Transcribe word timestamps via faster-whisper (if needed) and return matching fillers."""
    if words is not None:
        found = match_fillers_from_words(words, custom_fillers=custom_fillers)
        return found, {"used": True, "filler_count": len(found), "word_count": len(words)}

    tr_words, info = transcribe_words(wav_path, duration, model_size=model_size, language=language)
    if not info.get("used"):
        return [], info
    found = match_fillers_from_words(tr_words, custom_fillers=custom_fillers)
    info["filler_count"] = len(found)
    return found, info
