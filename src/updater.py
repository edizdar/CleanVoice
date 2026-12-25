"""Non-blocking GitHub Releases update checker with silent offline handling."""

from __future__ import annotations

import re
from typing import Any

import httpx

from src.version import GITHUB_REPO, __version__


def _parse_semver(version_str: str) -> tuple[int, int, int]:
    """Parse a semantic version string like 'v1.2.3' into a 3-tuple of ints."""
    cleaned = version_str.strip().lstrip("vV")
    match = re.match(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?", cleaned)
    if not match:
        return (0, 0, 0)
    return (
        int(match.group(1) or 0),
        int(match.group(2) or 0),
        int(match.group(3) or 0),
    )


def check_for_updates(timeout_sec: float = 5.0) -> dict[str, Any]:
    """Check GitHub Releases API for a newer version; fail silently offline."""
    api_url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    current = __version__
    try:
        with httpx.Client(timeout=timeout_sec, follow_redirects=True) as client:
            resp = client.get(
                api_url,
                headers={"Accept": "application/vnd.github+json", "User-Agent": f"CleanVoice/{current}"},
            )
        if resp.status_code != 200:
            return {
                "status": "unavailable",
                "current_version": f"v{current}",
                "latest_version": None,
                "update_available": False,
                "download_url": None,
                "release_notes": "",
            }
        data = resp.json()
        tag = str(data.get("tag_name") or "").strip()
        html_url = str(data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases")
        assets = data.get("assets") or []
        download_url = html_url
        for asset in assets:
            name = str(asset.get("name") or "").lower()
            if name.endswith(".exe"):
                download_url = str(asset.get("browser_download_url") or html_url)
                break
        is_newer = _parse_semver(tag) > _parse_semver(current)
        return {
            "status": "ok",
            "current_version": f"v{current}",
            "latest_version": tag if tag.startswith("v") else (f"v{tag}" if tag else None),
            "update_available": is_newer,
            "download_url": download_url if is_newer else None,
            "release_url": html_url,
            "release_notes": str(data.get("body") or "")[:500],
        }
    except Exception:
        return {
            "status": "offline",
            "current_version": f"v{current}",
            "latest_version": None,
            "update_available": False,
            "download_url": None,
            "release_notes": "",
        }
