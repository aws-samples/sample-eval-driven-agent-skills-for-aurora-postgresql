"""Plays a scripted timeline into a run.

A script is data — an ordered list of :class:`Step` — and this module is the
only thing that turns it into events. Lifecycle steps go through
``ScenarioRun.fire`` so the state machine validates every transition the script
claims: a script that misorders the arc fails at play time, not in the UI.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from agenteats.engine.run import ScenarioRun


@dataclass(frozen=True)
class Step:
    """One scripted moment: either a lifecycle trigger or a telemetry event."""

    t: int
    trigger: str | None = None
    source: str = "scenario-engine"
    type: str = ""
    severity: str = "info"
    correlation: dict[str, Any] = field(default_factory=dict)
    payload: dict[str, Any] = field(default_factory=dict)


def play(run: ScenarioRun, steps: tuple[Step, ...]) -> ScenarioRun:
    """Append every step to ``run`` in order and return it."""
    for step in steps:
        if step.trigger is not None:
            run.fire(step.trigger, scenario_time_ms=step.t, payload=step.payload)
        else:
            run.record(
                scenario_time_ms=step.t,
                source=step.source,
                type=step.type,
                severity=step.severity,
                correlation=step.correlation,
                payload=step.payload,
            )
    return run
