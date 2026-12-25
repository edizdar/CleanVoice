"""Filesystem path resolution for development and PyInstaller frozen modes."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def get_bundle_root() -> Path:
    """Return the root directory containing bundled read-only resources."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def get_web_dir() -> Path:
    """Return path to frontend static files."""
    return get_bundle_root() / "web"


def get_assets_dir() -> Path:
    """Return path to logo and icon assets."""
    return get_bundle_root() / "assets"


def get_data_dir() -> Path:
    """Return writable user data directory under %LOCALAPPDATA%\\CleanVoice."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        base = Path(local_app_data) / "CleanVoice"
    else:
        base = Path.home() / ".cleanvoice"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_models_dir() -> Path:
    """Return directory for cached faster-whisper models."""
    path = get_data_dir() / "models"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_sessions_dir() -> Path:
    """Return directory for temporary media processing sessions."""
    path = get_data_dir() / "sessions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_logs_dir() -> Path:
    """Return directory for runtime logs."""
    path = get_data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path
