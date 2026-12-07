"""Facilitator rehearsal timing recorder for the workshop dry run.

Dry-run timing is a remaining release risk for this workshop: the budget is
120 minutes, it spans three AgentEats events, and no timing instrumentation existed before this
module. This module does not measure anything by itself and must never be mistaken for
automatic instrumentation: **all ten marks below are facilitator-emitted**.
A human runs the CLI (or calls :class:`RehearsalRecorder` directly) at each
boundary while a real dry run is underway. Nothing here hooks into the
backend request path, the scenario runner, or ``scripts/load-checkpoint.sh``
to emit a mark automatically. In particular, ``checkpoint_loaded`` is a
plausible future auto-emission point from ``scripts/load-checkpoint.sh``, but
that script is owned by another workstream this pass and is not touched or
wired here — see ``docs/storefront-mechanisms.md`` for that follow-up.

The clock is injectable exactly as ``agenteats/agenteats/events/log.py``
injects one for :class:`~agenteats.events.log.EventLog`: production code calls
``datetime.now(UTC)`` and :func:`time.monotonic` through a default, and tests
supply deterministic callables so recorded durations never depend on real
wall time.

Closed vocabulary
------------------

Exactly ten mark names are recognized, in this order:

``module_started``, ``task_started``, ``task_completed``, ``checkpoint_loaded``,
``live_evidence_started``, ``live_evidence_completed``, ``publish_started``,
``publish_completed``, ``capstone_started``, ``capstone_completed``.

An unrecorded mark is a fact, not a zero
-----------------------------------------

:func:`report` treats "this mark was never recorded" as a third state,
distinct from "this mark was recorded once, at the same monotonic reading as
its pair" (a genuine zero-length interval). The former renders as the literal
string ``"NOT_RUN"`` with no numeric value at all; the latter renders as a
real ``0.0`` next to the status ``"MEASURED"``. Collapsing those two cases
would let a module nobody timed silently read as a module that finished
instantly, which is exactly the fabricated measurement this instrumentation
exists to prevent.

A derived module duration (``report()["modules"]``) has two more possible
statuses beyond ``NOT_RUN`` and ``MEASURED``, each guarding against a
different way a number could misrepresent what happened:

* ``"REPEATED"`` — the start or end mark was recorded more than once (the
  facilitator doc instructs repeating ``task_started``/``task_completed``
  per scenario for finer granularity). Deriving one duration from only the
  first occurrence would silently discard every later span. Rather than
  guess how repeats pair up, ``elapsed_seconds`` is ``None`` and the reader
  is pointed at ``report()["intervals"]``, which reflects every recorded
  occurrence in the order it actually happened.
* ``"ANOMALOUS"`` — exactly one start and one end were recorded, but the end
  mark's monotonic reading precedes the start mark's (the facilitator marked
  ``task_completed`` before ``task_started``, for example). The naive
  subtraction is negative; rendering a negative span as ``"MEASURED"`` would
  be a misreport, so it is flagged instead, with ``elapsed_seconds`` ``None``.

Conditional marks
------------------

Nine of the ten marks are required for :func:`report`'s ``budget`` verdict.
``checkpoint_loaded`` (see :data:`CONDITIONAL_MARKS`) is the exception: it
only fires when a facilitator falls back to a saved checkpoint instead of
running a step live, so a genuine end-to-end rehearsal that never needed the
fallback must still be able to reach a budget verdict.
``docs/storefront-mechanisms.md`` documents this same mark as conditional; keep
the two in sync if the set of conditional marks ever changes.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from time import monotonic
from typing import Any

MARKS: tuple[str, ...] = (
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
"""The closed vocabulary, in the order a single dry-run pass emits them."""

# Each pair names a phase this recorder derives a duration for: the first mark
# opens the phase, the second closes it. They intentionally remain generic so
# the recorder can preserve repeated per-event marks without inventing a
# single duration for multiple events.
_MODULE_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("task", "task_started", "task_completed"),
    ("live_evidence", "live_evidence_started", "live_evidence_completed"),
    ("publish", "publish_started", "publish_completed"),
    ("capstone", "capstone_started", "capstone_completed"),
)

BUDGET_MINUTES = 120
"""The sibling Workshop Studio guide's session budget. A constant, never a
measurement: see docs/storefront-mechanisms.md for the source and its caveats."""

CONDITIONAL_MARKS: frozenset[str] = frozenset({"checkpoint_loaded"})
"""Marks that are legitimately absent from a genuine, complete rehearsal.

