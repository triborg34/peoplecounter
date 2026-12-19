"""The engine must take its tuning from the settings, not from hard coded defaults."""
from __future__ import annotations

import pytest

from app.config import Settings
from app.engine.camera_manager import CameraManager
from app.engine.counter import DEFAULT_COOLDOWN_S, DEFAULT_MIN_DISPLACEMENT
from app.engine.detector import Detector
from app.engine.runtime import EngineRuntime


@pytest.fixture()
def tuned_settings(monkeypatch):
    """Settings whose counting values differ from every default."""
    settings = Settings(
        counting_cooldown_s=0.25,
        counting_min_displacement=0.5,
        track_point="center",
        capture_buffer_size=3,
        batch_size=2,
        batch_window_ms=15,
    )
    monkeypatch.setattr(Detector, "load", lambda self: False)
    return settings


def test_counting_engine_uses_the_configured_cooldown(db, tuned_settings):
    manager = CameraManager(db, _NullWriter(), tuned_settings)
    assert manager.counter.cooldown_s == 0.25
    assert manager.counter.min_displacement == 0.5
    assert manager.counter.point_mode == "center"


def test_counting_defaults_apply_when_the_settings_are_default(db):
    manager = CameraManager(db, _NullWriter(), Settings())
    assert manager.counter.cooldown_s == DEFAULT_COOLDOWN_S
    assert manager.counter.min_displacement == DEFAULT_MIN_DISPLACEMENT


def test_runtime_hands_its_settings_to_the_camera_manager(db, tuned_settings):
    engine = EngineRuntime(settings=tuned_settings, db=db)
    assert engine.camera_manager.settings is tuned_settings
    assert engine.camera_manager.counter.cooldown_s == 0.25
    assert engine.camera_manager.counter.min_displacement == 0.5


class _NullWriter:
    """Stand-in for EventWriter: the manager only needs ``submit``."""

    def submit(self, event) -> None:  # noqa: D102 - test double
        pass
