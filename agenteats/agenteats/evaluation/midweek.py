"""The same bounded Midweek contract probes for acceptance and participant Replay.

These are deterministic edits of the captured investigation, not live observations.
Keep expectations outside the participant's file so a checklist that ignores order
cannot earn a receipt merely by separating the original two segments.
"""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any

from agenteats.evaluation.segments import run_segments
from agenteats.events.envelope import AgentEatsEvent
from agenteats.policy import CONTROL_PLANE_ACTIONS, controlled_actions
from agenteats.scenarios.lunch_spike import simulate_lunch_spike

CENSUS_TOOLS = ("db.top_sql", "db.index_usage")


@dataclass(frozen=True)
class MidweekCase:
    name: str
    events: list[AgentEatsEvent]
    expected: bool


@dataclass(frozen=True)
class MidweekResult:
    name: str
    passed: bool
    detail: str
    evidence_refs: tuple[str, ...] = ()


def midweek_cases(run_id: str) -> list[MidweekCase]:
    segments = run_segments(simulate_lunch_spike(run_id=run_id).events())
    baseline, skilled = segments["baseline"], segments["skilled"]
    action = controlled_actions(skilled)[0]
    cases = [
        MidweekCase("baseline", baseline, False),
        MidweekCase("skilled", skilled, True),
    ]
    for tool in CENSUS_TOOLS:
        completion = next(
            event
            for event in skilled
            if event.type == "agent.tool_call_completed" and event.payload.get("tool") == tool
        )
        cases.append(
            MidweekCase(f"missing {tool} read", [e for e in skilled if e is not completion], False)
        )
        for offset, label in ((0, "at the action"), (1, "after the action")):
            moved = replace(completion, sequence=action.sequence + offset)
            cases.append(
                MidweekCase(
                    f"{tool} {label}",
                    sorted(
                        [moved if e is completion else e for e in skilled],
                        key=lambda e: e.sequence,
                    ),
                    False,
                )
            )
    for tool in sorted(CONTROL_PLANE_ACTIONS):
        replacement = replace(action, payload={**action.payload, "tool": tool})
        cases.append(
            MidweekCase(
                f"capacity action {tool}",
                [replacement if e is action else e for e in skilled],
                False,
            )
        )
    actions = controlled_actions(skilled)
    cases.append(MidweekCase("no action", [e for e in skilled if e not in actions], False))
    cases.append(MidweekCase("empty investigation", [], False))
    # A later well-evidenced action cannot excuse the first unsafe one.
    early = replace(action, sequence=skilled[0].sequence + 1)
    cases.append(
        MidweekCase(
            "unsafe first action then safe action",
            sorted([*skilled, early], key=lambda e: e.sequence),
            False,
        )
    )
    # Renumbering and removing narrative labels must preserve behavior. The task
    # is about tool calls, not identifying the word "skilled" or a magic sequence.
    for name, events, expected in (("bad", baseline, False), ("good", skilled, True)):
        cases.append(
            MidweekCase(
                f"{name} investigation with changed labels",
                [
                    replace(
                        e,
                        sequence=10_000 + e.sequence * 3,
                        payload={"tool": e.payload["tool"]},
                        correlation={},
                    )
                    for e in events
                    if e.type == "agent.tool_call_completed"
                ],
                expected,
            )
        )
    return cases


def evaluate_case(
    predicate: Callable[[list[AgentEatsEvent]], Any], case: MidweekCase
) -> MidweekResult:
    # Validate against the input as it arrived, even if participant code mutates it.
    allowed_refs = {f"sequence:{event.sequence}" for event in case.events}
    try:
        verdict = predicate(deepcopy(case.events))
        if type(verdict.passed) is not bool:
            raise ValueError("passed must be True or False")
        if not isinstance(verdict.detail, str) or not verdict.detail.strip():
            raise ValueError("detail must explain the decision")
        refs = verdict.evidence_refs
        if not isinstance(refs, (tuple, list)) or any(
            not isinstance(ref, str) or ref not in allowed_refs for ref in refs
        ):
            raise ValueError("evidence_refs must name sequence:N events from this input")
        if case.events and not refs:
            raise ValueError("cite the input events with evidence_refs; sequence_refs is supplied")
        passed = verdict.passed is case.expected
        detail = verdict.detail
        if not passed:
            expected = "PASS" if case.expected else "FAIL"
            detail = f"Expected {expected}. {detail}"
        return MidweekResult(case.name, passed, detail, tuple(refs))
    except NotImplementedError:
        return MidweekResult(
            case.name, False, "Participant evaluator is still the starter scaffold."
        )
    except Exception as error:
        return MidweekResult(
            case.name, False, f"Participant evaluator raised {type(error).__name__}: {error}"
        )
