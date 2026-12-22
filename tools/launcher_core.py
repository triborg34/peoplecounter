"""Process plumbing behind the Windows launcher GUI.

Everything here is plain Python (no Tk), so it can be tested anywhere:

* which interpreter to use (the project venv when it exists),
* whether the runtime dependencies and the prebuilt web UI are present,
* starting / stopping ``python -m app`` on the chosen host and port,
* waiting for ``/health`` before the browser is opened.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
#: source-mode default; frozen builds resolve it next to the executable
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
    "auto_start": False,
    "server_exe": "",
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


# ---------------------------------------------------------------------------
# frozen (PyInstaller) support
# ---------------------------------------------------------------------------
def is_frozen() -> bool:
    """True inside a PyInstaller executable."""
    return bool(getattr(sys, "frozen", False)) or hasattr(sys, "_MEIPASS")


def runtime_root(base: Path = BASE_DIR) -> Path:
    """Folder that may be written to: next to the .exe when frozen.

    A frozen app unpacks itself into a temporary directory (``sys._MEIPASS``),
    so the database, the logs and the model files must live beside the
    executable, otherwise they would disappear on the next start.
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return base


def bundle_root(base: Path = BASE_DIR) -> Path:
    """Where the read-only bundled files sit (web UI, default model)."""
    meipass = getattr(sys, "_MEIPASS", None)
    return Path(meipass) if meipass else base


def seed_runtime_data(root: Optional[Path] = None) -> List[str]:
    """Copy the bundled model files next to the executable on the first start.

    A frozen build keeps its read-only files inside the unpack folder, but the
    detector reads ``data/models`` from the writable data folder. Copying once
    means the weights are visible (and replaceable) next to the .exe.
    """
    root = root or runtime_root()
    source = bundle_root() / "data" / "models"
    target = root / "data" / "models"
    copied: List[str] = []
    if not is_frozen() or not source.is_dir():
        return copied
    target.mkdir(parents=True, exist_ok=True)
    for item in sorted(source.iterdir()):
        destination = target / item.name
        if destination.exists():
            continue
        try:
            if item.is_dir():
                shutil.copytree(item, destination)
            else:
                shutil.copy2(item, destination)
            copied.append(item.name)
        except OSError:
            continue
    return copied


def prepare_environment(backend: str, root: Optional[Path] = None) -> dict:
    """Put the backend/offline/data settings into os.environ for an in-process run."""
    root = root or runtime_root()
    seed_runtime_data(root)
    env = child_env(backend)
    if is_frozen():
        env.setdefault("PCC_DATA_DIR", str(root / "data"))
        env.setdefault("PCC_LOG_DIR", str(root / "logs"))
        env.setdefault("PCC_REPORT_OUTPUT_DIR", str(root / "reports"))
    os.environ.update(env)
    return env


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


#: names the packaged server executable may have
SERVER_EXE_NAMES = ("PeopleCounter.exe", "PeopleCounter", "peoplecounter.exe", "peoplecounter")


def find_server_exe(launcher_dir: Optional[Path] = None, explicit: str = "") -> Optional[Path]:
    """Find the PeopleCounter executable that the launcher should start.

    Looked up next to the launcher, then in a ``PeopleCounter/`` or ``server/``
    subfolder. ``explicit`` (a saved choice from the GUI) wins when it exists.
    """
    if explicit:
        candidate = Path(explicit)
        if candidate.is_file():
            return candidate
    root = launcher_dir or (Path(sys.executable).resolve().parent if is_frozen() else BASE_DIR)
    for name in SERVER_EXE_NAMES:
        for folder in (root, root / "PeopleCounter", root / "server"):
            candidate = folder / name
            if candidate.is_file():
                return candidate
    return None


def build_server_command(server_exe: Path, host: str, port: int) -> List[str]:
    """Command line for the packaged server (``python -m app`` equivalent)."""
    return [str(server_exe), "--host", host, "--port", str(port), "--no-web"]


def ui_dir(base: Path = BASE_DIR) -> Path:
    root = bundle_root(base) if is_frozen() else base
    return root / "web-ui" / "dist"


def ui_built(base: Path = BASE_DIR) -> bool:
    """True when a complete web UI build can be served (bundled build included).

    ``index.html`` alone is not enough: the hashed bundles live in ``assets/``
    and are produced by ``npm run build``.
    """
    dist = ui_dir(base)
    if not (dist / "index.html").is_file():
        return False
    assets = dist / "assets"
    return assets.is_dir() and any(assets.iterdir())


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
def settings_path(base: Optional[Path] = None) -> Path:
    """Where the launcher keeps its profile (next to the exe when frozen)."""
    return (Path(base) if base is not None else runtime_root()) / "data" / "launcher.json"


