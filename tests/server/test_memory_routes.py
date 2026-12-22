from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server.api_routes import memory_router


class MemoryBackend:
    backend_id = "mock"

    def __init__(self):
        self.cleared = False

    def count(self):
        return 2 if not self.cleared else 0

    def clear(self):
        self.cleared = True


class AuditLogger:
    def __init__(self):
        self.events = []

    def log(self, event):
        self.events.append(event)


def make_app(*, audit=True):
    app = FastAPI()
    app.state.memory_backend = MemoryBackend()
    if audit:
        app.state.audit_logger = AuditLogger()
    app.include_router(memory_router)
    return app


def test_memory_deletion_requires_explicit_confirmation():
    response = TestClient(make_app()).request(
        "DELETE", "/v1/memory", json={"confirm": False}
    )

    assert response.status_code == 400


def test_memory_deletion_fails_closed_without_audit():
    response = TestClient(make_app(audit=False)).request(
        "DELETE", "/v1/memory", json={"confirm": True}
    )

    assert response.status_code == 503


def test_confirmed_memory_deletion_is_audited_and_clears_backend():
    app = make_app()
    client = TestClient(app)

    response = client.request("DELETE", "/v1/memory", json={"confirm": True})

    assert response.status_code == 200
    assert app.state.memory_backend.cleared is True
    assert app.state.audit_logger.events[0].action_taken == "memory_deleted"
