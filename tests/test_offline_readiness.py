"""Offline readiness: the app must start and serve the UI with no internet.

These tests are static (no network calls) and cover the things that silently
break an air gapped install: a CDN reference in the built UI, a remote URL in
the application code, a missing offline audit, and the launcher plumbing.
"""
from __future__ import annotations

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
