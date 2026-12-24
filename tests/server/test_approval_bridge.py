"""Focused tests for the desktop tool-confirmation bridge."""

from __future__ import annotations

import threading
import time

from openjarvis.server.approval_bridge import DesktopApprovalBridge
from openjarvis.tools.approval_store import (
    STATUS_APPROVED,
    STATUS_DENIED,
    STATUS_EXECUTED,
    STATUS_EXPIRED,
    STATUS_PENDING,
    ApprovalStore,
)


def _run_async(callback, prompt):
    result = {}
    done = threading.Event()

    def run():
        result["value"] = callback(prompt)
        done.set()

    thread = threading.Thread(target=run)
    thread.start()
    return thread, done, result


def test_approval_queues_exact_request_and_consumes_once(tmp_path):
    store = ApprovalStore(str(tmp_path / "approvals.db"))
    bridge = DesktopApprovalBridge(
        store,
        timeout_seconds=1,
        poll_interval_seconds=0.01,
    )
    thread, done, result = _run_async(
        bridge.confirm, "Allow shell_exec with {'command': 'echo ok'}"
    )

    deadline = time.monotonic() + 1
    while not store.list_pending() and time.monotonic() < deadline:
        time.sleep(0.01)
    action = store.list_pending()[0]
    assert action.action_type == "tool_confirmation"
    assert action.description == "Allow shell_exec with {'command': 'echo ok'}"
    assert action.payload["prompt"] == action.description
    assert action.payload["request_digest"]

    assert store.update_status_if_current(action.id, STATUS_PENDING, STATUS_APPROVED)
    thread.join(timeout=1)
    assert done.is_set()
    assert result["value"] is True
    assert store.get_action(action.id).status == STATUS_EXECUTED
    assert not store.update_status_if_current(
        action.id, STATUS_APPROVED, STATUS_EXECUTED
    )
    bridge.close()


def test_denial_and_timeout_fail_closed(tmp_path):
    store = ApprovalStore(str(tmp_path / "approvals.db"))
    bridge = DesktopApprovalBridge(
        store,
        timeout_seconds=0.05,
        poll_interval_seconds=0.01,
    )

    thread, done, result = _run_async(bridge.confirm, "deny this request")
    deadline = time.monotonic() + 1
    while not store.list_pending() and time.monotonic() < deadline:
        time.sleep(0.01)
    action = store.list_pending()[0]
    assert store.update_status_if_current(action.id, STATUS_PENDING, STATUS_DENIED)
    thread.join(timeout=1)
    assert done.is_set()
    assert result["value"] is False

    assert bridge.confirm("expire this request") is False
    expired = store.get_action(
        store._conn.execute(
            "SELECT id FROM pending_actions ORDER BY created_at DESC LIMIT 1"
        ).fetchone()[0]
    )
    assert expired.status == STATUS_EXPIRED
    bridge.close()


def test_changed_arguments_create_a_distinct_pending_request(tmp_path):
    store = ApprovalStore(str(tmp_path / "approvals.db"))
    bridge = DesktopApprovalBridge(
        store,
        timeout_seconds=0.05,
        poll_interval_seconds=0.01,
    )

    first_thread, _, first_result = _run_async(
        bridge.confirm,
        "Allow shell_exec with {'command': 'echo first'}",
    )
    deadline = time.monotonic() + 1
    while len(store.list_pending()) < 1 and time.monotonic() < deadline:
        time.sleep(0.01)
    first = store.list_pending()[0]
    assert store.update_status_if_current(first.id, STATUS_PENDING, STATUS_APPROVED)
    first_thread.join(timeout=1)
    assert first_result["value"] is True

    assert bridge.confirm("Allow shell_exec with {'command': 'echo changed'}") is False
    pending = store.list_pending()
    assert len(pending) == 0
    assert store.get_action(first.id).status == STATUS_EXECUTED
    bridge.close()
