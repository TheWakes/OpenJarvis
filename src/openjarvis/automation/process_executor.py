"""Process-bound execution for the approved mock automation boundary.

This module intentionally contains only deterministic mock handlers. It is not
an OS sandbox and must not be used as proof that arbitrary external actions
are isolated.
"""

from __future__ import annotations

import multiprocessing
import time
from multiprocessing.connection import Connection
from typing import Any


class TrustedExecutorError(RuntimeError):
    """Raised when the trusted process boundary cannot execute a mock task."""


def _mock_noop(payload: dict[str, Any]) -> None:
    del payload


def _mock_sleep(payload: dict[str, Any]) -> None:
    seconds = float(payload.get("seconds", 0))
    if seconds < 0 or seconds > 5:
        raise ValueError("mock sleep duration must be between 0 and 5 seconds")
    time.sleep(seconds)


def _mock_fail(payload: dict[str, Any]) -> None:
    del payload
    raise RuntimeError("mock failure")


def _mock_sms_draft(payload: dict[str, Any]) -> tuple[bool, str]:
    contact = payload.get("contact")
    body = payload.get("body")
    if not isinstance(contact, str) or not contact.strip():
        return False, "Missing contact in payload"
    if not isinstance(body, str) or not body.strip():
        return False, "Missing body in payload"
    return True, f"Draft for {contact.strip()}: {body.strip()[:80]}"


_HANDLER_NAMES = frozenset({"mock_fail", "mock_noop", "mock_sleep", "mock_sms_draft"})


def _run_handler(name: str, payload: dict[str, Any]) -> Any:
    if name == "mock_noop":
        return _mock_noop(payload)
    if name == "mock_sleep":
        return _mock_sleep(payload)
    if name == "mock_fail":
        return _mock_fail(payload)
    if name == "mock_sms_draft":
        return _mock_sms_draft(payload)
    raise TrustedExecutorError(f"Unregistered trusted executor: {name}")


def _worker_entry(
    name: str,
    payload: dict[str, Any],
    connection: Connection,
) -> None:
    try:
        connection.send((True, _run_handler(name, payload)))
    except BaseException as exc:
        connection.send((False, f"{type(exc).__name__}: {exc}"))
    finally:
        connection.close()


class TrustedProcessExecutor:
    """Run one approved mock handler in a separately terminated process.

    The registry is intentionally closed: callers can select only handlers
    shipped by this module and cannot provide a callable, module, or path.
    This provides a process boundary for deterministic mocks, not a general
    purpose OS sandbox.
    """

    def __init__(self, handler_name: str, *, timeout_seconds: float = 30.0):
        if handler_name not in _HANDLER_NAMES:
            raise ValueError(f"Unregistered trusted executor: {handler_name}")
        if timeout_seconds <= 0 or timeout_seconds > 300:
            raise ValueError("Executor timeout must be between 0 and 300 seconds")
        self.handler_name = handler_name
        self.timeout_seconds = float(timeout_seconds)

    def execute(self, payload: dict[str, Any]) -> Any:
        if not isinstance(payload, dict):
            raise TrustedExecutorError("Executor payload must be a dictionary")

        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe(duplex=False)
        process = context.Process(
            target=_worker_entry,
            args=(self.handler_name, payload, child),
        )
        process.start()
        child.close()
        try:
            if not parent.poll(self.timeout_seconds):
                self._terminate(process)
                raise TrustedExecutorError(
                    f"Execution timed out after {self.timeout_seconds:.0f} seconds"
                )
            ok, result = parent.recv()
            process.join(timeout=1)
            if process.is_alive():
                self._terminate(process)
                raise TrustedExecutorError("Trusted executor did not exit")
            if not ok:
                raise TrustedExecutorError(result)
            return result
        except EOFError as exc:
            self._terminate(process)
            raise TrustedExecutorError(
                "Trusted executor exited without a result"
            ) from exc
        finally:
            parent.close()
            if process.is_alive():
                self._terminate(process)

    @staticmethod
    def _terminate(process: multiprocessing.Process) -> None:
        process.terminate()
        process.join(timeout=1)
        if process.is_alive():
            process.kill()
            process.join(timeout=1)
        if process.is_alive():
            raise TrustedExecutorError("Unable to terminate trusted executor")


__all__ = ["TrustedExecutorError", "TrustedProcessExecutor"]
