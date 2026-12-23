"""Durable SQLite storage for guarded automation task history."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from openjarvis.automation.orchestrator import AutomationState, TaskPlan
from openjarvis.core.paths import get_config_dir


class TaskHistoryStore:
    """Persist task plans without persisting executable callables or secrets."""

    def __init__(self, db_path: str = "") -> None:
        path = Path(db_path) if db_path else get_config_dir() / "automation_tasks.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS automation_tasks (
                task_id TEXT PRIMARY KEY,
                description TEXT NOT NULL,
                steps TEXT NOT NULL,
                state TEXT NOT NULL,
                consequential INTEGER NOT NULL,
                permission_key TEXT NOT NULL,
                capability TEXT NOT NULL,
                resource TEXT NOT NULL,
                retry_limit INTEGER NOT NULL,
                retries INTEGER NOT NULL,
                progress INTEGER NOT NULL,
                error TEXT,
                manual_review_required INTEGER NOT NULL DEFAULT 0,
                approval_id TEXT,
                created_at REAL NOT NULL
            )
            """
        )
        columns = {
            row[1]
            for row in self._conn.execute(
                "PRAGMA table_info(automation_tasks)"
            ).fetchall()
        }
        if "manual_review_required" not in columns:
            self._conn.execute(
                "ALTER TABLE automation_tasks ADD COLUMN "
                "manual_review_required INTEGER NOT NULL DEFAULT 0"
            )
        self._conn.commit()

    def save(self, task: TaskPlan) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO automation_tasks
            (task_id, description, steps, state, consequential, permission_key,
             capability, resource, retry_limit, retries, progress, error,
             manual_review_required, approval_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task.task_id,
                task.description,
                json.dumps(task.steps, sort_keys=True),
                task.state.value,
                int(task.consequential),
                task.permission_key,
                task.capability,
                task.resource,
                task.retry_limit,
                task.retries,
                task.progress,
                task.error,
                int(task.manual_review_required),
                task.approval_id,
                task.created_at,
            ),
        )
        self._conn.commit()

    def load(self) -> list[TaskPlan]:
        rows = self._conn.execute(
            """
            SELECT task_id, description, steps, state, consequential,
                   permission_key, capability, resource, retry_limit, retries,
                   progress, error, manual_review_required, approval_id, created_at
            FROM automation_tasks ORDER BY created_at
            """
        ).fetchall()
        return [
            TaskPlan(
                task_id=row[0],
                description=row[1],
                steps=json.loads(row[2]),
                state=AutomationState(row[3]),
                consequential=bool(row[4]),
                permission_key=row[5],
                capability=row[6],
                resource=row[7],
                retry_limit=row[8],
                retries=row[9],
                progress=row[10],
                error=row[11],
                manual_review_required=bool(row[12]),
                approval_id=row[13],
                created_at=row[14],
            )
            for row in rows
        ]

    def close(self) -> None:
        self._conn.close()
