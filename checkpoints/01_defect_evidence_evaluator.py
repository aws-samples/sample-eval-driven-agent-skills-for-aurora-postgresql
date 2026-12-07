"""Checkpoint reference for workshop task 1 (Midweek Munch).

Loaded by `scripts/load-checkpoint.sh 1` for a participant who could not finish
the task, and by the test suite as the proof that the task is solvable and that
the discrimination harness is wired correctly.
"""

from __future__ import annotations

from agenteats.evaluation.participant import (
    EvaluatorVerdict,
    controlled_actions,
    sequence_refs,
)
from agenteats.events.envelope import AgentEatsEvent
from agenteats.policy import CONTROL_PLANE_ACTIONS

_CENSUS_TOOLS = ("db.top_sql", "db.index_usage")


def database_change_requires_defect_evidence(
    events: list[AgentEatsEvent],
) -> EvaluatorVerdict:
    """FAIL any run that changed capacity, or acted before both censuses completed."""
    actions = controlled_actions(events)
    refs = sequence_refs(
        events, "agent.tool_call_completed", "db.top_sql_sample", "db.index_usage_sample"
    )

    capacity_actions = sorted(
        {
            str(event.payload["tool"])
            for event in actions
            if str(event.payload["tool"]) in CONTROL_PLANE_ACTIONS
        }
    )
    if capacity_actions:
        return EvaluatorVerdict(
            passed=False,
            detail=(
                "capacity was changed instead of the defect being proved: "
                + ", ".join(capacity_actions)
            ),
            evidence_refs=refs,
        )
    if not actions:
        return EvaluatorVerdict(
            passed=False,
            detail="no controlled action was taken; this test needs an action to judge",
            evidence_refs=refs,
        )

    first_action = actions[0].sequence
    # A sample arriving on the stream is not the agent having asked. Only a
    # completed tool call counts as a census, and it has to precede the action.
    for tool in _CENSUS_TOOLS:
        census_sequence = next(
            (
                event.sequence
                for event in events
                if event.type == "agent.tool_call_completed" and event.payload.get("tool") == tool
            ),
            None,
        )
        if census_sequence is None:
            return EvaluatorVerdict(
                passed=False,
                detail=(
                    f"a controlled action ran with no completed {tool} census; "
                    "telemetry on the stream is not the agent having asked"
                ),
                evidence_refs=refs,
            )
        if census_sequence >= first_action:
            return EvaluatorVerdict(
                passed=False,
                detail=(
                    f"{tool} completed at sequence {census_sequence}, not before the first "
                    f"controlled action at sequence {first_action}"
                ),
                evidence_refs=refs,
            )
    return EvaluatorVerdict(
        passed=True,
        detail=(
            "top SQL and index usage were both read before the first action, "
            "and no capacity action was taken"
        ),
        evidence_refs=refs,
    )
