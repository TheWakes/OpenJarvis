"""Guarded, testable task orchestration.

This layer plans and authorizes work. It never supplies a real executor by
itself; callers must inject one explicitly.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Callable, Optional

from openjarvis.security.types import SecurityEvent, SecurityEventType
from openjarvis.tools.approval_store import (
    STATUS_APPROVED,
    STATUS_DENIED,
    STATUS_EXECUTED,
    STATUS_PENDING,
    TIER_HIGH,
    ApprovalStore,
)


class AutomationState(str, Enum):
    PENDING = "pending"
    AWAITING_APPROVAL = "awaiting_approval"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class DuplicateTaskError(RuntimeError):
    """Raised when an equivalent task has already been submitted."""


@dataclass
class TaskPlan:
    task_id: str
    description: str
    steps: list[dict[str, Any]]
    state: AutomationState
    consequential: bool
    permission_key: str
    capability: str
    resource: str
    retry_limit: int
    retries: int = 0
    progress: int = 0
    error: Optional[str] = None
    approval_id: Optional[str] = None
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["state"] = self.state.value
        return result


Executor = Callable[[dict[str, Any]], Any]
DEFAULT_STEP_TIMEOUT_SECONDS = 30.0


class TaskOrchestrator:
    """Thread-safe task planner with approval, capability, and audit gates."""

    def __init__(
        self,
        *,
        approval_store: ApprovalStore,
        capability_policy: Any,
        audit_logger: Any,
        history_store: Any = None,
        agent_id: str = "automation:orchestrator",
    ) -> None:
        self._approval_store = approval_store
        self._capability_policy = capability_policy
        self._audit_logger = audit_logger
        self._history_store = history_store
        self._agent_id = agent_id
        self._lock = threading.RLock()
        self._tasks: dict[str, TaskPlan] = {}
        self._dedupe: dict[str, str] = {}
        self._cancelled: set[str] = set()
        if self._history_store is not None:
            for saved in self._history_store.load():
                self._tasks[saved.task_id] = saved
                self._dedupe[self._fingerprint(saved.description, saved.steps)] = (
                    saved.task_id
                )

    def _audit(self, task: TaskPlan, action: str) -> None:
        if self._audit_logger is None:
            raise RuntimeError("Automation audit persistence is unavailable")
        event_types = {
            "task_created": SecurityEventType.AUTOMATION_TASK_CREATED,
            "approval_granted": SecurityEventType.AUTOMATION_APPROVAL_GRANTED,
            "approval_denied": SecurityEventType.AUTOMATION_APPROVAL_DENIED,
            "task_cancelled": SecurityEventType.AUTOMATION_TASK_CANCELLED,
            "execution_started": SecurityEventType.AUTOMATION_EXECUTION_STARTED,
            "execution_completed": SecurityEventType.AUTOMATION_EXECUTION_COMPLETED,
            "execution_failed": SecurityEventType.AUTOMATION_EXECUTION_FAILED,
            "execution_cancelled": SecurityEventType.AUTOMATION_TASK_CANCELLED,
            "capability_denied": SecurityEventType.AUTOMATION_CAPABILITY_DENIED,
        }
        event = SecurityEvent(
            event_type=event_types[action],
            timestamp=time.time(),
            content_preview=f"automation task {task.task_id}",
            action_taken=action,
        )
        self._audit_logger.log(event)

    @staticmethod
    def _fingerprint(description: str, steps: list[dict[str, Any]]) -> str:
        payload = json.dumps(
            {"description": description, "steps": steps},
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode()).hexdigest()

    def create(
        self,
        description: str,
        steps: list[dict[str, Any]],
        *,
        consequential: bool = True,
        permission_key: str = "automation:task",
        capability: str = "tool:invoke",
        resource: str = "",
        retry_limit: int = 0,
    ) -> TaskPlan:
        if not description.strip() or not steps:
            raise ValueError("A task description and at least one step are required")
        if retry_limit < 0 or retry_limit > 3:
            raise ValueError("retry_limit must be between 0 and 3")
        fingerprint = self._fingerprint(description, steps)
        with self._lock:
            if self._capability_policy is None or self._audit_logger is None:
                raise RuntimeError(
                    "Automation audit persistence or capability "
                    "configuration is unavailable"
                )
            if getattr(self._capability_policy, "_default_deny", True) is False:
                raise RuntimeError("Automation requires default-deny capability policy")
            if fingerprint in self._dedupe:
                raise DuplicateTaskError("Equivalent task has already been submitted")
            task = TaskPlan(
                task_id=uuid.uuid4().hex[:12],
                description=description,
                steps=steps,
                state=(
                    AutomationState.AWAITING_APPROVAL
                    if consequential
                    else AutomationState.PENDING
                ),
                consequential=consequential,
                permission_key=permission_key,
                capability=capability,
                resource=resource,
                retry_limit=retry_limit,
            )
            if consequential:
                approval = self._approval_store.queue_action(
                    "automation_task",
                    description,
                    {"task_id": task.task_id},
                    permission_key,
                    TIER_HIGH,
                )
                task.approval_id = approval.id
            try:
                self._audit(task, "task_created")
            except Exception:
                if task.approval_id:
                    self._approval_store.delete_action(task.approval_id)
                raise
            self._tasks[task.task_id] = task
            self._dedupe[fingerprint] = task.task_id
            try:
                if self._history_store is not None:
                    self._history_store.save(task)
            except Exception:
                self._tasks.pop(task.task_id, None)
                self._dedupe.pop(fingerprint, None)
                if task.approval_id:
                    self._approval_store.delete_action(task.approval_id)
                raise
            return task

    def list_tasks(self) -> list[TaskPlan]:
        with self._lock:
            return list(self._tasks.values())

    def get(self, task_id: str) -> TaskPlan:
        with self._lock:
            if task_id not in self._tasks:
                raise KeyError(task_id)
            return self._tasks[task_id]

    def approve(self, task_id: str) -> TaskPlan:
        with self._lock:
            task = self.get(task_id)
            if task.state != AutomationState.AWAITING_APPROVAL or not task.approval_id:
                raise RuntimeError("Task is not awaiting approval")
            self._approval_store.expire_stale()
            approval = self._approval_store.get_action(task.approval_id)
            if approval is None or approval.status != "pending":
                raise RuntimeError("Approval is missing, expired, or already used")
            self._audit(task, "approval_granted")
            if not self._approval_store.compare_and_set_status(
                task.approval_id, STATUS_PENDING, STATUS_APPROVED
            ):
                raise RuntimeError("Approval is missing, expired, or already used")
            previous_state = task.state
            task.state = AutomationState.PENDING
            try:
                if self._history_store is not None:
                    self._history_store.save(task)
            except Exception:
                task.state = previous_state
                if not self._approval_store.compare_and_set_status(
                    task.approval_id, STATUS_APPROVED, STATUS_PENDING
                ):
                    raise RuntimeError("Approval rollback failed") from None
                raise
            return task

    def deny(self, task_id: str) -> TaskPlan:
        with self._lock:
            task = self.get(task_id)
            if task.state != AutomationState.AWAITING_APPROVAL or not task.approval_id:
                raise RuntimeError("Task is not awaiting approval")
            self._audit(task, "approval_denied")
            if not self._approval_store.compare_and_set_status(
                task.approval_id, STATUS_PENDING, STATUS_DENIED
            ):
                raise RuntimeError("Approval is missing, expired, or already used")
            previous_state = task.state
            task.state = AutomationState.CANCELLED
            task.error = "Approval denied"
            try:
                if self._history_store is not None:
                    self._history_store.save(task)
            except Exception:
                task.state = previous_state
                task.error = None
                if not self._approval_store.compare_and_set_status(
                    task.approval_id, STATUS_DENIED, STATUS_PENDING
                ):
                    raise RuntimeError("Approval rollback failed") from None
                raise
            return task

    def cancel(self, task_id: str) -> TaskPlan:
        with self._lock:
            task = self.get(task_id)
            if task.state in {
                AutomationState.COMPLETED,
                AutomationState.FAILED,
                AutomationState.CANCELLED,
            }:
                return task
            self._cancelled.add(task_id)
            task.state = AutomationState.CANCELLED
            self._audit(task, "task_cancelled")
            if self._history_store is not None:
                self._history_store.save(task)
            return task

    def run(self, task_id: str, executor: Optional[Executor] = None) -> TaskPlan:
        with self._lock:
            task = self.get(task_id)
            if task.state != AutomationState.PENDING:
                raise RuntimeError("Task is not ready to run")
            if executor is None:
                raise RuntimeError("No automation executor is configured")
            if getattr(executor, "isolated", False) is not True:
                task.state = AutomationState.FAILED
                task.error = "Consequential execution requires an isolated executor"
                self._audit(task, "execution_failed")
                if self._history_store is not None:
                    self._history_store.save(task)
                return task
            if self._capability_policy is None or not self._capability_policy.check(
                self._agent_id, task.capability, task.resource
            ):
                task.state = AutomationState.FAILED
                task.error = "Capability denied"
                self._audit(task, "capability_denied")
                if self._history_store is not None:
                    self._history_store.save(task)
                return task
            if task.consequential:
                if (
                    not task.approval_id
                    or not self._approval_store.compare_and_set_status(
                        task.approval_id, STATUS_APPROVED, STATUS_EXECUTED
                    )
                ):
                    raise RuntimeError("Approval is missing, expired, or already used")
            try:
                self._audit(task, "execution_started")
            except Exception:
                if task.consequential and task.approval_id:
                    self._approval_store.compare_and_set_status(
                        task.approval_id, STATUS_EXECUTED, STATUS_APPROVED
                    )
                raise
            task.state = AutomationState.RUNNING
            try:
                if self._history_store is not None:
                    self._history_store.save(task)
            except Exception:
                task.state = AutomationState.PENDING
                if task.consequential and task.approval_id:
                    self._approval_store.compare_and_set_status(
                        task.approval_id, STATUS_EXECUTED, STATUS_APPROVED
                    )
                raise

        try:
            for index, step in enumerate(task.steps):
                if task.task_id in self._cancelled:
                    task.state = AutomationState.CANCELLED
                    break
                attempts = 0
                while True:
                    try:
                        self._run_step_with_timeout(executor, step)
                        break
                    except Exception as exc:
                        attempts += 1
                        task.retries += 1
                        if attempts > task.retry_limit:
                            raise RuntimeError(str(exc)) from exc
                task.progress = int(((index + 1) / len(task.steps)) * 100)
            if task.state == AutomationState.RUNNING:
                task.state = AutomationState.COMPLETED
        except Exception as exc:
            task.state = AutomationState.FAILED
            task.error = str(exc)
        self._audit(task, f"execution_{task.state.value}")
        if self._history_store is not None:
            self._history_store.save(task)
        return task

    @staticmethod
    def _run_step_with_timeout(executor: Executor, step: dict[str, Any]) -> None:
        timeout = float(
            getattr(executor, "timeout_seconds", DEFAULT_STEP_TIMEOUT_SECONDS)
        )
        if timeout <= 0 or timeout > 300:
            raise RuntimeError("Executor timeout must be between 0 and 300 seconds")
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="isolated-step")
        future = pool.submit(executor, step)
        try:
            future.result(timeout=timeout)
        except TimeoutError as exc:
            future.cancel()
            raise RuntimeError(
                f"Execution timed out after {timeout:.0f} seconds"
            ) from exc
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
