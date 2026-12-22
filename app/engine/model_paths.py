"""Which runtime infer, and which local file to load for it.

Every backend is served from disk - the engine never downloads weights or
pip-installs anything at runtime, so it works on an isolated network.

=======  =================================================  =====================
backend  artifact                                           runs on
=======  =================================================  =====================
``pt``      ``yolov8n.pt``                                  CPU or CUDA
``onnx``    ``yolov8n.onnx`` (onnxruntime / onnxruntime-gpu) CPU or CUDA
``openvino`` ``yolov8n_openvino_model/`` (OpenVINO IR)       CPU / Intel iGPU / NPU
``engine``  ``yolov8n.engine`` (TensorRT)                    NVIDIA GPU
=======  =================================================  =====================

``PCC_BACKEND=auto`` picks the best artifact that is actually present: TensorRT
on a CUDA host, otherwise OpenVINO, otherwise ONNX, otherwise plain ``.pt``.
"""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from ..config import BACKENDS, BASE_DIR, Settings

log = logging.getLogger(__name__)

#: OpenVINO export directory suffixes produced by ``tools/export_model.py``,
#: in the order they are preferred.
OPENVINO_DIR_SUFFIXES = ("_openvino_model", "_int8_openvino_model", "_openvino_model_int8")
#: Order tried on a CPU-only host, and on a CUDA host.
CPU_ORDER = ("openvino", "onnx", "pt")
CUDA_ORDER = ("engine", "pt", "openvino", "onnx")


@dataclass(frozen=True)
class ModelTarget:
    """The resolved backend plus the file it should load."""

    backend: str
    requested: str
    path: Optional[Path]
    device: str
    available: bool = True
    note: str = ""
    error: str = ""
    missing: List[Path] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.path.name if self.path is not None else ""

    def describe(self) -> Dict[str, object]:
        return {
            "backend": self.backend,
            "requested_backend": self.requested,
            "model": self.name,
            "model_path": str(self.path) if self.path is not None else "",
            "device": self.device,
            "available": self.available,
            "note": self.note,
            "error": self.error,
        }


# ---------------------------------------------------------------------------
# files on disk
# ---------------------------------------------------------------------------
def is_frozen() -> bool:
    """True inside a PyInstaller build (the bundle holds a read-only copy)."""
    return bool(getattr(sys, "frozen", False)) or hasattr(sys, "_MEIPASS")


def model_folder(settings: Settings) -> Path:
    return Path(settings.data_dir) / "models"


def weights_path(settings: Settings) -> Path:
    """The ``.pt`` file the exported artifacts sit next to.

    The writable ``data/models`` folder wins; a packaged build falls back to the
    copy that ships inside the bundle.
    """
    name = Path(settings.model_name)
    if name.exists():
        return name
    folder = model_folder(settings)
    candidate = folder / name.name
    if candidate.exists() or not is_frozen():
        return candidate
    bundled = BASE_DIR / "data" / "models" / name.name
    return bundled if bundled.exists() else candidate


def base_stem(weights: Path) -> str:
    """``yolov8n_openvino_model`` / ``yolov8n_int8_openvino_model`` -> ``yolov8n``."""
    stem = weights.stem
    for suffix in OPENVINO_DIR_SUFFIXES:
        if stem.endswith(suffix):
            return stem[: -len(suffix)]
    return stem


def artifact_paths(settings: Settings) -> Dict[str, List[Path]]:
    """Candidate artifact paths per backend (first existing one wins)."""
    weights = weights_path(settings)
    folder = weights.parent
    stem = base_stem(weights)
    openvino = [folder / f"{stem}{suffix}" for suffix in OPENVINO_DIR_SUFFIXES]
    return {
        "pt": [weights if weights.suffix.lower() == ".pt" else folder / f"{stem}.pt"],
        "onnx": [folder / f"{stem}.onnx", folder / f"{stem}_dyn.onnx"],
        "openvino": openvino,
        "engine": [folder / f"{stem}.engine"],
    }


def backend_for_path(path: Path) -> str:
    """Guess the backend from a file/directory name (the path may not exist yet)."""
    if path.is_dir() or any(path.name.endswith(suffix) for suffix in OPENVINO_DIR_SUFFIXES):
        return "openvino"
    suffix = path.suffix.lower()
    if suffix == ".engine":
        return "engine"
    if suffix == ".onnx":
        return "onnx"
    return "pt"


