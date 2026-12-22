from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from openjarvis.automation.history import TaskHistoryStore
from openjarvis.automation.orchestrator import (
    AutomationState,
    DuplicateTaskError,
    TaskOrchestrator,
)
from openjarvis.tools.approval_store import ApprovalStore


class Audit:
    def __init__(self, fail: bool = False):
        self.events = []
        self.fail = fail

    def log(self, event):
        if self.fail:
            raise RuntimeError("audit unavailable")
        self.events.append(event)


class Policy:
    def __init__(self, allowed: bool = True):
        self.allowed = allowed

    def check(self, agent_id, capability, resource):
        return self.allowed


class PersistenceFailure:
    def save(self, task):
        raise OSError("history unavailable")

    def load(self):
        return []


def isolated(fn, timeout_seconds=30.0):
    fn.isolated = True
    fn.timeout_seconds = timeout_seconds
    return fn


def make_orchestrator(tmp_path, *, audit=None, allowed=True, history=None):
    return TaskOrchestrator(
        approval_store=ApprovalStore(str(tmp_path / "approvals.db")),
        capability_policy=Policy(allowed),
        audit_logger=audit or Audit(),
        history_store=history,
    )


def test_consequential_task_requires_approval_and_can_run(tmp_path):
    audit = Audit()
    orchestrator = make_orchestrator(tmp_path, audit=audit)
    task = orchestrator.create("write report", [{"name": "step"}], retry_limit=1)

    assert task.state is AutomationState.AWAITING_APPROVAL
    assert task.approval_id
    orchestrator.approve(task.task_id)
    result = orchestrator.run(task.task_id, isolated(lambda step: None))

    assert result.state is AutomationState.COMPLETED
    assert result.progress == 100
    assert (
        orchestrator._approval_store.get_action(task.approval_id).status == "executed"
    )
    assert [event.event_type.value for event in audit.events] == [
        "automation_task_created",
        "automation_approval_granted",
        "automation_execution_started",
        "automation_execution_completed",
    ]


def test_duplicate_plans_are_rejected(tmp_path):
    orchestrator = make_orchestrator(tmp_path)
    orchestrator.create("same", [{"action": "inspect"}])

    with pytest.raises(DuplicateTaskError):
        orchestrator.create("same", [{"action": "inspect"}])


def test_approval_cannot_be_reused(tmp_path):
    orchestrator = make_orchestrator(tmp_path)
    task = orchestrator.create("approve once", [{"action": "inspect"}])

    orchestrator.approve(task.task_id)
    with pytest.raises(RuntimeError, match="not awaiting approval"):
        orchestrator.approve(task.task_id)


def test_denial_cancels_task(tmp_path):
    orchestrator = make_orchestrator(tmp_path)
    task = orchestrator.create("deny", [{"action": "inspect"}])

    result = orchestrator.deny(task.task_id)

    assert result.state is AutomationState.CANCELLED
    assert result.error == "Approval denied"


def test_cancel_prevents_execution(tmp_path):
    orchestrator = make_orchestrator(tmp_path)
    task = orchestrator.create("cancel", [{"action": "inspect"}], consequential=False)
    orchestrator.cancel(task.task_id)

    with pytest.raises(RuntimeError, match="not ready"):
        orchestrator.run(task.task_id, isolated(lambda step: None))


def test_retry_limit_fails_closed(tmp_path):
    orchestrator = make_orchestrator(tmp_path)
    task = orchestrator.create(
        "retry", [{"action": "inspect"}], consequential=False, retry_limit=1
    )

    result = orchestrator.run(
        task.task_id,
        isolated(lambda step: (_ for _ in ()).throw(RuntimeError("boom"))),
    )

    assert result.state is AutomationState.FAILED
    assert result.retries == 2
    assert result.error == "boom"


def test_capability_denial_is_recorded(tmp_path):
    orchestrator = make_orchestrator(tmp_path, allowed=False)
    task = orchestrator.create("blocked", [{"action": "inspect"}], consequential=False)

    result = orchestrator.run(task.task_id, isolated(lambda step: None))

    assert result.state is AutomationState.FAILED
    assert result.error == "Capability denied"


def test_missing_audit_does_not_register_task(tmp_path):
    orchestrator = make_orchestrator(tmp_path, audit=None)
    orchestrator._audit_logger = None

    with pytest.raises(RuntimeError, match="audit persistence"):
        orchestrator.create("no audit", [{"action": "inspect"}])

    assert orchestrator.list_tasks() == []


def test_audit_failure_rolls_back_approval(tmp_path):
    audit = Audit(fail=True)
    orchestrator = make_orchestrator(tmp_path, audit=audit)

    with pytest.raises(RuntimeError, match="audit unavailable"):
        orchestrator.create("audit failure", [{"action": "inspect"}])

    assert orchestrator.list_tasks() == []
    assert orchestrator._approval_store.list_pending() == []


def test_task_history_survives_orchestrator_restart(tmp_path):
    history = TaskHistoryStore(str(tmp_path / "tasks.db"))
    first = make_orchestrator(tmp_path, history=history)
    task = first.create("persist this", [{"action": "inspect"}], consequential=False)

    restarted = make_orchestrator(
        tmp_path,
        audit=Audit(),
        history=TaskHistoryStore(str(tmp_path / "tasks.db")),
    )

    assert restarted.get(task.task_id).description == "persist this"
    with pytest.raises(DuplicateTaskError):
        restarted.create("persist this", [{"action": "inspect"}], consequential=False)


