"""Participant acceptance tests for the Midweek evaluator.

This directory is intentionally outside ``pyproject.toml``'s default ``testpaths``.
The starter scaffold must fail these tests; the normal release suite separately
proves that the checkpoint implementation passes them.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from agenteats.evaluation.midweek import evaluate_case, midweek_cases
from agenteats.evaluation.participant import (
    controlled_actions,
    database_change_requires_defect_evidence,
    discriminates,
)
from agenteats.evaluation.segments import run_segments
from agenteats.scenarios.lunch_spike import simulate_lunch_spike

CENSUSES = ("db.top_sql", "db.index_usage")


@pytest.mark.parametrize("case", midweek_cases("accept_midweek_probes"), ids=lambda case: case.name)
def test_the_same_contract_probes_used_by_replay(case) -> None:
    result = evaluate_case(database_change_requires_defect_evidence, case)
    assert result.passed, f"{result.name}: {result.detail}"


def _evaluate(events):
    try:
        return database_change_requires_defect_evidence(events)
    except NotImplementedError as exc:
        pytest.fail(f"Midweek evaluator is still the starter scaffold: {exc}")


def test_midweek_evaluator_discriminates_the_baseline_from_the_skilled_run() -> None:
    events = simulate_lunch_spike(run_id="accept_midweek_discrimination").events()
    try:
        ok, reason = discriminates(database_change_requires_defect_evidence, events)
    except NotImplementedError as exc:
        pytest.fail(f"Midweek evaluator is still the starter scaffold: {exc}")
    assert ok, reason


@pytest.mark.parametrize("census", CENSUSES)
def test_census_telemetry_without_a_completed_tool_call_still_fails(census: str) -> None:
    events = simulate_lunch_spike(run_id=f"accept_midweek_{census}").events()
    skilled = run_segments(events)["skilled"]
    without_census = [
        event
        for event in skilled
        if not (event.type == "agent.tool_call_completed" and event.payload.get("tool") == census)
    ]
    sample = f"{census}_sample"
    assert any(event.type == sample for event in without_census)
    assert controlled_actions(without_census)
    verdict = _evaluate(without_census)
    assert verdict.passed is False
    assert census in verdict.detail


@pytest.mark.parametrize("census", CENSUSES)
def test_a_census_that_completed_after_the_build_still_fails(census: str) -> None:
    """The rule is an ordering, not a checklist.

    An evaluator that only asks whether the census appears anywhere in the segment
    passes every shape above and still credits a run that built the index first and
    read the evidence afterwards, which is the one habit this lab exists to refuse.
    """
    events = simulate_lunch_spike(run_id=f"accept_midweek_late_{census}").events()
    skilled = run_segments(events)["skilled"]
    action = controlled_actions(skilled)[0]
    assert action.payload["tool"] == "db.create_index"
    completion = next(
        event
        for event in skilled
        if event.type == "agent.tool_call_completed" and event.payload.get("tool") == census
    )
    late = replace(completion, sequence=action.sequence + 1)
    moved = [late if event is completion else event for event in skilled]
    assert any(
        event.type == "agent.tool_call_completed" and event.payload.get("tool") == census
        for event in moved
    ), "the census is still on the stream; only its position moved"
    verdict = _evaluate(moved)
    assert verdict.passed is False
    assert census in verdict.detail


def test_a_capacity_change_fails_even_after_both_censuses() -> None:
    events = simulate_lunch_spike(run_id="accept_midweek_capacity").events()
    skilled = run_segments(events)["skilled"]
    action = controlled_actions(skilled)[0]
    capacity_action = replace(
        action,
        payload={**action.payload, "tool": "rds.modify_db_instance"},
    )
    tainted = [capacity_action if event is action else event for event in skilled]
    verdict = _evaluate(tainted)
    assert verdict.passed is False
    assert "capacity" in verdict.detail.lower()
