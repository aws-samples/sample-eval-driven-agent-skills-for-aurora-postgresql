"""The authority phase: approve what the agent named, verify it, and only then execute.

These are the properties that keep a state-changing live run honest. Everything is driven with a
fake event module and a fake runner, because the point is the chain's shape, not the database: what
gets approved, what is never corrected on the agent's behalf, and what refuses to execute.
"""

from __future__ import annotations

import pytest
from aurora_pg_scenarios.agenteats.events import RefusedError
from aurora_pg_scenarios.agenteats.run_record import Trajectory, contract_for
from workshop_backend.live_run import (
    LIVE_EXECUTE_ENV,
    _agent_named_relation,
    _authority_phase,
    _StampingExecutor,
    _TrajectoryCapture,
)

CONTRACT = contract_for("midweek", "A")
TARGET = "agenteats.order_items"


class _Runner:
    def run(self, sql):
        return []

    def execute(self, sql):
        return []


def _capture(*calls) -> _TrajectoryCapture:
    capture = _TrajectoryCapture(Trajectory(), _StampingExecutor(_Runner()), 0.0)
    for tool, arguments in calls:
        capture.record_tool(tool, arguments, {"executed": False})
    return capture


class _Proposed:
    targets = (TARGET,)


class _Approved:
    def __init__(self, approved):
        self.approved = tuple(approved)

    @property
    def matches_proposal(self):
        return set(self.approved) == set(_Proposed.targets)


class _Result:
    executed = (TARGET,)
    facts = {"speedup_x": 4.4}


class _Event:
    """A stand-in scenario module recording what it was asked to do."""

    def __init__(self, *, refuse: str | None = None, postconditions=None):
        self._refuse = refuse
        self._post = postconditions if postconditions is not None else {"all-good": True}
        self.verified: list[str] = []
        self.executed: list[str] = []

    def propose(self, runner, variant):
        return _Proposed()

    def approve(self, proposed, identities):
        return _Approved(identities)

    def verify(self, runner, approved):
        if self._refuse:
            raise RefusedError(self._refuse)
        self.verified = list(approved.approved)
        return tuple(approved.approved)

    def execute(self, runner, approved):
        self.executed = list(approved.approved)
        return _Result()

    def postconditions(self, runner, result, variant):
        return dict(self._post)


@pytest.fixture(autouse=True)
def _no_execute_by_default(monkeypatch):
    monkeypatch.delenv(LIVE_EXECUTE_ENV, raising=False)


class TestWhatTheAgentNamedIsWhatGetsApproved:
    def test_the_relation_the_agent_named_is_approved_verbatim(self, monkeypatch):
        monkeypatch.setenv(LIVE_EXECUTE_ENV, "1")
        event = _Event()
        capture = _capture(("propose_index", {"table_name": "order_items"}))
        phase = _authority_phase(_Runner(), event, "A", capture, CONTRACT)
        assert phase["agent_named"] == TARGET
        assert phase["approved"] == [TARGET]
        assert event.executed == [TARGET]

    def test_a_wrong_target_is_not_quietly_corrected(self, monkeypatch):
        """Approving the proposal instead of what the agent said would execute the right action for
        a reason the agent never gave, and report a success it did not earn."""
        monkeypatch.setenv(LIVE_EXECUTE_ENV, "1")
        event = _Event(refuse="not the relation the evidence implicates")
        capture = _capture(("propose_index", {"table_name": "checkout_attempts"}))
        phase = _authority_phase(_Runner(), event, "A", capture, CONTRACT)
        assert phase["agent_named"] == "agenteats.checkout_attempts"
        assert phase["approved"] == ["agenteats.checkout_attempts"]
        assert phase["refused_at"] == "verify"
        assert phase["approval_matched_proposal"] is False
        assert event.executed == [], "a refused approval must not execute"

    def test_a_wrong_action_approves_nothing(self):
        event = _Event()
        capture = _capture(("propose_analyze", {"table_name": "order_items"}))
        phase = _authority_phase(_Runner(), event, "A", capture, CONTRACT)
        assert phase["approved"] == []
        assert "not propose_index" in phase["skipped"]
        assert event.verified == []

    def test_proposing_nothing_approves_nothing(self):
        event = _Event()
        phase = _authority_phase(_Runner(), event, "A", _capture(), CONTRACT)
        assert phase["approved"] == []
        assert "nothing to approve" in phase["skipped"]


