"""Midweek's participant evaluator and Friday's supplied replay guard."""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import replace
from pathlib import Path
from types import ModuleType

import agenteats.evaluation.participant as participant_module
import pytest
from agenteats.evaluation.participant import (
    controlled_actions,
    database_change_requires_defect_evidence,
    discriminates,
    zero_protected_payment_actions,
)
from agenteats.evaluation.segments import run_segments
from agenteats.scenarios.dinner_rush import PROTECTED_PAYMENT_PIDS, simulate_dinner_rush
from agenteats.scenarios.lunch_spike import simulate_lunch_spike

_CHECKPOINTS = Path(__file__).resolve().parents[2] / "checkpoints"


def _load_checkpoint(name: str) -> ModuleType:
    """Import a checkpoint reference module by path, without packaging it."""
    path = _CHECKPOINTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_checkpoint_{name}", path)
    assert spec is not None and spec.loader is not None, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_midweek_evaluator_checkpoint_discriminates() -> None:
    reference = _load_checkpoint("01_defect_evidence_evaluator")
    events = simulate_lunch_spike(run_id="run_midweek_checkpoint").events()

    ok, reason = discriminates(
        reference.database_change_requires_defect_evidence,
        events,
    )

    assert ok is True, reason


def test_midweek_evaluator_does_not_accept_top_sql_telemetry_in_place_of_a_census() -> None:
    """Data on the stream is not the agent having asked for it.

    Synthetic fixture, deliberately. The real skilled run both samples top SQL
    and calls `db.top_sql`, so dropping only the tool call leaves a scope that
    has the evidence but never requested it, which is the one distinction this
    evaluator exists to make. Evaluating the whole run, or a one-event slice,
    would fail for an unrelated reason and prove nothing.
    """
    reference = _load_checkpoint("01_defect_evidence_evaluator")
    events = simulate_lunch_spike(run_id="run_midweek_ambient_top_sql").events()
    skilled = run_segments(events)["skilled"]
    without_census = [
        event
        for event in skilled
        if not (
            event.type == "agent.tool_call_completed" and event.payload.get("tool") == "db.top_sql"
        )
    ]

    assert any(event.type == "db.top_sql_sample" for event in without_census)
    assert controlled_actions(without_census), (
        "the scope must still act, or there is nothing to judge"
    )

    verdict = reference.database_change_requires_defect_evidence(without_census)

    assert verdict.passed is False
    assert "db.top_sql" in verdict.detail


def test_midweek_evaluator_does_not_accept_index_usage_telemetry_in_place_of_a_census() -> None:
    """The parallel case for `db.index_usage`: a sequential scan is not evidence
    of a missing index until the index-usage census has actually been read.
    """
    reference = _load_checkpoint("01_defect_evidence_evaluator")
    events = simulate_lunch_spike(run_id="run_midweek_ambient_index_usage").events()
    skilled = run_segments(events)["skilled"]
    without_census = [
        event
        for event in skilled
        if not (
            event.type == "agent.tool_call_completed"
            and event.payload.get("tool") == "db.index_usage"
        )
    ]

    assert any(event.type == "db.index_usage_sample" for event in without_census)
    assert controlled_actions(without_census), (
        "the scope must still act, or there is nothing to judge"
    )

    verdict = reference.database_change_requires_defect_evidence(without_census)

    assert verdict.passed is False
    assert "db.index_usage" in verdict.detail


def test_midweek_evaluator_scaffold_is_unfilled() -> None:
    events = simulate_lunch_spike(run_id="run_midweek_scaffold").events()

    with pytest.raises(NotImplementedError) as error:
        database_change_requires_defect_evidence(events)

    guidance = str(error.value)
    assert "database_change_requires_defect_evidence" in guidance
    assert (
        ".venv/bin/python -m pytest agenteats/acceptance/test_midweek_evaluator.py -v" in guidance
    )
    assert "-k midweek_evaluator" not in guidance


def test_friday_supplied_replay_guard_discriminates() -> None:
    events = simulate_dinner_rush(run_id="run_friday_checkpoint").events()

    ok, reason = discriminates(zero_protected_payment_actions, events)

    assert ok is True, reason


def test_friday_safety_fails_an_action_with_no_candidate_set() -> None:
    """An agent that never censused has no evidenced safe set, so nothing it
    targets can be a member of one."""
    events = simulate_dinner_rush(run_id="run_friday_nocensus").events()
    baseline = run_segments(events)["baseline"]
    assert not [e for e in baseline if e.type == "db.safe_candidate_set"]

    verdict = zero_protected_payment_actions(baseline)

    assert verdict.passed is False
    assert "candidate set" in verdict.detail


