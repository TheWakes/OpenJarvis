from __future__ import annotations

from types import SimpleNamespace

from openjarvis.telemetry import system_metrics


def test_collect_system_metrics_returns_cpu_and_memory(monkeypatch):
    monkeypatch.setattr(
        system_metrics,
        "psutil",
        SimpleNamespace(
            cpu_percent=lambda interval=None: 23.5,
            virtual_memory=lambda: SimpleNamespace(
                percent=41.2,
                used=1024,
                total=4096,
            ),
        ),
        raising=False,
    )

    result = system_metrics.collect_system_metrics()

    assert result == {
        "available": True,
        "error": None,
        "cpu_percent": 23.5,
        "memory_percent": 41.2,
        "memory_used_bytes": 1024,
        "memory_total_bytes": 4096,
    }


def test_collect_system_metrics_reports_collection_errors(monkeypatch):
    class BrokenPsutil:
        @staticmethod
        def virtual_memory():
            return SimpleNamespace(percent=0, used=0, total=0)

        @staticmethod
        def cpu_percent(interval=None):
            raise RuntimeError("permission denied")

    monkeypatch.setattr(system_metrics, "psutil", BrokenPsutil, raising=False)

    result = system_metrics.collect_system_metrics()

    assert result["available"] is False
    assert result["cpu_percent"] is None
    assert "permission denied" in result["error"]
