"""Backend selection: the engine must load local artifacts only.

These tests never touch ultralytics - they only check that the resolver picks
the right file/directory, falls back sanely and explains what is missing.
"""
from __future__ import annotations

import pytest

from app.config import Settings
from app.engine.detector import Detector
from app.engine.model_paths import (
    artifact_paths,
    backend_for_path,
    resolve_target,
    weights_path,
)


@pytest.fixture()
def data_dir(tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    return tmp_path


def make_settings(data_dir, **overrides) -> Settings:
    """Settings pinned to the temp folder (explicit values beat the environment,
    which other tests may have modified)."""
    overrides.setdefault("model_name", "yolov8n.pt")
    return Settings(data_dir=str(data_dir), **overrides)


def touch_pt(data_dir, name: str = "yolov8n.pt"):
    path = data_dir / "models" / name
    path.write_bytes(b"fake-weights")
    return path


def touch_openvino(data_dir, stem: str = "yolov8n"):
    folder = data_dir / "models" / f"{stem}_openvino_model"
    folder.mkdir()
    (folder / f"{stem}.xml").write_text("<net/>")
    return folder


def test_backend_defaults_and_validation(data_dir):
    assert Settings().backend == "auto"
    assert Settings().offline_mode is True
    # TensorRT is an accepted alias for the engine backend
    assert Settings(backend="TensorRT").backend == "engine"
    with pytest.raises(ValueError):
        Settings(backend="cuda")


def test_weights_path_falls_back_to_the_models_folder(data_dir):
    assert weights_path(make_settings(data_dir)) == data_dir / "models" / "yolov8n.pt"
    pt = touch_pt(data_dir)
    assert weights_path(make_settings(data_dir)) == pt


def test_artifact_paths_use_the_weights_stem(data_dir):
    make_settings(data_dir)
    paths = artifact_paths(make_settings(data_dir, model_name="yolov8n_openvino_model"))
    assert paths["pt"][0].name == "yolov8n.pt"
    assert paths["onnx"][0].name == "yolov8n.onnx"
    assert paths["engine"][0].name == "yolov8n.engine"
    assert paths["openvino"][0].name == "yolov8n_openvino_model"
    assert backend_for_path(paths["openvino"][0]) == "openvino"


def test_missing_artifacts_report_how_to_export(data_dir):
    target = resolve_target(make_settings(data_dir, backend="openvino"), has_cuda=False)
    assert target.available is False
    assert target.path is None
    assert "tools/export_model.py" in target.error
    assert "openvino" in target.error


def test_pt_backend_loads_the_pt_file(data_dir):
    pt = touch_pt(data_dir)
    target = resolve_target(make_settings(data_dir, backend="pt", device="cpu"), has_cuda=False)
    assert target.available is True
    assert target.backend == "pt"
    assert target.path == pt
    assert target.device == "cpu"


def test_auto_prefers_openvino_over_pt_on_cpu(data_dir):
    touch_pt(data_dir)
    ov = touch_openvino(data_dir)
    target = resolve_target(make_settings(data_dir, backend="auto", device="cpu"), has_cuda=False)
    assert target.backend == "openvino"
    assert target.path == ov
    assert target.device == "cpu"


def test_auto_prefers_tensorrt_on_a_cuda_host(data_dir):
    touch_pt(data_dir)
    touch_openvino(data_dir)
    engine = data_dir / "models" / "yolov8n.engine"
    engine.write_bytes(b"fake-engine")
    target = resolve_target(make_settings(data_dir, backend="auto", device="0"), has_cuda=True)
    assert target.backend == "engine"
    assert target.path == engine
    assert target.device == "0"


def test_auto_falls_back_to_pt_when_nothing_is_exported(data_dir):
    pt = touch_pt(data_dir)
    target = resolve_target(make_settings(data_dir, backend="auto", device="cpu"), has_cuda=False)
    assert target.backend == "pt"
    assert target.path == pt


def test_engine_without_cuda_falls_back_to_pt_with_a_note(data_dir):
    pt = touch_pt(data_dir)
    target = resolve_target(make_settings(data_dir, backend="engine", device="cpu"), has_cuda=False)
    assert target.available is True
    assert target.backend == "pt"
    assert target.path == pt
    assert "TensorRT" in target.note


def test_engine_without_cuda_and_without_pt_explains_the_gpu_requirement(data_dir):
    target = resolve_target(make_settings(data_dir, backend="engine", device="cpu"), has_cuda=False)
    assert target.available is False
    assert "NVIDIA GPU" in target.error


def test_openvino_device_setting_is_passed_through(data_dir):
    touch_openvino(data_dir)
    target = resolve_target(
        make_settings(data_dir, backend="openvino", openvino_device="intel:gpu"), has_cuda=False
    )
    assert target.backend == "openvino"
    assert target.device == "intel:gpu"


def test_explicit_backend_model_wins(data_dir):
    touch_pt(data_dir)
    custom = data_dir / "models" / "custom_model.onnx"
    custom.write_bytes(b"fake-onnx")
    target = resolve_target(
        make_settings(data_dir, backend="auto", backend_model="custom_model.onnx"), has_cuda=False
    )
    assert target.backend == "onnx"
    assert target.path == custom


def test_int8_openvino_folder_is_used_when_it_is_the_only_one(data_dir):
    folder = data_dir / "models" / "yolov8n_int8_openvino_model"
    folder.mkdir()
    target = resolve_target(make_settings(data_dir, backend="openvino"), has_cuda=False)
    assert target.path == folder


def test_detector_reports_the_backend_without_a_model(data_dir):
    detector = Detector(make_settings(data_dir, backend="openvino"))
    assert detector.load() is False
    stats = detector.stats
    assert stats["available"] is False
    assert "export_model.py" in stats["error"]


def test_detector_sets_the_offline_environment(data_dir, monkeypatch):
    monkeypatch.delenv("YOLO_OFFLINE", raising=False)
    monkeypatch.delenv("YOLO_AUTOINSTALL", raising=False)
    Detector(make_settings(data_dir, backend="pt", offline_mode=True)).load()
    import os

    assert os.environ["YOLO_OFFLINE"] == "true"
    assert os.environ["YOLO_AUTOINSTALL"] == "false"
