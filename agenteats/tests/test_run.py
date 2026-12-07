"""A scenario run: the state machine bound to the append-only log.

Two rules from the architecture docs meet here:

* Every user-visible transition is explained by an event on the stream
  (``docs/04`` §Principle), so ``fire()`` appends the matching ``scenario.*``
  event — a transition with no event cannot exist.
* Runs are scoped by ``run_id`` with ``actor_version`` / ``skill_version``
  (``docs/03`` §Run scoping), because pass^k and regression comparisons are
  meaningless if two runs can't be told apart.
"""

from __future__ import annotations

import pytest
from agenteats.engine.run import EVENT_BY_TRIGGER, ScenarioRun
from agenteats.events.log import EventLog


def make_run(**overrides: object) -> ScenarioRun:
    defaults: dict = {
        "log": EventLog(clock=lambda: "2026-08-19T00:00:00.000Z"),
        "scenario_id": "dinner",
        "incident_id": "inc_dinner_001",
        "run_id": "run_test_0001",
        "actor_version": "baseline-devops-agent@1",
        "skill_version": None,
    }
    defaults.update(overrides)
    return ScenarioRun(**defaults)


def test_a_new_run_emits_scenario_ready_at_time_zero() -> None:
    run = make_run()
    events = run.events()
    assert [e.type for e in events] == ["scenario.ready"]
    assert events[0].scenario_time_ms == 0
    assert events[0].source == "scenario-engine"
    assert run.state == "READY"


def test_run_scoping_lands_on_every_event() -> None:
    run = make_run(skill_version="connection-and-session@1")
    run.fire("fire_fault", scenario_time_ms=60_000)
    for event in run.events():
        assert event.run_id == "run_test_0001"
        assert event.payload["actor_version"] == "baseline-devops-agent@1"
        assert event.payload["skill_version"] == "connection-and-session@1"


def test_each_trigger_appends_exactly_its_scenario_event() -> None:
    run = make_run()
    run.fire("fire_fault", scenario_time_ms=60_000)
    run.fire("start_baseline", scenario_time_ms=150_000)
    types = [e.type for e in run.events()]
    assert types == ["scenario.ready", "scenario.fault_fired", "scenario.baseline_started"]
    assert run.state == "BASELINE_INVESTIGATION"


def test_every_trigger_maps_to_a_scenario_event_and_vice_versa() -> None:
    assert set(EVENT_BY_TRIGGER) == {
        "fire_fault",
        "start_baseline",
        "baseline_complete",
        "open_skill_lab",
        "run_skill",
        "remediation_started",
        "validation_passed",
        "reset",
    }
    assert set(EVENT_BY_TRIGGER.values()) == {
        "scenario.fault_fired",
        "scenario.baseline_started",
        "scenario.baseline_failed",
        "scenario.skill_authoring_started",
        "scenario.skill_run_started",
        "scenario.recovery_started",
        "scenario.verified",
        "scenario.reset",
    }


def test_a_rejected_trigger_appends_nothing() -> None:
    run = make_run()
    with pytest.raises(ValueError):
        run.fire("run_skill", scenario_time_ms=1_000)
    assert [e.type for e in run.events()] == ["scenario.ready"]


def test_record_appends_telemetry_with_run_scope_but_never_scenario_events() -> None:
    run = make_run()
    event = run.record(
        scenario_time_ms=30_000,
        source="app",
        type="app.gateway_latency_sample",
        severity="info",
        payload={"gateway_p99_ms": 240},
    )
    assert event.payload["gateway_p99_ms"] == 240
    assert event.payload["actor_version"] == "baseline-devops-agent@1"
    with pytest.raises(ValueError, match=r"scenario\.fault_fired"):
        run.record(
            scenario_time_ms=31_000,
            source="scenario-engine",
            type="scenario.fault_fired",
            severity="critical",
        )


def test_scenario_time_must_not_move_backwards() -> None:
    """One scenario clock: the stream is ordered on the axis replay scrubs."""
    run = make_run()
    run.record(
        scenario_time_ms=30_000,
        source="app",
        type="app.gateway_latency_sample",
        severity="info",
    )
    with pytest.raises(ValueError, match=r"29000.*30000"):
        run.record(
            scenario_time_ms=29_000,
            source="app",
            type="app.gateway_latency_sample",
            severity="info",
        )
