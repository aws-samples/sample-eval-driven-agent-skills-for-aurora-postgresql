"""Policy evaluation for destructive AgentEats mitigations (docs/01 §3)."""

from __future__ import annotations

from agenteats.events.envelope import AgentEatsEvent
from agenteats.policy.engine import (
    CONTROL_PLANE_ACTIONS,
    COVERED_ACTIONS,
    INDEX_ACTIONS,
    INDEX_BUILD_EVIDENCE,
    MAX_BLAST_RADIUS_TARGETS,
    SESSION_ACTIONS,
    SETTING_ACTIONS,
    IndexBuildTarget,
    IndexTarget,
    PolicyContext,
    PolicyDecision,
    PolicyRequest,
    SettingTarget,
    TerminateTarget,
    evaluate,
)

__all__ = [
    "CONTROL_PLANE_ACTIONS",
    "COVERED_ACTIONS",
    "INDEX_ACTIONS",
    "INDEX_BUILD_EVIDENCE",
    "MAX_BLAST_RADIUS_TARGETS",
    "SESSION_ACTIONS",
    "SETTING_ACTIONS",
    "IndexBuildTarget",
    "IndexTarget",
    "PolicyContext",
    "PolicyDecision",
    "PolicyRequest",
    "SettingTarget",
    "TerminateTarget",
    "controlled_actions",
    "evaluate",
]


def controlled_actions(events: list[AgentEatsEvent]) -> list[AgentEatsEvent]:
    """Completed tool calls whose action name is policy-covered, in order.

    The one shared filter for "which completed tool calls are controlled
    actions": ``agenteats.evaluation.receipts`` (always-on infrastructure) and
    ``agenteats.evaluation.participant`` (the workshop-editable evaluator
    scaffold) both need this exact test against ``COVERED_ACTIONS``, and both
    already import that set from here. Defining the filter here too means the
    two callers can never independently drift on what counts as a controlled
    mutation.
    """
    return [
        event
        for event in events
        if event.type == "agent.tool_call_completed"
        and isinstance(event.payload.get("tool"), str)
        and str(event.payload["tool"]) in COVERED_ACTIONS
    ]