def explicit_artifact(settings: Settings) -> Optional[Path]:
    """``PCC_BACKEND_MODEL`` resolved against the data/models folder."""
    raw = (settings.backend_model or "").strip()
    if not raw:
        return None
    candidate = Path(raw)
    if candidate.exists():
        return candidate
    fallback = model_folder(settings) / candidate.name
    return fallback if fallback.exists() else candidate


def _first_existing(paths: List[Path]) -> Optional[Path]:
    for path in paths:
        if path.exists():
            return path
    return None


# ---------------------------------------------------------------------------
# devices
# ---------------------------------------------------------------------------
def cuda_available() -> bool:
    try:  # pragma: no cover - depends on host hardware
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def device_for(backend: str, settings: Settings, has_cuda: bool) -> str:
    """The ``device`` string to hand to Ultralytics for this backend."""
    if backend == "openvino":
        return (settings.openvino_device or "cpu").strip().lower()
    if backend == "engine":
        return settings.resolved_device if has_cuda else "cpu"
    return settings.resolved_device


# ---------------------------------------------------------------------------
# resolution
# ---------------------------------------------------------------------------
def resolve_target(settings: Settings, has_cuda: Optional[bool] = None) -> ModelTarget:
    """Pick the backend and artifact the detector should load."""
    has_cuda = cuda_available() if has_cuda is None else has_cuda
    requested = (settings.backend or "auto").strip().lower()
    if requested not in BACKENDS:
        requested = "auto"

    candidates = artifact_paths(settings)
    explicit = explicit_artifact(settings)

    # An explicit artifact decides which artifact wins inside a backend.
    explicit_backend = backend_for_path(explicit) if explicit is not None else ""

    if requested == "auto":
        order = list(CUDA_ORDER if has_cuda else CPU_ORDER)
        if explicit_backend in order:
            order.remove(explicit_backend)
            order.insert(0, explicit_backend)
    elif requested == "engine" and not has_cuda:
        # Ask for TensorRT on a CPU host: try it, then degrade to plain weights.
        order = ["engine", "pt"]
    else:
        order = [requested]

    notes: List[str] = []
    missing: List[Path] = []

    for backend in order:
        if backend == "engine" and not has_cuda:
            notes.append("TensorRT (.engine) needs an NVIDIA GPU with CUDA")
            missing.append(candidates["engine"][0])
            continue

        chosen: Optional[Path] = None
        if explicit is not None and explicit_backend == backend and explicit.exists():
            chosen = explicit
        else:
            chosen = _first_existing(candidates[backend])

        if chosen is None or not chosen.exists():
            missing.append(candidates[backend][0])
            notes.append(f"{backend} artifact not found at {candidates[backend][0].name}")
            continue

        return ModelTarget(
            backend=backend,
            requested=requested,
            path=Path(chosen),
            device=device_for(backend, settings, has_cuda),
            note="; ".join(notes),
        )

    # Nothing usable: explain what is missing and how to produce it.
    pt_missing = not paths_exist(candidates["pt"])
    if requested == "auto" and pt_missing:
        error = (
            f"No model found under {model_folder(settings)}. Export or copy the weights first, "
            "e.g. python tools/export_model.py --formats openvino"
        )
    elif "engine" in order and not has_cuda:
        error = "TensorRT needs an NVIDIA GPU with CUDA; use PCC_BACKEND=openvino, onnx or pt"
    else:
        wanted = requested if requested != "auto" else order[0]
        error = (
            f"PCC_BACKEND={wanted} but no artifact found "
            f"({', '.join(p.name for p in candidates.get(wanted, []))}). "
            f"Export it once: python tools/export_model.py --formats {wanted}"
        )
    return ModelTarget(
        backend=requested if requested != "auto" else "pt",
        requested=requested,
        path=None,
        device=settings.resolved_device,
        available=False,
        note="; ".join(notes),
        error=error,
        missing=missing,
    )


def paths_exist(paths: List[Path]) -> bool:
    return any(p.exists() for p in paths)
