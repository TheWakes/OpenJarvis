"""Regression tests for proactive pending-action execution."""

from __future__ import annotations

import json

import pytest

from openjarvis.tools.approval_store import (
    STATUS_APPROVED,
    STATUS_EXECUTED,
    STATUS_FAILED,
    TIER_LOW,
    ApprovalStore,
)
from openjarvis.tools.proactive_tools import ExecutePendingActionsTool, QueueActionTool


class MockIsolatedExecutor:
    isolated = True
    timeout_seconds = 30.0

    def __call__(self, action):
        if action.action_type != "sms_draft_reply":
            return False, f"unsupported action: {action.action_type}"
        contact = action.payload.get("contact")
        body = action.payload.get("body")
        if not isinstance(contact, str) or not contact.strip():
            return False, "Missing contact in payload"
        if not isinstance(body, str) or not body.strip():
            return False, "Missing body in payload"
        return True, f"Draft for {contact.strip()}: {body.strip()[:80]}"


def _approved_sms_draft(store: ApprovalStore, payload: dict[str, str]):
    action = store.queue_action(
        action_type="sms_draft_reply",
        description="Reply to the message",
        payload=payload,
        permission_key="sms_draft_reply:contact:+15551234567",
        tier=TIER_LOW,
    )
    store.update_status(action.id, STATUS_APPROVED)
    return action


def test_sms_draft_uses_documented_body_and_marks_success(tmp_path) -> None:
    store = ApprovalStore(str(tmp_path / "approvals.db"))
    action = _approved_sms_draft(
        store,
        {
            "contact": "+15551234567",
            "body": "Sounds good, see you tomorrow.",
        },
    )

    result = ExecutePendingActionsTool(
        store=store, executor_fn=MockIsolatedExecutor()
    ).execute()
    entry = json.loads(result.content)[0]

    assert entry["success"] is True
    assert entry["message"] == (
        "Draft for +15551234567: Sounds good, see you tomorrow."
    )
    persisted = store.get_action(action.id)
    assert persisted is not None
    assert persisted.status == STATUS_EXECUTED
    assert persisted.payload["body"] == "Sounds good, see you tomorrow."
    assert result.metadata == {"attempted": 1, "executed": 1, "failed": 0}
    store.close()


def test_invalid_sms_draft_does_not_report_or_mark_success(tmp_path) -> None:
    store = ApprovalStore(str(tmp_path / "approvals.db"))
    action = _approved_sms_draft(
        store,
        {"contact": "+15551234567", "body": " \n"},
    )

    result = ExecutePendingActionsTool(
        store=store, executor_fn=MockIsolatedExecutor()
    ).execute()
    entry = json.loads(result.content)[0]

    assert entry["success"] is False
    assert entry["message"] == "Missing body in payload"
    assert result.success is False
    assert result.metadata == {"attempted": 1, "executed": 0, "failed": 1}
    persisted = store.get_action(action.id)
    assert persisted is not None
    assert persisted.status == STATUS_FAILED
    store.close()


@pytest.mark.parametrize(
    ("payload", "expected_message"),
    [
        ({"contact": None, "body": "hello"}, "Missing contact in payload"),
        ({"contact": 15551234567, "body": "hello"}, "Missing contact in payload"),
        ({"contact": "+15551234567", "body": None}, "Missing body in payload"),
        ({"contact": "+15551234567", "body": ["hello"]}, "Missing body in payload"),
    ],
)
def test_non_string_sms_fields_are_not_executed(
    tmp_path, payload, expected_message
) -> None:
    store = ApprovalStore(str(tmp_path / "approvals.db"))
    action = _approved_sms_draft(store, payload)

    result = ExecutePendingActionsTool(
        store=store, executor_fn=MockIsolatedExecutor()
    ).execute()
    entry = json.loads(result.content)[0]

    assert result.success is False
    assert entry["success"] is False
    assert entry["message"] == expected_message
    assert result.metadata == {"attempted": 1, "executed": 0, "failed": 1}
    persisted = store.get_action(action.id)
    assert persisted is not None
    assert persisted.status == STATUS_FAILED
    store.close()


def test_missing_executor_isolation_fails_closed(tmp_path) -> None:
    store = ApprovalStore(str(tmp_path / "approvals.db"))
    action = _approved_sms_draft(store, {"contact": "+15551234567", "body": "hello"})

    result = ExecutePendingActionsTool(
        store=store, executor_fn=lambda _: (True, "bad")
    ).execute()

    assert result.success is False
    assert store.get_action(action.id).status == "failed"
    store.close()


def test_concurrent_claim_allows_one_executor(tmp_path) -> None:
    store = ApprovalStore(str(tmp_path / "approvals.db"))
    action = _approved_sms_draft(store, {"contact": "+15551234567", "body": "hello"})

    first = store.claim_action(action.id, "worker-1")
    second = store.claim_action(action.id, "worker-2")

    assert first is not None
    assert second is None
    assert store.get_action(action.id).status == "claimed"
    store.close()


def test_expired_claim_is_interrupted_without_replay(tmp_path) -> None:
    store = ApprovalStore(str(tmp_path / "approvals.db"))
    action = _approved_sms_draft(store, {"contact": "+15551234567", "body": "hello"})
    assert store.claim_action(action.id, "worker-1") is not None
    store._conn.execute(
        "UPDATE pending_actions SET claim_expires_at = ? WHERE id = ?",
        ("2000-01-01T00:00:00+00:00", action.id),
    )
    store._conn.commit()

    assert store.recover_stale_claims() == 1
    assert store.get_action(action.id).status == "interrupted"
    assert store.claim_action(action.id, "worker-2") is None
    store.close()


def test_executor_timeout_is_terminal(tmp_path) -> None:
    import time

    class SlowExecutor(MockIsolatedExecutor):
        timeout_seconds = 1.0

        def __call__(self, action):
            time.sleep(2)
            return True, "late"

    store = ApprovalStore(str(tmp_path / "approvals.db"))
    action = _approved_sms_draft(store, {"contact": "+15551234567", "body": "hello"})

    result = ExecutePendingActionsTool(
        store=store, executor_fn=SlowExecutor(), timeout_seconds=1
    ).execute()

    assert result.success is False
    assert "timed out" in json.loads(result.content)[0]["message"]
    assert store.get_action(action.id).status == "failed"
    store.close()


@pytest.mark.parametrize(
    "payload",
    [
        {"contact": None, "body": "hello"},
        {"contact": 15551234567, "body": "hello"},
        {"contact": " \n", "body": "hello"},
        {"contact": "+15551234567", "body": None},
        {"contact": "+15551234567", "body": ["hello"]},
        {"contact": "+15551234567", "body": " \n"},
    ],
)
def test_invalid_sms_draft_is_rejected_before_queueing(tmp_path, payload) -> None:
    store = ApprovalStore(str(tmp_path / "approvals.db"))

    result = QueueActionTool(store=store).execute(
        action_type="sms_draft_reply",
        description="Reply to the message",
        payload=payload,
        permission_key="sms_draft_reply:contact:+15551234567",
        tier=TIER_LOW,
    )

    assert result.success is False
    assert result.metadata == {"status": "rejected"}
    assert store.list_pending() == []
    assert store.list_approved() == []
    store.close()
