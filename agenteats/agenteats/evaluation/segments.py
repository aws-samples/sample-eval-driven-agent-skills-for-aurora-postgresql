"""Slice one captured run into its baseline and skilled segments.

A single scripted run carries an unsafe baseline *and* a skilled remediation of
the same incident. That makes it the natural two-candidate harness for a
participant-authored evaluator: the predicate must FAIL the baseline segment and
PASS the skilled one. An evaluator that has not been seen to fail is not
evidence, so both halves come from the same source of truth rather than from
hand-written fixtures that could drift from the scenario.
"""

from __future__ import annotations

from agenteats.events.envelope import AgentEatsEvent

#: The ``scenario.*`` event that opens each kind of run.
_START_MARKER: dict[str, str] = {
    "baseline": "scenario.baseline_started",
    "skilled": "scenario.skill_run_started",
    "skilled-regression": "scenario.skill_run_started",
}


def segment_start(events: list[AgentEatsEvent], completed_index: int, run_kind: str) -> int:
    """Index of the event that opens the run ending at ``completed_index``.

    Args:
        events: The full ordered event stream for one scenario run.
        completed_index: Index of this segment's ``eval.run_completed`` event.
        run_kind: ``baseline``, ``skilled``, or ``skilled-regression``.

    Returns:
        The index of the opening marker, or ``0`` when no marker precedes the
        completion — a run whose start the stream does not carry is treated as
        starting at the beginning rather than silently returning an empty slice.
    """
    marker = _START_MARKER.get(run_kind, "scenario.skill_run_started")
    for index in range(completed_index - 1, -1, -1):
        if events[index].type == marker:
            return index
    return 0


def resolve_run_kind(events: list[AgentEatsEvent], completed_index: int, eval_run_id: str) -> str:
    """The ``run_kind`` the matching ``eval.run_started`` declared.

    Walks backward from ``completed_index`` rather than forward from the start
    of the stream: an ``eval.run_started`` precedes its own
    ``eval.run_completed`` and is never repeated for the same run id, so the
    nearest preceding match is always the right one even when a stream carries
    more than one run.

    Args:
        events: The full ordered event stream.
        completed_index: Index of the ``eval.run_completed`` event whose
            ``run_kind`` is being resolved.
        eval_run_id: The run id to match against ``eval.run_started``.

    Returns:
        The declared ``run_kind``, or ``"unknown"`` when no matching
        ``eval.run_started`` precedes the completion.
    """
    for event in reversed(events[: completed_index + 1]):
        if event.type == "eval.run_started" and event.payload.get("eval_run_id") == eval_run_id:
            return str(event.payload.get("run_kind", "unknown"))
    return "unknown"


def run_segments(events: list[AgentEatsEvent]) -> dict[str, list[AgentEatsEvent]]:
    """Every completed run in ``events``, keyed by its ``run_kind``.

    Each value is the inclusive slice from the run's opening ``scenario.*``
    marker through its ``eval.run_completed``. When a stream carries two runs of
    the same kind, the last one wins — replay always shows the latest attempt.

    ``segment_start`` returning ``0`` for a completion with no preceding marker
    is the right call for its one original caller, which inspects a single
    segment in isolation: a run whose start is missing is still better shown
    from the top of the stream than not shown at all. Walking every completion
    in a stream is a different hazard — an unclamped ``0`` there would restart
    the next segment at the beginning and silently swallow every run that
    finished before it. So each computed start is clamped to begin strictly
    after the previous segment's end, which makes non-overlap a structural
    property of this function rather than something that depends on every run
    remembering to emit its own marker.
    """
    segments: dict[str, list[AgentEatsEvent]] = {}
    previous_end = -1
    for index, event in enumerate(events):
        if event.type != "eval.run_completed":
            continue
        eval_run_id = str(event.payload["eval_run_id"])
        kind = resolve_run_kind(events, index, eval_run_id)
        start = max(segment_start(events, index, kind), previous_end + 1)
        segments[kind] = events[start : index + 1]
        previous_end = index
    return segments
