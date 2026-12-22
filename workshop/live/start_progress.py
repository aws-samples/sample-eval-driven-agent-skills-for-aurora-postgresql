"""What a run's Start incident has done and observed so far, for the app to show while it runs.

``inject`` records each stage as it begins and ends. While it waits for the incident, it
records each of the lab's own incident conditions with what it last observed and whether it
holds: ``None`` until a reading exists, so nothing reads as met before it was seen. The record
lives in the run's ``state.json`` under ``start_progress``; the caller persists the state after
each change. It never decides whether the incident is established, which stays the lab's own
rule, and ``conclude`` only copies that decision.

Shape::

    {"stages": [{"id", "started_at", "finished_at", "limit_seconds",
                 "observed": {name: scalar}, "conditions": [{"id", "met", "observed"}]}],
     "observed_at": str | None, "outcome": None | "established" | "not_established"}
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

KEY = "start_progress"
OUTCOMES = ("established", "not_established")
#: A value an observation may hold: what the app shows as a number, a word or a yes/no.
Scalar = int | float | bool | str | None
Condition = tuple[bool | None, Mapping[str, Scalar]]


def _record(state: dict[str, Any]) -> dict[str, Any]:
    return state.setdefault(KEY, {"stages": [], "observed_at": None, "outcome": None})


def _stage(state: dict[str, Any], stage: str) -> dict[str, Any]:
    for item in _record(state)["stages"]:
        if item["id"] == stage:
            return item
    raise KeyError(f"Start incident stage {stage!r} has not begun")


def begin(state: dict[str, Any], stage: str, at: str, *, limit_seconds: int | None = None) -> None:
    """Record that ``stage`` began at ``at``; a stage that waits has its time limit.

    The first stage after an outcome is a retry, which starts a record of its own: stages are
    found by name, so an earlier attempt's would take the retry's readings and its outcome.
    """
    if _record(state)["outcome"] is not None:
        del state[KEY]
    record = _record(state)
    record["stages"].append(
        {
            "id": stage,
            "started_at": at,
            "finished_at": None,
            "limit_seconds": limit_seconds,
            "observed": {},
            "conditions": [],
        }
    )
    record["observed_at"] = at


def finish(
    state: dict[str, Any], stage: str, at: str, observed: Mapping[str, Scalar] | None = None
) -> None:
    """Record that ``stage`` ended at ``at``, with what it observed."""
    item = _stage(state, stage)
    item["finished_at"] = at
    item["observed"] = {**item["observed"], **(observed or {})}
    _record(state)["observed_at"] = at


def watch(state: dict[str, Any], stage: str, at: str, conditions: Mapping[str, Condition]) -> None:
    """Record one reading of the incident's conditions while ``stage`` waits."""
    _stage(state, stage)["conditions"] = [
        {"id": name, "met": met, "observed": dict(observed)}
        for name, (met, observed) in conditions.items()
    ]
    _record(state)["observed_at"] = at


def extend(state: dict[str, Any], stage: str, seconds: int) -> None:
    """Give a waiting ``stage`` ``seconds`` more on its time limit: it measures again."""
    item = _stage(state, stage)
    item["limit_seconds"] = (item["limit_seconds"] or 0) + seconds


def conclude(state: dict[str, Any], stage: str, at: str, *, established: bool) -> None:
    """End the waiting stage with the lab's own decision."""
    finish(state, stage, at)
    _record(state)["outcome"] = OUTCOMES[0] if established else OUTCOMES[1]


def abandon(state: dict[str, Any], at: str) -> None:
    """End a Start incident that stopped without deciding: its open stage ends at ``at`` and the
    outcome is not established. A record that already has an outcome is left as it is."""
    record = state.get(KEY)
    if not record or record["outcome"] is not None:
        return
    for item in record["stages"]:
        if item["finished_at"] is None:
            item["finished_at"] = at
    record["outcome"] = OUTCOMES[1]
    record["observed_at"] = at
