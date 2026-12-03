from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from backend.app.database import get_data_dir

HOST = "127.0.0.1"
PORT = 8000
HEALTH_URL = f"http://{HOST}:{PORT}/api/health"
ROOT_DIR = Path(__file__).resolve().parents[1]


def backend_health() -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=1.5) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return response.status == 200 and payload.get("app") == "LORE Chat"
    except (OSError, ValueError, urllib.error.URLError):
        return False


def port_is_open() -> bool:
    try:
        with socket.create_connection((HOST, PORT), timeout=0.5):
            return True
    except OSError:
        return False


def ensure_backend() -> None:
    if backend_health():
        return
    if port_is_open():
        raise RuntimeError(f"Port {PORT} is already used by another application. Close it or configure a different LORE port.")

    log_path = get_data_dir() / "backend.log"
    creation_flags = 0
    if os.name == "nt":
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)

    with log_path.open("ab") as log_file:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", HOST, "--port", str(PORT)],
            cwd=str(ROOT_DIR),
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            close_fds=True,
            creationflags=creation_flags,
            start_new_session=(os.name != "nt"),
        )

    for _ in range(40):
        if backend_health():
            return
        if process.poll() is not None:
            break
        time.sleep(0.5)

    detail = ""
    try:
        detail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
    except OSError:
        pass
    raise RuntimeError("LORE backend did not start. Check the backend log at " + str(log_path) + "\n" + detail)


def main() -> int:
    parser = argparse.ArgumentParser(description="Start the shared local LORE Chat backend.")
    parser.add_argument("--browser", action="store_true", help="Open the browser interface after startup.")
    args = parser.parse_args()
    try:
        ensure_backend()
        if args.browser:
            webbrowser.open(f"http://{HOST}:{PORT}")
        print(f"LORE Chat backend is ready at http://{HOST}:{PORT}")
        return 0
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
