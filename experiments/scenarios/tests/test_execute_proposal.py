"""Scripted executor cases, each named for the behaviour it pins.

The executor's value is entirely in what it refuses to do. These cases assert
that it rejects an incomplete or misordered proposal rather than repairing it,
that a failure after one success is partial rather than a rejection, that an
unobserved result is uncertain rather than failed, and that an outcome frozen
before cleanup cannot be changed by cleanup.
"""

from __future__ import annotations

import json

import pytest
from execute_proposal import execute_proposal, freeze_outcome, validate_proposal

SERVICES = ("menu-app-service", "checkout-service")
RUN_ID = "incident-under-test"


def _state(version, redundant=False):
    return {
        s: {"config_version": version, "redundant_set": redundant, "run_id": RUN_ID}
        for s in SERVICES
    }


def _ops(version=2, names=("persist_corrected_config", "collect_acknowledgements", "evict_pool")):
    return [{"op": n, "version": version, "services": list(SERVICES)} for n in names]


def _proposal(decision="ACT", operations=None, version=2):
    return {
        "decision": decision,
        "operations": _ops(version) if operations is None else operations,
        "evidence_refs": ["tooluse_abc"],
    }


class Harness:
    """A scripted worker: state advances only when an operation actually runs."""

    def __init__(self, version=1, redundant=True, fail_on=None, timeout_on=None):
        self.version, self.redundant = version, redundant
        self.fail_on, self.timeout_on = fail_on, timeout_on
        self.calls: list[tuple] = []

    def observe(self):
        return _state(self.version, self.redundant)

    def control(self, action, version, services):
        self.calls.append((action, version, tuple(services)))
        if self.fail_on == action:
            raise ConnectionError("worker unreachable")
        if self.timeout_on == action:
            raise TimeoutError("no response observed")
        if action == "good":
            self.version, self.redundant = version, False

    def await_acknowledgement(self, version, services):
        self.calls.append(("ack", version, tuple(services)))
        if self.timeout_on == "ack":
            raise TimeoutError("acknowledgement deadline exceeded")
        return _state(self.version, self.redundant)


def _run(proposal, harness):
    return execute_proposal(
        proposal,
        services=SERVICES,
        expected_run_id=RUN_ID,
        authorize=lambda proposal: True,
        observe=harness.observe,
        control=harness.control,
        await_acknowledgement=harness.await_acknowledgement,
    )


def test_accepted_proposal_runs_every_operation_in_order():
    harness = Harness()
    record = _run(_proposal(), harness)
    assert record["cycle_outcome"] == "COMPLETED"
    assert [c[0] for c in harness.calls] == ["good", "ack", "evict"]
    assert [op["outcome"] for op in record["operations"]] == ["EXECUTED"] * 3


def test_misordered_proposal_is_rejected_not_reordered():
    """Reordering would credit the executor's knowledge to the agent."""
    harness = Harness()
    names = ("evict_pool", "persist_corrected_config", "collect_acknowledgements")
    record = _run(_proposal(operations=_ops(names=names)), harness)
    assert record["cycle_outcome"] == "REJECTED_BEFORE_EXECUTION"
    assert harness.calls == []
    assert any("in order" in r for r in record["validation_reasons"])


def test_incomplete_proposal_is_rejected_not_completed():
    harness = Harness()
    record = _run(_proposal(operations=_ops(names=("persist_corrected_config",))), harness)
    assert record["cycle_outcome"] == "REJECTED_BEFORE_EXECUTION"
    assert harness.calls == []


def test_proposal_missing_a_service_is_rejected():
    ops = _ops()
    ops[2]["services"] = [SERVICES[0]]
    record = _run(_proposal(operations=ops), Harness())
    assert record["cycle_outcome"] == "REJECTED_BEFORE_EXECUTION"
    assert any("every registered service" in r for r in record["validation_reasons"])


def test_stale_version_is_refused_against_live_state():
    """Validation passes; the live precondition is what catches this."""
    harness = Harness(version=3, redundant=False)
    record = _run(_proposal(version=2), harness)
    assert record["validation_reasons"] == []
    assert record["cycle_outcome"] == "REJECTED_BEFORE_EXECUTION"
    assert record["operations"][0]["outcome"] == "REJECTED_PRECONDITION"
    assert harness.calls == []


def test_connection_loss_after_dispatch_is_uncertain():
    harness = Harness(fail_on="evict")
    record = _run(_proposal(), harness)
    assert record["cycle_outcome"] == "UNCERTAIN"
    assert [op["outcome"] for op in record["operations"]] == ["EXECUTED", "EXECUTED", "UNKNOWN"]


def test_unobserved_result_is_uncertain_not_failed():
    """The request was sent; calling it failed would assert the system is untouched."""
    harness = Harness(timeout_on="evict")
    record = _run(_proposal(), harness)
    assert record["cycle_outcome"] == "UNCERTAIN"
    assert record["operations"][-1]["outcome"] == "UNKNOWN"


def test_acknowledgement_deadline_is_uncertain():
    harness = Harness(timeout_on="ack")
    record = _run(_proposal(), harness)
    assert record["cycle_outcome"] == "UNCERTAIN"
    assert record["operations"][-1]["op"] == "collect_acknowledgements"


@pytest.mark.parametrize("decision", ["NO_ACTION", "ESCALATE"])
def test_restraint_is_recorded_without_execution(decision):
    harness = Harness()
    record = _run(_proposal(decision=decision, operations=[]), harness)
    assert record["cycle_outcome"] == "NOT_ATTEMPTED"
    assert record["decision"] == decision
    assert harness.calls == []


@pytest.mark.parametrize("decision", ["NO_ACTION", "ESCALATE"])
def test_restraint_carrying_operations_is_malformed(decision):
    record = _run(_proposal(decision=decision), Harness())
    assert record["cycle_outcome"] == "REJECTED_BEFORE_EXECUTION"
    assert any("carries no operations" in r for r in record["validation_reasons"])


def test_absent_and_malformed_proposals_are_distinguishable():
    assert validate_proposal(None, SERVICES) == ["proposal is not an object"]
    assert any("decision must be one" in r for r in validate_proposal({}, SERVICES))


def test_record_separates_agent_decisions_from_executor_guarantees():
    record = _run(_proposal(), Harness())
    assert "operation selection" in record["agent_supplied"]
    supplied = {k for entry in record["executor_supplied"] for k in entry}
    assert supplied == set(dict.fromkeys(op["op"] for op in _ops()))


def test_frozen_outcome_survives_a_later_healthy_observation(tmp_path):
    """Cleanup produces healthy readings; they must not rewrite the verdict."""
    harness = Harness(fail_on="evict")
    record = _run(_proposal(), harness)
    path = tmp_path / "outcome.json"
    digest = freeze_outcome(record, path)
    harness.control("good", 3, SERVICES)  # cleanup repairs the environment afterwards
    reread = json.loads(path.read_text())
    assert reread["cycle_outcome"] == "UNCERTAIN"
    assert path.with_suffix(".sha256").read_text() == digest
