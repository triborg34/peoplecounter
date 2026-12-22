#!/usr/bin/env python3
"""Export the detector weights to OpenVINO, ONNX and/or TensorRT (``.engine``).

The engine loads whatever ``PCC_MODEL_NAME`` points at, so the exported
artifacts can be used without touching the code: export once, then set the
name in ``.env``.

Examples
--------
Export both formats into ``data/models`` (TensorRT is skipped when no GPU is
visible, with a clear reason instead of a traceback)::

    python tools/export_model.py

OpenVINO only, FP16, custom image size::

    python tools/export_model.py --formats openvino --half --imgsz 640

TensorRT only, on the first GPU, dynamic batch::

    python tools/export_model.py --formats engine --device 0 --dynamic

Show the plan without exporting anything::

    python tools/export_model.py --dry-run

Notes
-----
* OpenVINO export produces a **directory** (``<name>_openvino_model/``).
* TensorRT export needs an NVIDIA GPU, the ``tensorrt`` package and a CUDA
  build of torch; the resulting ``.engine`` is bound to that GPU model, the
  TensorRT version and the export imgsz - re-export on the target machine.
* INT8 needs a calibration dataset (``--data path/to.yaml``); without it
  Ultralytics calibrates on ``coco8.yaml``.
* Only the export itself may touch the network once (Ultralytics downloads the
  weights if they are absent and pip-installs ``onnxslim``). At runtime the
  engine never does: ``PCC_OFFLINE_MODE=true`` blocks both.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path
from typing import Any, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

FORMATS = ("openvino", "onnx", "engine")


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def log(message: str) -> None:
    print(message, flush=True)


def human_size(num_bytes: float) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def dir_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def resolve_model(name: str, outdir: Path) -> Path:
    """Same lookup order as ``app.engine.detector.Detector``."""
    candidate = Path(name)
    if candidate.exists():
        return candidate.resolve()
    bare = outdir / Path(name).name
    if bare.exists():
        return bare
    return (outdir / Path(name).name).resolve()


def supports_quantize() -> bool:
    """True when ``model.export`` takes ``quantize=`` (newer Ultralytics)."""
    try:
        from ultralytics.cfg import get_cfg

        return "quantize" in get_cfg()
    except Exception:  # pragma: no cover - very old / broken install
        return False


def precision_kwargs(half: bool, int8: bool, data: Optional[str]) -> dict:
    """Map --half/--int8 onto whatever the installed Ultralytics understands."""
    if int8:
        if supports_quantize():
            kwargs: dict = {"quantize": 8}
        else:
            kwargs = {"int8": True}
        if data:
            kwargs["data"] = data
        return kwargs
    if not half:
        return {}
    return {"quantize": 16} if supports_quantize() else {"half": True}


def relocate(artifact: Any, outdir: Path) -> Optional[Path]:
    """Move an exported artifact into ``outdir`` if Ultralytics put it elsewhere."""
    if artifact is None:
        return None
    produced = artifact[0] if isinstance(artifact, (list, tuple)) else artifact
    produced = Path(str(produced))
    if not produced.exists() or produced.parent.resolve() == outdir.resolve():
        return produced
    target = outdir / produced.name
    if target.exists():
        shutil.rmtree(target) if target.is_dir() else target.unlink()
    shutil.move(str(produced), str(target))
    return target


# ---------------------------------------------------------------------------
# environment probes
# ---------------------------------------------------------------------------
def torch_info() -> tuple:
    try:
        import torch
    except Exception as exc:
        return None, f"torch not importable ({exc})"
    cuda = bool(torch.cuda.is_available())
    return torch, ("cuda" if cuda else "no cuda")


def check_engine_ready(device: str) -> tuple:
    """(ok, reason) for a TensorRT export."""
    torch, note = torch_info()
    if torch is None:
        return False, note
    if not torch.cuda.is_available():
        return False, "no CUDA device visible (TensorRT export needs an NVIDIA GPU)"
    try:
        import tensorrt  # noqa: F401
    except ImportError:
        try:
            import tensorrt_libs  # noqa: F401
        except ImportError:
            return False, "tensorrt package is not installed (pip install tensorrt)"
    try:
        import onnx  # noqa: F401
    except ImportError:
        return False, "onnx package is not installed (pip install onnx onnxsim)"
    if device == "cpu":
        return False, "TensorRT export cannot run on device=cpu"
    return True, "cuda ready"


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------
def verify_device(device: str) -> str:
    """Verification runs on the CPU unless a CUDA device is really present."""
    if device == "cpu":
        return "cpu"
    torch, _ = torch_info()
    return device if (torch is not None and torch.cuda.is_available()) else "cpu"


def verify(artifact: Path, imgsz: int, device: str) -> bool:
    """Load the exported artifact and run one dummy frame through it."""
    device = verify_device(device)
    try:
        import numpy as np
        from ultralytics import YOLO

        model = YOLO(str(artifact))
        frame = np.zeros((imgsz, imgsz, 3), dtype=np.uint8)
        frame[imgsz // 3: imgsz // 2, imgsz // 3: imgsz // 2] = 128
        results = model.predict(frame, imgsz=imgsz, conf=0.01, device=device, verbose=False)
        assert results is not None, "no result object"
        log(f"    verified: inference on a {imgsz}x{imgsz} frame returned {len(results)} result(s)")
        return True
    except Exception as exc:
        log(f"    verification FAILED: {exc}")
        return False


def export_openvino(model, args, outdir: Path) -> Optional[Path]:
    kwargs = {"format": "openvino", "imgsz": args.imgsz, "dynamic": args.dynamic}
    kwargs.update(precision_kwargs(args.half, args.int8, args.data))
    log(f"  OpenVINO: exporting (imgsz={args.imgsz}, "
        f"{'int8' if args.int8 else ('fp16' if args.half else 'fp32')}, dynamic={args.dynamic})")
    artifact = relocate(model.export(**kwargs), outdir)
    if artifact is None or not Path(artifact).exists():
        log("  OpenVINO: export reported no artifact")
        return None
    return Path(artifact)


def export_onnx(model, args, outdir: Path) -> Optional[Path]:
    kwargs = {"format": "onnx", "imgsz": args.imgsz, "dynamic": args.dynamic, "batch": args.batch}
    kwargs.update(precision_kwargs(args.half, args.int8, args.data))
    log(f"  ONNX: exporting (imgsz={args.imgsz}, {'fp16' if args.half else 'fp32'}, dynamic={args.dynamic})")
    artifact = relocate(model.export(**kwargs), outdir)
    if artifact is None or not Path(artifact).exists():
        log("  ONNX: export reported no artifact")
        return None
    return Path(artifact)


def export_engine(model, args, outdir: Path) -> Optional[Path]:
    kwargs = {
        "format": "engine",
        "imgsz": args.imgsz,
        "batch": args.batch,
        "dynamic": args.dynamic,
        "workspace": args.workspace,
        "device": args.device,
    }
    kwargs.update(precision_kwargs(args.half, args.int8, args.data))
    log(f"  TensorRT: exporting (imgsz={args.imgsz}, batch={args.batch}, "
        f"workspace={args.workspace} GiB, device={args.device}, "
        f"{'int8' if args.int8 else ('fp16' if args.half else 'fp32')})")
    artifact = relocate(model.export(**kwargs), outdir)
    if artifact is None or not Path(artifact).exists():
        log("  TensorRT: export reported no artifact")
        return None
    return Path(artifact)


# ---------------------------------------------------------------------------
# cli
# ---------------------------------------------------------------------------
def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    from app.config import get_settings

    settings = get_settings()
    default_outdir = Path(settings.data_dir) / "models"

    parser = argparse.ArgumentParser(
        description="Export the people-counter detector to OpenVINO, ONNX and/or TensorRT (.engine).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--model", default=settings.model_name,
                        help="source weights (.pt); a bare name is looked up in --outdir")
    parser.add_argument("--formats", default=",".join(FORMATS),
                        help="comma separated: openvino,onnx,engine")
    parser.add_argument("--outdir", default=str(default_outdir), help="where artifacts are written")
    parser.add_argument("--imgsz", type=int, default=int(settings.imgsz), help="inference image size")
    parser.add_argument("--half", action="store_true", help="FP16 precision")
    parser.add_argument("--int8", action="store_true", help="INT8 quantization (with --data)")
    parser.add_argument("--data", default=None, help="calibration dataset yaml for --int8")
    parser.add_argument("--dynamic", action="store_true", help="dynamic batch/shape input")
    parser.add_argument("--batch", type=int, default=1, help="static batch size (TensorRT)")
    parser.add_argument("--workspace", type=float, default=4.0, help="TensorRT workspace in GiB")
    parser.add_argument("--device", default="0", help="export device for TensorRT (0, 1, ... or cpu)")
    parser.add_argument("--no-verify", dest="verify", action="store_false",
                        help="skip loading the exported artifact afterwards")
    parser.add_argument("--force", action="store_true", help="re-export even if the artifact exists")
    parser.add_argument("--dry-run", action="store_true", help="print the plan and exit")
    args = parser.parse_args(argv)

    args.formats = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    unknown = [f for f in args.formats if f not in FORMATS]
    if unknown:
        parser.error(f"unknown format(s): {', '.join(unknown)} (choose from {', '.join(FORMATS)})")
    if "engine" in args.formats and "cpu" in args.device:
        parser.error("TensorRT export needs a GPU; drop 'engine' or pass --device 0")
    if args.int8 and args.half:
        parser.error("--int8 and --half are mutually exclusive")
    return args


def artifact_path(source: Path, fmt: str, outdir: Path) -> Path:
    stem = source.stem
    if fmt == "openvino":
        return outdir / f"{stem}_openvino_model"
    if fmt == "onnx":
        return outdir / f"{stem}.onnx"
    return outdir / f"{stem}.engine"


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    source = resolve_model(args.model, outdir)

    log("People Counter model export")
    log(f"  source : {source}")
    log(f"  targets: {', '.join(args.formats)}")
    log(f"  outdir : {outdir}")

    if not source.exists():
        log(f"\nERROR: weights not found at {source}")
        log("Download them once, e.g.:  cd data/models && python -c \"from ultralytics import YOLO; YOLO('yolov8n.pt')\"")
        return 2

    plan = []
    for fmt in args.formats:
        target = artifact_path(source, fmt, outdir)
        exists = target.exists()
        plan.append((fmt, target, exists))
        log(f"  -> {fmt}: {target} ({'exists, will be replaced' if exists else 'new'})")

    engine_ok, engine_reason = (False, "not requested")
    if "engine" in args.formats:
        engine_ok, engine_reason = check_engine_ready(args.device)
        log(f"  TensorRT readiness: {'ok' if engine_ok else 'unavailable - ' + engine_reason}")

    if args.dry_run:
        log("\nDry run: nothing exported.")
        return 0

    try:
        from ultralytics import YOLO
    except ImportError:
        log("\nERROR: ultralytics is not installed. Run: pip install -r requirements.txt")
        return 2

    log(f"\nLoading {source} ...")
    try:
        model = YOLO(str(source))
    except Exception as exc:
        log(f"ERROR: could not load weights: {exc}")
        return 2

    results: dict = {}
    started = time.time()

    for fmt, target, exists in plan:
        if exists and not args.force:
            log(f"\n[{fmt}] already exported at {target} ({human_size(dir_size(target))}) - use --force to redo")
            results[fmt] = {"path": target, "status": "cached", "verified": None}
            continue

        log(f"\n[{fmt}] start")
        t0 = time.time()
        try:
            if fmt == "openvino":
                artifact = export_openvino(model, args, outdir)
            elif fmt == "onnx":
                artifact = export_onnx(model, args, outdir)
            else:
                if not engine_ok:
                    log(f"  skipped: {engine_reason}")
                    results[fmt] = {"path": None, "status": "skipped", "reason": engine_reason, "verified": None}
                    continue
                artifact = export_engine(model, args, outdir)
        except Exception as exc:
            log(f"  [{fmt}] FAILED: {exc}")
            results[fmt] = {"path": None, "status": "failed", "reason": str(exc), "verified": None}
            continue

        if artifact is None:
            results[fmt] = {"path": None, "status": "failed", "reason": "no artifact produced", "verified": None}
            continue

        elapsed = time.time() - t0
        size = human_size(dir_size(artifact))
        log(f"  done in {elapsed:.1f}s -> {artifact} ({size})")
        verified = verify(artifact, args.imgsz, args.device) if args.verify else None
        results[fmt] = {"path": artifact, "status": "ok", "verified": verified}

    # -- summary ---------------------------------------------------------
    log("\n" + "=" * 72)
    log("Summary")
    log("=" * 72)
    model_names = []
    for fmt, target, _ in plan:
        info = results.get(fmt, {})
        status = info.get("status", "?")
        extra = ""
        if info.get("verified") is False:
            extra = " (verify failed)"
        elif info.get("reason"):
            extra = f" - {info['reason']}"
        log(f"  {fmt:<9} {status:<8} {target if info.get('path') else '-'}{extra}")
        path = info.get("path")
        if path:
            model_names.append((fmt, Path(path).name))

    if model_names:
        log("\nUse an exported model by pointing .env at it:")
        for fmt, name in model_names:
            log(f"  PCC_BACKEND={fmt}")
            log(f"  PCC_BACKEND_MODEL={name}   # empty = derived from PCC_MODEL_NAME inside data/models")
    log(f"\nTotal time: {time.time() - started:.1f}s")

    failed = [f for f, info in results.items() if info.get("status") == "failed"]
    if failed:
        log(f"\nFailed: {', '.join(failed)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
