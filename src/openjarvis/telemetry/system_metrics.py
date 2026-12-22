"""Read-only host CPU and memory metrics."""

from __future__ import annotations

from typing import Any

try:
    import psutil
except ImportError:
    psutil = None  # type: ignore[assignment]


def collect_system_metrics() -> dict[str, Any]:
    """Return host metrics with explicit availability and error states."""
    if psutil is None:
        return {
            "available": False,
            "error": "psutil unavailable",
            "cpu_percent": None,
            "memory_percent": None,
            "memory_used_bytes": None,
            "memory_total_bytes": None,
        }

    try:
        memory = psutil.virtual_memory()
        return {
            "available": True,
            "error": None,
            "cpu_percent": psutil.cpu_percent(interval=None),
            "memory_percent": memory.percent,
            "memory_used_bytes": memory.used,
            "memory_total_bytes": memory.total,
        }
    except Exception as exc:
        return {
            "available": False,
            "error": f"system metrics unavailable: {exc}",
            "cpu_percent": None,
            "memory_percent": None,
            "memory_used_bytes": None,
            "memory_total_bytes": None,
        }
