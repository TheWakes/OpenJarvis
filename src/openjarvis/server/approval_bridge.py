"""Synchronous desktop approval bridge for protected tool calls."""

from __future__ import annotations

import hashlib
import time
from typing import Any, Callable, Optional

from openjarvis.tools.approval_store import (
    STATUS_APPROVED,
    STATUS_DENIED,
    STATUS_EXECUTED,
    STATUS_EXPIRED,
    STATUS_PENDING,
    TIER_HIGH,
    ApprovalStore,
)

_DEFAULT_TIMEOUT_SECONDS = 120.0
_POLL_INTERVAL_SECONDS = 0.25


class DesktopApprovalBridge:
    """Queue a protected tool request and wait for one explicit decision."""

    def __init__(
        self,
        store: Optional[ApprovalStore] = None,
        *,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
        poll_interval_seconds: float = _POLL_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], Any] = time.sleep,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be positive")
        self._store = store or ApprovalStore()
        self._timeout_seconds = timeout_seconds
        self._poll_interval_seconds = poll_interval_seconds
        self._clock = clock
        self._sleeper = sleeper

    @property
    def store(self) -> ApprovalStore:
        """Return the backing store for lifecycle and integration tests."""
        return self._store

    def confirm(self, prompt: str) -> bool:
        """Return true only after the exact queued request is approved once."""
        if not isinstance(prompt, str) or not prompt.strip():
            return False

        request_digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        try:
            action = self._store.queue_action(
                action_type="tool_confirmation",
                description=prompt,
                payload={
                    "prompt": prompt,
                    "request_digest": request_digest,
                },
                permission_key=f"tool_confirmation:{request_digest}",
                tier=TIER_HIGH,
                ttl_hours=1,
            )
        except Exception:
            return False

        deadline = self._clock() + self._timeout_seconds
        try:
            while self._clock() < deadline:
                current = self._store.get_action(action.id)
                if current is None:
                    return False
                if current.status == STATUS_APPROVED:
                    # Consume the decision before returning it to the executor.
                    # This prevents a second consumer from replaying approval.
                    return self._store.update_status_if_current(
                        action.id,
                        STATUS_APPROVED,
                        STATUS_EXECUTED,
                    )
                if current.status in (
                    STATUS_DENIED,
                    STATUS_EXPIRED,
                    STATUS_EXECUTED,
                ):
                    return False
                self._sleeper(self._poll_interval_seconds)
        except Exception:
            return False

        self._store.update_status_if_current(
            action.id,
            STATUS_PENDING,
            STATUS_EXPIRED,
        )
        return False

    def close(self) -> None:
        """Close the bridge's store connection."""
        self._store.close()


__all__ = ["DesktopApprovalBridge"]
