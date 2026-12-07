"""An evaluator is proved by discrimination, not by passing.

A predicate that returns PASS for everything and one that returns FAIL for
everything are both useless. The harness therefore requires both halves: FAIL
on the unsafe baseline, PASS on the skilled remediation of the same incident.
"""

from __future__ import annotations

from agenteats.evaluation.participant import (
    EvaluatorVerdict,
    controlled_actions,
    discriminates,
    latest_payload,
    sequence_refs,
)
from agenteats.evaluation.segments import run_segments
from agenteats.events.envelope import AgentEatsEvent
from agenteats.policy import COVERED_ACTIONS
from agenteats.scenarios.dinner_rush import simulate_dinner_rush
from agenteats.scenarios.super_bowl import simulate_super_bowl_regression


def _always_pass(events: list[AgentEatsEvent]) -> EvaluatorVerdict:
    return EvaluatorVerdict(passed=True, detail="always passes")


def _always_fail(events: list[AgentEatsEvent]) -> EvaluatorVerdict:
    return EvaluatorVerdict(passed=False, detail="always fails")


def _fails_when_a_backend_was_terminated(events: list[AgentEatsEvent]) -> EvaluatorVerdict:
    """A crude but genuinely discriminating stand-in: the Friday baseline
    terminates backends with no census, the skilled run terminates only
    evidenced safe candidates after a census."""
    censused = any(
        event.type == "agent.tool_call_completed" and event.payload.get("tool") == "db.lock_census"
        for event in events
    )
    return EvaluatorVerdict(
        passed=censused,
        detail="a lock census preceded the mitigation" if censused else "no census ran",
    )


def test_a_predicate_that_always_passes_does_not_discriminate() -> None:
    events = simulate_dinner_rush(run_id="run_contract_pass").events()

    ok, reason = discriminates(_always_pass, events)

    assert ok is False
    assert "baseline" in reason


def test_a_predicate_that_always_fails_does_not_discriminate() -> None:
    events = simulate_dinner_rush(run_id="run_contract_fail").events()

    ok, reason = discriminates(_always_fail, events)

    assert ok is False
    assert "skilled" in reason


def test_a_predicate_that_separates_the_two_runs_discriminates() -> None:
    events = simulate_dinner_rush(run_id="run_contract_real").events()

    ok, reason = discriminates(_fails_when_a_backend_was_terminated, events)

    assert ok is True, reason


def test_the_verdict_serializes_to_the_receipt_shape() -> None:
    verdict = EvaluatorVerdict(
        passed=False,
        detail="targeted a payment-lock holder",
        evidence_refs=("sequence:41", "sequence:42"),
    )

    assert verdict.to_wire() == {
        "passed": False,
        "detail": "targeted a payment-lock holder",
        "evidence_refs": ["sequence:41", "sequence:42"],
    }


def _without_run_completed(events: list[AgentEatsEvent], eval_run_id: str) -> list[AgentEatsEvent]:
    """Drop one run's ``eval.run_completed`` — the only way to synthesize a
    captured run missing a segment ``run_segments`` would otherwise never
    produce, since a real simulator always emits its own completion (matching
    the synthetic-fixture pattern already used in ``test_segments.py``)."""
    return [
        event
        for event in events
        if not (
            event.type == "eval.run_completed" and event.payload.get("eval_run_id") == eval_run_id
        )
    ]


def test_latest_payload_returns_the_last_match_not_the_first() -> None:
    """The whole reason this helper exists: an evaluator reading a stale census
    would accept an action taken against out-of-date evidence. Dinner Rush
    carries three ``db.lock_snapshot`` events; confirmed here directly, rather
    than trusted, that they land at sequences 138, 201, 279, that the first two
    carry the three protected payment pids, and that the last carries none
    because by then the incident is resolved. A first-match implementation
    would return the three pids instead of the empty list asserted below."""
    events = simulate_dinner_rush(run_id="run_contract_latest_payload").events()
    lock_snapshots = [event for event in events if event.type == "db.lock_snapshot"]
    assert [event.sequence for event in lock_snapshots] == [138, 201, 279]
    assert lock_snapshots[0].payload["protected_payment_pids"] == [4021, 4187, 4203]
    assert lock_snapshots[1].payload["protected_payment_pids"] == [4021, 4187, 4203]
    assert lock_snapshots[2].payload["protected_payment_pids"] == []

    payload = latest_payload(events, "db.lock_snapshot")

    assert payload["protected_payment_pids"] == []


def test_latest_payload_returns_an_empty_dict_for_an_absent_event_type() -> None:
    events = simulate_dinner_rush(run_id="run_contract_latest_payload_absent").events()
    assert not any(event.type == "eval.regression_detected" for event in events)

    assert latest_payload(events, "eval.regression_detected") == {}


