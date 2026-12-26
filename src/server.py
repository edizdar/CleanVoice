"""FastAPI backend serving the CleanVoice web UI and REST API."""

from __future__ import annotations

import mimetypes
import tempfile
import threading
import urllib.parse
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from src.ai_engine import DEFAULT_FILLERS, get_ai_status, get_cached_models, is_ai_available
from src.autocut_features import DEFAULT_PROFANITY
from src.ffmpeg_utils import (
    OUTPUT_AUDIO_FORMATS,
    OUTPUT_VIDEO_FORMATS,
    SUPPORTED_EXTS,
    MediaError,
    get_ffmpeg_exe,
)
from src.paths import get_assets_dir, get_sessions_dir, get_web_dir
from src.processor import PRESETS, SessionManager
from src.updater import check_for_updates
from src.version import APP_NAME, AUTHOR, AUTHOR_URL, LICENSE_NAME, VERSION_LABEL, __version__

app = FastAPI(title=APP_NAME, version=__version__, docs_url=None, redoc_url=None)
sessions = SessionManager()
_shutdown_callback: list[Any] = []

mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("audio/mp4", ".m4a")
mimetypes.add_type("audio/ogg", ".ogg")
mimetypes.add_type("audio/ogg", ".opus")
mimetypes.add_type("video/webm", ".webm")


def set_shutdown_callback(cb: Any) -> None:
    _shutdown_callback.clear()
    _shutdown_callback.append(cb)


@app.get("/api/info")
def api_info() -> dict[str, Any]:
    return {
        "app_name": APP_NAME,
        "version": __version__,
        "version_label": VERSION_LABEL,
        "author": AUTHOR,
        "author_url": AUTHOR_URL,
        "license": LICENSE_NAME,
        "ffmpeg_available": get_ffmpeg_exe() is not None,
        "ai_available": is_ai_available(),
        "ai_status": get_ai_status(),
        "cached_models": get_cached_models(),
        "supported_extensions": sorted(SUPPORTED_EXTS),
        "output_audio_formats": sorted(OUTPUT_AUDIO_FORMATS),
        "output_video_formats": sorted(OUTPUT_VIDEO_FORMATS),
        "presets": PRESETS,
        "default_fillers": DEFAULT_FILLERS,
        "default_profanity_count": len(DEFAULT_PROFANITY),
    }


