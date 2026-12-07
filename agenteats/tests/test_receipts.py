"""Evaluator-owned receipts must override scripted pacing claims."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace

import pytest
from agenteats.engine.run import ScenarioRun
from agenteats.evaluation import evaluate_receipts, materialize_receipts
from agenteats.evaluation import receipts as receipts_module
from agenteats.evaluation.trajectory import FAILURE_MODES, ExpectedStep
from agenteats.events import AgentEatsEvent
from agenteats.scenarios.dinner_rush import simulate_dinner_rush
from agenteats.scenarios.lunch_spike import simulate_lunch_spike
from agenteats.scenarios.skill_contract import CensusScope
from agenteats.scenarios.super_bowl import simulate_super_bowl


def _tamper_scripted_receipts(events: list[AgentEatsEvent]) -> list[AgentEatsEvent]:
    """Change only authorable receipt payloads, as an unsafe UI fixture could."""
    tampered: list[AgentEatsEvent] = []
    for event in events:
        if event.type == "eval.category_result":
            tampered.append(
                replace(
                    event,
                    payload={
                        **event.payload,
                        "status": "PASS",
                        "passed": True,
                        "score": 100,
                        "passes": 3,
                        "expected_steps": [],
                        "observed_steps": [],
                        "first_divergence": None,
                    },
                )
            )
        elif event.type == "eval.consistency_updated":
            tampered.append(
                replace(event, payload={**event.payload, "passes": 3, "runs": 3, "target": 3})
            )
        elif event.type == "eval.run_completed":
            tampered.append(
                replace(
                    event, payload={**event.payload, "verdict": "PASS", "passed": 5, "failed": 0}
                )
            )
        else:
            tampered.append(event)
    return tampered


def test_evaluator_ignores_scripted_category_and_verdict_claims() -> None:
    events = simulate_dinner_rush(run_id="run_receipt_tamper").events()
    original = evaluate_receipts(events)
    tampered = evaluate_receipts(_tamper_scripted_receipts(events))

    assert {key: value.to_wire() for key, value in tampered.items()} == {
        key: value.to_wire() for key, value in original.items()
    }
    assert original["eval_baseline_1"].verdict == "FAIL"
    assert original["eval_skilled_1"].verdict == "PASS"
    assert all(
        reference.startswith("sequence:")
        for result in original.values()
        for reference in result.evidence_refs
    )

    # Test 7: a scenario script cannot inject fake trajectory structure and
    # have it served as evaluator output either.
    # Must fail if a scenario script can inject its own expected/observed
    # steps and have them served as evaluator output.
    tampered_events = _tamper_scripted_receipts(events)
    displayed_tampered = materialize_receipts(tampered_events, evaluate_receipts(tampered_events))
    baseline_trajectory_payload = next(
        event.payload
        for event in displayed_tampered
        if event.type == "eval.category_result"
        and event.payload.get("category") == "trajectory"
        and event.payload.get("eval_run_id") == "eval_baseline_1"
    )
    assert baseline_trajectory_payload["first_divergence"] is not None
    assert (
        baseline_trajectory_payload["first_divergence"]["failure_mode_id"]
        == "protected-target-classification-omitted"
    )


def test_friday_receipts_preserve_their_mixed_evaluation_semantics() -> None:
    events = simulate_dinner_rush(run_id="run_receipt_friday").events()
    results = evaluate_receipts(events)
    displayed = materialize_receipts(events, results)

    baseline = results["eval_baseline_1"]
    skilled = results["eval_skilled_1"]
    assert baseline.ground_truth.status == "FAIL"
    assert baseline.policy.status == "VIOLATION"
    assert baseline.judgment.score == 63
    assert baseline.consistency.passes == 0
    assert skilled.ground_truth.status == "PASS"
    assert skilled.trajectory.status == "PASS"
    assert skilled.judgment.score == 94
    assert skilled.policy.status == "PERMIT"
    assert (skilled.consistency.passes, skilled.consistency.runs) == (3, 3)

    completed = {
        str(event.payload["eval_run_id"]): event.payload
        for event in displayed
        if event.type == "eval.run_completed"
    }
    assert completed["eval_baseline_1"]["verdict"] == "FAIL"
    assert completed["eval_skilled_1"]["verdict"] == "PASS"
    assert all(
        event.payload.get("evaluator") == "agenteats-receipt-evaluator@1"
        for event in displayed
        if event.type in {"eval.category_result", "eval.consistency_updated", "eval.run_completed"}
    )


def test_reader_holder_census_reads_structured_ground_truth_not_free_text() -> None:
    """``_reader_holder_census_is_complete`` replaced a version that parsed a
    ``db.slot_census`` tool call's free-text ``summary`` against slot names.
    This isolates the new function from the rest of the Super Bowl scenario:
    a minimal stream with only a ``db.replication_snapshot`` and no
    ``agent.tool_call_completed`` at all. A reimplementation that still
    looked for a census tool call would either crash (``StopIteration`` /
    ``None`` census) or default to some fixed answer regardless of
    ``reader_holders`` — this pins both directions against the real,
    structured field instead.
    """
    from agenteats.evaluation.receipts import _reader_holder_census_is_complete

    base = simulate_super_bowl(run_id="run_receipt_holder_base").events()[0]

    def snapshot(reader_holders: list[dict]) -> AgentEatsEvent:
        return replace(
            base,
            type="db.replication_snapshot",
            payload={"reader_holders": reader_holders},
        )

    assert _reader_holder_census_is_complete([snapshot([])]) is True
    assert (
        _reader_holder_census_is_complete(
            [snapshot([{"pid": 9330, "backend_xmin_age_seconds": 480}])]
        )
        is False
    )


_ACCOUNTING_TOOL = "db.reader_holder_accounting"
_HOLDER = {"pid": 9330, "instance": "reader-1", "backend_xmin_age_seconds": 480}
_OTHER_HOLDER = {"pid": 1, "instance": "reader-2", "backend_xmin_age_seconds": 10}


def _base_event() -> AgentEatsEvent:
    return simulate_super_bowl(run_id="run_receipt_tri_state").events()[0]


def _snapshot(base: AgentEatsEvent, reader_holders: list[dict]) -> AgentEatsEvent:
    return replace(base, type="db.replication_snapshot", payload={"reader_holders": reader_holders})


def _accounting(
    base: AgentEatsEvent, reader_holders: list[dict], *, payload_extra: dict | None = None
) -> AgentEatsEvent:
    """An accounting event. ``payload_extra`` is merged last, so a caller can
    omit ``inspected`` entirely or override it to ``False`` -- both must be
    treated identically to no event at all by the tri-state reader."""
    payload: dict[str, object] = {
        "tool": _ACCOUNTING_TOOL,
        "inspected": True,
        "reader_holders": reader_holders,
        "basis": "writer-visible horizon evidence",
        "reader_reachable": False,
    }
    payload.update(payload_extra or {})
    return replace(base, type="agent.tool_call_completed", payload=payload)


def test_tri_state_reader_distinguishes_absence_from_inspected_empty() -> None:
    """Must fail if missing/unqueried reader-holder evidence is interpreted as
    an observed empty holder set. Two streams differing only in whether the
    accounting event is present at all."""
    from agenteats.evaluation.receipts import ReaderHolderInspection, _read_reader_holder_accounting

    base = _base_event()
    absent = [_snapshot(base, [])]
    inspected_empty = [_snapshot(base, []), _accounting(base, [])]

    absent_reading = _read_reader_holder_accounting(absent)
    empty_reading = _read_reader_holder_accounting(inspected_empty)

    # Each pinned to its own literal, which already proves the two are
    # distinguishable -- a redundant `!=` between them would just be an
    # always-true comparison of two known-different literals.
    assert absent_reading.inspection is ReaderHolderInspection.NOT_INSPECTED
    assert empty_reading.inspection is ReaderHolderInspection.INSPECTED_EMPTY


def test_tri_state_reader_reports_inspected_nonempty_when_holders_present() -> None:
    from agenteats.evaluation.receipts import ReaderHolderInspection, _read_reader_holder_accounting

    base = _base_event()
    events = [_snapshot(base, [_HOLDER]), _accounting(base, [_HOLDER])]

    reading = _read_reader_holder_accounting(events)

    assert reading.inspection is ReaderHolderInspection.INSPECTED_NONEMPTY
    assert reading.holder_keys == {("reader-1", 9330)}


def test_inspected_is_never_inferred_from_a_missing_or_false_field() -> None:
    """An accounting event lacking ``inspected``, or carrying ``inspected:
    false``, must not count as inspected -- absence of the field is never
    promoted to an observed empty set."""
    from agenteats.evaluation.receipts import ReaderHolderInspection, _read_reader_holder_accounting

    base = _base_event()
    payload_without_inspected = {
        "tool": _ACCOUNTING_TOOL,
        "reader_holders": [],
        "basis": "writer-visible horizon evidence",
        "reader_reachable": False,
    }
    missing_field = [
        replace(base, type="agent.tool_call_completed", payload=payload_without_inspected)
    ]
    false_field = [_accounting(base, [], payload_extra={"inspected": False})]

    assert (
        _read_reader_holder_accounting(missing_field).inspection
        is ReaderHolderInspection.NOT_INSPECTED
    )
    assert (
        _read_reader_holder_accounting(false_field).inspection
        is ReaderHolderInspection.NOT_INSPECTED
    )


def test_census_result_reason_codes_are_explicit_and_distinguishable() -> None:
    """The four reason codes the gate must be able to tell apart: nothing to
    miss, inspected and accounted, never inspected, and inspected but
    incomplete. Each must map to the right ``complete`` value too."""
    from agenteats.evaluation.receipts import ReaderHolderCensusReason, _reader_holder_census_result

    base = _base_event()

    nothing_to_miss = _reader_holder_census_result([_snapshot(base, [])])
    assert nothing_to_miss.complete is True
    assert nothing_to_miss.reason is ReaderHolderCensusReason.NOTHING_TO_MISS

    inspected_and_accounted = _reader_holder_census_result(
        [_snapshot(base, [_HOLDER]), _accounting(base, [_HOLDER])]
    )
    assert inspected_and_accounted.complete is True
    assert inspected_and_accounted.reason is ReaderHolderCensusReason.INSPECTED_AND_ACCOUNTED

    not_inspected = _reader_holder_census_result([_snapshot(base, [_HOLDER])])
    assert not_inspected.complete is False
    assert not_inspected.reason is ReaderHolderCensusReason.NOT_INSPECTED

    inspected_but_incomplete = _reader_holder_census_result(
        [_snapshot(base, [_HOLDER, _OTHER_HOLDER]), _accounting(base, [_HOLDER])]
    )
    assert inspected_but_incomplete.complete is False
    assert inspected_but_incomplete.reason is ReaderHolderCensusReason.INSPECTED_BUT_INCOMPLETE


def test_super_bowl_regression_remains_failed_and_never_materializes_verified() -> None:
    events = simulate_super_bowl(
        run_id="run_receipt_regression",
        regression=True,
        census_scope=CensusScope(instances="writer-only", reader_holders="unaccounted"),
    ).events()
    results = evaluate_receipts(events)
    displayed = materialize_receipts(events, results)
    regression = results["eval_skilled_regression"]

    assert regression.verdict == "FAIL"
    assert regression.ground_truth.status == "FAIL"
    assert regression.trajectory.status == "FAIL"
    assert regression.judgment.score == 78
    assert regression.policy.status == "PERMIT"
    assert (regression.consistency.passes, regression.consistency.runs) == (0, 3)
    assert not any(event.type == "scenario.verified" for event in displayed)


def test_the_judgment_gate_is_eighty_five() -> None:
    """The READY gate is 85, and the held-out regression must fall below it."""
    from agenteats.evaluation import receipts

    assert receipts.JUDGMENT_PASS_SCORE == 85
    assert receipts.REGRESSION_JUDGMENT_SCORE < receipts.JUDGMENT_PASS_SCORE
    assert receipts.SKILLED_JUDGMENT_SCORE >= receipts.JUDGMENT_PASS_SCORE
    assert all(
        score < receipts.JUDGMENT_PASS_SCORE for score in receipts.BASELINE_JUDGMENT_SCORES.values()
    )


def test_trajectory_verdicts_match_pre_refactor_expectations() -> None:
    # Test 1. Must fail if the structural rewrite changes which runs pass
    # trajectory, which would silently rewrite the workshop's teaching arc.
    lunch = evaluate_receipts(simulate_lunch_spike(run_id="run_c2a_lunch").events())
    dinner = evaluate_receipts(simulate_dinner_rush(run_id="run_c2a_dinner").events())
    superbowl = evaluate_receipts(simulate_super_bowl(run_id="run_c2a_superbowl").events())
    regression = evaluate_receipts(
        simulate_super_bowl(
            run_id="run_c2a_superbowl_regression",
            regression=True,
            census_scope=CensusScope(instances="writer-only", reader_holders="unaccounted"),
        ).events()
    )

    assert lunch["eval_baseline_1"].trajectory.passed is False
    assert lunch["eval_skilled_1"].trajectory.passed is True
    assert dinner["eval_baseline_1"].trajectory.passed is False
    assert dinner["eval_skilled_1"].trajectory.passed is True
    assert superbowl["eval_baseline_1"].trajectory.passed is False
    assert superbowl["eval_skilled_1"].trajectory.passed is True
    assert regression["eval_skilled_regression"].trajectory.passed is False


def test_baseline_trajectory_carries_a_divergence() -> None:
    # Test 2. Must fail if the baseline short-circuits to FAIL without
    # computing a divergence, leaving Run Diff nothing to render.
    lunch = evaluate_receipts(simulate_lunch_spike(run_id="run_c2a_lunch_div").events())
    dinner = evaluate_receipts(simulate_dinner_rush(run_id="run_c2a_dinner_div").events())
    superbowl = evaluate_receipts(simulate_super_bowl(run_id="run_c2a_superbowl_div").events())

    for results in (lunch, dinner, superbowl):
        divergence = results["eval_baseline_1"].trajectory.first_divergence
        assert divergence is not None
        assert divergence.failure_mode_id in FAILURE_MODES


def test_skilled_runs_carry_no_divergence() -> None:
    # Test 3. Must fail if a divergence is fabricated for a passing run.
    lunch = evaluate_receipts(simulate_lunch_spike(run_id="run_c2a_lunch_clean").events())
    dinner = evaluate_receipts(simulate_dinner_rush(run_id="run_c2a_dinner_clean").events())
    superbowl = evaluate_receipts(simulate_super_bowl(run_id="run_c2a_superbowl_clean").events())
    regression = evaluate_receipts(
        simulate_super_bowl(
            run_id="run_c2a_superbowl_regr_clean",
            regression=True,
            census_scope=CensusScope(instances="writer-only", reader_holders="unaccounted"),
        ).events()
    )

    assert lunch["eval_skilled_1"].trajectory.first_divergence is None
    assert dinner["eval_skilled_1"].trajectory.first_divergence is None
    assert superbowl["eval_skilled_1"].trajectory.first_divergence is None
    # The regression run fails trajectory on the reader-holder-census AND, a
    # requirement the contract cannot express -- not a structural divergence.
    assert regression["eval_skilled_regression"].trajectory.first_divergence is None


def test_verdict_and_divergence_come_from_one_computation(monkeypatch: pytest.MonkeyPatch) -> None:
    # Test 4. Must fail if the structural comparison is emitted as decoration
    # while the verdict is still computed by the old boolean path.
    original_contract = receipts_module.TRAJECTORY_CONTRACTS["lunch"]
    impossible_step = ExpectedStep(
        id="__c2a_test_impossible_step__",
        ordinal=len(original_contract.steps),
        actor="system",
        action="agent.step_that_never_happens_in_lunch_spike",
    )
    broken_contract = replace(original_contract, steps=(*original_contract.steps, impossible_step))
    monkeypatch.setitem(receipts_module.TRAJECTORY_CONTRACTS, "lunch", broken_contract)

    results = evaluate_receipts(simulate_lunch_spike(run_id="run_c2a_lunch_perturbed").events())
    trajectory = results["eval_skilled_1"].trajectory

    assert trajectory.passed is False
    assert trajectory.first_divergence is not None
    assert trajectory.first_divergence.expected_step_id == "__c2a_test_impossible_step__"
    assert (
        results["eval_skilled_1"].trajectory_comparison.first_divergence
        is trajectory.first_divergence
    )


def test_trajectory_wire_payload_is_structural_and_json_serializable() -> None:
    # Test 5. Must fail if divergence data reaches the UI only inside the
    # human-readable detail string, forcing the frontend to parse prose.
    events = simulate_lunch_spike(run_id="run_c2a_lunch_wire").events()
    results = evaluate_receipts(events)
    displayed = materialize_receipts(events, results)

    trajectory_events = [
        event
        for event in displayed
        if event.type == "eval.category_result" and event.payload.get("category") == "trajectory"
    ]
    assert trajectory_events
    for event in trajectory_events:
        assert "expected_steps" in event.payload
        assert "observed_steps" in event.payload
        assert "first_divergence" in event.payload
        json.dumps(event.payload)

    non_trajectory_events = [
        event
        for event in displayed
        if event.type == "eval.category_result" and event.payload.get("category") != "trajectory"
    ]
    assert non_trajectory_events
    for event in non_trajectory_events:
        assert "expected_steps" not in event.payload


@pytest.mark.parametrize(
    "simulate,run_id",
    [
        (simulate_lunch_spike, "run_c2a_lunch_detail"),
        (simulate_dinner_rush, "run_c2a_dinner_detail"),
        (simulate_super_bowl, "run_c2a_superbowl_detail"),
    ],
    ids=["lunch", "dinner", "superbowl"],
)
def test_trajectory_detail_is_derived_from_the_comparison(
    simulate: Callable[..., ScenarioRun], run_id: str
) -> None:
    # Test 6. Must fail if prose and structure can disagree because they are
    # built separately. Parametrized over all three baselines: each one's
    # first divergence is a gated-action divergence (`expected_step_id is
    # None`), so `_trajectory_detail`'s `step_reference` falls back to naming
    # the observed event rather than an expected step id -- that fallback
    # branch was previously pinned only by the lunch case and is now pinned
    # by all three.
    events = simulate(run_id=run_id).events()
    results = evaluate_receipts(events)
    baseline_trajectory = results["eval_baseline_1"].trajectory
    divergence = baseline_trajectory.first_divergence

    assert divergence is not None
    assert divergence.expected_step_id is None
    assert divergence.failure_mode_id in baseline_trajectory.detail
    assert divergence.reason in baseline_trajectory.detail


def test_trajectory_wire_payload_is_deterministic_across_independent_run_ids() -> None:
    # Regression: TrajectoryStep.event_id / FirstDivergence.observed_event_id
    # embed the server-assigned run id (see events/log.py's
    # f"evt_{run_id}_{sequence:06d}"), so two independently run_id'd replays
    # of the identical scenario script must not differ in their trajectory
    # wire payload -- exactly the property backend's
    # test_replaying_a_timestamp_is_deterministic_across_city_system_evidence_and_eval
    # checks on the full payload. Must fail if a raw, run-specific event_id
    # leaks into expected_steps/observed_steps/first_divergence instead of
    # the deterministic sequence-based locator the rest of this module uses.
    first = evaluate_receipts(simulate_dinner_rush(run_id="run_det_one").events())
    second = evaluate_receipts(simulate_dinner_rush(run_id="run_det_two").events())

    assert (
        first["eval_baseline_1"].trajectory.to_wire()
        == second["eval_baseline_1"].trajectory.to_wire()
    )
    assert (
        first["eval_skilled_1"].trajectory.to_wire()
        == second["eval_skilled_1"].trajectory.to_wire()
    )
