"""The scenario lifecycle state machine.

``docs/01`` §5 (mirrored verbatim in the build package's
``starter/backend/scenario-engine/state-machine.yaml``) fixes eight states and
eight triggers. The machine's whole job is to make an out-of-order transition an
error at the moment it is attempted, instead of a stream that quietly skipped a
state and a reducer that has to guess.
"""

from __future__ import annotations

import pytest
from agenteats.engine.state_machine import STATES, TRANSITIONS, ScenarioStateMachine

FULL_ARC = [
    ("fire_fault", "FAULT_ACTIVE"),
    ("start_baseline", "BASELINE_INVESTIGATION"),
    ("baseline_complete", "BASELINE_FAILED"),
    ("open_skill_lab", "SKILL_AUTHORING"),
    ("run_skill", "SKILLED_INVESTIGATION"),
    ("remediation_started", "RECOVERING"),
    ("validation_passed", "VERIFIED"),
    ("reset", "READY"),
]


def test_the_contract_has_exactly_the_eight_states_from_docs_01() -> None:
    assert STATES == (
        "READY",
        "FAULT_ACTIVE",
        "BASELINE_INVESTIGATION",
        "BASELINE_FAILED",
        "SKILL_AUTHORING",
        "SKILLED_INVESTIGATION",
        "RECOVERING",
        "VERIFIED",
    )


def test_every_state_has_exactly_one_outgoing_trigger() -> None:
    """The lifecycle is a single loop: one way forward from every state."""
    assert set(TRANSITIONS) == set(STATES)
    assert all(len(triggers) == 1 for triggers in TRANSITIONS.values())


def test_a_new_machine_starts_ready() -> None:
    assert ScenarioStateMachine().state == "READY"


def test_the_full_arc_walks_all_eight_states_and_loops_back_to_ready() -> None:
    machine = ScenarioStateMachine()
    for trigger, expected_state in FULL_ARC:
        assert machine.fire(trigger) == expected_state
        assert machine.state == expected_state


def test_an_out_of_order_trigger_is_rejected_and_changes_nothing() -> None:
    machine = ScenarioStateMachine()
    with pytest.raises(ValueError, match=r"'run_skill'.*READY.*fire_fault"):
        machine.fire("run_skill")
    assert machine.state == "READY"


def test_an_unknown_trigger_is_rejected() -> None:
    with pytest.raises(ValueError, match="unplug_database"):
        ScenarioStateMachine().fire("unplug_database")
