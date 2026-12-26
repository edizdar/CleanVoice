"""CleanVoice desktop/local-web launcher with PyInstaller --noconsole support."""

from __future__ import annotations

import argparse
import asyncio
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

from src.paths import get_assets_dir, get_logs_dir
from src.version import APP_NAME, VERSION_LABEL


def _ensure_std_streams() -> None:
    """Redirect None stdout/stderr to a log file when running as a --noconsole exe."""
    if sys.stdout is None or sys.stderr is None:
        log_path = get_logs_dir() / "cleanvoice.log"
        log_file = open(log_path, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file


def _find_free_port(preferred: int = 8765) -> int:
    for port in (preferred, *range(preferred + 1, preferred + 40), 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return int(s.getsockname()[1])
            except OSError:
                continue
    return preferred


def _wait_for_server(url: str, timeout_sec: float = 15.0) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/info", timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(prog=APP_NAME, description="Audio & Video Silence, Breath, and Filler Cleaner")
    parser.add_argument("--version", action="store_true", help="Show version and exit")
    parser.add_argument("--port", type=int, default=8765, help="Preferred local server port")
    parser.add_argument("--no-browser", action="store_true", help="Do not open web browser automatically")
    args = parser.parse_args()

    if args.version:
        print(f"{APP_NAME} {VERSION_LABEL}")
        return 0

    _ensure_std_streams()

    import uvicorn
    from src.server import app, set_shutdown_callback

    port = _find_free_port(args.port)
    url = f"http://127.0.0.1:{port}"
    stop_event = threading.Event()

    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        log_config=None,
    )
    server = uvicorn.Server(config)

    tray_holder: list[object] = []

    def shutdown() -> None:
        stop_event.set()
        server.should_exit = True
        if tray_holder:
            try:
                tray_holder[0].stop()  # type: ignore[attr-defined]
            except Exception:
                pass

    set_shutdown_callback(shutdown)

    def _quiet_proactor_reset(loop: asyncio.AbstractEventLoop, context: dict[str, object]) -> None:
        exc = context.get("exception")
        if isinstance(exc, ConnectionResetError) and getattr(exc, "winerror", None) == 10054:
            return
        if isinstance(exc, OSError) and getattr(exc, "winerror", None) in {10053, 10054}:
            return
        loop.default_exception_handler(context)

    def _run_server() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.set_exception_handler(_quiet_proactor_reset)
        try:
            loop.run_until_complete(server.serve())
        finally:
            loop.close()

    server_thread = threading.Thread(target=_run_server, daemon=True)
    server_thread.start()

    _wait_for_server(url, timeout_sec=15.0)

    if not args.no_browser:
        webbrowser.open(url)
        try:
            from PIL import Image
            import pystray

            icon_path = get_assets_dir() / "icon-192.png"
            if icon_path.exists():
                image = Image.open(icon_path)
            else:
                image = Image.new("RGB", (64, 64), color=(15, 23, 42))

            def on_open(_icon: object, _item: object) -> None:
                webbrowser.open(url)

            def on_exit(_icon: object, _item: object) -> None:
                shutdown()

            menu = pystray.Menu(
                pystray.MenuItem(f"{APP_NAME} ({url})", on_open, default=True),
                pystray.MenuItem("Çıkış / Exit", on_exit),
            )
            tray = pystray.Icon(APP_NAME, image, f"{APP_NAME} {VERSION_LABEL}", menu)
            tray_holder.append(tray)
            tray.run()
            server_thread.join(timeout=2.0)
            return 0
        except Exception:
            pass

    try:
        while not stop_event.is_set() and server_thread.is_alive():
            time.sleep(0.25)
    except KeyboardInterrupt:
        shutdown()

    server_thread.join(timeout=3.0)
    return 0


if __name__ == "__main__":
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    sys.exit(main())
