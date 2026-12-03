from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


HOST = "127.0.0.1"
PORT = 8000
HEALTH_URL = f"http://{HOST}:{PORT}/api/health"


def _health() -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=1.5) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return response.status == 200 and payload.get("app") == "LORE Chat"
    except (OSError, ValueError, urllib.error.URLError):
        return False


def _port_open() -> bool:
    try:
        with socket.create_connection((HOST, PORT), timeout=0.5):
            return True
    except OSError:
        return False


def _run_backend() -> int:
    from backend.app.database import get_data_dir

    if sys.stdout is None or sys.stderr is None:
        log_stream = (get_data_dir() / "backend.log").open(
            "a", encoding="utf-8", buffering=1
        )
        sys.stdout = log_stream
        sys.stderr = log_stream

    import uvicorn
    from backend.app.main import app

    uvicorn.run(app, host=HOST, port=PORT, log_level="info")
    return 0


def _start_backend() -> None:
    if _health():
        return
    if _port_open():
        raise RuntimeError(
            f"Port {PORT} is already in use by another application. "
            "Close it before starting LORE Chat."
        )

    from backend.app.database import get_data_dir

    data_dir = get_data_dir()
    log_path = data_dir / "backend.log"
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )

    with log_path.open("ab") as log_file:
        process = subprocess.Popen(
            [sys.executable, "--lore-backend"],
            cwd=str(Path(sys.executable).resolve().parent),
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            close_fds=True,
            creationflags=flags,
        )

    for _ in range(120):
        if _health():
            return
        if process.poll() is not None:
            break
        time.sleep(0.5)

    try:
        detail = log_path.read_text(encoding="utf-8", errors="replace")[-5000:]
    except OSError:
        detail = ""
    raise RuntimeError(
        "The local LORE Chat service could not start. "
        f"See the log file at: {log_path}\n\n{detail}"
    )


def main() -> int:
    if "--lore-backend" in sys.argv[1:]:
        return _run_backend()

    try:
        _start_backend()
    except Exception as error:
        if os.name == "nt":
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                0, str(error), "LORE Chat startup error", 0x10
            )
        else:
            print(str(error), file=sys.stderr)
        return 1

    from PySide6.QtWidgets import QApplication
    from desktop.main import LoreWindow

    app = QApplication(sys.argv)
    app.setApplicationName("LORE Chat")
    window = LoreWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
