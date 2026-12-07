"""The append-only run log.

``docs/04`` §Replay: "Store events append-only by ``(run_id, sequence)``" and
``stateAt(t) = reduce(events where scenario_time_ms <= t)``. The log owns
sequence assignment so no producer can get the total order wrong.
"""

from __future__ import annotations

import pytest
from agenteats.events import EventLog


def _log() -> EventLog:
    """A log with a fixed clock, so ``observed_at`` is deterministic in tests."""
    return EventLog(clock=lambda: "2026-08-18T23:42:19.612Z")


def _record(log: EventLog, run_id: str, scenario_time_ms: int, **overrides: object) -> object:
    """Record one scenario-engine event on ``run_id`` at a scenario time."""
    fields: dict[str, object] = {
        "scenario_id": "dinner-rush",
        "incident_id": "ae-dinner-002",
        "run_id": run_id,
        "scenario_time_ms": scenario_time_ms,
        "source": "scenario-engine",
        "type": "scenario.ready",
        "severity": "info",
    }
    fields.update(overrides)
    return log.record(**fields)  # type: ignore[arg-type]


def test_record_assigns_a_monotonic_sequence_within_a_run() -> None:
    log = _log()

    first = log.record(
        scenario_id="dinner-rush",
        incident_id="ae-dinner-002",
        run_id="run-baseline-01",
        scenario_time_ms=0,
        source="scenario-engine",
        type="scenario.ready",
        severity="info",
    )
    second = log.record(
        scenario_id="dinner-rush",
        incident_id="ae-dinner-002",
        run_id="run-baseline-01",
        scenario_time_ms=1_000,
        source="scenario-engine",
        type="scenario.fault_fired",
        severity="critical",
    )

    assert (first.sequence, second.sequence) == (0, 1)


def test_sequences_are_scoped_per_run() -> None:
    """A regression guard on run isolation, not a new behavior.

    The baseline run and the skilled run of the same incident are separate
    ``run_id``s replayed independently, so each must own its total order. A
    shared counter would make the skilled run's scrubber start mid-timeline.
    """
    log = _log()

    baseline = _record(log, "run-baseline-01", 0)
    skilled = _record(log, "run-skilled-01", 0)

    assert (baseline.sequence, skilled.sequence) == (0, 0)  # type: ignore[attr-defined]


def test_events_come_back_in_sequence_order() -> None:
    log = _log()
    _record(log, "run-baseline-01", 0, type="scenario.ready")
    _record(log, "run-baseline-01", 1_000, type="scenario.fault_fired", severity="critical")
    _record(log, "run-baseline-01", 2_000, type="scenario.baseline_started")

    assert [e.type for e in log.events("run-baseline-01")] == [
        "scenario.ready",
        "scenario.fault_fired",
        "scenario.baseline_started",
    ]


def test_events_for_an_unknown_run_is_empty() -> None:
    """An unstarted run is empty, not an error — the UI mounts before a run exists."""
    assert _log().events("run-that-never-ran") == []


def test_up_to_returns_the_replay_prefix() -> None:
    """``stateAt(t)`` reduces only events at or before the scrubber position."""
    log = _log()
    _record(log, "run-baseline-01", 0, type="scenario.ready")
    _record(log, "run-baseline-01", 60_000, type="scenario.fault_fired", severity="critical")
    _record(log, "run-baseline-01", 120_000, type="scenario.baseline_started")

    assert [e.scenario_time_ms for e in log.up_to("run-baseline-01", 60_000)] == [0, 60_000]


def test_up_to_is_inclusive_of_the_boundary() -> None:
    """The moment the fault fires must be visible when scrubbed to exactly it.

    ``docs/00`` §10 requires stopping at "the exact moment the baseline went
    wrong"; an exclusive bound would hide that event at its own timestamp.
    """
    log = _log()
    _record(log, "run-baseline-01", 60_000, type="scenario.fault_fired", severity="critical")

    assert len(log.up_to("run-baseline-01", 60_000)) == 1


def test_reading_the_log_cannot_mutate_it() -> None:
    """The log is append-only, so a reader gets a copy it cannot corrupt."""
    log = _log()
    _record(log, "run-baseline-01", 0)

    log.events("run-baseline-01").clear()

    assert len(log.events("run-baseline-01")) == 1


def test_a_rejected_event_does_not_consume_a_sequence_number() -> None:
    """Validation runs before the append, so a bad producer cannot leave a hole.

    A gap in the sequence is indistinguishable from a dropped event, which would
    make the Trajectory evaluator unable to prove an ordering invariant.
    """
    log = _log()
    _record(log, "run-baseline-01", 0)

    with pytest.raises(ValueError, match="datadog"):
        _record(log, "run-baseline-01", 1_000, source="datadog")

    assert _record(log, "run-baseline-01", 2_000).sequence == 1  # type: ignore[attr-defined]
