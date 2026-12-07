"""The event envelope is the wire contract every surface and replay depends on.

Field names and the value sets come from
``docs/04-TELEMETRY-EVENT-CONTRACT.md`` §Envelope in the DAT432 build package.
"""

from __future__ import annotations

import pytest
from agenteats.events import AgentEatsEvent
from agenteats.events.vocabulary import EVENT_TYPES


def _event(**overrides: object) -> AgentEatsEvent:
    """A valid event, with fields overridden per test."""
    fields: dict[str, object] = {
        "event_id": "evt_01H8Z3",
        "scenario_id": "dinner-rush",
        "incident_id": "ae-dinner-002",
        "run_id": "run-baseline-01",
        "sequence": 1042,
        "scenario_time_ms": 86_000,
        "observed_at": "2026-08-18T23:42:19.612Z",
        "source": "postgres",
        "type": "db.lock_snapshot",
        "severity": "info",
    }
    fields.update(overrides)
    return AgentEatsEvent(**fields)  # type: ignore[arg-type]


def test_event_serializes_every_envelope_field() -> None:
    event = AgentEatsEvent(
        event_id="evt_01H8Z3",
        scenario_id="dinner-rush",
        incident_id="ae-dinner-002",
        run_id="run-baseline-01",
        sequence=1042,
        scenario_time_ms=86_000,
        observed_at="2026-08-18T23:42:19.612Z",
        source="postgres",
        type="db.lock_snapshot",
        severity="info",
        correlation={"session_pid": 6812},
        payload={"blocked_sessions": 184},
    )

    assert event.to_dict() == {
        "event_id": "evt_01H8Z3",
        "scenario_id": "dinner-rush",
        "incident_id": "ae-dinner-002",
        "run_id": "run-baseline-01",
        "sequence": 1042,
        "scenario_time_ms": 86_000,
        "observed_at": "2026-08-18T23:42:19.612Z",
        "source": "postgres",
        "type": "db.lock_snapshot",
        "severity": "info",
        "provenance": "replay",
        "correlation": {"session_pid": 6812},
        "payload": {"blocked_sessions": 184},
    }


def test_event_rejects_a_source_outside_the_contract() -> None:
    """A typo'd source produces an event no surface knows how to route.

    ``docs/04`` §Envelope fixes the seven producers. Accepting an eighth would
    let an event vanish from EVIDENCE while still counting toward replay.
    """
    with pytest.raises(ValueError, match="datadog"):
        _event(source="datadog")


def test_event_rejects_a_severity_outside_the_contract() -> None:
    """``docs/04`` fixes severity to info / warn / critical.

    IncidentBanner and the map's incident layer both key off severity, so a
    fourth value renders as neither degraded nor impacted.
    """
    with pytest.raises(ValueError, match="sev1"):
        _event(severity="sev1")


def test_event_rejects_a_type_outside_the_contract() -> None:
    """The ``type`` vocabulary is closed, so a typo fails loudly.

    A misspelled type is the worst kind of bug here: the event is accepted, the
    reducer ignores it, and the surface it should have driven just stays
    still — which reads as "the scenario didn't fire" rather than as an error.
    """
    with pytest.raises(ValueError, match=r"db\.lock_snapshots"):
        _event(source="postgres", type="db.lock_snapshots")


def test_event_accepts_every_type_in_the_contract() -> None:
    """Guards the vocabulary against drifting away from ``docs/04``."""
    for event_type in sorted(EVENT_TYPES):
        assert _event(source="scenario-engine", type=event_type).type == event_type


def test_every_engine_lifecycle_state_has_an_event_that_reaches_it() -> None:
    """Closes the gap between the state machine and the event families.

    ``docs/01`` §5 defines eight engine states but ``docs/04`` names a
    ``scenario.*`` event for only six of them: BASELINE_FAILED and
    SKILL_AUTHORING have none. A state no event can explain is a state the
    reducer would have to infer, which breaks the rule that every user-visible
    transition is explained by one or more events — so the two missing events are
    added to the contract rather than inferred in the UI.
    """
    assert "scenario.baseline_failed" in EVENT_TYPES
    assert "scenario.skill_authoring_started" in EVENT_TYPES


def test_every_headline_symptom_in_docs_02_has_a_type_that_carries_it() -> None:
    """Closes the gap between the scenario telemetry tables and the families.

    ``docs/02`` §Scenario 3 names two headline *business* symptoms the capstone
    is diagnosed by — stale reads served off a lagging reader (a
    replica-visibility effect on the read path, not a vacuum-retention effect),
    and the promo path's own p99 — and ``docs/04`` §Business/application
    has no type for either. A gate the evaluator must read off the stream, with no
    event that can carry it, is a receipt with nothing behind it, so the two events
    are added to the contract rather than smuggled into an unrelated payload.
    """
    assert "app.stale_read_sample" in EVENT_TYPES
    assert "app.path_latency_sample" in EVENT_TYPES


def test_event_rejects_a_negative_sequence() -> None:
    """``sequence`` is the total order within a run; it cannot run backwards."""
    with pytest.raises(ValueError, match="sequence"):
        _event(sequence=-1)


def test_event_rejects_a_negative_scenario_time() -> None:
    """``scenario_time_ms`` is the replay axis and starts at zero.

    A negative value would sit before every scrubber position, so the event
    would be included in *every* projection including the healthy opening state.
    """
    with pytest.raises(ValueError, match="scenario_time_ms"):
        _event(scenario_time_ms=-1)


def test_provenance_defaults_to_replay() -> None:
    """The honest value is the one that costs no thought: replayed evidence
    presented as live is the failure this field exists to prevent."""
    event = AgentEatsEvent(
        event_id="evt_1",
        scenario_id="dinner",
        incident_id="inc_1",
        run_id="run_1",
        sequence=0,
        scenario_time_ms=0,
        observed_at="2026-08-22T00:00:00.000Z",
        source="postgres",
        type="db.lock_snapshot",
        severity="info",
    )

    assert event.provenance == "replay"
    assert event.to_dict()["provenance"] == "replay"


def test_a_live_read_declares_itself() -> None:
    event = AgentEatsEvent(
        event_id="evt_2",
        scenario_id="dinner",
        incident_id="inc_1",
        run_id="run_1",
        sequence=1,
        scenario_time_ms=0,
        observed_at="2026-08-22T00:00:00.000Z",
        source="postgres",
        type="db.lock_snapshot",
        severity="info",
        provenance="live",
    )

    assert event.to_dict()["provenance"] == "live"


def test_an_unknown_provenance_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown event provenance"):
        AgentEatsEvent(
            event_id="evt_3",
            scenario_id="dinner",
            incident_id="inc_1",
            run_id="run_1",
            sequence=2,
            scenario_time_ms=0,
            observed_at="2026-08-22T00:00:00.000Z",
            source="postgres",
            type="db.lock_snapshot",
            severity="info",
            provenance="simulated",
        )
