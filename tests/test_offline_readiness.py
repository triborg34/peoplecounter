"""Offline readiness: the app must start and serve the UI with no internet.

These tests are static (no network calls) and cover the things that silently
break an air gapped install: a CDN reference in the built UI, a remote URL in
the application code, a missing offline audit, and the launcher plumbing.
"""
from __future__ import annotations

import os
import re
import socket
import sys
import time
from pathlib import Path

import pytest

from tools import launcher_core as core

BASE_DIR = Path(__file__).resolve().parents[1]
DIST = BASE_DIR / "web-ui" / "dist"


# --- web UI is self contained ------------------------------------------------
def test_built_ui_exists_or_is_skipped():
    if not (DIST / "index.html").is_file():
        pytest.skip("web-ui/dist is not built in this checkout")
    assert (DIST / "fonts" / "Vazirmatn-Variable.woff2").is_file()
    assert (DIST / "fonts" / "OFL.txt").is_file()


def test_built_ui_has_no_external_urls():
    if not DIST.is_dir():
        pytest.skip("web-ui/dist is not built in this checkout")
    offenders = []
    for path in list(DIST.rglob("*.html")) + list(DIST.rglob("*.css")):
        text = path.read_text(errors="ignore")
        for marker in ("cdn.jsdelivr.net", "fonts.googleapis.com", "unpkg.com", "cdnjs.cloudflare.com"):
            if marker in text:
                offenders.append(f"{path.name}: {marker}")
    assert offenders == [], f"the UI still loads remote assets: {offenders}"


def test_index_html_has_no_cdn_link():
    html = (BASE_DIR / "web-ui" / "index.html").read_text()
    assert "cdn.jsdelivr.net" not in html
    assert 'rel="preconnect"' not in html


def test_font_is_shipped_with_the_project():
    font = BASE_DIR / "web-ui" / "public" / "fonts" / "Vazirmatn-Variable.woff2"
    assert font.is_file() and font.stat().st_size > 50_000


# --- application code does not call the internet -----------------------------
#: a URL that names a real host (locally built urls look like "http://" + host)
DOMAIN_RE = re.compile(r"https?://[A-Za-z0-9-]+\.[A-Za-z]{2,}")


def test_app_code_has_no_remote_urls():
    allowed = {"app/tools/sample_data.py"}  # dev-only helper
    remote = []
    for path in (BASE_DIR / "app").rglob("*.py"):
        relative = path.relative_to(BASE_DIR).as_posix()
        if relative in allowed:
            continue
        for line_no, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
            for url in DOMAIN_RE.findall(line):
                if not any(local in url for local in ("localhost", "127.0.0.1", "0.0.0.0")):
                    remote.append(f"{relative}:{line_no} {url}")
    assert remote == [], f"remote URL(s) in the app code: {remote}"


# --- the audit itself --------------------------------------------------------
def test_offline_audit_finds_no_failures():
    """Every check that does not depend on the (gitignored) model files passes."""
    from app.config import Settings
    from tools.check_offline import FAIL, run_checks

    settings = Settings(data_dir=str(BASE_DIR / "data"))
    report = run_checks(settings, network=False)
    failures = [row for row in report.rows if row[0] == FAIL and row[1] != "model artifact"]
    assert failures == [], report.render()


def test_audit_reports_the_missing_backend_module(monkeypatch):
    from tools import check_offline

    report = check_offline.Report()
    monkeypatch.setattr(check_offline, "BACKEND_MODULES", {"openvino": ("definitely_missing_module", "openvino")})
    check_offline.check_backend_module(report, "openvino")
    assert report.rows[0][0] == check_offline.FAIL


# --- windows launcher plumbing ----------------------------------------------
def test_launcher_uses_the_project_venv_when_present(tmp_path):
    venv_bin = tmp_path / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    python = venv_bin / "python"
    python.write_text("")
    assert core.project_python(tmp_path) == python


def test_launcher_falls_back_to_the_running_interpreter(tmp_path):
    assert core.project_python(tmp_path) == Path(sys.executable)


def test_launcher_builds_the_right_command():
    command = core.build_command(Path("py"), "0.0.0.0", 8123, "openvino")
    assert command[1:4] == ["-m", "app", "--no-web"]
    assert command[command.index("--port") + 1] == "8123"
    assert command[command.index("--host") + 1] == "0.0.0.0"


def test_launcher_child_env_forces_the_backend_and_offline_mode():
    env = core.child_env("onnx", {"PATH": "x"})
    assert env["PCC_BACKEND"] == "onnx"
    assert env["PCC_OFFLINE_MODE"] == "true"
    assert env["PATH"] == "x"


def test_port_is_free_detects_a_busy_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        busy = listener.getsockname()[1]
        assert core.port_is_free("127.0.0.1", busy) is False
        assert core.port_is_free("127.0.0.1", busy + 1) is True