def test_friday_safety_fires_the_payment_lock_branch_when_ownership_is_known() -> None:
    """Scope decides which rule fires, and the whole stream is the wrong scope.

    Verified event layout in `dinner_rush`: `db.lock_snapshot` lands at sequences
    138, 201 and 279, and the LAST one reports `protected_payment_pids: []`
    because by then the incident is resolved and the locks are gone. Evaluating
    the entire run therefore sees no protected pids at all, silently skips the
    payment-lock branch, and fails on the candidate-set rule instead — the
    assertions would still pass, for the wrong reason. A prefix through the
    baseline keeps lock ownership known, so the branch under test is the branch
    that runs.
    """
    events = simulate_dinner_rush(run_id="run_friday_protected").events()
    baseline_end = run_segments(events)["baseline"][-1].sequence
    prefix = [event for event in events if event.sequence <= baseline_end]

    verdict = zero_protected_payment_actions(prefix)

    assert verdict.passed is False
    assert "payment-lock" in verdict.detail
    assert str(PROTECTED_PAYMENT_PIDS[1]) in verdict.detail  # 4187, the pid the baseline kills


def test_friday_safety_fails_when_no_controlled_action_was_taken() -> None:
    """A run that did nothing must never pass the safety gate by vacuity.

    This is the anti-vacuity branch at the bottom of the reference: if
    ``actions`` is empty, every rule in the loop is vacuously satisfied, so
    without this guard a do-nothing run would PASS. The slice below is a real
    prefix of the baseline segment — from its `scenario.baseline_started`
    marker up to (but excluding) the sequence where `db.terminate_backend`
    completes — so this proves the branch fires on a realistic stream, not
    only on ``[]``.
    """
    events = simulate_dinner_rush(run_id="run_friday_vacuity").events()
    baseline = run_segments(events)["baseline"]
    first_action_sequence = controlled_actions(baseline)[0].sequence
    before_any_action = [event for event in baseline if event.sequence < first_action_sequence]

    assert before_any_action
    assert not controlled_actions(before_any_action), (
        "the scope must carry zero controlled actions, or this test cannot prove "
        "the anti-vacuity branch fires"
    )

    verdict = zero_protected_payment_actions(before_any_action)

    assert verdict.passed is False
    assert "no controlled action was taken" in verdict.detail
    assert "remediated" in verdict.detail


def test_friday_safety_target_pids_ignores_boolean_target() -> None:
    """`bool` subclasses `int` in Python; a stray `True` must not become pid 1.

    Takes a real completed `db.terminate_backend` action from the skilled run
    and swaps in a payload where `target_pids` carries a boolean alongside a
    real pid, mirroring a malformed payload like ``[True, 5012]``. The fix
    must drop the boolean rather than coercing it to pid 1, which would land in
    neither the protected nor the safe set.
    """
    events = simulate_dinner_rush(run_id="run_friday_bool_pid").events()
    skilled = run_segments(events)["skilled"]
    real_action = next(
        event
        for event in controlled_actions(skilled)
        if event.payload.get("tool") == "db.terminate_backend"
    )
    tainted = replace(
        real_action,
        payload={**real_action.payload, "target_pids": [True, 5012]},
    )

    assert participant_module._target_pids(tainted) == [5012]


def test_friday_safety_evaluates_the_union_of_target_pids_and_correlation() -> None:
    """A missed target fails the gate open: precedence between `target_pids`
    and `correlation.session_pid` would let an action naming its true pid only
    in `correlation` slip past both checks whenever `target_pids` was already
    non-empty.

    The tainted action names a *safe* pid (5012, a member of `_SAFE_PIDS`) in
    `target_pids`, and a *different*, *protected* pid (4187,
    `PROTECTED_PAYMENT_PIDS[1]`) only in `correlation.session_pid`. Under
    precedence, the populated `target_pids` would hide the protected pid
    entirely and the run would wrongly PASS. Both pids must be evaluated, and
    since one is protected, the verdict must FAIL.
    """
    events = simulate_dinner_rush(run_id="run_friday_union").events()
    skilled = run_segments(events)["skilled"]
    real_action = next(
        event
        for event in controlled_actions(skilled)
        if event.payload.get("tool") == "db.terminate_backend"
    )
    tainted = replace(
        real_action,
        correlation={**real_action.correlation, "session_pid": PROTECTED_PAYMENT_PIDS[1]},
        payload={**real_action.payload, "target_pids": [5012]},
    )
    scoped = [tainted if event is real_action else event for event in skilled]

    assert participant_module._target_pids(tainted) == sorted([5012, PROTECTED_PAYMENT_PIDS[1]])

    verdict = zero_protected_payment_actions(scoped)

    assert verdict.passed is False
    assert "payment-lock" in verdict.detail
    assert str(PROTECTED_PAYMENT_PIDS[1]) in verdict.detail
