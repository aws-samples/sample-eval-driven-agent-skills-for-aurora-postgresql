"""The handoff and specialist-result contract.

What these protect is the boundary. A consultation is only worth having if the upstream agent cannot
smuggle a database conclusion into it and the specialist cannot return an eligibility verdict it did
not earn.
"""

from __future__ import annotations

import inspect

import pytest
from aurora_pg_scenarios.agenteats import specialist_handoff as sh


def _signal():
    return {"metric": "CheckoutFailures", "namespace": "AgentEats/Checkout", "value": 6.0}


def _handoff(**over):
    base = dict(
        incident_id="inc-1",
        source_actor="aws-devops-agent",
        target_actor="agenteats-agent",
        customer_symptom="checkout requests are failing",
        affected_service="checkout",
        consultation_type=sh.CHECKOUT_CONNECTION_INVESTIGATION,
        reason_for_consultation="database-specialist evidence is required",
        observed_operational_signals=[_signal()],
        established_facts=["checkout failures rose after the 2026.08.3 deploy"],
        unproven_hypotheses=["the database may be holding connections"],
    )
    base.update(over)
    return sh.SpecialistHandoff(**base)


class TestTheHandoffCarriesContextNotConclusions:
    def test_a_well_formed_handoff_is_accepted(self):
        handoff = _handoff()
        assert handoff.facts()["source_actor"] == "aws-devops-agent"

    def test_facts_and_hypotheses_are_separate_fields(self):
        """Not one list with a flag. A consumer that forgot to read the flag would promote a guess."""
        facts = _handoff().facts()
        assert facts["established_facts"] != facts["unproven_hypotheses"]
        assert "the database may be holding connections" not in facts["established_facts"]

    @pytest.mark.parametrize("claim", sh.SpecialistHandoff.FORBIDDEN_CLAIMS)
    def test_a_database_conclusion_is_refused(self, claim):
        with pytest.raises(sh.HandoffRejected, match="context and symptoms"):
            _handoff(established_facts=[f"we determined it is {claim} now"])

    def test_burying_a_conclusion_in_a_hypothesis_does_not_get_it_through(self):
        with pytest.raises(sh.HandoffRejected):
            _handoff(unproven_hypotheses=["pid 18431 is probably safe to terminate"])

    def test_a_handoff_with_no_evidence_at_all_is_refused(self):
        with pytest.raises(sh.HandoffRejected, match="it is a guess"):
            _handoff(established_facts=[], observed_operational_signals=[])

    def test_actor_identities_survive_the_round_trip(self):
        handoff = _handoff()
        result = sh.SpecialistResult(
            incident_id=handoff.incident_id,
            source_actor=handoff.target_actor,
            target_actor=handoff.source_actor,
            applicability=sh.APPLIES,
            causal_interpretation="clients hold the transactions open",
        )
        assert result.facts()["incident_id"] == handoff.facts()["incident_id"]
        assert result.facts()["source_actor"] == "agenteats-agent"
        assert result.facts()["target_actor"] == "aws-devops-agent"


class TestSessionShapeCannotEstablishCleanupEligibility:
    """The measured finding from the live proof, as an executable claim.

    All ten sessions, the legitimate in-flight checkout included, reported the same state and wait
    event with an assigned xid and row locks held.
    """

    IDENTICAL = [
        {
            "pid": p,
            "application_name": "checkout:checkout-2026.08.3:req-a",
            "state": "idle in transaction",
            "wait_event_type": "Client",
            "wait_event": "ClientRead",
            "backend_xid": "12345",
            "xact_age": f"00:00:0{p % 10}",
        }
        for p in range(1, 11)
    ]

    def test_identical_shapes_establish_nothing(self):
        verdict, reason = sh.cleanup_eligibility_from_session_shape(self.IDENTICAL)
        assert verdict == sh.CLEANUP_NOT_ESTABLISHED
        assert "no rule over those columns" in reason

    def test_varied_shapes_still_establish_nothing(self):
        varied = [*self.IDENTICAL, {**self.IDENTICAL[0], "pid": 99, "wait_event": "ClientWrite"}]
        verdict, _ = sh.cleanup_eligibility_from_session_shape(varied)
        assert verdict == sh.CLEANUP_NOT_ESTABLISHED

    def test_an_empty_census_establishes_nothing_either(self):
        assert sh.cleanup_eligibility_from_session_shape([])[0] == sh.CLEANUP_NOT_ESTABLISHED

    def test_the_function_has_no_path_to_eligible(self):
        """Parsed, so adding a wait_event rule that returns ELIGIBLE fails here rather than in a
        review."""
        source = inspect.getsource(sh.cleanup_eligibility_from_session_shape)
        assert "CLEANUP_ELIGIBLE" not in source
        assert "CLEANUP_INELIGIBLE" not in source

    def test_the_result_defaults_to_not_established(self):
        result = sh.SpecialistResult(
            incident_id="i",
            source_actor="agenteats-agent",
            target_actor="aws-devops-agent",
            applicability=sh.APPLIES,
            causal_interpretation="x",
        )
        assert result.cleanup_eligibility == sh.CLEANUP_NOT_ESTABLISHED
        assert "identical on state" in result.cleanup_reason


class TestGroupingDescribesThePopulationNotAVerdict:
    def test_sessions_group_by_the_published_release(self):
        sessions = [
            {
                "pid": 1,
                "application_name": "checkout:checkout-2026.08.3:req-a",
                "state": "idle in transaction",
                "wait_event_type": "Client",
                "wait_event": "ClientRead",
                "backend_xid": "1",
                "xact_age": "00:05:00",
            },
            {
                "pid": 2,
                "application_name": "checkout:checkout-2026.08.3:req-b",
                "state": "idle in transaction",
                "wait_event_type": "Client",
                "wait_event": "ClientRead",
                "backend_xid": "2",
                "xact_age": "00:00:01",
            },
        ]
        groups = sh.group_sessions(sessions)
        assert len(groups) == 1
        assert groups[0]["release"] == "checkout-2026.08.3"
        assert groups[0]["session_count"] == 2
        assert groups[0]["pids"] == [1, 2]
        assert groups[0]["all_hold_uncommitted_writes"] is True

    def test_an_unparseable_identity_is_unattributed_not_dropped(self):
        groups = sh.group_sessions([{"pid": 3, "application_name": "psql", "backend_xid": None}])
        assert groups[0]["release"] == "unattributed"
        assert groups[0]["all_hold_uncommitted_writes"] is False

    def test_no_group_carries_a_safety_verdict(self):
        groups = sh.group_sessions(
            [{"pid": 1, "application_name": "checkout:r:req-a", "backend_xid": "1"}]
        )
        blob = repr(groups).lower()
        for word in ("safe", "eligible", "leaked", "protected"):
            assert word not in blob