def test_launcher_settings_roundtrip(tmp_path):
    path = tmp_path / "launcher.json"
    core.save_settings({"port": 9123, "host": "0.0.0.0", "backend": "pt", "open_browser": False}, path)
    loaded = core.load_settings(path)
    assert loaded["port"] == 9123
    assert loaded["backend"] == "pt"
    assert loaded["open_browser"] is False
    # a broken file falls back to the defaults instead of crashing
    path.write_text("{not json")
    assert core.load_settings(path)["port"] == core.DEFAULTS["port"]


def test_server_process_streams_output_and_stops(monkeypatch):
    lines: list[str] = []
    exits: list[int] = []

    monkeypatch.setattr(
        core,
        "build_command",
        lambda *args, **kwargs: [sys.executable, "-c", "print('hello'); print('world')"],
    )
    server = core.ServerProcess(
        python=Path(sys.executable),
        host="127.0.0.1",
        port=8099,
        backend="auto",
        on_line=lines.append,
        on_exit=exits.append,
    )
    server.start()
    for _ in range(100):  # read the output while the child is still alive
        if len(lines) >= 2:
            break
        time.sleep(0.05)
    assert isinstance(server.stop(timeout=10), int)
    assert lines[:2] == ["hello", "world"]
    assert server.running is False


# --- frozen executable mode -------------------------------------------------
def test_is_frozen_detects_pyinstaller(monkeypatch):
    assert core.is_frozen() is False
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert core.is_frozen() is True


def test_runtime_root_is_next_to_the_executable_when_frozen(tmp_path, monkeypatch):
    fake_exe = tmp_path / "PeopleCounter.exe"
    fake_exe.write_text("")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    assert core.runtime_root(tmp_path) == tmp_path


def test_prepare_environment_points_data_next_to_the_executable(tmp_path, monkeypatch):
    fake_exe = tmp_path / "PeopleCounter.exe"
    fake_exe.write_text("")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    for name in ("PCC_DATA_DIR", "PCC_LOG_DIR", "PCC_REPORT_OUTPUT_DIR", "PCC_BACKEND", "PCC_OFFLINE_MODE"):
        monkeypatch.delenv(name, raising=False)
    env = core.prepare_environment("openvino", tmp_path)
    assert env["PCC_DATA_DIR"] == str(tmp_path / "data")
    assert env["PCC_LOG_DIR"] == str(tmp_path / "logs")
    assert env["PCC_REPORT_OUTPUT_DIR"] == str(tmp_path / "reports")
    assert env["PCC_BACKEND"] == "openvino"


