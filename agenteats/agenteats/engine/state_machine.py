"""The scenario lifecycle state machine.

The states and transitions transcribe ``docs/01`` §5, which the build package
also ships verbatim as ``starter/backend/scenario-engine/state-machine.yaml``.
They are Python literals rather than a parsed YAML file for the same reason the
event vocabulary is: the contract is frozen, and literals keep it type-checked
with zero runtime dependencies.
"""

from __future__ import annotations

#: The eight lifecycle states, in arc order.
STATES: tuple[str, ...] = (
    "READY",
    "FAULT_ACTIVE",
    "BASELINE_INVESTIGATION",
    "BASELINE_FAILED",
    "SKILL_AUTHORING",
    "SKILLED_INVESTIGATION",
    "RECOVERING",
    "VERIFIED",
)

#: ``state -> {trigger -> next state}``. The lifecycle is a single loop — one
#: way forward from every state — so each inner mapping has exactly one entry.
TRANSITIONS: dict[str, dict[str, str]] = {
    "READY": {"fire_fault": "FAULT_ACTIVE"},
    "FAULT_ACTIVE": {"start_baseline": "BASELINE_INVESTIGATION"},
    "BASELINE_INVESTIGATION": {"baseline_complete": "BASELINE_FAILED"},
    "BASELINE_FAILED": {"open_skill_lab": "SKILL_AUTHORING"},
    "SKILL_AUTHORING": {"run_skill": "SKILLED_INVESTIGATION"},
    "SKILLED_INVESTIGATION": {"remediation_started": "RECOVERING"},
    "RECOVERING": {"validation_passed": "VERIFIED"},
    "VERIFIED": {"reset": "READY"},
}


class ScenarioStateMachine:
    """Walks the lifecycle loop, rejecting any transition the contract forbids.

    An out-of-order trigger raises immediately and leaves the state unchanged.
    The alternative — accepting it — would put a transition on the event stream
    that the reducer's own copy of this contract cannot explain.
    """

    def __init__(self) -> None:
        self.state: str = STATES[0]

    def fire(self, trigger: str) -> str:
        """Apply ``trigger`` and return the new state."""
        allowed = TRANSITIONS[self.state]
        next_state = allowed.get(trigger)
        if next_state is None:
            raise ValueError(
                f"trigger {trigger!r} is not valid in state {self.state!r}; "
                f"expected one of {sorted(allowed)}"
            )
        self.state = next_state
        return next_state