@app.post("/api/upload")
async def api_upload(file: UploadFile = File(...)) -> JSONResponse:
    original_name = Path(file.filename or "upload.bin").name
    ext = Path(original_name).suffix.lower()
    if ext not in SUPPORTED_EXTS:
        return JSONResponse(status_code=400, content={"error_code": "UNSUPPORTED_FORMAT", "detail": ext})

    sessions_root = get_sessions_dir()
    fd, tmp_path_str = tempfile.mkstemp(prefix="cv_up_", suffix=ext, dir=str(sessions_root))
    tmp_path = Path(tmp_path_str)
    total_bytes = 0
    try:
        with open(fd, "wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                out.write(chunk)

        if total_bytes == 0:
            tmp_path.unlink(missing_ok=True)
            return JSONResponse(status_code=400, content={"error_code": "EMPTY_FILE", "detail": "Uploaded file is empty."})

        sess = await run_in_threadpool(sessions.create_session, original_name, tmp_path)
        return JSONResponse(
            content={
                "session_id": sess.id,
                "filename": sess.original_filename,
                "media_info": sess.media_info,
            }
        )
    except MediaError as exc:
        tmp_path.unlink(missing_ok=True)
        return JSONResponse(status_code=400, content={"error_code": exc.code, "detail": exc.detail})
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        return JSONResponse(status_code=500, content={"error_code": "UPLOAD_FAILED", "detail": str(exc)[:300]})


@app.post("/api/auto-threshold/{session_id}")
async def api_auto_threshold(session_id: str) -> JSONResponse:
    """AutoCut-style 'Calculate by AI' silence threshold estimator."""
    sess = sessions.get(session_id)
    if not sess:
        return JSONResponse(status_code=404, content={"error_code": "SESSION_NOT_FOUND"})
    try:
        result = await run_in_threadpool(sessions.estimate_threshold, sess)
        return JSONResponse(content=result)
    except Exception as exc:
        return JSONResponse(status_code=500, content={"error_code": "ANALYZE_FAILED", "detail": str(exc)[:300]})


@app.post("/api/analyze/{session_id}")
async def api_analyze(session_id: str, request: Request) -> JSONResponse:
    sess = sessions.get(session_id)
    if not sess:
        return JSONResponse(status_code=404, content={"error_code": "SESSION_NOT_FOUND"})

    try:
        body = await request.json()
    except Exception:
        body = {}

    try:
        opts = body if isinstance(body, dict) else {}
        if request.query_params.get("background") == "1":
            job_id = sessions.start_analyze(sess, opts)
            return JSONResponse(content={"job_id": job_id, "session_id": session_id})
        result = await run_in_threadpool(sessions.analyze, sess, opts)
        return JSONResponse(content=result)
    except MediaError as exc:
        status = 409 if exc.code == "BUSY" else 400
        return JSONResponse(status_code=status, content={"error_code": exc.code, "detail": exc.detail})
    except Exception as exc:
        return JSONResponse(status_code=500, content={"error_code": "ANALYZE_FAILED", "detail": str(exc)[:300]})


@app.post("/api/process/{session_id}")
async def api_process(session_id: str, request: Request) -> JSONResponse:
    sess = sessions.get(session_id)
    if not sess:
        return JSONResponse(status_code=404, content={"error_code": "SESSION_NOT_FOUND"})

    try:
        body = await request.json()
    except Exception:
        body = {}

    try:
        job_id = sessions.start_export(sess, body if isinstance(body, dict) else {})
        return JSONResponse(content={"job_id": job_id, "session_id": session_id})
    except MediaError as exc:
        status = 409 if exc.code == "BUSY" else 400
        return JSONResponse(status_code=status, content={"error_code": exc.code, "detail": exc.detail})
    except Exception as exc:
        return JSONResponse(status_code=500, content={"error_code": "EXPORT_FAILED", "detail": str(exc)[:300]})


@app.get("/api/status/{job_id}")
def api_status(job_id: str) -> JSONResponse:
    job = sessions.get_job(job_id)
    if not job:
        return JSONResponse(status_code=404, content={"error_code": "JOB_NOT_FOUND"})
    return JSONResponse(content=job)


@app.get("/api/ai-status")
def api_ai_status() -> dict[str, Any]:
    return get_ai_status()


@app.get("/api/media/{session_id}/{kind}")
def api_media(session_id: str, kind: str) -> FileResponse:
    if kind not in {"original", "output"}:
        raise HTTPException(status_code=400, detail="Invalid media kind")
    sess = sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")

    target = sess.input_path if kind == "original" else sess.output_path
    if not target or not target.exists():
        raise HTTPException(status_code=404, detail="Media file not found")

    media_type, _ = mimetypes.guess_type(str(target))
    return FileResponse(str(target), media_type=media_type or "application/octet-stream")


@app.get("/api/download/{session_id}")
def api_download(session_id: str) -> FileResponse:
    sess = sessions.get(session_id)
    if not sess or not sess.output_path or not sess.output_path.exists():
        raise HTTPException(status_code=404, detail="Processed file not found")

    dl_name = sess.output_filename or sess.output_path.name
    ascii_fallback = dl_name.encode("ascii", "ignore").decode("ascii").strip() or f"cleanvoice_output{sess.output_path.suffix}"
    encoded_utf8 = urllib.parse.quote(dl_name, safe="")
    media_type, _ = mimetypes.guess_type(str(sess.output_path))
    headers = {
        "Content-Disposition": f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded_utf8}"
    }
    return FileResponse(str(sess.output_path), media_type=media_type or "application/octet-stream", headers=headers)


