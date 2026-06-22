from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


def run_api() -> None:
    port = os.environ.get("CHRONOS_API_PORT", "8000")
    _exec([sys.executable, "-m", "uvicorn", "chronos.main:app", "--app-dir", "apps/api", "--reload", "--port", port])


def run_web() -> None:
    api_url = os.environ.setdefault("NEXT_PUBLIC_API_URL", "http://localhost:8000")
    npm = _npm_command()
    print(f"Chronos web using NEXT_PUBLIC_API_URL={api_url}")
    _exec([npm, "run", "dev"])


def run_dev() -> None:
    api_port = os.environ.get("CHRONOS_API_PORT", "8000")
    api_url = os.environ.setdefault("NEXT_PUBLIC_API_URL", f"http://localhost:{api_port}")
    npm = _npm_command()
    commands = [
        [sys.executable, "-m", "uvicorn", "chronos.main:app", "--app-dir", "apps/api", "--reload", "--port", api_port],
        [npm, "run", "dev"],
    ]
    print(f"Chronos API: http://localhost:{api_port}")
    print(f"Chronos web: http://localhost:3000")
    print(f"Chronos web using NEXT_PUBLIC_API_URL={api_url}")

    processes = [subprocess.Popen(command, cwd=ROOT, env=os.environ.copy()) for command in commands]
    try:
        exit_codes = [process.wait() for process in processes]
        raise SystemExit(next((code for code in exit_codes if code), 0))
    except KeyboardInterrupt:
        for process in processes:
            _terminate(process)
        raise SystemExit(0)


def _exec(command: list[str]) -> None:
    os.chdir(ROOT)
    os.execvpe(command[0], command, os.environ.copy())


def _npm_command() -> str:
    return "npm.cmd" if os.name == "nt" else "npm"


def _terminate(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        process.terminate()
    else:
        process.send_signal(signal.SIGTERM)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
