"""Failure cases found while auditing the deployed controller handoff."""

from copy import deepcopy

import pytest
from execute_proposal import execute_proposal, freeze_outcome
from guard_clean_state import may_start, write_marker
from test_execute_proposal import RUN_ID, SERVICES, Harness, _ops, _proposal, _state
from test_guard_clean_state import _clean, _marker


def run(harness, proposal=None, **overrides):
    arguments = dict(
        services=SERVICES,
        expected_run_id=RUN_ID,
        authorize=lambda proposal: True,
        observe=harness.observe,
        control=harness.control,
        await_acknowledgement=harness.await_acknowledgement,
    )
    arguments.update(overrides)
    return execute_proposal(_proposal() if proposal is None else proposal, **arguments)


@pytest.mark.parametrize("operations", [1, "bad", {}, False])
def test_malformed_operation_container_returns_a_rejection(operations):
    harness = Harness()
    record = run(harness, _proposal(operations=operations))
    assert record["cycle_outcome"] == "REJECTED_BEFORE_EXECUTION"
    assert harness.calls == []


@pytest.mark.parametrize("version", [[], {}, True, -1, 0, "2", None])
def test_untrusted_version_cannot_crash_or_enter_execution(version):
    harness = Harness()
    record = run(harness, _proposal(version=version))
    assert record["cycle_outcome"] == "REJECTED_BEFORE_EXECUTION"
    assert harness.calls == []


@pytest.mark.parametrize("targets", [1, None, "ab", [SERVICES[0], 2], [SERVICES[0]] * 2])
def test_bad_targets_are_rejected_without_sorting_errors(targets):
    harness = Harness()
    operations = _ops()
    operations[0]["services"] = targets
    record = run(harness, _proposal(operations=operations))
    assert record["cycle_outcome"] == "REJECTED_BEFORE_EXECUTION"
    assert harness.calls == []


@pytest.mark.parametrize("authorize", [None, lambda _: False, lambda _: "ALLOW", lambda _: 1])
def test_execution_requires_literal_workflow_authorization(authorize):
    harness = Harness()
    record = run(harness, authorize=authorize)
    assert record["cycle_outcome"] == "REJECTED_BEFORE_EXECUTION"
    assert harness.calls == []


def test_authorization_is_rechecked_after_mutation():
    harness = Harness()
    answers = iter([True, False])
    record = run(harness, authorize=lambda _: next(answers))
    assert record["cycle_outcome"] == "PARTIAL"
    assert [c[0] for c in harness.calls] == ["good"]


@pytest.mark.parametrize(
    "states",
    [
        {},
        {SERVICES[0]: _state(1)[SERVICES[0]]},
        _state(True),
        _state(1, redundant=None),
        {s: {"config_version": 1, "redundant_set": True} for s in SERVICES},
        {s: {"config_version": 1, "redundant_set": True, "run_id": "other"} for s in SERVICES},
    ],
)
def test_missing_malformed_or_foreign_observations_prevent_control(states):
    harness = Harness()
    record = run(harness, observe=lambda: states)
    assert record["cycle_outcome"] == "REJECTED_BEFORE_EXECUTION"
    assert harness.calls == []


def test_observation_failure_after_mutation_retains_partial_receipt():
    harness = Harness()
    count = 0

    def observe():
        nonlocal count
        count += 1
        if count > 1:
            raise ConnectionError("observation unavailable")
        return harness.observe()

    record = run(harness, observe=observe)
    assert record["cycle_outcome"] == "PARTIAL"
    assert record["operations"][0]["outcome"] == "EXECUTED"
    assert [c[0] for c in harness.calls] == ["good"]


@pytest.mark.parametrize("ack", [{}, _state(1, True), {SERVICES[0]: _state(2)[SERVICES[0]]}])
def test_invalid_acknowledgements_never_authorize_eviction(ack):
    harness = Harness()
    record = run(harness, await_acknowledgement=lambda *_: ack)
    assert record["cycle_outcome"] == "PARTIAL"
    assert [c[0] for c in harness.calls] == ["good"]


def test_acknowledgement_polling_can_wait_for_asynchronous_configuration():
    harness = Harness()
    observations = iter([_state(1, True), _state(1, True), _state(2)])
    record = run(harness, observe=lambda: next(observations))
    assert record["cycle_outcome"] == "COMPLETED"
    assert record["recovery_verified"] is False


def test_authorization_cannot_rewrite_the_recorded_proposal():
    harness = Harness()

    def authorize(proposal):
        proposal["operations"].clear()
        return True

    record = run(harness, authorize=authorize)
    assert len(record["operations"]) == 3


@pytest.mark.parametrize("field", ["redundant_set", "pool_waiting", "service", "run_id"])
def test_missing_standby_observations_fail_closed(field):
    states = _clean()
    del states[0][field]
    assert not may_start(states, _marker(), "next")["allowed"]


def test_duplicate_service_cannot_substitute_for_the_missing_service():
    states = _clean()
    states[1] = deepcopy(states[0])
    assert not may_start(states, _marker(), "next")["allowed"]


def test_old_completion_marker_cannot_authorize_a_new_standby():
    assert not may_start(_clean("standby-new"), _marker(), "next")["allowed"]


def test_completion_marker_requires_observed_standby_identity(tmp_path):
    with pytest.raises(ValueError):
        write_marker(tmp_path / "marker.json", "batch", "COMPLETED")
    assert not (tmp_path / "marker.json").exists()


def test_cleanup_cannot_overwrite_a_frozen_outcome(tmp_path):
    path = tmp_path / "outcome.json"
    freeze_outcome({"cycle_outcome": "UNCERTAIN"}, path)
    original = path.read_bytes()
    with pytest.raises(FileExistsError):
        freeze_outcome({"cycle_outcome": "COMPLETED"}, path)
    assert path.read_bytes() == original