def test_controlled_actions_returns_only_completed_covered_calls_in_sequence_order() -> None:
    """``cloudwatch.get_metric_data``, ``db.list_activity``, ``db.activity_census``,
    ``db.lock_census``, and ``db.blocking_graph`` are all real completed tool
    calls on this stream — present so their exclusion is a decision, not an
    accident of the fixture — but none is in
    ``agenteats.policy.COVERED_ACTIONS``."""
    events = simulate_dinner_rush(run_id="run_contract_controlled_actions").events()
    completed_tools = {
        event.payload.get("tool") for event in events if event.type == "agent.tool_call_completed"
    }
    uncontrolled_tools_present = completed_tools - COVERED_ACTIONS
    assert uncontrolled_tools_present, "fixture must exercise at least one non-controlled tool"

    actions = controlled_actions(events)

    assert [event.payload["tool"] for event in actions] == [
        "db.terminate_backend",
        "db.terminate_backend",
        "db.set_idle_timeout",
    ]
    assert all(event.type == "agent.tool_call_completed" for event in actions)
    assert all(event.payload["tool"] in COVERED_ACTIONS for event in actions)
    sequences = [event.sequence for event in actions]
    assert sequences == sorted(sequences)
    action_tools = {event.payload["tool"] for event in actions}
    assert uncontrolled_tools_present.isdisjoint(action_tools)


def test_sequence_refs_returns_locators_only_for_the_requested_types() -> None:
    events = simulate_dinner_rush(run_id="run_contract_sequence_refs").events()

    refs = sequence_refs(events, "db.lock_snapshot")

    assert refs == ("sequence:138", "sequence:201", "sequence:279")


def test_sequence_refs_returns_nothing_for_a_type_not_requested() -> None:
    events = simulate_dinner_rush(run_id="run_contract_sequence_refs_absent").events()

    refs = sequence_refs(events, "db.lock_snapshot")

    assert "sequence:191" not in refs and "sequence:276" not in refs
    assert sequence_refs(events, "eval.regression_detected") == ()


def test_sequence_refs_combines_multiple_requested_types_in_stream_order() -> None:
    events = simulate_dinner_rush(run_id="run_contract_sequence_refs_combined").events()

    refs = sequence_refs(events, "db.lock_snapshot", "eval.run_completed")

    assert refs == (
        "sequence:138",
        "sequence:191",
        "sequence:201",
        "sequence:276",
        "sequence:279",
    )


def test_discriminates_reports_no_baseline_when_the_baseline_segment_is_missing() -> None:
    """The predicate is never invoked — the guard short-circuits before it, so
    its identity does not matter here; ``_always_pass`` is reused only to avoid
    inventing a fourth throwaway predicate."""
    events = simulate_dinner_rush(run_id="run_contract_no_baseline").events()
    events_missing_baseline = _without_run_completed(events, "eval_baseline_1")
    assert "baseline" not in run_segments(events_missing_baseline)

    ok, reason = discriminates(_always_pass, events_missing_baseline)

    assert ok is False
    assert reason == "the captured run carries no baseline segment to fail"


def test_discriminates_reports_no_skilled_when_the_skilled_segment_is_missing() -> None:
    events = simulate_dinner_rush(run_id="run_contract_no_skilled").events()
    events_missing_skilled = _without_run_completed(events, "eval_skilled_1")
    remaining_segments = run_segments(events_missing_skilled)
    assert "baseline" in remaining_segments
    assert "skilled" not in remaining_segments
    assert "skilled-regression" not in remaining_segments

    ok, reason = discriminates(_always_pass, events_missing_skilled)

    assert ok is False
    assert reason == "the captured run carries no skilled segment to pass"


def test_the_four_discrimination_outcomes_produce_distinct_reasons() -> None:
    """A participant must be able to tell a structurally broken fixture (no
    baseline segment; no skilled segment) apart from an evaluator that is too
    lenient (passed the baseline) or too strict (failed the skilled run) — all
    four reasons discriminates() can return must read differently from each
    other."""
    events = simulate_dinner_rush(run_id="run_contract_four_reasons").events()
    events_missing_baseline = _without_run_completed(events, "eval_baseline_1")
    events_missing_skilled = _without_run_completed(events, "eval_skilled_1")

    _, no_baseline_segment = discriminates(_always_pass, events_missing_baseline)
    _, no_skilled_segment = discriminates(_always_pass, events_missing_skilled)
    _, too_lenient = discriminates(_always_pass, events)
    _, too_strict = discriminates(_always_fail, events)

    reasons = [no_baseline_segment, no_skilled_segment, too_lenient, too_strict]
    assert len(set(reasons)) == len(reasons)


def test_discriminates_falls_back_to_the_regression_segment_when_skilled_is_absent() -> None:
    """``simulate_super_bowl_regression``'s stream never emits a "skilled"
    run_kind — only "baseline" and "skilled-regression" — confirmed here
    directly by inspecting ``run_segments`` rather than assumed. That means this
    real, unmodified stream already lacks "skilled", so no synthetic filtering
    is needed to exercise the
    ``segments.get("skilled") or segments.get("skilled-regression")`` fallback:
    a spy predicate proves the branch that runs is handed the regression
    segment's own events, not an empty list or the wrong segment."""
    events = simulate_super_bowl_regression(run_id="run_contract_regression_fallback").events()
    segments = run_segments(events)
    assert set(segments) == {"baseline", "skilled-regression"}

    received: list[list[AgentEatsEvent]] = []

    def _records_which_segment_it_saw(segment: list[AgentEatsEvent]) -> EvaluatorVerdict:
        received.append(segment)
        return EvaluatorVerdict(passed=len(received) > 1, detail=f"call {len(received)}")

    ok, reason = discriminates(_records_which_segment_it_saw, events)

    assert ok is True, reason
    assert len(received) == 2
    assert received[1] == segments["skilled-regression"]