def test_ui_built_uses_the_bundle_when_frozen(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    (bundle / "web-ui" / "dist" / "assets").mkdir(parents=True)
    (bundle / "web-ui" / "dist" / "index.html").write_text("<html></html>")
    (bundle / "web-ui" / "dist" / "assets" / "index-abc.js").write_text("//")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    assert core.ui_built(tmp_path) is True


def test_create_runner_picks_the_embedded_server_when_frozen(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    runner = core.create_runner(Path("py"), "127.0.0.1", 8199, "auto")
    assert isinstance(runner, core.EmbeddedServer)
    assert runner.base_url == "http://127.0.0.1:8199"


def test_create_runner_picks_a_subprocess_in_source_mode(tmp_path):
    runner = core.create_runner(Path(sys.executable), "127.0.0.1", 8199, "auto", base=tmp_path)
    assert isinstance(runner, core.ServerProcess)


@pytest.mark.slow
def test_embedded_server_serves_health_in_process():
    """The frozen executable path: uvicorn inside this very process."""
    import json
    import urllib.request

    saved = dict(os.environ)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    lines: list[str] = []
    server = core.EmbeddedServer(host="127.0.0.1", port=port, backend="auto", on_line=lines.append)
    try:
        server.start()
        health = core.wait_for_health(f"http://127.0.0.1:{port}", timeout=120)
        assert health is not None, "\n".join(lines[-20:])
        assert health["status"] == "ok"
        assert health["offline_mode"] is True
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as response:
            assert json.loads(response.read())["status"] == "ok"
        assert server.running is True
    finally:
        server.stop()
        os.environ.clear()
        os.environ.update(saved)
    assert server.running is False


def test_seed_runtime_data_copies_the_bundled_models(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    models = bundle / "data" / "models"
    (models / "yolov8n_openvino_model").mkdir(parents=True)
    (models / "yolov8n.pt").write_bytes(b"weights")
    (models / "yolov8n_openvino_model" / "yolov8n.xml").write_text("<net/>")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)

    root = tmp_path / "app"
    root.mkdir()
    copied = core.seed_runtime_data(root)
    assert sorted(copied) == ["yolov8n.pt", "yolov8n_openvino_model"]
    assert (root / "data" / "models" / "yolov8n.pt").read_bytes() == b"weights"
    assert (root / "data" / "models" / "yolov8n_openvino_model" / "yolov8n.xml").is_file()
    # a second start must not overwrite a model the user replaced
    assert core.seed_runtime_data(root) == []


def test_seed_runtime_data_does_nothing_in_source_mode(tmp_path):
    assert core.seed_runtime_data(tmp_path) == []


# --- launcher -> server executable ------------------------------------------
def make_server_exe(folder: Path, name: str = "PeopleCounter.exe") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / name
    exe.write_text("")
    exe.chmod(0o755)
    return exe


def test_find_server_exe_next_to_the_launcher(tmp_path):
    exe = make_server_exe(tmp_path)
    assert core.find_server_exe(tmp_path) == exe


def test_find_server_exe_in_subfolders(tmp_path):
    exe = make_server_exe(tmp_path / "PeopleCounter")
    assert core.find_server_exe(tmp_path) == exe
    other = make_server_exe(tmp_path / "server", name="PeopleCounter")
    (tmp_path / "PeopleCounter" / "PeopleCounter.exe").unlink()
    assert core.find_server_exe(tmp_path) == other


def test_find_server_exe_prefers_the_saved_choice(tmp_path):
    make_server_exe(tmp_path)
    saved = make_server_exe(tmp_path / "elsewhere", name="Custom.exe")
    assert core.find_server_exe(tmp_path, explicit=str(saved)) == saved
    # a stale saved path falls back to the automatic search
    assert core.find_server_exe(tmp_path, explicit=str(tmp_path / "gone.exe")) is not None


def test_find_server_exe_returns_none_when_missing(tmp_path):
    assert core.find_server_exe(tmp_path) is None


def test_build_server_command_uses_the_port_and_host():
    command = core.build_server_command(Path("C:/app/PeopleCounter.exe"), "0.0.0.0", 9123)
    assert command[0].endswith("PeopleCounter.exe")
    assert command[command.index("--port") + 1] == "9123"
    assert command[command.index("--host") + 1] == "0.0.0.0"
    assert "--no-web" in command


def test_server_process_runs_the_packaged_executable(monkeypatch, tmp_path):
    exe = make_server_exe(tmp_path)
    captured: dict = {}

    class FakePopen:
        def __init__(self, command, **kwargs):
            captured["command"] = command
            captured["cwd"] = kwargs.get("cwd")
            self.stdout = None

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(core.subprocess, "Popen", FakePopen)
    runner = core.create_runner(Path("py"), "127.0.0.1", 8130, "pt", server_exe=exe)
    assert isinstance(runner, core.ServerProcess)
    runner.start()
    assert captured["command"][0] == str(exe)
    assert captured["cwd"] == str(tmp_path)


def test_create_runner_prefers_the_server_exe_over_the_embedded_server(tmp_path, monkeypatch):
    exe = make_server_exe(tmp_path)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    runner = core.create_runner(Path("py"), "127.0.0.1", 8130, "auto", server_exe=exe)
    assert isinstance(runner, core.ServerProcess)


def test_run_server_script_is_the_packaged_entry_point():
    """Frozen executables cannot use app/__main__.py (relative import)."""
    import run_server

    assert callable(run_server.main)
    source = (BASE_DIR / "run_server.py").read_text()
    assert "from ." not in source  # absolute imports only


def test_server_spec_uses_run_server():
    spec = (BASE_DIR / "build_exe.spec").read_text()
    assert '"run_server.py"' in spec


def test_runtime_dir_is_next_to_the_frozen_executable(tmp_path, monkeypatch):
    from app import config

    fake_exe = tmp_path / "PeopleCounter.exe"
    fake_exe.write_text("")
    assert config.runtime_dir() == config.BASE_DIR  # source mode
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    assert config.runtime_dir() == tmp_path


def test_launcher_defaults_include_auto_start_and_saved_server():
    settings = core.load_settings(Path("/nonexistent/launcher.json"))
    assert settings["auto_start"] is False
    assert settings["server_exe"] == ""


def test_launcher_settings_keep_auto_start(tmp_path):
    path = tmp_path / "launcher.json"
    core.save_settings(
        {"port": 8081, "host": "127.0.0.1", "backend": "auto", "open_browser": False,
         "auto_start": True, "server_exe": "C:/app/PeopleCounter.exe"},
        path,
    )
    loaded = core.load_settings(path)
    assert loaded["auto_start"] is True
    assert loaded["server_exe"] == "C:/app/PeopleCounter.exe"
    assert loaded["port"] == 8081


def test_ui_built_requires_the_hashed_bundles(tmp_path, monkeypatch):
    dist = tmp_path / "web-ui" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<script src="/assets/index-abc.js"></script>')
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    # index.html alone is not a usable build
    assert core.ui_built(tmp_path) is False
    (dist / "assets" / "index-abc.js").write_text("//")
    assert core.ui_built(tmp_path) is True


def test_audit_reports_missing_ui_bundles(tmp_path):
    from tools.check_offline import missing_ui_assets

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<script src="/assets/index-abc.js"></script>')
    assert missing_ui_assets(dist) == ["/assets/index-abc.js"]
    (dist / "assets" / "index-abc.js").write_text("//")
    assert missing_ui_assets(dist) == []