def test_expired_approval_cannot_start_task(tmp_path):
    orchestrator = make_orchestrator(tmp_path)
    task = orchestrator.create("expired", [{"action": "inspect"}])
    orchestrator._approval_store._conn.execute(
        "UPDATE pending_actions SET expires_at = ? WHERE id = ?",
        ("2000-01-01T00:00:00+00:00", task.approval_id),
    )
    orchestrator._approval_store._conn.commit()

    with pytest.raises(RuntimeError, match="expired"):
        orchestrator.approve(task.task_id)

    assert task.state is AutomationState.AWAITING_APPROVAL


def test_audit_failure_does_not_consume_approval(tmp_path):
    audit = Audit()
    orchestrator = make_orchestrator(tmp_path, audit=audit)
    task = orchestrator.create("audit approval", [{"action": "inspect"}])
    failing_audit = Audit(fail=True)
    orchestrator._audit_logger = failing_audit

    with pytest.raises(RuntimeError, match="audit unavailable"):
        orchestrator.approve(task.task_id)

    approval = orchestrator._approval_store.get_action(task.approval_id)
    assert approval is not None and approval.status == "pending"
    assert task.state is AutomationState.AWAITING_APPROVAL


def test_second_execution_is_rejected_after_completion(tmp_path):
    orchestrator = make_orchestrator(tmp_path)
    task = orchestrator.create("once", [{"action": "inspect"}], consequential=False)

    def executor(step):
        return None

    orchestrator.run(task.task_id, isolated(executor))
    with pytest.raises(RuntimeError, match="not ready"):
        orchestrator.run(task.task_id, isolated(executor))


def test_denied_capability_never_calls_executor(tmp_path):
    orchestrator = make_orchestrator(tmp_path, allowed=False)
    task = orchestrator.create(
        "no filesystem", [{"action": "write"}], consequential=False
    )
    called = []

    result = orchestrator.run(task.task_id, isolated(lambda step: called.append(step)))

    assert result.state is AutomationState.FAILED
    assert called == []


def test_missing_executor_isolation_fails_closed(tmp_path):
    orchestrator = make_orchestrator(tmp_path)
    task = orchestrator.create(
        "unsafe executor", [{"action": "write"}], consequential=False
    )

    result = orchestrator.run(task.task_id, lambda step: None)

    assert result.state is AutomationState.FAILED
    assert result.error == "Consequential execution requires an isolated executor"


def test_step_timeout_fails_closed(tmp_path):
    import time

    orchestrator = make_orchestrator(tmp_path)
    task = orchestrator.create("slow", [{"action": "inspect"}], consequential=False)

    def slow(step):
        time.sleep(2)

    result = orchestrator.run(task.task_id, isolated(slow, timeout_seconds=1))

    assert result.state is AutomationState.FAILED
    assert "timed out" in result.error


def test_cancellation_is_audited(tmp_path):
    audit = Audit()
    orchestrator = make_orchestrator(tmp_path, audit=audit)
    task = orchestrator.create(
        "cancel audit", [{"action": "inspect"}], consequential=False
    )
    orchestrator.cancel(task.task_id)

    assert audit.events[-1].event_type.value == "automation_task_cancelled"


def test_default_deny_is_required_for_real_policy_configuration(tmp_path):
    policy = Policy()
    policy._default_deny = False
    orchestrator = make_orchestrator(tmp_path, allowed=True)
    orchestrator._capability_policy = policy

    with pytest.raises(RuntimeError, match="default-deny"):
        orchestrator.create("unsafe policy", [{"action": "inspect"}])


def test_history_failure_rolls_back_created_task_and_approval(tmp_path):
    orchestrator = make_orchestrator(
        tmp_path,
        history=PersistenceFailure(),
    )

    with pytest.raises(OSError, match="history unavailable"):
        orchestrator.create("history failure", [{"action": "inspect"}])

    assert orchestrator.list_tasks() == []
    assert orchestrator._approval_store.list_pending() == []


def test_approval_history_failure_rolls_back_approval(tmp_path):
    history = TaskHistoryStore(str(tmp_path / "tasks.db"))
    orchestrator = make_orchestrator(tmp_path, history=history)
    task = orchestrator.create("approve rollback", [{"action": "inspect"}])
    failing = PersistenceFailure()
    orchestrator._history_store = failing

    with pytest.raises(OSError, match="history unavailable"):
        orchestrator.approve(task.task_id)

    approval = orchestrator._approval_store.get_action(task.approval_id)
    assert approval is not None and approval.status == "pending"
    assert task.state is AutomationState.AWAITING_APPROVAL


def test_execution_history_failure_rolls_back_consumption(tmp_path):
    orchestrator = make_orchestrator(tmp_path)
    task = orchestrator.create("run rollback", [{"action": "inspect"}])
    orchestrator.approve(task.task_id)
    orchestrator._history_store = PersistenceFailure()

    with pytest.raises(OSError, match="history unavailable"):
        orchestrator.run(task.task_id, isolated(lambda step: None))

    approval = orchestrator._approval_store.get_action(task.approval_id)
    assert approval is not None and approval.status == "approved"
    assert task.state is AutomationState.PENDING


def test_approval_and_denial_are_atomic_under_concurrency(tmp_path):
    orchestrator = make_orchestrator(tmp_path)
    task = orchestrator.create("race", [{"action": "inspect"}])

    def decide(action):
        try:
            action(task.task_id)
            return "won"
        except RuntimeError:
            return "lost"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(decide, (orchestrator.approve, orchestrator.deny)))

    assert sorted(results) == ["lost", "won"]
    assert orchestrator.get(task.task_id).state in {
        AutomationState.PENDING,
        AutomationState.CANCELLED,
    }