``checkpoint_loaded`` only fires when a facilitator falls back to a saved
checkpoint instead of running a step live; a rehearsal that never needed the
fallback is still a complete rehearsal. Every mark outside this set is
required before :func:`report` will render a ``budget`` verdict other than
``NOT_RUN``. Keep this set consistent with ``docs/storefront-mechanisms.md``."""

DEFAULT_JSONL_ENV = "WORKSHOP_REHEARSAL_LOG"
DEFAULT_JSONL_NAME = "rehearsal.jsonl"


class UnknownMarkError(ValueError):
    """Raised when a mark name is outside the closed ten-name vocabulary.

    Rejecting loudly is the point: a typo'd mark that silently landed would
    leave a hole in the timing report that nobody notices until the report is
    read and a phase that clearly ran shows ``NOT_RUN``.
    """


def _utc_now() -> str:
    """Wall-clock instant as ISO-8601 with a ``Z`` suffix, millisecond precision."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class MarkRecord:
    """One recorded mark: a name, a wall-clock stamp, and a monotonic reading.

    ``monotonic_s`` is what durations are computed from; ``observed_at`` is
    for a human reading the JSONL, never for arithmetic — wall clocks can jump
    (NTP, DST, sleep/resume) in a way a monotonic clock cannot.
    """

    mark: str
    observed_at: str
    monotonic_s: float
    label: str | None = None
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-safe dict, preserving ``monotonic_s`` exactly."""
        return {
            "mark": self.mark,
            "observed_at": self.observed_at,
            "monotonic_s": self.monotonic_s,
            "label": self.label,
            "note": self.note,
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> MarkRecord:
        """Deserialize one JSONL line back into a :class:`MarkRecord`."""
        return MarkRecord(
            mark=data["mark"],
            observed_at=data["observed_at"],
            monotonic_s=float(data["monotonic_s"]),
            label=data.get("label"),
            note=data.get("note"),
        )


class RehearsalRecorder:
    """Append-only JSONL recorder for the ten-mark rehearsal vocabulary.

    One JSON object per line, one line per mark. There is no update or
    delete: a rehearsal is a sequence of facts about when a facilitator
    pressed a key, and rewriting history would defeat the point of timing it.
    """

    def __init__(
        self,
        jsonl_path: Path,
        *,
        clock: Callable[[], str] | None = None,
        monotonic_clock: Callable[[], float] | None = None,
    ) -> None:
        self._path = jsonl_path
        self._clock = clock or _utc_now
        self._monotonic = monotonic_clock or monotonic

    def mark(
        self,
        name: str,
        *,
        label: str | None = None,
        note: str | None = None,
    ) -> MarkRecord:
        """Record one mark and append it to the JSONL file.

        Raises:
            UnknownMarkError: if ``name`` is outside the closed vocabulary.
                Validation happens before either clock is read, so a rejected
                mark never consumes a timestamp or touches the file.
        """
        if name not in MARKS:
            valid = ", ".join(MARKS)
            raise UnknownMarkError(f"{name!r} is not a recognized mark. Valid marks: {valid}")
        record = MarkRecord(
            mark=name,
            observed_at=self._clock(),
            monotonic_s=self._monotonic(),
            label=label,
            note=note,
        )
        self._append(record)
        return record

    def _append(self, record: MarkRecord) -> None:
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record.to_dict()) + "\n")

    def read_all(self) -> list[MarkRecord]:
        """Every mark recorded so far, in append order. Empty if the file is absent."""
        if not self._path.exists():
            return []
        records: list[MarkRecord] = []
        with self._path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                records.append(MarkRecord.from_dict(json.loads(line)))
        return records


def _mark_summary(records: Sequence[MarkRecord]) -> dict[str, dict[str, Any]]:
    """Per-canonical-mark occurrence list, with absent marks flagged NOT_RUN."""
    summary: dict[str, dict[str, Any]] = {}
    for name in MARKS:
        occurrences = [r for r in records if r.mark == name]
        summary[name] = {
            "status": "RECORDED" if occurrences else "NOT_RUN",
            "occurrences": [
                {
                    "observed_at": r.observed_at,
                    "monotonic_s": r.monotonic_s,
                    "label": r.label,
                    "note": r.note,
                }
                for r in occurrences
            ],
        }
    return summary


def _intervals(records: Sequence[MarkRecord]) -> list[dict[str, Any]]:
    """Elapsed time between each consecutive *recorded* pair, in append order.

    Only spans records that actually exist in the JSONL: a mark that was
    never recorded cannot open or close an interval here, so every entry in
    this list is a genuine measurement. Absence is reported separately, by
    :func:`_mark_summary`.
    """
    intervals: list[dict[str, Any]] = []
    for earlier, later in pairwise(records):
        intervals.append(
            {
                "from_mark": earlier.mark,
                "from_label": earlier.label,
                "to_mark": later.mark,
                "to_label": later.label,
                "status": "MEASURED",
                "elapsed_seconds": later.monotonic_s - earlier.monotonic_s,
            }
        )
    return intervals


def _module_span(
    start_occurrences: Sequence[dict[str, Any]],
    end_occurrences: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Classify one module's start/end occurrences into a status and duration.

    Four mutually exclusive outcomes:

    * ``NOT_RUN`` — the start or end mark (or both) was never recorded.
    * ``REPEATED`` — either mark was recorded more than once. Picking the
      first occurrence of each would silently discard every later span, so no
      single duration is derived; the reader is directed to ``intervals``.
    * ``ANOMALOUS`` — exactly one start and one end were recorded, but the end
      mark's monotonic reading precedes the start mark's (marks recorded out
      of order). A negative span is a facilitator mistake, never a real
      measurement.
    * ``MEASURED`` — exactly one start and one end, in the expected order.
    """
    start_count = len(start_occurrences)
    end_count = len(end_occurrences)
    if start_count == 0 or end_count == 0:
        return {
            "status": "NOT_RUN",
            "elapsed_seconds": None,
            "start_count": start_count,
            "end_count": end_count,
            "detail": None,
        }
    if start_count > 1 or end_count > 1:
        return {
            "status": "REPEATED",
            "elapsed_seconds": None,
            "start_count": start_count,
            "end_count": end_count,
            "detail": "recorded more than once; read every span from 'intervals' instead",
        }
    elapsed = end_occurrences[0]["monotonic_s"] - start_occurrences[0]["monotonic_s"]
    if elapsed < 0:
        return {
            "status": "ANOMALOUS",
            "elapsed_seconds": None,
            "start_count": start_count,
            "end_count": end_count,
            "detail": "end mark's monotonic reading precedes the start mark's",
        }
    return {
        "status": "MEASURED",
        "elapsed_seconds": elapsed,
        "start_count": start_count,
        "end_count": end_count,
        "detail": None,
    }


