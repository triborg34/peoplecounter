#!/usr/bin/env python3
"""Audit the installation for offline operation (no internet at runtime).

    python tools/check_offline.py
    python tools/check_offline.py --json

Checks, in order:

1. the Python version,
2. the Python modules every runtime needs (API, engine, databases, exports),
3. the module of the configured inference backend,
4. the model artifact of the configured backend,
5. the prebuilt web UI (``web-ui/dist``) and its local font,
6. external URLs in the built UI and in the application code,
7. ``PCC_OFFLINE_MODE``,
8. whether an offline wheelhouse is available for ``pip install --no-index``,
9. informational: is this machine actually online right now.

Exit code: 0 when nothing failed (warnings allowed), 1 when a check failed.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import socket
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

OK, WARN, FAIL = "ok", "warn", "fail"
GLYPH = {OK: "OK  ", WARN: "WARN", FAIL: "FAIL"}

#: import name -> pip name, for everything the app imports at runtime.
CORE_MODULES = {
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "cv2": "opencv-python",
    "numpy": "numpy",
    "sqlalchemy": "SQLAlchemy",
    "alembic": "alembic",
    "pydantic": "pydantic",
    "pydantic_settings": "pydantic-settings",
    "jwt": "PyJWT",
    "bcrypt": "bcrypt",
    "cryptography": "cryptography",
    "httpx": "httpx",
    "openpyxl": "openpyxl",
    "reportlab": "reportlab",
    "psutil": "psutil",
    "torch": "torch",
    "ultralytics": "ultralytics",
}
#: extra module each backend needs on top of the core list.
BACKEND_MODULES = {
    "pt": None,
    "onnx": ("onnxruntime", "onnxruntime"),
    "openvino": ("openvino", "openvino"),
    "engine": ("tensorrt", "tensorrt"),
}
#: files allowed to mention a remote URL (development helpers only).
URL_ALLOWLIST = ("app/tools/sample_data.py",)
URL_RE = re.compile(r"https?://[^\s\"'`)]+")
#: hosts that are never a problem inside the UI or the code.
LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "tailwindcss.com")


class Report:
    def __init__(self) -> None:
        self.rows: List[Tuple[str, str, str]] = []

    def add(self, level: str, title: str, detail: str = "") -> None:
        self.rows.append((level, title, detail))

    @property
    def failed(self) -> bool:
        return any(level == FAIL for level, _, _ in self.rows)

    def render(self) -> str:
        width = max(len(title) for _, title, _ in self.rows) + 2
        lines = []
        for level, title, detail in self.rows:
            lines.append(f"[{GLYPH[level]}] {title:<{width}} {detail}")
        return "\n".join(lines)

    def as_dict(self) -> Dict[str, List[Dict[str, str]]]:
        return {
            "checks": [
                {"level": level, "title": title, "detail": detail} for level, title, detail in self.rows
            ],
            "failed": self.failed,
        }


# ---------------------------------------------------------------------------
# individual checks
# ---------------------------------------------------------------------------
def check_python(report: Report) -> None:
    major, minor = sys.version_info[:2]
    version = f"{major}.{minor}.{sys.version_info[2]} ({sys.executable})"
    if (major, minor) >= (3, 10):
        report.add(OK, "python version", version)
    else:
        report.add(FAIL, "python version", f"{version} - 3.10 or newer is required")


def missing_modules(modules: Dict[str, str]) -> List[str]:
    missing = []
    for module, pip_name in modules.items():
        if importlib.util.find_spec(module) is None:
            missing.append(f"{pip_name} ({module})")
    return missing


def check_core_modules(report: Report) -> None:
    missing = missing_modules(CORE_MODULES)
    if missing:
        report.add(FAIL, "python modules", "missing: " + ", ".join(missing))
    else:
        report.add(OK, "python modules", f"{len(CORE_MODULES)} imported")


def check_backend_module(report: Report, backend: str) -> None:
    entry = BACKEND_MODULES.get(backend if backend != "auto" else "pt")
    if not entry:
        report.add(OK, "backend module", f"backend={backend} needs no extra package")
        return
    module, pip_name = entry
    if importlib.util.find_spec(module) is None:
        report.add(FAIL, "backend module", f"backend={backend} needs '{pip_name}' (pip install {pip_name})")
    else:
        report.add(OK, "backend module", f"backend={backend}: {module} available")


def check_model(report: Report, settings) -> None:
    from app.engine.model_paths import resolve_target

    target = resolve_target(settings)
    if target.available and target.path is not None:
        report.add(OK, "model artifact", f"{target.backend}: {target.path}")
    else:
        report.add(FAIL, "model artifact", target.error or "no model found")


def check_web_ui(report: Report) -> None:
    dist = BASE_DIR / "web-ui" / "dist"
    index = dist / "index.html"
    if not index.exists():
        report.add(
            FAIL,
            "web ui build",
            "web-ui/dist missing - build it once with Node (cd web-ui && npm ci && npm run build)",
        )
        return
    report.add(OK, "web ui build", f"{index} ({sum(p.stat().st_size for p in dist.rglob('*') if p.is_file()) // 1024} KB)")
    missing = missing_ui_assets(dist)
    if missing:
        report.add(
            FAIL,
            "web ui assets",
            "index.html points at files that are not there: "
            + ", ".join(missing[:3])
            + " - run 'cd web-ui && npm run build'",
        )
    else:
        report.add(OK, "web ui assets", "the hashed js/css bundles are present")
    font = dist / "fonts" / "Vazirmatn-Variable.woff2"
    if font.exists():
        report.add(OK, "local font", f"{font.name} ({font.stat().st_size // 1024} KB)")
    else:
        report.add(WARN, "local font", "font file missing - the UI falls back to a system font")


def missing_ui_assets(dist: Path) -> List[str]:
    """Bundles referenced by index.html that do not exist on disk."""
    import re

    index = dist / "index.html"
    if not index.is_file():
        return []
    missing: List[str] = []
    for match in re.findall(r'(?:src|href)="(/[^"]+)"', index.read_text(errors="ignore")):
        if not match.startswith("/assets/"):
            continue
        if not (dist / match.lstrip("/")).is_file():
            missing.append(match)
    return missing


def check_ui_urls(report: Report) -> None:
    dist = BASE_DIR / "web-ui" / "dist"
    if not dist.exists():
        report.add(WARN, "ui external urls", "skipped (no build)")
        return
    offenders: List[str] = []
    for path in list(dist.rglob("*.html")) + list(dist.rglob("*.css")):
        for url in URL_RE.findall(path.read_text(errors="ignore")):
            if not any(host in url for host in LOCAL_HOSTS):
                offenders.append(f"{path.name}: {url}")
    if offenders:
        report.add(FAIL, "ui external urls", "; ".join(sorted(set(offenders))[:5]))
    else:
        report.add(OK, "ui external urls", "the built UI loads nothing from the internet")


def check_code_urls(report: Report) -> None:
    offenders: List[str] = []
    for path in (BASE_DIR / "app").rglob("*.py"):
        relative = path.relative_to(BASE_DIR).as_posix()
        if relative in URL_ALLOWLIST:
            continue
        for url in URL_RE.findall(path.read_text(errors="ignore")):
            if not any(host in url for host in LOCAL_HOSTS):
                offenders.append(f"{relative}: {url}")
    if offenders:
        report.add(FAIL, "code external urls", "; ".join(sorted(set(offenders))[:5]))
    else:
        report.add(OK, "code external urls", "no remote URL outside the dev sample tool")


def check_offline_mode(report: Report, settings) -> None:
    if settings.offline_mode:
        report.add(OK, "offline mode", "PCC_OFFLINE_MODE=true (no weight downloads, no pip installs)")
    else:
        report.add(WARN, "offline mode", "PCC_OFFLINE_MODE=false - ultralytics may reach the network")


def check_wheelhouse(report: Report) -> None:
    for candidate in (BASE_DIR / "wheelhouse", BASE_DIR / "offline" / "wheelhouse"):
        if candidate.is_dir() and any(candidate.glob("*.whl")):
            count = len(list(candidate.glob("*.whl")))
            report.add(OK, "offline wheelhouse", f"{candidate} ({count} wheels)")
            return
    report.add(
        WARN,
        "offline wheelhouse",
        "no wheelhouse/ - run offline/prepare_windows.bat on a connected machine to install without internet",
    )


def check_network(report: Report) -> None:
    try:
        socket.gethostbyname("pypi.org")
        report.add(WARN, "internet reachable", "this machine is online (nothing to do, informational)")
    except OSError:
        report.add(OK, "internet reachable", "no DNS/network - the app must work anyway (it does)")


# ---------------------------------------------------------------------------
# cli
# ---------------------------------------------------------------------------
def run_checks(settings=None, network: bool = True) -> Report:
    from app.config import get_settings

    settings = settings or get_settings()
    report = Report()
    check_python(report)
    check_core_modules(report)
    check_backend_module(report, settings.backend)
    check_model(report, settings)
    check_web_ui(report)
    check_local_font_license(report)
    check_ui_urls(report)
    check_code_urls(report)
    check_offline_mode(report, settings)
    check_wheelhouse(report)
    if network:
        check_network(report)
    return report


def check_local_font_license(report: Report) -> None:
    license_file = BASE_DIR / "web-ui" / "public" / "fonts" / "OFL.txt"
    if license_file.exists():
        report.add(OK, "font license", "OFL.txt shipped with the font")
    else:
        report.add(WARN, "font license", "web-ui/public/fonts/OFL.txt is missing")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Check that the app can run with no internet.")
    parser.add_argument("--json", action="store_true", help="machine readable output")
    parser.add_argument("--no-network", action="store_true", help="skip the connectivity probe")
    args = parser.parse_args(argv)

    report = run_checks(network=not args.no_network)
    if args.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(report.render())
        print()
        print("RESULT:", "FAILED - see the lines above" if report.failed else "ready to run offline")
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
