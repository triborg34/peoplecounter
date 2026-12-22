"""Process plumbing behind the Windows launcher GUI.

Everything here is plain Python (no Tk), so it can be tested anywhere:

* which interpreter to use (the project venv when it exists),
* whether the runtime dependencies and the prebuilt web UI are present,
* starting / stopping ``python -m app`` on the chosen host and port,
* waiting for ``/health`` before the browser is opened.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
SETTINGS_FILE = BASE_DIR / "data" / "launcher.json"
DIST_INDEX = BASE_DIR / "web-ui" / "dist" / "index.html"

#: modules checked before starting (import name, pip name)
RUNTIME_MODULES = [
    ("fastapi", "fastapi"),
    ("uvicorn", "uvicorn"),
    ("cv2", "opencv-python"),
    ("numpy", "numpy"),
    ("sqlalchemy", "SQLAlchemy"),
    ("torch", "torch"),
    ("ultralytics", "ultralytics"),
]

DEFAULTS = {
    "port": 8000,
    "host": "127.0.0.1",
    "backend": "auto",
    "open_browser": True,
}


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
def project_python(base: Path = BASE_DIR) -> Path:
    """The venv interpreter when it exists, otherwise the running one."""
    candidates = [
        base / ".venv" / "Scripts" / "python.exe",  # Windows
        base / ".venv" / "bin" / "python",  # Linux / macOS / Git Bash
        base / ".venv-win" / "Scripts" / "python.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return Path(sys.executable)


def venv_exists(base: Path = BASE_DIR) -> bool:
    return (base / ".venv").is_dir()


def port_is_free(host: str, port: int) -> bool:
    """True when nothing is listening on host:port."""
    bind_host = "127.0.0.1" if host in ("127.0.0.1", "localhost") else "0.0.0.0"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((bind_host, port))
            return True
        except OSError:
            return False


def missing_runtime_modules(python: Path, base: Path = BASE_DIR) -> List[str]:
    """Pip names of the runtime modules that cannot be imported by *python*."""
    names = [import_name for import_name, _ in RUNTIME_MODULES]
    probe = (
        "import importlib.util as u, json, sys\n"
        f"names = {names!r}\n"
        "print(json.dumps([n for n in names if u.find_spec(n) is None]))\n"
    )
    try:
        result = subprocess.run(
            [str(python), "-c", probe],
            cwd=str(base),
            capture_output=True,
            text=True,
            timeout=90,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [f"<probe failed: {exc}>"]
    if result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()
        return ["<probe failed: " + (detail[-1] if detail else "unknown error") + ">"]
    try:
        missing = json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return ["<probe returned no answer>"]
    pip_names = {import_name: pip_name for import_name, pip_name in RUNTIME_MODULES}
    return [pip_names.get(name, name) for name in missing]


def ui_built(base: Path = BASE_DIR) -> bool:
    return (base / "web-ui" / "dist" / "index.html").is_file()


def build_command(python: Path, host: str, port: int, backend: str) -> List[str]:
    return [
        str(python),
        "-m",
        "app",
        "--no-web",
        "--host",
        host,
        "--port",
        str(port),
    ]


def child_env(backend: str, base_env: Optional[dict] = None) -> dict:
    env = dict(base_env or os.environ)
    env["PCC_BACKEND"] = backend
    env["PCC_OFFLINE_MODE"] = env.get("PCC_OFFLINE_MODE", "true")
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


# ---------------------------------------------------------------------------
# settings
# ---------------------------------------------------------------------------
def load_settings(path: Path = SETTINGS_FILE) -> dict:
    settings = dict(DEFAULTS)
    try:
        settings.update(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return settings


def save_settings(settings: dict, path: Path = SETTINGS_FILE) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# server process
# ---------------------------------------------------------------------------
class ServerProcess:
    """Runs ``python -m app`` and streams its output to a callback."""

    def __init__(
        self,
        python: Path,
        host: str,
        port: int,
        backend: str,
        on_line: Optional[Callable[[str], None]] = None,
        on_exit: Optional[Callable[[int], None]] = None,
        base: Path = BASE_DIR,
    ) -> None:
        self.python = python
        self.host = host
        self.port = port
        self.backend = backend
        self.on_line = on_line or (lambda line: None)
        self.on_exit = on_exit or (lambda code: None)
        self.base = base
        self.process: Optional[subprocess.Popen] = None
        self._reader: Optional[threading.Thread] = None

    # -- lifecycle ------------------------------------------------------
    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    @property
    def url_host(self) -> str:
        return "127.0.0.1" if self.host in ("0.0.0.0", "::") else self.host

    @property
    def base_url(self) -> str:
        return f"http://{self.url_host}:{self.port}"

    def start(self) -> None:
        if self.running:
            return
        kwargs: dict = {}
        if os.name == "nt":  # pragma: no cover - Windows only
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        self.process = subprocess.Popen(
            build_command(self.python, self.host, self.port, self.backend),
            cwd=str(self.base),
            env=child_env(self.backend),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **kwargs,
        )
        self._reader = threading.Thread(target=self._pump, name="server-log", daemon=True)
        self._reader.start()

    def _pump(self) -> None:
        process = self.process
        if process is None or process.stdout is None:
            return
        for line in process.stdout:
            self.on_line(line.rstrip("\n"))
        code = process.wait()
        self.on_exit(code)

    def stop(self, timeout: float = 8.0) -> int:
        process = self.process
        if process is None or process.poll() is not None:
            return 0
        try:
            process.terminate()
        except OSError:
            return 0
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            try:
                return process.wait(timeout=5)
            except subprocess.TimeoutExpired:  # pragma: no cover
                return -1


# ---------------------------------------------------------------------------
# health
# ---------------------------------------------------------------------------
def fetch_health(base_url: str, timeout: float = 2.0) -> Optional[dict]:
    try:
        with urllib.request.urlopen(base_url + "/health", timeout=timeout) as response:
            return json.loads(response.read())
    except (urllib.error.URLError, OSError, ValueError):
        return None


def wait_for_health(
    base_url: str,
    timeout: float = 90.0,
    on_tick: Optional[Callable[[float], None]] = None,
    stop_flag: Optional[Callable[[], bool]] = None,
) -> Optional[dict]:
    """Poll /health until the API answers or the timeout expires."""
    waited = 0.0
    step = 0.5
    while waited < timeout:
        if stop_flag is not None and stop_flag():
            return None
        health = fetch_health(base_url)
        if health and health.get("status") == "ok":
            return health
        if on_tick is not None:
            on_tick(waited)
        threading.Event().wait(step)
        waited += step
    return None
