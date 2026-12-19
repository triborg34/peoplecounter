"""Compile every Python file of the project to catch syntax errors fast.

    python tools/compile_check.py

This is a smoke check for broken files (a step below running the tests): it
parses every module without importing it, so it also covers modules whose
optional dependencies (torch, ultralytics, opencv) are not installed.
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SKIP_DIRS = {".venv", ".venv-win", "venv", "__pycache__", "build", "dist", "node_modules",
             "app/db/migrations"}


def main() -> int:
    failures = []
    for path in sorted(ROOT.rglob("*.py")):
        relative = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in relative.parts[:-1]):
            continue
        try:
            compile(path.read_text(encoding="utf-8"), str(relative), "exec")
        except SyntaxError as exc:
            failures.append("%s:%s  %s  |  %s" % (relative, exc.lineno, exc.msg, (exc.text or "").strip()))
    for failure in failures:
        print("SYNTAX ERROR " + failure)
    print("checked files, errors:", len(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