def _module_durations(mark_summary: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Derived phase durations for the four ``_started``/``_completed`` pairs."""
    modules: dict[str, dict[str, Any]] = {}
    for phase, start_mark, end_mark in _MODULE_PAIRS:
        span = _module_span(
            mark_summary[start_mark]["occurrences"],
            mark_summary[end_mark]["occurrences"],
        )
        modules[phase] = {"start_mark": start_mark, "end_mark": end_mark, **span}
    return modules


def _total(records: Sequence[MarkRecord], intervals: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The sum of measured intervals only — never a count over absent marks."""
    if len(records) < 2:
        return {"status": "NOT_RUN", "elapsed_seconds": None}
    elapsed = sum(interval["elapsed_seconds"] for interval in intervals)
    return {"status": "MEASURED", "elapsed_seconds": elapsed}


def _budget(mark_summary: dict[str, dict[str, Any]], total: dict[str, Any]) -> dict[str, Any]:
    """Compare the total against the 120-minute budget, but only once complete.

    A partial rehearsal's elapsed time is real, but comparing it against a
    120-minute budget for the *whole* rehearsal would imply a pass/fail
    verdict the data does not support. The comparison fires once every
    *required* mark has been recorded at least once — every mark except
    :data:`CONDITIONAL_MARKS`, which are legitimately absent from a genuine
    rehearsal that never needed them. This still never renders a verdict from
    absent required measurements.
    """
    required_marks = [name for name in MARKS if name not in CONDITIONAL_MARKS]
    complete = all(mark_summary[name]["status"] == "RECORDED" for name in required_marks)
    if not complete or total["status"] != "MEASURED":
        return {
            "budget_minutes": BUDGET_MINUTES,
            "elapsed_minutes": None,
            "remaining_minutes": None,
            "status": "NOT_RUN",
        }
    elapsed_minutes = total["elapsed_seconds"] / 60
    return {
        "budget_minutes": BUDGET_MINUTES,
        "elapsed_minutes": elapsed_minutes,
        "remaining_minutes": BUDGET_MINUTES - elapsed_minutes,
        "status": "OVER_BUDGET" if elapsed_minutes > BUDGET_MINUTES else "UNDER_BUDGET",
    }


def report(records: Sequence[MarkRecord]) -> dict[str, Any]:
    """Build the structured rehearsal summary from a sequence of marks.

    Pure: the same ``records`` always produce the same report, with no clock
    reads and no I/O. Returns a dict with four top-level sections:

    * ``marks`` — every canonical mark name, its ``RECORDED``/``NOT_RUN``
      status, and every occurrence recorded for it.
    * ``intervals`` — elapsed seconds between each consecutive pair of
      records as they were actually written, oldest first.
    * ``modules`` — derived durations for the ``task``, ``live_evidence``,
      ``publish``, and ``capstone`` start/complete phases.
    * ``total`` and ``budget`` — the sum of measured intervals, and that sum
      against the 120-minute budget once the full ten-mark vocabulary has
      been recorded at least once.
    """
    mark_summary = _mark_summary(records)
    intervals = _intervals(records)
    modules = _module_durations(mark_summary)
    total = _total(records, intervals)
    budget = _budget(mark_summary, total)
    return {
        "marks": mark_summary,
        "intervals": intervals,
        "modules": modules,
        "total": total,
        "budget": budget,
    }


def _default_jsonl_path() -> Path:
    return Path(os.environ.get(DEFAULT_JSONL_ENV, DEFAULT_JSONL_NAME))


def _cmd_mark(args: argparse.Namespace) -> int:
    recorder = RehearsalRecorder(Path(args.jsonl))
    try:
        record = recorder.mark(args.name, label=args.label, note=args.note)
    except UnknownMarkError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"recorded {record.mark} at {record.observed_at} (monotonic={record.monotonic_s:.3f})")
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    recorder = RehearsalRecorder(Path(args.jsonl))
    records = recorder.read_all()
    print(json.dumps(report(records), indent=2, sort_keys=True))
    return 0


def _cmd_marks(_args: argparse.Namespace) -> int:
    for name in MARKS:
        print(name)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="workshop_backend.rehearsal")
    default_jsonl = str(_default_jsonl_path())
    sub = parser.add_subparsers(dest="command", required=True)

    p_mark = sub.add_parser("mark", help="record one facilitator-emitted mark")
    p_mark.add_argument("name", choices=MARKS)
    p_mark.add_argument("--label", default=None, help="which task/phase this mark names")
    p_mark.add_argument("--note", default=None, help="free-text note")
    p_mark.add_argument("--jsonl", default=default_jsonl, help="rehearsal JSONL path")
    p_mark.set_defaults(func=_cmd_mark)

    p_report = sub.add_parser("report", help="print the structured rehearsal summary")
    p_report.add_argument("--jsonl", default=default_jsonl, help="rehearsal JSONL path")
    p_report.set_defaults(func=_cmd_report)

    p_marks = sub.add_parser("marks", help="print the closed mark vocabulary")
    p_marks.set_defaults(func=_cmd_marks)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point: ``python -m workshop_backend.rehearsal <command> ...``."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
