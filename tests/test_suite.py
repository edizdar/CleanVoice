"""Comprehensive end-to-end test suite covering CleanVoice v1.1.0 scenarios 1-17."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from src.autocut_features import (  # noqa: E402
    detect_profanity,
    detect_repeated_takes,
    find_viral_clips,
    generate_ass,
    generate_chapters,
    generate_edl,
    generate_fcpxml,
    generate_srt,
    generate_vtt,
)
from src.acoustic_engine import estimate_optimal_threshold  # noqa: E402
from src.ai_engine import match_fillers_from_words  # noqa: E402
from src.ffmpeg_utils import compute_keep_intervals, export_cleaned_media, get_ffmpeg_exe, probe_media  # noqa: E402
from src.processor import PRESETS, SessionManager, merge_detected_segments, protect_speech_segments  # noqa: E402
from src.server import app  # noqa: E402
from src.updater import check_for_updates  # noqa: E402
from src.version import AUTHOR, AUTHOR_URL, VERSION_LABEL  # noqa: E402


def _ff(args: list[str]) -> None:
    ff = get_ffmpeg_exe()
    assert ff, "FFmpeg not available"
    proc = subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True)
    assert proc.returncode == 0, f"FFmpeg failed: {proc.stderr}"


def create_fixtures(tmp: Path) -> dict[str, Path]:
    mixed_wav = tmp / "mixed.wav"
    _ff([
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
        "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=1.2",
        "-f", "lavfi", "-i", "anoisesrc=d=0.35:c=white:r=16000:a=0.12",
        "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=0.9",
        "-f", "lavfi", "-i", "sine=frequency=520:duration=1.5",
        "-f", "lavfi", "-i", "sine=frequency=220:duration=0.6",
        "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=0.9",
        "-f", "lavfi", "-i", "sine=frequency=380:duration=1.0",
        "-filter_complex", "[0:a][1:a][2:a][3:a][4:a][5:a][6:a][7:a]concat=n=8:v=0:a=1[a]",
        "-map", "[a]", "-ar", "16000", "-ac", "1", str(mixed_wav),
    ])

    sample_mp4 = tmp / "sample.mp4"
    _ff([
        "-f", "lavfi", "-i", "color=c=0x112233:s=320x240:r=25:d=7.95",
        "-i", str(mixed_wav),
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(sample_mp4),
    ])

    no_audio_mp4 = tmp / "no_audio.mp4"
    _ff([
        "-f", "lavfi", "-i", "color=c=black:s=160x120:r=15:d=2",
        "-c:v", "libx264", "-preset", "ultrafast", "-an", str(no_audio_mp4),
    ])

    silent_wav = tmp / "silent.wav"
    _ff(["-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=3.0", "-ar", "16000", "-ac", "1", str(silent_wav)])

    pure_wav = tmp / "pure.wav"
    _ff(["-f", "lavfi", "-i", "sine=frequency=440:duration=2.5", "-ar", "16000", "-ac", "1", str(pure_wav)])

    turkish_wav = tmp / "örnek kayıt ğüşiöç.wav"
    turkish_wav.write_bytes(mixed_wav.read_bytes())

    corrupt_mp3 = tmp / "corrupt.mp3"
    corrupt_mp3.write_bytes(b"not-a-real-mp3-data-1234567890")
    empty_wav = tmp / "empty.wav"
    empty_wav.write_bytes(b"")
    bad_ext = tmp / "notes.txt"
    bad_ext.write_text("hello", encoding="utf-8")

    return {
        "mixed_wav": mixed_wav,
        "sample_mp4": sample_mp4,
        "no_audio_mp4": no_audio_mp4,
        "silent_wav": silent_wav,
        "pure_wav": pure_wav,
        "turkish_wav": turkish_wav,
        "corrupt_mp3": corrupt_mp3,
        "empty_wav": empty_wav,
        "bad_ext": bad_ext,
    }


def _wait_job(client: TestClient, job_id: str, timeout: float = 45.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/status/{job_id}")
        assert r.status_code == 200
        data = r.json()
        if data["state"] in {"done", "error"}:
            return data
        time.sleep(0.15)
    raise AssertionError(f"Job {job_id} timed out")


def _upload(client: TestClient, path: Path) -> tuple[int, dict]:
    with open(path, "rb") as f:
        r = client.post("/api/upload", files={"file": (path.name, f, "application/octet-stream")})
    return r.status_code, r.json()


def run_all() -> None:
    results: list[tuple[str, bool, str]] = []
    client = TestClient(app)

    def check(name: str, fn) -> None:
        try:
            detail = fn()
            results.append((name, True, detail or "OK"))
            print(f"[PASS] {name} — {detail or 'OK'}")
        except Exception as exc:
            results.append((name, False, str(exc)))
            print(f"[FAIL] {name} — {exc}")

    with tempfile.TemporaryDirectory(prefix="cv_test_") as td:
        tmp = Path(td)
        fx = create_fixtures(tmp)

        def s1():
            code, up = _upload(client, fx["mixed_wav"])
            assert code == 200, up
            sid = up["session_id"]
            orig_dur = up["media_info"]["duration"]
            an = client.post(f"/api/analyze/{sid}", json={"use_ai": False, "silence_threshold_db": -38, "min_silence_ms": 400}).json()
            assert len(an["segments"]) >= 2
            pr = client.post(f"/api/process/{sid}", json={"mode": "cut", "output_format": "wav", "padding_ms": 60, "crossfade_ms": 20, "segments": an["segments"]}).json()
            job = _wait_job(client, pr["job_id"])
            assert job["state"] == "done", job
            cleaned = job["stats"]["cleaned_duration"]
            assert cleaned < orig_dur - 1.0
            dl = client.get(f"/api/download/{sid}")
            assert dl.status_code == 200 and len(dl.content) > 1000
            return f"orig={orig_dur:.2f}s -> cleaned={cleaned:.2f}s, segs={len(an['segments'])}"

        check("1. Audio Jump Cut", s1)

        def s2():
            code, up = _upload(client, fx["mixed_wav"])
            assert code == 200
            sid = up["session_id"]
            orig_dur = up["media_info"]["duration"]
            an = client.post(f"/api/analyze/{sid}", json={"use_ai": False}).json()
            pr = client.post(f"/api/process/{sid}", json={"mode": "mute", "output_format": "mp3", "mute_gain": 0.0, "segments": an["segments"]}).json()
            job = _wait_job(client, pr["job_id"])
            assert job["state"] == "done", job
            out_path = tmp / "s2_out.mp3"
            out_path.write_bytes(client.get(f"/api/download/{sid}").content)
            out_info = probe_media(out_path)
            assert abs(out_info["duration"] - orig_dur) < 0.25
            return f"preserved={out_info['duration']:.2f}s"

        check("2. Audio Mute Mode", s2)

        def s3():
            code, up = _upload(client, fx["sample_mp4"])
            assert code == 200 and up["media_info"]["has_video"] is True
            sid = up["session_id"]
            orig_dur = up["media_info"]["duration"]
            an = client.post(f"/api/analyze/{sid}", json={"use_ai": False, "min_silence_ms": 400}).json()
            job_cut = _wait_job(client, client.post(f"/api/process/{sid}", json={"mode": "cut", "output_format": "mp4", "segments": an["segments"]}).json()["job_id"])
            assert job_cut["state"] == "done", job_cut
            cut_file = tmp / "s3_cut.mp4"
            cut_file.write_bytes(client.get(f"/api/download/{sid}").content)
            cut_info = probe_media(cut_file)
            assert cut_info["has_video"] and cut_info["has_audio"] and cut_info["duration"] < orig_dur - 1.0
            job_mute = _wait_job(client, client.post(f"/api/process/{sid}", json={"mode": "mute", "output_format": "mp4", "segments": an["segments"]}).json()["job_id"])
            assert job_mute["state"] == "done", job_mute
            mute_file = tmp / "s3_mute.mp4"
            mute_file.write_bytes(client.get(f"/api/download/{sid}").content)
            mute_info = probe_media(mute_file)
            assert mute_info["has_video"] and mute_info["has_audio"] and abs(mute_info["duration"] - orig_dur) < 0.3
            return f"cut={cut_info['duration']:.2f}s, mute={mute_info['duration']:.2f}s"

        check("3. Video MP4 Jump Cut & Mute", s3)

        def s4():
            _, up = _upload(client, fx["mixed_wav"])
            sid = up["session_id"]
            an = client.post(f"/api/analyze/{sid}", json={"use_ai": False, "min_silence_ms": 400}).json()
            segs_all = [dict(s, enabled=True) for s in an["segments"]]
            segs_one = [dict(s, enabled=(i == 0)) for i, s in enumerate(an["segments"])]
            j_all = _wait_job(client, client.post(f"/api/process/{sid}", json={"mode": "cut", "output_format": "wav", "segments": segs_all}).json()["job_id"])
            j_one = _wait_job(client, client.post(f"/api/process/{sid}", json={"mode": "cut", "output_format": "wav", "segments": segs_one}).json()["job_id"])
            assert j_one["stats"]["cleaned_duration"] > j_all["stats"]["cleaned_duration"]
            return f"all={j_all['stats']['cleaned_duration']:.2f}s < one={j_one['stats']['cleaned_duration']:.2f}s"

        check("4. Segment Exclusion Toggle", s4)

        def s5():
            _, up = _upload(client, fx["mixed_wav"])
            sid = up["session_id"]
            loose = client.post(f"/api/analyze/{sid}", json={"use_ai": False, "silence_threshold_db": -55, "min_silence_ms": 1500, "detect_breaths": False}).json()
            tight = client.post(f"/api/analyze/{sid}", json={"use_ai": False, "silence_threshold_db": -25, "min_silence_ms": 200, "detect_breaths": True, "breath_sensitivity": 0.9}).json()
            assert len(tight["segments"]) > len(loose["segments"])
            return f"loose={len(loose['segments'])} vs tight={len(tight['segments'])}"

        check("5. Settings Change Sensitivity", s5)

        def s6():
            c1, d1 = _upload(client, fx["bad_ext"])
            assert c1 == 400 and d1["error_code"] == "UNSUPPORTED_FORMAT"
            c2, d2 = _upload(client, fx["empty_wav"])
            assert c2 == 400 and d2["error_code"] == "EMPTY_FILE"
            c3, d3 = _upload(client, fx["corrupt_mp3"])
            assert c3 == 400 and d3["error_code"] == "INVALID_MEDIA"
            c4, d4 = _upload(client, fx["no_audio_mp4"])
            assert c4 == 400 and d4["error_code"] == "NO_AUDIO_STREAM"
            return "4/4 bad inputs rejected cleanly"

        check("6. Invalid Inputs Handled", s6)

        def s7():
            _, up_s = _upload(client, fx["silent_wav"])
            sid_s = up_s["session_id"]
            an_s = client.post(f"/api/analyze/{sid_s}", json={"use_ai": False, "silence_threshold_db": -30, "min_silence_ms": 300}).json()
            j_s = _wait_job(client, client.post(f"/api/process/{sid_s}", json={"mode": "cut", "output_format": "wav", "padding_ms": 0, "segments": an_s["segments"]}).json()["job_id"])
            assert j_s["state"] == "error" and j_s["error_code"] == "NO_REMAINING_AUDIO", j_s
            _, up_p = _upload(client, fx["pure_wav"])
            sid_p = up_p["session_id"]
            an_p = client.post(f"/api/analyze/{sid_p}", json={"use_ai": False, "detect_breaths": False, "detect_hesitations": False}).json()
            assert len(an_p["segments"]) == 0
            j_p = _wait_job(client, client.post(f"/api/process/{sid_p}", json={"mode": "cut", "output_format": "wav", "segments": []}).json()["job_id"])
            assert j_p["state"] == "done" and j_p["stats"]["removed_count"] == 0
            _, up_m = _upload(client, fx["mixed_wav"])
            sid_m = up_m["session_id"]
            an_m = client.post(f"/api/analyze/{sid_m}", json={"use_ai": False}).json()
            segs_off = [dict(s, enabled=False) for s in an_m["segments"]]
            j_m = _wait_job(client, client.post(f"/api/process/{sid_m}", json={"mode": "cut", "output_format": "wav", "segments": segs_off}).json()["job_id"])
            assert j_m["state"] == "done" and j_m["stats"]["removed_count"] == 0
            return "silent/zero/all-disabled handled safely"

        check("7. Boundary Cases", s7)

        def s8():
            code, up = _upload(client, fx["turkish_wav"])
            assert code == 200
            sid = up["session_id"]
            an = client.post(f"/api/analyze/{sid}", json={"use_ai": False}).json()
            j = _wait_job(client, client.post(f"/api/process/{sid}", json={"mode": "cut", "output_format": "wav", "segments": an["segments"]}).json()["job_id"])
            assert j["state"] == "done"
            dl = client.get(f"/api/download/{sid}")
            assert dl.status_code == 200 and "filename*=UTF-8''" in dl.headers.get("content-disposition", "")
            return "Content-Disposition UTF-8 OK"

        check("8. Turkish Filename & Spaces", s8)

        def s9():
            upd = check_for_updates(timeout_sec=1.5)
            assert "update_available" in upd and "current_version" in upd
            info = client.get("/api/info").json()
            assert info["ffmpeg_available"] is True and info["version_label"] == VERSION_LABEL
            return f"version={info['version_label']}, ai={info['ai_available']}"

        check("9. Update Check & API Info", s9)

        def s10():
            mgr = SessionManager(max_sessions=10, ttl_seconds=60)
            for i in range(3):
                src = tmp / f"clean_{i}.wav"
                src.write_bytes(fx["pure_wav"].read_bytes())
                mgr.create_session(src.name, src)
            mgr.ttl_seconds = 0
            time.sleep(0.05)
            removed = mgr.cleanup_old()
            assert removed == 3, f"Expected 3, got {removed}"
            return f"cleaned {removed} expired sessions"

        check("10. Session Cleanup & Lock", s10)

        def s11():
            i18n_src = (ROOT / "web" / "i18n.js").read_text(encoding="utf-8")
            tr_block = i18n_src.split("tr: {")[1].split("en: {")[0]
            en_block = i18n_src.split("en: {")[1]
            tr_keys = set(re.findall(r"^\s*([a-zA-Z0-9_]+)\s*:", tr_block, re.MULTILINE))
            en_keys = set(re.findall(r"^\s*([a-zA-Z0-9_]+)\s*:", en_block, re.MULTILINE))
            missing_en = tr_keys - en_keys
            missing_tr = en_keys - tr_keys
            assert not missing_en and not missing_tr, f"en_miss={missing_en}, tr_miss={missing_tr}"
            html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
            assert AUTHOR in html and AUTHOR_URL in html and VERSION_LABEL in html
            assert not re.search(r"[\U0001F1E6-\U0001F1FF]", html + i18n_src), "Flag emoji found!"
            css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
            assert "@media (max-width: 640px)" in css
            for icon in ("logo.svg", "favicon.svg", "icon.ico", "icon-192.png", "icon-512.png", "apple-touch-icon.png"):
                assert (ROOT / "assets" / icon).exists()
            assert (ROOT / "LICENSE").exists() and AUTHOR in (ROOT / "LICENSE").read_text(encoding="utf-8")
            assert (ROOT / "README.md").exists() and VERSION_LABEL in (ROOT / "README.md").read_text(encoding="utf-8")
            return f"i18n={len(tr_keys)} keys (100% parity), standards OK"

        check("11. UI, i18n & Kodlama Standards", s11)

        # Scenario 12: AutoCut Repeat Detection
        def s12():
            words = [
                {"word": "Bugün", "norm": "bugün", "start": 0.0, "end": 0.4, "probability": 0.9},
                {"word": "sizlere", "norm": "sizlere", "start": 0.4, "end": 0.8, "probability": 0.9},
                {"word": "harika", "norm": "harika", "start": 0.8, "end": 1.2, "probability": 0.9},
                {"word": "Bugün", "norm": "bugün", "start": 1.9, "end": 2.3, "probability": 0.95},
                {"word": "sizlere", "norm": "sizlere", "start": 2.3, "end": 2.7, "probability": 0.95},
                {"word": "harika", "norm": "harika", "start": 2.7, "end": 3.1, "probability": 0.95},
                {"word": "bir", "norm": "bir", "start": 3.1, "end": 3.3, "probability": 0.95},
                {"word": "video", "norm": "video", "start": 3.3, "end": 3.7, "probability": 0.95},
            ]
            reps = detect_repeated_takes(words)
            assert len(reps) == 1 and reps[0]["type"] == "repeat" and reps[0]["start"] == 0.0, reps
            return f"detected retake: '{reps[0]['label']}'"

        check("12. AutoCut Repeat Detection", s12)

        # Scenario 13: AutoProfanity Detection + Bleep Export
        def s13():
            words = [
                {"word": "Bu", "norm": "bu", "start": 0.0, "end": 0.3, "probability": 0.9},
                {"word": "fuck", "norm": "fuck", "start": 1.0, "end": 1.5, "probability": 0.95},
                {"word": "harika", "norm": "harika", "start": 2.0, "end": 2.4, "probability": 0.9},
            ]
            profs = detect_profanity(words)
            assert len(profs) == 1 and profs[0]["label"] == "f**k", profs
            out_bleep = tmp / "bleep_out.wav"
            info = probe_media(fx["mixed_wav"])
            res = export_cleaned_media(
                fx["mixed_wav"], out_bleep, info,
                segments=[], mode="mute",
                profanity_segments=profs, profanity_mode="bleep",
            )
            assert out_bleep.exists() and probe_media(out_bleep)["has_audio"]
            return f"masked={profs[0]['label']}, bleep_dur={res['cleaned_duration']:.2f}s"

        check("13. AutoProfanity & Bleep Export", s13)

        # Scenario 14: AutoCaptions (SRT/VTT/ASS) + Video Burn-in
        def s14():
            words = [
                {"word": "Merhaba", "norm": "merhaba", "start": 0.2, "end": 0.8, "probability": 0.95},
                {"word": "dünya", "norm": "dünya", "start": 0.9, "end": 1.5, "probability": 0.95},
                {"word": "CleanVoice", "norm": "cleanvoice", "start": 1.6, "end": 2.3, "probability": 0.95},
            ]
            srt = generate_srt(words)
            vtt = generate_vtt(words)
            ass = generate_ass(words, style="social", video_w=320, video_h=240)
            assert "-->" in srt and "WEBVTT" in vtt and r"\k" in ass
            ass_file = tmp / "burn.ass"
            ass_file.write_text(ass, encoding="utf-8")
            out_vid = tmp / "captioned.mp4"
            info = probe_media(fx["sample_mp4"])
            export_cleaned_media(
                fx["sample_mp4"], out_vid, info,
                segments=[], mode="mute", ass_path=ass_file,
            )
            out_info = probe_media(out_vid)
            assert out_info["has_video"] and out_info["has_audio"]
            return f"SRT/VTT/ASS generated + burn-in OK ({out_info['resolution']})"

        check("14. AutoCaptions SRT/VTT/ASS Burn-in", s14)

        # Scenario 15: AutoZoom + AutoResize (9:16 crop & blur)
        def s15():
            info = probe_media(fx["sample_mp4"])
            segs = [{"start": 1.6, "end": 2.6, "type": "silence", "enabled": True}]
            out_crop = tmp / "zoom_916_crop.mp4"
            export_cleaned_media(
                fx["sample_mp4"], out_crop, info, segments=segs, mode="cut",
                auto_zoom=True, zoom_factor=1.15, aspect_ratio="9:16", resize_mode="crop",
            )
            ci = probe_media(out_crop)
            assert ci["resolution"] == "720x1280", f"Expected 720x1280, got {ci['resolution']}"

            out_blur = tmp / "resize_916_blur.mp4"
            export_cleaned_media(
                fx["sample_mp4"], out_blur, info, segments=[], mode="mute",
                aspect_ratio="9:16", resize_mode="blur",
            )
            bi = probe_media(out_blur)
            assert bi["resolution"] == "720x1280", f"Expected 720x1280, got {bi['resolution']}"
            return f"crop={ci['resolution']}, blur={bi['resolution']}"

        check("15. AutoZoom & AutoResize 9:16", s15)

        # Scenario 16: AutoChapters & AutoViral + Clip Export API
        def s16():
            _, up = _upload(client, fx["sample_mp4"])
            sid = up["session_id"]
            an = client.post(f"/api/analyze/{sid}", json={"use_ai": False}).json()
            assert "chapters" in an and len(an["chapters"]["chapters"]) >= 1
            assert "viral_clips" in an and len(an["viral_clips"]) >= 1
            clip_req = client.post(f"/api/viral-clip/{sid}", json={"start": 0.0, "end": 3.5, "aspect_ratio": "9:16", "resize_mode": "crop"})
            assert clip_req.status_code == 200, clip_req.text
            cd = clip_req.json()
            dl = client.get(cd["download_url"])
            assert dl.status_code == 200 and len(dl.content) > 2000
            return f"chapters={len(an['chapters']['chapters'])}, clips={len(an['viral_clips'])}, clip_bytes={len(dl.content)}"

        check("16. AutoChapters & AutoViral Clip", s16)

        # Scenario 17: Audio Polish + EDL & FCPXML Export API
        def s17():
            _, up = _upload(client, fx["mixed_wav"])
            sid = up["session_id"]
            an = client.post(f"/api/analyze/{sid}", json={"use_ai": False}).json()
            j = _wait_job(client, client.post(f"/api/process/{sid}", json={
                "mode": "cut", "output_format": "wav", "audio_polish": True, "segments": an["segments"]
            }).json()["job_id"])
            assert j["state"] == "done", j
            edl = client.get(f"/api/export/{sid}/edl")
            xml = client.get(f"/api/export/{sid}/fcpxml")
            assert edl.status_code == 200 and "TITLE:" in edl.text
            assert xml.status_code == 200 and "<fcpxml" in xml.text
            return "Audio polish + EDL + FCPXML verified"

        check("17. Audio Polish, EDL & FCPXML", s17)

        # Scenario 18: AI Speech-Protection Guard & Auto Noise-Floor
        def s18():
            ac_segs = [
                {"start": 0.0, "end": 6.25, "type": "silence", "label": "silence", "enabled": True, "source": "acoustic"},
                {"start": 7.93, "end": 8.62, "type": "silence", "label": "silence", "enabled": True, "source": "acoustic"},
                {"start": 10.0, "end": 10.35, "type": "filler", "label": "hesitation", "enabled": True, "source": "acoustic"},
            ]
            words = [
                {"word": "Erhan", "norm": "erhan", "start": 5.94, "end": 6.62},
                {"word": "Şu", "norm": "şu", "start": 8.48, "end": 8.66},
                {"word": "Bu", "norm": "bu", "start": 10.0, "end": 10.4},
            ]
            safe = protect_speech_segments(ac_segs, words, excluded_word_intervals=[], min_silence_sec=0.5, guard_margin=0.12)
            # Only 0.0..5.82 should remain; 7.93..8.36 (0.43s < 0.5s) and acoustic filler dropped
            assert len(safe) == 1 and safe[0]["end"] <= 5.83, safe
            for seg in safe:
                for w in words:
                    assert min(seg["end"], w["end"]) - max(seg["start"], w["start"]) <= 0.0, f"Overlap: {seg} vs {w}"
            return f"clamped safely: {safe[0]['start']}->{safe[0]['end']}, 0 word overlaps"

        check("18. Speech-Protection Guard", s18)

        # Scenario 19: Code Review Regression Guards (Bugs A–F)
        def s19():
            # A: 0.30s AI filler must NOT be cancelled by 160ms padding
            ai_filler = [{"start": 5.0, "end": 5.30, "type": "filler", "enabled": True, "source": "ai"}]
            _, rem = compute_keep_intervals(ai_filler, duration=10.0, padding_ms=160)
            assert len(rem) == 1, f"Bug A regressed: AI filler cancelled by padding: {rem}"

            # B: Normal consecutive sentences must NOT be flagged as retakes
            def mk(text: str, t0: float) -> list[dict]:
                out, t = [], t0
                for w in text.split():
                    out.append({"word": w, "norm": w.lower().strip(".,"), "start": t, "end": t + 0.3, "probability": 0.9})
                    t += 0.32
                return out

            assert detect_repeated_takes(mk("Bu çok güzel bir şey.", 0.0) + mk("Bu çok önemli bir konu.", 2.2)) == []
            assert detect_repeated_takes(mk("Evet aynen öyle", 0.0) + mk("evet aynen katılıyorum", 1.6)) == []

            # E: Whisper-split Turkish suffixes & single-char 'ı' must NOT be matched as fillers
            tr_suffix_words = [
                {"word": "'ı", "norm": "ı", "start": 1.0, "end": 1.2, "probability": 0.9},
                {"word": "'a", "norm": "a", "start": 2.0, "end": 2.2, "probability": 0.9},
                {"word": "ı", "norm": "ı", "start": 3.0, "end": 3.2, "probability": 0.9},
                {"word": "ııı", "norm": "ııı", "start": 4.0, "end": 4.4, "probability": 0.9},
            ]
            matched = match_fillers_from_words(tr_suffix_words)
            assert len(matched) == 1 and matched[0]["norm" if "norm" in matched[0] else "label"] == "ııı", matched

            # D: merge_detected_segments must NOT merge profanity with silence or enabled=False with enabled=True
            merged = merge_detected_segments([
                {"start": 1.0, "end": 1.5, "type": "profanity", "label": "f**k", "enabled": True, "source": "ai"},
                {"start": 1.52, "end": 2.5, "type": "silence", "label": "silence", "enabled": True, "source": "acoustic"},
                {"start": 3.0, "end": 4.0, "type": "repeat", "label": "test...", "enabled": False, "source": "ai"},
                {"start": 4.02, "end": 5.0, "type": "silence", "label": "silence", "enabled": True, "source": "acoustic"},
            ])
            assert len(merged) == 4, f"Bug D regressed: unexpected merge: {merged}"

            # Background analyze endpoint
            _, up_bg = _upload(client, fx["mixed_wav"])
            sid_bg = up_bg["session_id"]
            bg_resp = client.post(f"/api/analyze/{sid_bg}?background=1", json={"use_ai": False})
            assert bg_resp.status_code == 200 and "job_id" in bg_resp.json(), bg_resp.text
            bg_job = _wait_job(client, bg_resp.json()["job_id"])
            assert bg_job["state"] == "done" and "result" in bg_job and "segments" in bg_job["result"], bg_job

            # C: Verify profanity bleep export does not halve overall volume (normalize=0)
            src_ff = (ROOT / "src" / "ffmpeg_utils.py").read_text(encoding="utf-8")
            assert "normalize=0" in src_ff, "Bug C regressed: amix missing normalize=0"
            return "Bugs A-F & background analyze verified"

        check("19. Code Review Regression Guards", s19)

        # Scenario 20: Deep Audit Stress & Edge Guards
        def s20():
            # 1. 400-interval Mute mode (would crash unbatched av_expr_parse)
            long_wav = tmp / "long40.wav"
            _ff(["-f", "lavfi", "-i", "sine=f=440:r=48000:d=40", "-ac", "2", str(long_wav)])
            long_info = probe_media(long_wav)
            segs_400 = [{"start": i * 0.095, "end": i * 0.095 + 0.04, "type": "silence", "enabled": True} for i in range(400)]
            out_400 = tmp / "mute400.wav"
            export_cleaned_media(long_wav, out_400, long_info, segments=segs_400, mode="mute", padding_ms=0)
            assert out_400.exists() and probe_media(out_400)["has_audio"]

            # 2. 35-cut Batched Jump Cut on a 40s video (triggers Case 3a batched chunking)
            long_mp4 = tmp / "long40.mp4"
            _ff([
                "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=40",
                "-i", str(long_wav),
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", str(long_mp4),
            ])
            lmp4_info = probe_media(long_mp4)
            segs_35 = [{"start": i * 1.0 + 0.6, "end": i * 1.0 + 0.95, "type": "silence", "enabled": True} for i in range(35)]
            out_batched = tmp / "batched35.mp4"
            r_bat = export_cleaned_media(long_mp4, out_batched, lmp4_info, segments=segs_35, mode="cut", padding_ms=0, auto_zoom=True)
            assert out_batched.exists() and r_bat["kept_segments"] > 25
            b_info = probe_media(out_batched)
            assert b_info["has_video"] and b_info["has_audio"] and b_info["duration"] < 30.0, b_info

            # 3. MP4 -> WebM Mute mode conversion (must NOT use -c:v copy)
            out_webm = tmp / "mute_conv.webm"
            export_cleaned_media(fx["sample_mp4"], out_webm, probe_media(fx["sample_mp4"]), segments=[{"start": 1.0, "end": 2.0, "enabled": True}], mode="mute")
            w_info = probe_media(out_webm)
            assert w_info["has_video"] and w_info["has_audio"]

            # 4. Stereo 48kHz video profanity bleep with complement-gated sine
            out_bleep_v = tmp / "bleep_stereo.mp4"
            export_cleaned_media(
                long_mp4, out_bleep_v, lmp4_info, segments=[], mode="mute",
                profanity_segments=[{"start": 2.0, "end": 2.6, "type": "profanity", "enabled": True}],
                profanity_mode="bleep",
            )
            bv_info = probe_media(out_bleep_v)
            assert bv_info["has_video"] and bv_info["has_audio"]

            # 5. API media kind validation & preset auto_threshold
            _, up_p = _upload(client, fx["pure_wav"])
            bad_kind = client.get(f"/api/media/{up_p['session_id']}/invalid")
            assert bad_kind.status_code == 400
            assert PRESETS["aggressive"]["auto_threshold"] is False
            assert PRESETS["podcast"]["auto_threshold"] is True

            return f"mute400=OK, batched35={b_info['duration']:.1f}s ({r_bat['kept_segments']} segs), webm=OK, stereo_bleep=OK"

        check("20. Deep Audit Stress & Edge Guards", s20)

        # Scenario 21: AutoCut Speech-First, Silero VAD, Auto-Threshold & Reference Script
        def s21():
            # 1. Auto-threshold API returns valid dB in [-56, -24]
            _, up_m = _upload(client, fx["mixed_wav"])
            sid_m = up_m["session_id"]
            th_r = client.post(f"/api/auto-threshold/{sid_m}")
            assert th_r.status_code == 200, th_r.text
            th = th_r.json()
            assert -56.0 <= th["recommended_db"] <= -24.0, th

            # 2. Speech-first pipeline drops 100ms stray click when min_speech_ms=250 & marks pre_padded=True
            click_wav = tmp / "click_test.wav"
            _ff([
                "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=1.0",
                "-f", "lavfi", "-i", "sine=frequency=440:r=16000:d=0.10",
                "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=1.0",
                "-f", "lavfi", "-i", "sine=frequency=440:r=16000:d=1.5",
                "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=1.0",
                "-filter_complex", "[0:a][1:a][2:a][3:a][4:a]concat=n=5:v=0:a=1[a]",
                "-map", "[a]", "-ar", "16000", "-ac", "1", str(click_wav),
            ])
            _, up_c = _upload(client, click_wav)
            sid_c = up_c["session_id"]
            an_c = client.post(f"/api/analyze/{sid_c}", json={
                "use_ai": False, "use_vad": False, "silence_threshold_db": -40,
                "auto_threshold": False, "min_silence_ms": 500, "min_speech_ms": 250,
                "padding_before_ms": 150, "padding_after_ms": 200, "detect_breaths": False,
            }).json()
            sil_segs = [s for s in an_c["segments"] if s["type"] == "silence"]
            # Stray 100ms click at 1.0-1.1s dropped -> only 2 silences around the 1.5s speech (2.1-3.6s)
            assert len(sil_segs) == 2, sil_segs
            assert sil_segs[0].get("pre_padded") is True
            # WYSIWYG: compute_keep_intervals must NOT double-shrink pre_padded segments
            _, eff = compute_keep_intervals(sil_segs, duration=4.6, padding_ms=200)
            assert abs((eff[0][1] - eff[0][0]) - (sil_segs[0]["end"] - sil_segs[0]["start"])) < 0.05, (eff, sil_segs)

            # 3. Reference script boosts repeat detection for false start
            def mk(text: str, t0: float) -> list[dict]:
                out, t = [], t0
                for w in text.split():
                    out.append({"word": w, "norm": w.lower().strip(".,"), "start": t, "end": t + 0.3, "probability": 0.9})
                    t += 0.32
                return out

            w_rep = mk("Merhaba bugün yeni uygulama", 0.0) + mk("Merhaba bugün sizlere harika uygulama tanıtıyorum", 2.0)
            reps = detect_repeated_takes(w_rep, reference_script="Merhaba bugün sizlere harika uygulama tanıtıyorum.")
            assert len(reps) == 1 and reps[0]["enabled"] is True, reps

            # 4. Response includes acoustic_info & transcript_words
            assert "acoustic_info" in an_c and "transcript_words" in an_c
            return f"th={th['recommended_db']}dB ({th['method']}), click_dropped=OK, pre_padded=OK, ref_script=OK"

        check("21. AutoCut Speech-First & VAD", s21)

        # Scenario 22: v1.2.1 Audit Fixes Regression Suite
        def s22():
            import xml.etree.ElementTree as ET
            from unittest.mock import patch

            # 1. ASS burn-in on Windows path with apostrophe + Turkish Unicode + spaces
            tr_ap_dir = tmp / "Klasör Test's ışğüöç"
            tr_ap_dir.mkdir(parents=True, exist_ok=True)
            ap_ass = tr_ap_dir / "captions 'test'.ass"
            ap_ass.write_text(
                generate_ass(
                    [{"word": "Test", "norm": "test", "start": 0.1, "end": 0.8, "probability": 0.9}],
                    style="social", video_w=320, video_h=240,
                ),
                encoding="utf-8",
            )
            ap_out = tmp / "ap_captioned.mp4"
            export_cleaned_media(
                fx["sample_mp4"], ap_out, probe_media(fx["sample_mp4"]),
                segments=[], mode="mute", ass_path=ap_ass,
            )
            assert ap_out.exists() and probe_media(ap_out)["has_video"]

            # 2. merge_detected_segments: pre_padded separation + interleaved silence/profanity/silence
            m_prep = merge_detected_segments([
                {"start": 1.0, "end": 3.0, "type": "silence", "label": "silence", "enabled": True, "source": "acoustic", "pre_padded": True},
                {"start": 2.5, "end": 2.9, "type": "breath", "label": "breath", "enabled": True, "source": "acoustic"},
            ])
            assert len(m_prep) == 2 and m_prep[0].get("pre_padded") is True and not m_prep[1].get("pre_padded"), m_prep

            m_int = merge_detected_segments([
                {"start": 1.0, "end": 5.0, "type": "silence", "label": "silence", "enabled": True, "source": "acoustic", "pre_padded": True},
                {"start": 2.0, "end": 2.5, "type": "profanity", "label": "f**k", "enabled": True, "source": "ai"},
                {"start": 3.0, "end": 6.0, "type": "silence", "label": "silence", "enabled": True, "source": "acoustic", "pre_padded": True},
            ])
            assert len(m_int) == 2, m_int
            sils = [s for s in m_int if s["type"] == "silence"]
            assert len(sils) == 1 and sils[0]["start"] == 1.0 and sils[0]["end"] == 6.0, m_int

            # 3. Breath survival at default podcast padding_ms=160
            breaths = [
                {"start": 1.0, "end": 1.25, "type": "breath", "enabled": True, "source": "acoustic"},
                {"start": 3.0, "end": 3.35, "type": "breath", "enabled": True, "source": "acoustic"},
                {"start": 5.0, "end": 5.50, "type": "breath", "enabled": True, "source": "acoustic"},
            ]
            _, eff_b = compute_keep_intervals(breaths, duration=8.0, padding_ms=160)
            assert len(eff_b) == 3, f"Breaths silently dropped: {eff_b}"

            # 4. estimate_optimal_threshold ignores loud non-speech intro (music/SFX)
            loud_intro = tmp / "loud_intro.wav"
            _ff([
                "-f", "lavfi", "-i", "sine=frequency=220:r=16000:d=2.0:beep_factor=1",
                "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=2.0",
                "-f", "lavfi", "-i", "sine=frequency=440:r=16000:d=2.0",
                "-filter_complex", "[0:a]volume=1.0[a0];[1:a]volume=1.0[a1];[2:a]volume=0.15[a2];[a0][a1][a2]concat=n=3:v=0:a=1[a]",
                "-map", "[a]", "-ar", "16000", "-ac", "1", str(loud_intro),
            ])
            with patch("src.acoustic_engine.detect_vad_speech", return_value=[(4.0, 6.0)]):
                est = estimate_optimal_threshold(loud_intro)
            assert est["noise_floor_db"] < est["speech_db"], est

            # 5. generate_fcpxml quote escaping + NTSC fractional rate (29.97 -> 1001/30000s)
            xml_str = generate_fcpxml([(0.0, 2.0)], 'my video & "1" \'2\'.mp4', 10.0, fps=29.97)
            ET.fromstring(xml_str)
            assert 'frameDuration="1001/30000s"' in xml_str, xml_str
            assert "&quot;1&quot;" in xml_str and "%22" in xml_str, xml_str

            # 6. generate_edl non-integer FPS drift check (1h at 29.97 NDF == 01:00:00:00)
            edl_str = generate_edl([(3600.0, 3660.0)], title="Test", fps=29.97)
            assert "01:00:00:00 01:01:00:00" in edl_str, edl_str

            # 7. generate_srt zero-duration guard
            srt_z = generate_srt([{"word": "ok", "start": 59.9996, "end": 60.0}])
            assert "00:01:00,000 --> 00:01:00,001" in srt_z, srt_z

            # 8. generate_chapters first-title pause split
            ch = generate_chapters([
                {"word": "Start", "start": 0.0, "end": 0.4},
                {"word": "Later", "start": 3605.0, "end": 3605.5},
            ], total_duration=3610.0)
            assert ch["chapters"][0]["title"] == "Start", ch

            # 9. detect_repeated_takes filler-prefixed retake
            def mk(text: str, t0: float) -> list[dict]:
                out, t = [], t0
                for w in text.split():
                    out.append({"word": w, "norm": w.lower().strip(".,"), "start": t, "end": t + 0.3, "probability": 0.9})
                    t += 0.32
                return out
            fp_reps = detect_repeated_takes(mk("ıı bugün size şunu", 0.0) + mk("bugün size şunu anlatacağım", 2.0))
            assert len(fp_reps) == 1 and fp_reps[0]["type"] == "repeat", fp_reps

            # 10. api_download_clip blocks non-clip files inside session dir
            _, up_c = _upload(client, fx["mixed_wav"])
            sid_c = up_c["session_id"]
            assert client.get(f"/api/download-clip/{sid_c}/input.wav").status_code == 404
            assert client.get(f"/api/download-clip/{sid_c}/analysis.wav").status_code == 404
            assert client.get(f"/api/download-clip/{sid_c}/clip_fake.txt").status_code == 404

            return "all 10 v1.2.1 regression guards OK"

        check("22. v1.2.1 Audit Regression Guards", s22)

        # Scenario 23: v1.3.0 Dual Timeline & Manual Edit Guards
        def s23():
            import numpy as np
            from src.acoustic_engine import compute_waveform_peaks

            # 1. High-resolution peaks & empty array guard
            assert compute_waveform_peaks(np.zeros(0, dtype=np.float32), num_bars=2400) == []
            synth = np.sin(np.linspace(0, 400, 160000, dtype=np.float32))
            pks = compute_waveform_peaks(synth, num_bars=2400)
            assert len(pks) == 2400 and max(pks) == 1.0 and min(pks) >= 0.0, (len(pks), max(pks))

            # 2. /api/analyze returns >= 1200 peaks
            _, up_t = _upload(client, fx["mixed_wav"])
            sid_t = up_t["session_id"]
            an_t = client.post(f"/api/analyze/{sid_t}", json={"use_ai": False}).json()
            assert len(an_t["peaks"]) >= 1200, len(an_t["peaks"])

            # 3. compute_keep_intervals cuts exact WYSIWYG boundaries for manual cuts (even without pre_padded)
            man_segs = [
                {"start": 1.0, "end": 2.0, "type": "manual", "source": "manual", "enabled": True, "pre_padded": True},
                {"start": 3.0, "end": 3.5, "type": "manual", "enabled": True},
            ]
            _, eff_m = compute_keep_intervals(man_segs, duration=6.0, padding_ms=250)
            assert len(eff_m) == 2, eff_m
            assert abs((eff_m[0][1] - eff_m[0][0]) - 1.0) < 0.02, eff_m
            assert abs((eff_m[1][1] - eff_m[1][0]) - 0.5) < 0.02, eff_m

            # 4. merge_detected_segments prioritizes manual over profanity/silence
            m_man = merge_detected_segments([
                {"start": 1.0, "end": 2.0, "type": "silence", "label": "silence", "enabled": True, "source": "acoustic", "pre_padded": True},
                {"start": 1.2, "end": 1.8, "type": "manual", "label": "manual", "enabled": True, "source": "manual", "pre_padded": True},
            ])
            assert len(m_man) == 1 and m_man[0]["type"] == "manual" and m_man[0]["start"] == 1.0 and m_man[0]["end"] == 2.0, m_man

            # 5. End-to-end /api/process with manual cut trims accurately
            orig_dur = float(up_t["media_info"]["duration"])
            cut_len = min(1.0, orig_dur * 0.25)
            proc_r = client.post(f"/api/process/{sid_t}", json={
                "mode": "cut",
                "output_format": "wav",
                "padding_ms": 200,
                "segments": [{"start": 0.5, "end": 0.5 + cut_len, "type": "manual", "label": "manual", "source": "manual", "enabled": True, "pre_padded": True}],
            })
            assert proc_r.status_code == 200, proc_r.text
            job = _wait_job(client, proc_r.json()["job_id"])
            assert job["state"] == "done", job
            expected_clean = orig_dur - cut_len
            assert abs(job["stats"]["cleaned_duration"] - expected_clean) < 0.15, (job["stats"], expected_clean)

            # 6. audio_polish preserves source sample rate (44100 Hz stays 44100 Hz, not 96000 Hz)
            sr_wav = tmp / "sr44100.wav"
            _ff(["-f", "lavfi", "-i", "sine=f=440:r=44100:d=3", "-ac", "1", str(sr_wav)])
            sr_out = tmp / "sr44100_polish.wav"
            export_cleaned_media(sr_wav, sr_out, probe_media(sr_wav), segments=[], mode="mute", audio_polish=True)
            sr_info = probe_media(sr_out)
            assert int(sr_info["sample_rate"]) == 44100, sr_info

            return f"peaks={len(an_t['peaks'])}, manual_cut={job['stats']['cleaned_duration']:.2f}s/{orig_dur:.2f}s, polish_sr={sr_info['sample_rate']}Hz"

        check("23. v1.3.0 Dual Timeline & Manual Edit Guards", s23)

        # Scenario 24: v1.3.1 Trailing Steady Filler & Timeline UX Guards
        def s24():
            from src.acoustic_engine import detect_trailing_steady_fillers, run_acoustic_analysis

            # 1. Synthetic WAV: 1.0s spoken word area + 0.50s steady ~1550 Hz vowel tail + 0.5s silence
            tail_wav = tmp / "tail_filler.wav"
            _ff([
                "-f", "lavfi", "-i", "sine=f=440:r=16000:d=1.0",
                "-f", "lavfi", "-i", "sine=f=1550:r=16000:d=0.50",
                "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=0.5",
                "-filter_complex", "[0:a]volume=0.90[a0];[1:a]volume=0.45[a1];[2:a]volume=1.0[a2];[a0][a1][a2]concat=n=3:v=0:a=1[a]",
                "-map", "[a]", "-ar", "16000", "-ac", "1", str(tail_wav),
            ])
            words_ok = [{"word": "Arkadaşlar", "norm": "arkadaşlar", "start": 0.1, "end": 0.98, "probability": 0.9}]
            tf = detect_trailing_steady_fillers(tail_wav, words_ok, vad_segments=[(0.0, 1.50)], effective_silence_db=-45.0)
            assert len(tf) == 1, tf
            assert tf[0]["type"] == "filler" and tf[0].get("pre_padded") is True, tf[0]
            assert 0.95 <= tf[0]["start"] <= 1.15 and 1.35 <= tf[0]["end"] <= 1.52, tf[0]

            # 2. VAD block with zero Whisper words (pure music/tone) -> zero false positives
            tf_empty = detect_trailing_steady_fillers(tail_wav, [], vad_segments=[(0.0, 1.50)], effective_silence_db=-45.0)
            assert tf_empty == [], tf_empty

            # 3. run_acoustic_analysis exposes vad_segments
            ac = run_acoustic_analysis(tail_wav, duration=2.0, use_vad=False, detect_breaths=False)
            assert "vad_segments" in ac and isinstance(ac["vad_segments"], list), ac.keys()

            # 4. UI guards for Selection Cut, Cut/Undo Cut, Remove Marker
            html_s = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
            app_s = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
            for tok in ["selFields", "selCutBtn", "tl_undo_cut", "tl_remove_marker"]:
                assert tok in html_s, f"Missing in HTML: {tok}"
            for tok in ["tl_cut_btn", "tl_undo_cut", "maybe-select", "tl_saved_zone"]:
                assert tok in app_s, f"Missing in app.js: {tok}"

            return f"tail={tf[0]['start']:.2f}-{tf[0]['end']:.2f}s, music_guard=OK, ui_guards=OK"

        check("24. v1.3.1 Trailing Filler & Timeline UX Guards", s24)

        # Scenario 25: v1.3.2 Background Denoise (afftdn), Declick (adeclick) & Asyncio Reset Guard
        def s25():
            # 1. Export synthetic noisy audio with denoise + declick + audio_polish
            noisy_wav = tmp / "noisy.wav"
            _ff([
                "-f", "lavfi", "-i", "sine=f=440:r=44100:d=2.5",
                "-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.05:r=44100:d=2.5",
                "-filter_complex", "[0:a][1:a]amix=inputs=2:duration=first:normalize=0[a]",
                "-map", "[a]", "-ac", "1", str(noisy_wav),
            ])
            dn_out = tmp / "denoised.wav"
            stats = export_cleaned_media(
                noisy_wav, dn_out, probe_media(noisy_wav),
                segments=[], mode="mute",
                denoise=True, denoise_strength=0.6, declick=True, audio_polish=True,
            )
            assert dn_out.exists() and dn_out.stat().st_size > 1000, stats
            dn_info = probe_media(dn_out)
            assert dn_info["has_audio"] and int(dn_info["sample_rate"]) == 44100, dn_info

            # 2. Same filter chain via /api/process/{sid}
            _, up_n = _upload(client, noisy_wav)
            sid_n = up_n["session_id"]
            pr = client.post(f"/api/process/{sid_n}", json={
                "mode": "cut", "output_format": "wav",
                "denoise": True, "denoise_strength": 0.5, "declick": True,
                "segments": [],
            })
            assert pr.status_code == 200, pr.text
            job = _wait_job(client, pr.json()["job_id"])
            assert job["state"] == "done", job

            # 3. Verify WinError 10054 suppression handler exists in main.py
            main_src = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
            assert "_quiet_proactor_reset" in main_src and "10054" in main_src
            return f"denoise+declick={dn_info['duration']:.2f}s @ {dn_info['sample_rate']}Hz, api=OK, winerror_guard=OK"

        check("25. v1.3.2 Denoise, Declick & Reset Guard", s25)

        # Scenario 26: v1.3.3 Aggressive Hesitations, Turkish Humm Fillers & Model Cache
        def s26():
            from src.ai_engine import get_cached_models

            # 1. Aggressive preset enables acoustic hesitation detection
            assert PRESETS["aggressive"]["detect_hesitations"] is True, PRESETS["aggressive"]
            assert PRESETS["aggressive"]["hesitation_sensitivity"] >= 0.6, PRESETS["aggressive"]

            # 2. Turkish hımm / hım / hıı / hııı / ıhm / hmm / mmm filler matching
            words = [
                {"word": "hımm", "norm": "hımm", "start": 0.5, "end": 0.9, "probability": 0.8},
                {"word": "hıı", "norm": "hıı", "start": 1.5, "end": 1.9, "probability": 0.8},
                {"word": "ıhm", "norm": "ıhm", "start": 2.5, "end": 2.9, "probability": 0.8},
                {"word": "merhaba", "norm": "merhaba", "start": 3.5, "end": 4.0, "probability": 0.95},
                {"word": "mmm", "norm": "mmm", "start": 4.5, "end": 4.9, "probability": 0.8},
            ]
            matched = match_fillers_from_words(words)
            labels = [m["label"] for m in matched]
            assert labels == ["hımm", "hıı", "ıhm", "mmm"], labels

            # 3. /api/info exposes cached_models list
            info = client.get("/api/info").json()
            assert isinstance(info.get("cached_models"), list), info
            assert isinstance(get_cached_models(), list)

            # 4. Stage & cached model i18n keys present
            i18n_src = (ROOT / "web" / "i18n.js").read_text(encoding="utf-8")
            for k in ["stage_downloading_model", "stage_loading_model", "stage_transcribing", "model_cached_tag", "model_download_tag"]:
                assert k in i18n_src, f"Missing i18n key: {k}"

            return f"aggressive_hes=True, fillers={len(matched)}/4, cached={info['cached_models']}"

        check("26. v1.3.3 Aggressive Fillers & Stage Reporting", s26)

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nSUMMARY: {passed}/{total} passed")
    if passed != total:
        sys.exit(1)


if __name__ == "__main__":
    run_all()
