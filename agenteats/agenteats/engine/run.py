"""One scenario run: the state machine bound to the append-only log.

``fire()`` is the only way to move the lifecycle, and it appends the matching
``scenario.*`` event in the same call — so a transition with no explaining
event cannot exist (``docs/04`` §Principle). ``record()`` carries everything
else on the stream and refuses ``scenario.*`` types so telemetry can never fake
a transition the machine did not make.
"""

from __future__ import annotations

from typing import Any

from agenteats.engine.state_machine import ScenarioStateMachine
from agenteats.events.envelope import AgentEatsEvent
from agenteats.events.log import EventLog
from agenteats.events.vocabulary import SCENARIO_EVENTS

#: ``trigger -> scenario.* event type``. One entry per transition in
#: ``docs/01`` §5; ``scenario.ready`` is emitted at run start, not by a trigger.
EVENT_BY_TRIGGER: dict[str, str] = {
    "fire_fault": "scenario.fault_fired",
    "start_baseline": "scenario.baseline_started",
    "baseline_complete": "scenario.baseline_failed",
    "open_skill_lab": "scenario.skill_authoring_started",
    "run_skill": "scenario.skill_run_started",
    "remediation_started": "scenario.recovery_started",
    "validation_passed": "scenario.verified",
    "reset": "scenario.reset",
}

#: Transitions worth a red banner. Everything else on the lifecycle is the
#: workshop working as intended.
_SEVERITY_BY_TRIGGER: dict[str, str] = {
    "fire_fault": "critical",
    "baseline_complete": "critical",
}


class ScenarioRun:
    """A single scoped run of one scenario.

    ``actor_version`` and ``skill_version`` land in every event's payload so
    pass^k and regression comparisons can always tell two runs apart
    (``docs/03`` §Run scoping). ``scenario_time_ms`` must be monotonic: the
    stream is ordered on the one axis replay scrubs.

    ``census_scope_fingerprint``, when given, lands once on the initial
    ``scenario.ready`` event -- the artifact identity (content hash plus
    declared schema version and scope) that produced this run, so a 0/3 and
    a 3/3 result can be traced back to which participant artifact caused it.
    """

    def __init__(
        self,
        *,
        log: EventLog,
        scenario_id: str,
        incident_id: str,
        run_id: str,
        actor_version: str,
        skill_version: str | None = None,
        census_scope_fingerprint: dict[str, Any] | None = None,
    ):
        self._log = log
        self.scenario_id = scenario_id
        self.incident_id = incident_id
        self.run_id = run_id
        self.actor_version = actor_version
        self.skill_version = skill_version
        self.census_scope_fingerprint = census_scope_fingerprint
        self._machine = ScenarioStateMachine()
        self._last_time_ms = 0
        ready_payload = (
            {"census_scope_fingerprint": census_scope_fingerprint}
            if census_scope_fingerprint is not None
            else {}
        )
        self._append(
            scenario_time_ms=0,
            source="scenario-engine",
            type="scenario.ready",
            severity="info",
            correlation=None,
            payload=ready_payload,
        )

    @property
    def state(self) -> str:
        return self._machine.state

    def fire(
        self,
        trigger: str,
        *,
        scenario_time_ms: int,
        payload: dict[str, Any] | None = None,
    ) -> AgentEatsEvent:
        """Apply one lifecycle trigger and append its ``scenario.*`` event."""
        event_type = EVENT_BY_TRIGGER.get(trigger)
        if event_type is None:
            raise ValueError(
                f"unknown trigger {trigger!r}; expected one of {sorted(EVENT_BY_TRIGGER)}"
            )
        # Validate the transition before touching the log: a rejected trigger
        # must leave no trace on the stream.
        self._machine.fire(trigger)
        return self._append(
            scenario_time_ms=scenario_time_ms,
            source="scenario-engine",
            type=event_type,
            severity=_SEVERITY_BY_TRIGGER.get(trigger, "info"),
            correlation=None,
            payload=payload or {},
        )

    def record(
        self,
        *,
        scenario_time_ms: int,
        source: str,
        type: str,
        severity: str,
        provenance: str = "replay",
        correlation: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> AgentEatsEvent:
        """Append one telemetry event. ``scenario.*`` types must go via ``fire()``."""
        if type in SCENARIO_EVENTS:
            raise ValueError(
                f"{type!r} is a lifecycle event and must be emitted by fire(), "
                "so the state machine validates the transition it claims"
            )
        return self._append(
            scenario_time_ms=scenario_time_ms,
            source=source,
            type=type,
            severity=severity,
            provenance=provenance,
            correlation=correlation,
            payload=payload or {},
        )

    def events(self) -> list[AgentEatsEvent]:
        return self._log.events(self.run_id)

    def _append(
        self,
        *,
        scenario_time_ms: int,
        source: str,
        type: str,
        severity: str,
        provenance: str = "replay",
        correlation: dict[str, Any] | None,
        payload: dict[str, Any],
    ) -> AgentEatsEvent:
        if scenario_time_ms < self._last_time_ms:
            raise ValueError(
                f"scenario_time_ms moved backwards: {scenario_time_ms} after "
                f"{self._last_time_ms}; one scenario clock orders the stream"
            )
        event = self._log.record(
            scenario_id=self.scenario_id,
            incident_id=self.incident_id,
            run_id=self.run_id,
            scenario_time_ms=scenario_time_ms,
            source=source,
            type=type,
            severity=severity,
            provenance=provenance,
            correlation=correlation,
            payload={
                **payload,
                "actor_version": self.actor_version,
                "skill_version": self.skill_version,
            },
        )
        self._last_time_ms = scenario_time_ms
        return event