def load_settings(path: Optional[Path] = None) -> dict:
    path = Path(path) if path is not None else settings_path()
    settings = dict(DEFAULTS)
    try:
        settings.update(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return settings


def save_settings(settings: dict, path: Optional[Path] = None) -> None:
    path = Path(path) if path is not None else settings_path()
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
        server_exe: Optional[Path] = None,
    ) -> None:
        self.python = python
        self.server_exe = server_exe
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

    def command(self) -> List[str]:
        if self.server_exe is not None:
            return build_server_command(self.server_exe, self.host, self.port)
        return build_command(self.python, self.host, self.port, self.backend)

    def start(self) -> None:
        if self.running:
            return
        kwargs: dict = {}
        if os.name == "nt":  # pragma: no cover - Windows only
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(
                subprocess, "CREATE_NO_WINDOW", 0
            )
        self.process = subprocess.Popen(
            self.command(),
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


# ---------------------------------------------------------------------------
# in-process runner (the frozen .exe has no separate python to spawn)
# ---------------------------------------------------------------------------
class GuiLogHandler(logging.Handler):
    """Forward log records to the launcher window."""

    def __init__(self, on_line: Callable[[str], None]) -> None:
        super().__init__()
        self.on_line = on_line

    def emit(self, record: logging.LogRecord) -> None:  # pragma: no cover - trivial
        try:
            self.on_line(self.format(record))
        except Exception:
            pass


class EmbeddedServer:
    """Runs ``python -m app`` inside this process (the frozen executable).

    Same interface as :class:`ServerProcess`, so the launcher does not care
    which mode it is in: ``start()`` / ``stop()`` / ``running`` / ``base_url``.
    """

    def __init__(
        self,
        host: str,
        port: int,
        backend: str,
        on_line: Optional[Callable[[str], None]] = None,
        on_exit: Optional[Callable[[int], None]] = None,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.backend = backend
        self.on_line = on_line or (lambda line: None)
        self.on_exit = on_exit or (lambda code: None)
        self._server = None
        self._thread: Optional[threading.Thread] = None
        self._handler: Optional[GuiLogHandler] = None

    @property
    def running(self) -> bool:
        thread_alive = self._thread is not None and self._thread.is_alive()
        return bool(thread_alive and self._server is not None and self._server.started)

    @property
    def url_host(self) -> str:
        return "127.0.0.1" if self.host in ("0.0.0.0", "::") else self.host

    @property
    def base_url(self) -> str:
        return f"http://{self.url_host}:{self.port}"

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        prepare_environment(self.backend)
        from app.config import get_settings
        from app.logging_setup import setup_logging
        from app.server import create_server_app
        from app.webui import mount_static_webui

        settings = get_settings()
        root_logger = setup_logging(
            settings.log_level, settings.log_dir, settings.log_max_bytes, settings.log_backup_count
        )
        self._handler = GuiLogHandler(self.on_line)
        self._handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                                                     datefmt="%H:%M:%S"))
        root_logger.addHandler(self._handler)

        import uvicorn

        app = create_server_app(settings, manage_runtime=True)
        # run_server() does this too; the embedded path builds the app itself
        if mount_static_webui(app):
            self.on_line("serving the bundled web UI build")
        else:
            self.on_line("warning: no web UI build found, only the API is served")
        config = uvicorn.Config(
            app,
            host=self.host,
            port=self.port,
            log_level=settings.log_level.lower(),
            lifespan="on",
            timeout_graceful_shutdown=2.0,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._serve, name="embedded-api", daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        code = 0
        try:
            assert self._server is not None
            self._server.run()
        except Exception as exc:  # pragma: no cover - defensive
            code = 1
            self.on_line(f"server crashed: {exc}")
        finally:
            self._detach_handler()
            self.on_exit(code)

    def _detach_handler(self) -> None:
        if self._handler is not None:
            logging.getLogger().removeHandler(self._handler)
            self._handler = None

    def stop(self, timeout: float = 10.0) -> int:
        server = self._server
        if server is None:
            return 0
        server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout)
        self._detach_handler()
        return 0


def create_runner(
    python: Path,
    host: str,
    port: int,
    backend: str,
    on_line: Optional[Callable[[str], None]] = None,
    on_exit: Optional[Callable[[int], None]] = None,
    base: Path = BASE_DIR,
    server_exe: Optional[Path] = None,
):
    """Pick the right runner.

    1. a packaged ``PeopleCounter.exe`` next to the launcher -> start it,
    2. no server exe but we are frozen (all-in-one build) -> run it in-process,
    3. source folder -> ``python -m app`` as a child process.
    """
    if server_exe is not None:
        return ServerProcess(
            python=python,
            host=host,
            port=port,
            backend=backend,
            on_line=on_line,
            on_exit=on_exit,
            base=server_exe.resolve().parent,
            server_exe=server_exe,
        )
    if is_frozen():
        return EmbeddedServer(host=host, port=port, backend=backend, on_line=on_line, on_exit=on_exit)
    return ServerProcess(
        python=python,
        host=host,
        port=port,
        backend=backend,
        on_line=on_line,
        on_exit=on_exit,
        base=base,
    )
