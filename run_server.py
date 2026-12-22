"""Headless server entry point - the script the packaged PeopleCounter.exe runs.

``python -m app`` works for a source checkout, but a frozen executable turns its
entry script into ``__main__`` with no parent package, so the relative import in
``app/__main__.py`` fails there. This module only uses absolute imports, so it
works both as ``python run_server.py`` and inside the PyInstaller build.

    PeopleCounter.exe --host 0.0.0.0 --port 8080 --no-web
"""
from __future__ import annotations

import sys


def main() -> int:
    from app.server import main as server_main

    server_main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