@app.get("/api/export/{session_id}/{fmt}")
def api_export_sidecar(session_id: str, fmt: str) -> Response:
    """Export SRT, VTT, EDL (Premiere/Resolve), or FCPXML timeline file."""
    sess = sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")

    fmt_l = fmt.lower()
    stem = Path(sess.original_filename).stem or "cleanvoice"
    if fmt_l in {"edl", "fcpxml"} and (not sess.edl_content or not sess.fcpxml_content):
        from src.autocut_features import generate_edl, generate_fcpxml

        dur = float(sess.media_info["duration"])
        intervals = sess.kept_intervals or [(0.0, dur)]
        if not sess.edl_content:
            sess.edl_content = generate_edl(intervals, title=stem)
        if not sess.fcpxml_content:
            sess.fcpxml_content = generate_fcpxml(intervals, sess.original_filename, dur)
    mapping = {
        "srt": (sess.srt_content, f"{stem}_clean.srt", "application/x-subrip; charset=utf-8"),
        "vtt": (sess.vtt_content, f"{stem}_clean.vtt", "text/vtt; charset=utf-8"),
        "edl": (sess.edl_content, f"{stem}_clean.edl", "text/plain; charset=utf-8"),
        "fcpxml": (sess.fcpxml_content, f"{stem}_clean.fcpxml", "application/xml; charset=utf-8"),
    }
    if fmt_l not in mapping:
        raise HTTPException(status_code=400, detail="Unsupported export format")

    content, fname, mime = mapping[fmt_l]
    ascii_fallback = fname.encode("ascii", "ignore").decode("ascii").strip() or f"cleanvoice.{fmt_l}"
    encoded_utf8 = urllib.parse.quote(fname, safe="")
    headers = {
        "Content-Disposition": f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded_utf8}"
    }
    return Response(content=content or "", media_type=mime, headers=headers)


@app.post("/api/viral-clip/{session_id}")
async def api_viral_clip(session_id: str, request: Request) -> JSONResponse:
    sess = sessions.get(session_id)
    if not sess:
        return JSONResponse(status_code=404, content={"error_code": "SESSION_NOT_FOUND"})

    try:
        body = await request.json()
    except Exception:
        body = {}

    try:
        result = await run_in_threadpool(sessions.export_clip, sess, body if isinstance(body, dict) else {})
        return JSONResponse(content=result)
    except MediaError as exc:
        status = 409 if exc.code == "BUSY" else 400
        return JSONResponse(status_code=status, content={"error_code": exc.code, "detail": exc.detail})
    except Exception as exc:
        return JSONResponse(status_code=500, content={"error_code": "EXPORT_FAILED", "detail": str(exc)[:300]})


@app.get("/api/download-clip/{session_id}/{clip_name}")
def api_download_clip(session_id: str, clip_name: str) -> FileResponse:
    sess = sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    safe_name = Path(clip_name).name
    target = sess.directory / safe_name
    if (
        not safe_name.startswith("clip_")
        or target.suffix.lower() not in {".mp4", ".mp3"}
        or not target.exists()
        or target.parent != sess.directory
    ):
        raise HTTPException(status_code=404, detail="Clip not found")
    media_type, _ = mimetypes.guess_type(str(target))
    return FileResponse(str(target), media_type=media_type or "application/octet-stream", filename=safe_name)


@app.get("/api/check-update")
def api_check_update() -> dict[str, Any]:
    return check_for_updates()


@app.post("/api/shutdown")
def api_shutdown() -> dict[str, Any]:
    if _shutdown_callback:
        cb = _shutdown_callback[0]
        threading.Timer(0.3, cb).start()
    return {"status": "shutting_down"}


assets_dir = get_assets_dir()
web_dir = get_web_dir()

if assets_dir.exists():
    app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")


@app.get("/manifest.json")
def manifest() -> FileResponse:
    return FileResponse(str(web_dir / "manifest.json"), media_type="application/manifest+json")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(str(web_dir / "index.html"), media_type="text/html")


if web_dir.exists():
    app.mount("/web", StaticFiles(directory=str(web_dir)), name="web")
