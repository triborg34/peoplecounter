"""The web UI mount: a build is served, the API keeps precedence."""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import webui
from app.api.app import create_app


@pytest.fixture()
def dist_dir(monkeypatch):
    """A fake ``web-ui/dist`` with an index and one asset.

    Built in a plain temp dir (not ``tmp_path``): the sandbox this suite runs
    in cannot always traverse pytest's numbered temp directories.
    """
    root = Path(tempfile.mkdtemp(prefix="people-counter-webui-")) / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>UI</title>", encoding="utf-8")
    (root / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    monkeypatch.setattr(webui, "DIST_DIR", root)
    return root


def test_web_ui_enabled_flag_values():
    assert webui.web_ui_enabled("auto") is True
    assert webui.web_ui_enabled(None) is True
    for off in ("0", "off", "false", "no", " OFF "):
        assert webui.web_ui_enabled(off) is False


def test_no_build_is_a_no_op(monkeypatch):
    monkeypatch.setattr(webui, "DIST_DIR", Path(tempfile.mkdtemp()) / "missing")
    app = create_app()
    assert webui.mount_static_webui(app) is False


def test_build_is_served_and_the_api_wins(dist_dir, runtime):
    app = create_app(runtime=runtime)
    assert webui.mount_static_webui(app) is True
    with TestClient(app) as client:
        index = client.get("/")
        assert index.status_code == 200
        assert "UI" in index.text
        # client-side route falls back to the SPA
        assert client.get("/cameras").status_code == 200
        # mounted asset
        assert client.get("/assets/app.js").status_code == 200
        # the API keeps precedence over the catch-all
        assert client.get("/health").json()["status"] == "ok"
        unknown = client.get("/api/v1/does-not-exist")
        assert unknown.status_code == 404
        assert unknown.json()["detail"] == "Not found"
