"""Host resource snapshot for the system endpoint (cpu / ram / disk)."""
from __future__ import annotations

import os
from typing import Any, Dict

GB = 1024**3


def _percent_and_usage(func) -> Dict[str, Any]:
    """Run a psutil helper, never let a missing metric break the endpoint."""
    try:
        return func()
    except Exception:  # pragma: no cover - platform / psutil dependent
        return {}


def hardware_snapshot() -> Dict[str, Any]:
    """Current cpu, memory and disk usage of the host."""
    import psutil

    def cpu() -> Dict[str, Any]:
        return {"cpu": {"percent": psutil.cpu_percent(interval=None)}}

    def ram() -> Dict[str, Any]:
        memory = psutil.virtual_memory()
        return {
            "ram": {
                "percent": float(memory.percent),
                "used_gb": round(memory.used / GB, 1),
                "total_gb": round(memory.total / GB, 1),
            }
        }

    def disk() -> Dict[str, Any]:
        usage = psutil.disk_usage(os.path.abspath("."))
        return {
            "disk": {
                "percent": float(usage.percent),
                "used_gb": round(usage.used / GB, 1),
                "total_gb": round(usage.total / GB, 1),
            }
        }

    snapshot: Dict[str, Any] = {
        "cpu": {"percent": 0.0},
        "ram": {"percent": 0.0, "used_gb": 0.0, "total_gb": 0.0},
        "disk": {"percent": 0.0, "used_gb": 0.0, "total_gb": 0.0},
    }
    for part in (_percent_and_usage(cpu), _percent_and_usage(ram), _percent_and_usage(disk)):
        snapshot.update(part)
    return snapshot
