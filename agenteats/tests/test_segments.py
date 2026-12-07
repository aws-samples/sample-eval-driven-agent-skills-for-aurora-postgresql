"""One run carries both candidates the participant evaluators discriminate."""

from __future__ import annotations

from agenteats.evaluation.segments import run_segments, segment_start
from agenteats.scenarios.dinner_rush import simulate_dinner_rush
from agenteats.scenarios.super_bowl import simulate_super_bowl_regression


def test_a_friday_run_yields_a_baseline_and_a_skilled_segment() -> None:
    events = simulate_dinner_rush(run_id="run_segments_friday").events()

    segments = run_segments(events)

    assert set(segments) == {"baseline", "skilled"}
    for kind, segment in segments.items():
        assert segment, f"{kind} segment is empty"
        assert segment[-1].type == "eval.run_completed"


def test_segments_do_not_overlap_and_stay_in_sequence_order() -> None:
    events = simulate_dinner_rush(run_id="run_segments_order").events()

    segments = run_segments(events)
    baseline = segments["baseline"]
    skilled = segments["skilled"]

    assert baseline[-1].sequence < skilled[0].sequence
    for segment in (baseline, skilled):
        sequences = [event.sequence for event in segment]
        assert sequences == sorted(sequences)


def test_segment_start_finds_the_baseline_marker() -> None:
    events = simulate_dinner_rush(run_id="run_segments_marker").events()
    completed = next(
        index for index, event in enumerate(events) if event.type == "eval.run_completed"
    )

    start = segment_start(events, completed, "baseline")

    assert events[start].type == "scenario.baseline_started"


def test_a_super_bowl_regression_run_yields_a_segment_for_the_regression_kind() -> None:
    """``simulate_dinner_rush`` only ever emits ``baseline`` and ``skilled``; the
    Super Bowl regression scenario (``super_bowl.py``'s ``_regression_recovery``) is
    the one producer of an ``eval.run_started`` declaring ``run_kind ==
    "skilled-regression"``, confirmed by reading the scenario source rather than
    assumed. Without this test, ``_START_MARKER["skilled-regression"]`` is dead
    coverage — present in the mapping but never walked."""
    events = simulate_super_bowl_regression(run_id="run_segments_regression").events()

    segments = run_segments(events)

    assert "skilled-regression" in segments
    for kind, segment in segments.items():
        assert segment, f"{kind} segment is empty"
        assert segment[-1].type == "eval.run_completed"

    ordered = sorted(segments.values(), key=lambda segment: segment[0].sequence)
    previous_end_sequence: int | None = None
    for segment in ordered:
        sequences = [event.sequence for event in segment]
        assert sequences == sorted(sequences)
        if previous_end_sequence is not None:
            assert previous_end_sequence < sequences[0]
        previous_end_sequence = sequences[-1]


def test_run_segments_clamps_a_missing_start_marker_to_prevent_overlap() -> None:
    """``segment_start`` returns ``0`` when no opening marker precedes a completion
    (pinned by ``test_receipts.py`` — not changed here). That default is harmless
    for a single lookup, but ``run_segments`` walks every completion in a stream:
    unclamped, a missing marker would restart the next segment at index 0 and
    swallow the run that finished before it.

    A real simulator always emits its own marker, so this cannot be reproduced by
    simulating a scenario; the fixture below is synthetic by construction —
    filtering the ``skilled`` run's own start marker out of a captured dinner-rush
    stream is the only way to manufacture "completion with no preceding marker."
    """
    events = simulate_dinner_rush(run_id="run_segments_missing_marker").events()
    events_missing_skilled_marker = [
        event for event in events if event.type != "scenario.skill_run_started"
    ]

    segments = run_segments(events_missing_skilled_marker)
    baseline = segments["baseline"]
    skilled = segments["skilled"]

    assert baseline[-1].sequence < skilled[0].sequence
    for segment in (baseline, skilled):
        sequences = [event.sequence for event in segment]
        assert sequences == sorted(sequences)
