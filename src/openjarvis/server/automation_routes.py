"""REST endpoints for the guarded automation queue."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from openjarvis.automation.orchestrator import (
    DuplicateTaskError,
    TaskOrchestrator,
)
from openjarvis.automation.history import TaskHistoryStore
from openjarvis.tools.approval_store import ApprovalStore

router = APIRouter(prefix="/v1/automation", tags=["automation"])


class CreateAutomationRequest(BaseModel):
    description: str
    steps: list[dict[str, Any]] = Field(min_length=1)
    consequential: bool = True
    permission_key: str = "automation:task"
    capability: str = "tool:invoke"
    resource: str = ""
    retry_limit: int = Field(default=0, ge=0, le=3)


def _orchestrator(request: Request) -> TaskOrchestrator:
    state = request.app.state
    capability_policy = getattr(state, "capability_policy", None)
    audit_logger = getattr(state, "audit_logger", None)
    if capability_policy is None or audit_logger is None:
        raise HTTPException(
            status_code=503,
            detail="Automation security configuration is unavailable",
        )
    if getattr(capability_policy, "_default_deny", False) is not True:
        raise HTTPException(
            status_code=503,
            detail="Automation requires default-deny capability policy",
        )
    current = getattr(state, "automation_orchestrator", None)
    if current is None:
        current = TaskOrchestrator(
            approval_store=ApprovalStore(),
            capability_policy=capability_policy,
            audit_logger=audit_logger,
            history_store=TaskHistoryStore(),
        )
        state.automation_orchestrator = current
    return current


@router.get("/tasks")
async def list_tasks(request: Request) -> dict[str, Any]:
    return {"tasks": [task.to_dict() for task in _orchestrator(request).list_tasks()]}


@router.post("/tasks")
async def create_task(body: CreateAutomationRequest, request: Request):
    try:
        return _orchestrator(request).create(**body.model_dump()).to_dict()
    except (DuplicateTaskError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/approve")
async def approve_task(task_id: str, request: Request):
    try:
        return _orchestrator(request).approve(task_id).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/deny")
async def deny_task(task_id: str, request: Request):
    try:
        return _orchestrator(request).deny(task_id).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, request: Request):
    try:
        return _orchestrator(request).cancel(task_id).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found") from exc


__all__ = ["router"]