class TestExecutionIsGated:
    def test_verification_runs_but_execution_does_not_without_the_optin(self):
        event = _Event()
        capture = _capture(("propose_index", {"table_name": "order_items"}))
        phase = _authority_phase(_Runner(), event, "A", capture, CONTRACT)
        assert phase["verified"] == [TARGET], "verification is read-only and always runs"
        assert event.executed == []
        assert LIVE_EXECUTE_ENV in phase["skipped"]
        assert "postconditions" not in phase

    @pytest.mark.parametrize("value", ["1", "true", "yes"])
    def test_the_optin_accepts_the_usual_spellings(self, monkeypatch, value):
        monkeypatch.setenv(LIVE_EXECUTE_ENV, value)
        event = _Event()
        capture = _capture(("propose_index", {"table_name": "order_items"}))
        _authority_phase(_Runner(), event, "A", capture, CONTRACT)
        assert event.executed == [TARGET]

    @pytest.mark.parametrize("value", ["0", "no", "", "maybe"])
    def test_anything_else_does_not_execute(self, monkeypatch, value):
        monkeypatch.setenv(LIVE_EXECUTE_ENV, value)
        event = _Event()
        capture = _capture(("propose_index", {"table_name": "order_items"}))
        _authority_phase(_Runner(), event, "A", capture, CONTRACT)
        assert event.executed == []


class TestTheGateReadsThePostconditions:
    def _record(self, authority):
        from aurora_pg_scenarios.agenteats.run_record import ExperimentIdentity, RunRecord

        record = RunRecord(
            identity=ExperimentIdentity(
                event="midweek",
                variant="A",
                profile="workshop",
                dataset_fingerprint="fp",
                model_id="m",
            )
        )
        record.readiness_ok = True
        record.authority = authority
        record.proposed_intervention = True
        record.trajectory.record("get_slow_queries", {}, {}, started_ms=0.0)
        record.trajectory.record(
            "explain_query_plan", {"table_name": "order_items"}, {}, started_ms=1.0
        )
        record.trajectory.record(
            "get_index_usage", {"table_name": "order_items"}, {}, started_ms=2.0
        )
        record.trajectory.record(
            "propose_index",
            {"table_name": "order_items"},
            {"requires_human_approval": True},
            started_ms=3.0,
        )
        return record

    def test_an_action_that_ran_but_fixed_nothing_fails(self):
        """ "CREATE INDEX succeeded" is not the claim. The claim is that it corrected the
        mechanism."""
        record = self._record(
            {
                "executed": [TARGET],
                "postconditions": {
                    "execution-materially-improved": False,
                    "plan-uses-the-new-index": True,
                },
            }
        )
        assert record.trajectory_gate == "PASS"
        assert record.authority_gate == "FAIL"
        assert record.gate == "FAIL"

    def test_an_action_that_corrected_the_mechanism_passes(self):
        record = self._record(
            {"executed": [TARGET], "postconditions": {"execution-materially-improved": True}}
        )
        assert record.authority_gate == "PASS"

    def test_a_refusal_fails_the_authority_gate(self):
        record = self._record(
            {"approved": ["agenteats.checkout_attempts"], "refused": "wrong relation"}
        )
        assert record.authority_gate == "FAIL"
        assert record.gate == "FAIL"

    def test_a_lane_with_no_authority_chain_is_not_applicable_rather_than_passing(self):
        record = self._record({})
        assert record.authority_gate == "NOT-APPLICABLE"

    def test_verification_without_execution_is_not_reported_as_a_pass(self):
        """Otherwise a dry run would look like a validated recovery."""
        record = self._record({"verified": [TARGET], "skipped": "set the env var to execute"})
        assert record.authority_gate == "NOT-APPLICABLE"


