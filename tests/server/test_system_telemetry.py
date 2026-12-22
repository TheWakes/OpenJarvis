from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server.api_routes import telemetry_router
from openjarvis.server.auth_middleware import AuthMiddleware


def _make_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(AuthMiddleware, api_key="test-key")
    app.include_router(telemetry_router)
    return app


def test_system_metrics_requires_authentication():
    response = TestClient(_make_app()).get("/v1/telemetry/system")
    assert response.status_code == 401


def test_system_metrics_rejects_invalid_authentication():
    response = TestClient(_make_app()).get(
        "/v1/telemetry/system",
        headers={"Authorization": "Bearer wrong-key"},
    )
    assert response.status_code == 401


def test_system_metrics_returns_schema(monkeypatch):
    monkeypatch.setattr(
        "openjarvis.telemetry.system_metrics.collect_system_metrics",
        lambda: {
            "available": True,
            "error": None,
            "cpu_percent": 12.5,
            "memory_percent": 40.0,
            "memory_used_bytes": 100,
            "memory_total_bytes": 200,
        },
    )

    response = TestClient(_make_app()).get(
        "/v1/telemetry/system",
        headers={"Authorization": "Bearer test-key"},
    )
    assert response.status_code == 200
    assert response.json()["cpu_percent"] == 12.5


def test_system_metrics_reports_unavailable_state(monkeypatch):
    monkeypatch.setattr(
        "openjarvis.telemetry.system_metrics.collect_system_metrics",
        lambda: {
            "available": False,
            "error": "metrics unavailable",
            "cpu_percent": None,
            "memory_percent": None,
            "memory_used_bytes": None,
            "memory_total_bytes": None,
        },
    )

    response = TestClient(_make_app()).get(
        "/v1/telemetry/system",
        headers={"Authorization": "Bearer test-key"},
    )
    assert response.status_code == 200
    assert response.json()["available"] is False
    assert response.json()["cpu_percent"] is None


def test_system_metrics_rejects_invalid_collector_response(monkeypatch):
    monkeypatch.setattr(
        "openjarvis.telemetry.system_metrics.collect_system_metrics",
        lambda: {"available": "yes", "cpu_percent": "not-a-number"},
    )

    client = TestClient(_make_app(), raise_server_exceptions=False)
    response = client.get(
        "/v1/telemetry/system",
        headers={"Authorization": "Bearer test-key"},
    )
    assert response.status_code == 500
