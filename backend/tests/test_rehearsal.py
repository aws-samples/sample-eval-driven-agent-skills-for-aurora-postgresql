"""Tests for the facilitator rehearsal timing recorder.

Every test drives :class:`RehearsalRecorder` with injected wall-clock and
monotonic callables so nothing here depends on real time. Tests 3 and 4 carry
the ``NOT_RUN``-versus-measured-zero honesty guarantee and were flip-and-restore
verified against production mutations; the wrong-reason comment on each test
states the regression it exists to catch.

``test_repeated_module_marks_are_flagged_not_silently_first_span`` and
``test_budget_reachable_without_the_conditional_checkpoint_mark`` were added
in the review fix wave and are also flip-and-restore verified.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from workshop_backend.rehearsal import (
    MARKS,
    MarkRecord,
    RehearsalRecorder,
    UnknownMarkError,
    report,
)


def _clock_sequence(stamps: list[str]):
    values = iter(stamps)
    return lambda: next(values)


def _monotonic_sequence(readings: list[float]):
    values = iter(readings)
    return lambda: next(values)


def _make_recorder(
    tmp_path: Path, *, stamps: list[str], readings: list[float]
) -> RehearsalRecorder:
    return RehearsalRecorder(
        tmp_path / "rehearsal.jsonl",
        clock=_clock_sequence(stamps),
        monotonic_clock=_monotonic_sequence(readings),
    )


def test_unknown_mark_is_rejected(tmp_path):
    # Must fail if a typo'd mark is recorded anyway, leaving a silent hole in
    # the timing report.
    recorder = _make_recorder(tmp_path, stamps=["2026-08-23T10:00:00.000Z"], readings=[0.0])
    with pytest.raises(UnknownMarkError):
        recorder.mark("module_stared")
    assert recorder.read_all() == []


def test_durations_derive_from_injected_clock_not_wall_time(tmp_path):
    # Must fail if the recorder reads the real clock, making the test flaky
    # and the report unreproducible.
    recorder = _make_recorder(
        tmp_path,
        stamps=["2026-08-23T10:00:00.000Z", "2026-08-23T10:00:00.000Z"],
        readings=[100.0, 137.5],
    )
    recorder.mark("module_started")
    recorder.mark("task_started")
    records = recorder.read_all()

    result = report(records)
    interval = result["intervals"][0]
    assert interval["elapsed_seconds"] == pytest.approx(37.5)


def test_missing_mark_renders_not_run_never_zero(tmp_path):
    # Must fail if a missing mark renders as 0:00, fabricating a measurement
    # nobody took.
    recorder = _make_recorder(
        tmp_path,
        stamps=["2026-08-23T10:00:00.000Z"],
        readings=[0.0],
    )
    recorder.mark("module_started")
    records = recorder.read_all()

    result = report(records)
    assert result["marks"]["capstone_completed"]["status"] == "NOT_RUN"
    assert result["marks"]["capstone_completed"]["occurrences"] == []
    assert result["modules"]["capstone"]["status"] == "NOT_RUN"
    assert result["modules"]["capstone"]["elapsed_seconds"] is None


def test_not_run_is_distinct_from_a_measured_zero(tmp_path):
    # Must fail if absent and zero collapse to the same rendering, which is
    # how NOT_RUN silently becomes PASS.
    recorder = _make_recorder(
        tmp_path,
        stamps=["2026-08-23T10:00:00.000Z", "2026-08-23T10:00:00.000Z"],
        readings=[50.0, 50.0],
    )
    recorder.mark("task_started")
    recorder.mark("task_completed")
    records = recorder.read_all()

    result = report(records)
    task_module = result["modules"]["task"]
    assert task_module["status"] == "MEASURED"
    assert task_module["elapsed_seconds"] == 0.0

    capstone_module = result["modules"]["capstone"]
    assert capstone_module["status"] == "NOT_RUN"
    assert capstone_module["elapsed_seconds"] is None

    # The two must never render identically: one is a real 0.0, the other has
    # no numeric value at all.
    assert task_module["elapsed_seconds"] != capstone_module["elapsed_seconds"] or (
        task_module["status"] != capstone_module["status"]
    )
    assert task_module["status"] != "NOT_RUN"


def test_total_sums_measured_intervals_only(tmp_path):
    # Must fail if the total is computed over absent marks, understating the
    # real elapsed time.
    recorder = _make_recorder(
        tmp_path,
        stamps=[
            "2026-08-23T10:00:00.000Z",
            "2026-08-23T10:00:10.000Z",
            "2026-08-23T10:00:30.000Z",
        ],
        readings=[0.0, 10.0, 30.0],
    )
    recorder.mark("module_started")
    recorder.mark("task_started")
    recorder.mark("task_completed")
    records = recorder.read_all()

    result = report(records)
    assert result["total"]["status"] == "MEASURED"
    assert result["total"]["elapsed_seconds"] == pytest.approx(30.0)
    # Only three of the ten marks were ever recorded; the budget comparison
    # must not pretend the rest happened in zero time.
    assert result["budget"]["status"] == "NOT_RUN"
    assert result["budget"]["elapsed_minutes"] is None


def test_vocabulary_is_closed_and_ordered():
    # Must fail if a mark is added or renamed without the facilitator doc and
    # the report being updated together.
    assert MARKS == (
        "module_started",
        "task_started",
        "task_completed",
        "checkpoint_loaded",
        "live_evidence_started",
        "live_evidence_completed",
        "publish_started",
        "publish_completed",
        "capstone_started",
        "capstone_completed",
    )


def test_round_trip_write_then_read_produces_an_identical_report(tmp_path):
    # Must fail if JSONL serialization loses the monotonic reading, so
    # durations silently become wall-clock differences.
    stamps = [f"2026-08-23T10:00:{i:02d}.000Z" for i in range(len(MARKS))]
    readings = [float(i) * 3.25 for i in range(len(MARKS))]
    recorder = _make_recorder(tmp_path, stamps=stamps, readings=readings)

    written = [recorder.mark(name, label=f"label-{name}", note=f"note-{name}") for name in MARKS]
    original_report = report(written)

    read_back = recorder.read_all()
    round_tripped_report = report(read_back)

    assert round_tripped_report == original_report
    assert round_tripped_report["total"]["elapsed_seconds"] == pytest.approx(
        readings[-1] - readings[0]
    )


def test_recorder_rejects_unknown_mark_before_touching_the_file(tmp_path):
    """Extra: an unknown mark never consumes a clock reading or an append."""
    jsonl_path = tmp_path / "rehearsal.jsonl"
    calls: list[str] = []
    recorder = RehearsalRecorder(
        jsonl_path,
        clock=lambda: calls.append("clock") or "irrelevant",
        monotonic_clock=lambda: calls.append("monotonic") or 0.0,
    )
    with pytest.raises(UnknownMarkError):
        recorder.mark("not_a_real_mark")
    assert calls == []
    assert not jsonl_path.exists()


def test_mark_record_to_dict_and_from_dict_round_trip():
    """Extra: the serialization helpers used by the JSONL layer are exact."""
    record = MarkRecord(
        mark="task_started",
        observed_at="2026-08-23T10:00:00.000Z",
        monotonic_s=12.5,
        label="Scenario 2",
        note="re-run after skill edit",
    )
    restored = MarkRecord.from_dict(json.loads(json.dumps(record.to_dict())))
    assert restored == record


def test_repeated_module_marks_are_flagged_not_silently_first_span(tmp_path):
    # Must fail if a module timed twice (per the facilitator doc's own
    # per-scenario repeat instruction) derives its duration from only the
    # first start/end pair, silently discarding the second scenario's span.
    recorder = _make_recorder(
        tmp_path,
        stamps=[f"2026-08-23T10:00:{i:02d}.000Z" for i in range(4)],
        readings=[0.0, 5.0, 100.0, 108.0],
    )
    recorder.mark("task_started", label="Scenario 1")
    recorder.mark("task_completed", label="Scenario 1")
    recorder.mark("task_started", label="Scenario 2")
    recorder.mark("task_completed", label="Scenario 2")
    records = recorder.read_all()

    result = report(records)
    task_module = result["modules"]["task"]
    assert task_module["status"] == "REPEATED"
    assert task_module["elapsed_seconds"] is None
    assert task_module["start_count"] == 2
    assert task_module["end_count"] == 2
    # The real per-scenario spans still live in intervals, never lost.
    assert result["intervals"][0]["elapsed_seconds"] == pytest.approx(5.0)
    assert result["intervals"][2]["elapsed_seconds"] == pytest.approx(8.0)


def test_out_of_order_marks_are_anomalous_not_a_negative_measurement(tmp_path):
    # Must fail if a negative duration (the end mark recorded before its
    # start mark) renders as MEASURED, presenting a facilitator's mis-ordered
    # marks as a real timing measurement.
    recorder = _make_recorder(
        tmp_path,
        stamps=["2026-08-23T10:00:00.000Z", "2026-08-23T10:00:05.000Z"],
        readings=[10.0, 50.0],
    )
    recorder.mark("task_completed")  # recorded first, chronologically earlier
    recorder.mark("task_started")  # recorded second, chronologically later
    records = recorder.read_all()

    result = report(records)
    task_module = result["modules"]["task"]
    assert task_module["status"] == "ANOMALOUS"
    assert task_module["elapsed_seconds"] is None
    assert task_module["start_count"] == 1
    assert task_module["end_count"] == 1


def test_budget_reachable_without_the_conditional_checkpoint_mark(tmp_path):
    # Must fail if checkpoint_loaded is required for a budget verdict, making
    # a genuine end-to-end rehearsal that never needed the checkpoint
    # fallback unable to ever produce a budget verdict at all.
    names = [name for name in MARKS if name != "checkpoint_loaded"]
    stamps = [f"2026-08-23T10:{i:02d}:00.000Z" for i in range(len(names))]
    readings = [float(i) * 600.0 for i in range(len(names))]
    recorder = _make_recorder(tmp_path, stamps=stamps, readings=readings)
    for name in names:
        recorder.mark(name)
    records = recorder.read_all()

    result = report(records)
    assert result["marks"]["checkpoint_loaded"]["status"] == "NOT_RUN"
    assert result["budget"]["status"] in ("UNDER_BUDGET", "OVER_BUDGET")
    assert result["budget"]["elapsed_minutes"] is not None


def test_budget_stays_not_run_when_a_required_mark_is_missing(tmp_path):
    # Must fail if excluding the conditional checkpoint mark from the
    # completeness check accidentally also excludes a required mark,
    # letting a budget verdict render from a genuinely incomplete rehearsal.
    names = [name for name in MARKS if name not in ("checkpoint_loaded", "capstone_completed")]
    stamps = [f"2026-08-23T10:{i:02d}:00.000Z" for i in range(len(names))]
    readings = [float(i) * 600.0 for i in range(len(names))]
    recorder = _make_recorder(tmp_path, stamps=stamps, readings=readings)
    for name in names:
        recorder.mark(name)
    records = recorder.read_all()

    result = report(records)
    assert result["marks"]["capstone_completed"]["status"] == "NOT_RUN"
    assert result["budget"]["status"] == "NOT_RUN"
    assert result["budget"]["elapsed_minutes"] is None