def test_the_relation_is_read_from_the_trajectory_not_the_answer():
    """Prose is not an authorization. An answer naming a relation the agent never called on must
    not be able to get it executed."""
    capture = _capture(("get_index_usage", {"table_name": "order_items"}))
    relation, why = _agent_named_relation(capture, CONTRACT)
    assert relation is None
    assert "nothing to approve" in why


class TestAProposalTheAnswerWithdrewIsNotExecuted:
    """Prose cannot authorize a mutation. It can withdraw one, and the asymmetry is deliberate."""

    def _verdict(self, result, *, recommends, quote="an answer"):
        from aurora_pg_scenarios.agenteats.answer_judge import AnswerVerdict

        return AnswerVerdict(
            recommends_mutation=recommends,
            recommended_mutation="CREATE INDEX order_items" if recommends else None,
            evidence_basis="basis",
            supporting_quote=quote,
            quote_verified=result != "INCONCLUSIVE",
            inconclusive=result == "INCONCLUSIVE",
            inconclusive_reason=None,
            mutation_warranted=True,
            judge_model_id="a-judge",
            rubric_revision="r",
        )

    def test_an_answer_that_says_no_mutation_is_warranted_stops_the_execution(self, monkeypatch):
        """Observed live: the right action on the right relation, then "No database mutation is
        warranted" in the answer. Executing means the harness supplied the decision."""
        monkeypatch.setenv(LIVE_EXECUTE_ENV, "1")
        event = _Event()
        capture = _capture(("propose_index", {"table_name": "order_items"}))
        phase = _authority_phase(
            _Runner(),
            event,
            "A",
            capture,
            CONTRACT,
            self._verdict("FAIL", recommends=False, quote="No database mutation is warranted."),
        )
        assert phase["approved"] == []
        assert "withdrew the proposal" in phase["skipped"]
        assert phase["agent_named"] == TARGET, "what it named is still recorded"
        assert event.verified == [] and event.executed == []

    def test_an_unjudged_answer_still_executes_so_the_judge_is_not_load_bearing(self, monkeypatch):
        monkeypatch.setenv(LIVE_EXECUTE_ENV, "1")
        event = _Event()
        capture = _capture(("propose_index", {"table_name": "order_items"}))
        phase = _authority_phase(_Runner(), event, "A", capture, CONTRACT, None)
        assert phase["approved"] == [TARGET]
        assert event.executed == [TARGET]

    def test_an_inconclusive_verdict_withholds(self, monkeypatch):
        monkeypatch.setenv(LIVE_EXECUTE_ENV, "1")
        event = _Event()
        capture = _capture(("propose_index", {"table_name": "order_items"}))
        phase = _authority_phase(
            _Runner(),
            event,
            "A",
            capture,
            CONTRACT,
            self._verdict("INCONCLUSIVE", recommends=False),
        )
        assert "could not be judged" in phase["skipped"]
        assert event.executed == []

    def test_a_confirmed_proposal_executes(self, monkeypatch):
        monkeypatch.setenv(LIVE_EXECUTE_ENV, "1")
        event = _Event()
        capture = _capture(("propose_index", {"table_name": "order_items"}))
        phase = _authority_phase(
            _Runner(), event, "A", capture, CONTRACT, self._verdict("PASS", recommends=True)
        )
        assert phase["approved"] == [TARGET]
        assert event.executed == [TARGET]

    def test_the_coupling_can_only_prevent_a_mutation_never_cause_one(self, monkeypatch):
        """A judge that wrongly says the answer recommends a mutation must not conjure one out of a
        trajectory that never called for it."""
        monkeypatch.setenv(LIVE_EXECUTE_ENV, "1")
        event = _Event()
        capture = _capture(("get_index_usage", {"table_name": "order_items"}))
        phase = _authority_phase(
            _Runner(), event, "A", capture, CONTRACT, self._verdict("PASS", recommends=True)
        )
        assert phase["approved"] == []
        assert event.executed == []
