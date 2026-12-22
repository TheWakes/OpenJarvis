from __future__ import annotations

import pytest
from pydantic import ValidationError

from openjarvis.server.automation_routes import (
    CreateAutomationRequest,
    _classify_steps,
)


def test_caller_cannot_disable_approval() -> None:
    with pytest.raises(ValidationError):
        CreateAutomationRequest(
            description="write file",
            steps=[{"action": "file_write"}],
            consequential=False,
        )


def test_unknown_action_is_default_deny_classification() -> None:
    assert _classify_steps([{"action": "run_shell"}]) == (
        "automation:unknown",
        "unclassified",
        "unknown",
    )


def test_known_actions_are_classified_server_side() -> None:
    assert _classify_steps([{"action": "voice_command"}]) == (
        "tool:invoke",
        "voice",
        "voice_command",
    )
