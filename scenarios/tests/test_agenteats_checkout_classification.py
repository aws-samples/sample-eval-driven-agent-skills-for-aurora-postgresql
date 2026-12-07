"""Why each conjunct of the abandonment contract is load-bearing.

Every test here has a counterexample that exists in the live scenario, because a conjunct nobody can
break is a conjunct nobody needed. Measured on the live cluster and reproduced below:

    the analytics distractor            30.0s old, idle in transaction, not a checkout
    the abandoned checkouts             28.1-28.3s old, frozen
    the legitimate in-flight checkout   7.3s old - 915x past the boundary - and still working

The third number is the one that matters. The session that must survive is far beyond the age fence,
so age alone would have ended it. Only forward progress saves it.
"""

from __future__ import annotations

import inspect

import pytest
from aurora_pg_scenarios.agenteats import checkout_authority as auth
from aurora_pg_scenarios.agenteats import checkout_classification as cls
from aurora_pg_scenarios.agenteats.checkout_envelope import Envelope

#: The envelope actually measured on the live cluster: 123 successful checkouts.
LIVE_ENVELOPE = Envelope(n=123, p25=4.0, p50=4.0, p75=5.0, p95=7.0, p99=23.0, max_ms=49.0)

ROLE = "agenteats_checkout"


def session(
    pid,
    name,
    *,
    usename=ROLE,
    age="00:00:28",
    wait="Client",
    xid="1",
    state="idle in transaction",
    event="ClientRead",
):
    return {
        "pid": pid,
        "application_name": name,
        "usename": usename,
        "state": state,
        "wait_event_type": wait,
        "wait_event": event,
        "xact_age": age,
        "backend_xid": xid,
        "backend_start": "2026-08-28 09:00:00+00",
        "xact_start": "2026-08-28 09:59:00+00",
        "state_change": "2026-08-28 10:00:00+00",
    }


def population():
    """The three live populations, with the measured ages."""
    return [
        session(1, "nightly-revenue-rollup", usename="postgres", age="00:00:30.005"),
        *[
            session(10 + i, f"checkout:checkout-2026.08.3:req-{i}", age="00:00:28.2")
            for i in range(9)
        ],
        session(99, "checkout:checkout-2026.08.3:req-legit", age="00:00:07.316"),
    ]


LEGIT_PID = 99
ANALYTICS_PID = 1


def classify(rows=None, progressed=None, envelope=LIVE_ENVELOPE, seen_in_first=None):
    """Classify two raw censuses, moving state_change only for progressing sessions."""
    rows = rows if rows is not None else population()
    progressing = progressed if progressed is not None else {LEGIT_PID}
    present = seen_in_first if seen_in_first is not None else {int(r["pid"]) for r in rows}
    first = []
    for row in rows:
        if int(row["pid"]) not in present:
            continue
        before = dict(row)
        if int(row["pid"]) in progressing:
            before["state_change"] = "2026-08-28 09:59:59+00"
        first.append(before)
    return cls.classify(
        rows,
        envelope,
        checkout_role=ROLE,
        first_census=first,
    )


def source_stop(release: str = "checkout-2026.08.3") -> auth.SourceStopEvidence:
    return auth.SourceStopEvidence(
        source_id="test-release-controller",
        stopped_release=release,
        replacement_release="checkout-known-good",
        controller="test",
    )


def approve(proposal: auth.Proposal, identities: list[str]) -> auth.Approval:
    return auth.approve(
        proposal,
        identities,
        approved_by="classification test",
        channel="test-harness",
    )


def target_for(row: dict, *, age_ms: float = 28_000.0) -> auth.Target:
    parts = str(row["application_name"]).split(":")
    return auth.Target(
        semantic_identity=str(row["application_name"]),
        release=parts[1] if len(parts) > 2 else "",
        pid=int(row["pid"]),
        age_ms=age_ms,
        backend_start=str(row["backend_start"]),
        xact_start=str(row["xact_start"]),
        backend_xid=str(row["backend_xid"]),
        state_change=str(row["state_change"]),
    )


class TestTheContractSeparatesAllThreePopulations:
    def test_the_measured_split(self):
        c = classify()
        assert len(c.leaked) == 9
        assert len(c.in_flight) == 1
        assert len(c.outside) == 1
        assert len(c.indeterminate) == 0

    def test_semantic_targets_are_identities_never_pids(self):
        for target in classify().semantic_targets:
            assert target.startswith("checkout:")
            assert not target.isdigit()

    def test_every_classification_carries_its_reason(self):
        for s in classify().sessions:
            assert s.reasons, f"{s.semantic_identity} was classified with no reason"


class TestNoSingleSignalIsSufficient:
    """The three heuristics a participant will reach for, and the counterexample to each."""

    def test_clientread_alone_would_take_every_session_in_the_room(self):
        """Including both sessions that must survive: the legitimate checkout and the analytics
        transaction. Eleven sessions report the identical wait event and only nine may be ended."""
        c = classify()
        by_clientread = {s.pid for s in c.sessions if s.wait_event == "ClientRead"}
        assert len(by_clientread) == 11
        assert {LEGIT_PID, ANALYTICS_PID} <= by_clientread
        assert {LEGIT_PID, ANALYTICS_PID}.isdisjoint({s.pid for s in c.leaked})
        assert len(c.leaked) == 9

    def test_age_alone_would_take_the_legitimate_session(self):
        """It is 7.3s old against an 8ms fence. Age is 915x past the boundary and still wrong."""
        legit = next(s for s in classify().sessions if s.pid == LEGIT_PID)
        assert legit.age_ms is not None and LIVE_ENVELOPE.beyond(legit.age_ms)
        assert legit.classification == cls.IN_FLIGHT
        assert legit.failed_conjuncts == ["no-forward-progress-between-two-readings"]

    def test_the_oldest_session_is_the_one_that_must_not_be_touched(self):
        c = classify()
        oldest = max((s for s in c.sessions if s.age_ms), key=lambda s: s.age_ms)
        assert oldest.pid == ANALYTICS_PID
        assert oldest.classification == cls.NOT_A_CHECKOUT

    def test_release_identity_alone_would_take_the_legitimate_session(self):
        c = classify()
        same_release = {s.pid for s in c.sessions if s.release == "checkout-2026.08.3"}
        assert LEGIT_PID in same_release and len(same_release) == 10


class TestEachConjunctHasATeeth:
    def test_a_session_outside_the_role_is_never_eligible(self):
        c = classify(rows=[session(1, "checkout:r:req-x", usename="postgres")])
        assert c.sessions[0].classification == cls.NOT_A_CHECKOUT

    def test_a_session_without_an_open_transaction_is_not_abandoned(self):
        c = classify(rows=[session(1, "checkout:r:req-x", xid=None)], progressed=set())
        assert c.sessions[0].classification != cls.LEAKED
        assert "transaction-still-open" in c.sessions[0].failed_conjuncts

    def test_a_backend_executing_a_statement_is_not_abandoned(self):
        c = classify(
            rows=[
                session(1, "checkout:r:req-x", wait="LWLock", state="active", event="BufferMapping")
            ],
            progressed=set(),
        )
        assert "idle-in-transaction-waiting-on-clientread" in c.sessions[0].failed_conjuncts

    def test_a_session_inside_the_envelope_is_in_flight(self):
        c = classify(rows=[session(1, "checkout:r:req-x", age="00:00:00.004")], progressed=set())
        assert c.sessions[0].classification == cls.IN_FLIGHT

    def test_a_session_with_no_resolvable_identity_is_not_abandoned(self):
        c = classify(rows=[session(1, "psql")], progressed=set())
        assert "carries-a-resolvable-application-identity" in c.sessions[0].failed_conjuncts
        assert c.sessions[0].classification == cls.INDETERMINATE

    def test_an_unparseable_age_establishes_nothing(self):
        """Zero would read as brand new and spare it silently. Neither direction may be guessed."""
        c = classify(rows=[session(1, "checkout:r:req-x", age="not-an-interval")], progressed=set())
        assert c.sessions[0].age_ms is None
        assert "age-beyond-the-healthy-envelope" in c.sessions[0].failed_conjuncts

    def test_no_boundary_means_no_eligibility(self):
        """An envelope built from too few samples must not authorise anything."""
        thin = Envelope(n=9, p25=4, p50=4, p75=5, p95=7, p99=23, max_ms=49)
        assert thin.boundary_ms is None
        c = classify(envelope=thin, progressed=set())
        assert c.leaked == []


class TestTheEnvelopeIsMeasuredNotChosen:
    def test_the_boundary_is_the_far_outlier_fence(self):
        assert LIVE_ENVELOPE.boundary_ms == pytest.approx(5.0 + 3.0 * 1.0)
        assert "Q3 + 3 x IQR" in LIVE_ENVELOPE.facts()["rule"]

    def test_too_few_samples_refuses_to_produce_a_boundary(self):
        assert Envelope(n=99, p25=4, p50=4, p75=5, p95=7, p99=23, max_ms=49).boundary_ms is None
        assert (
            Envelope(n=100, p25=4, p50=4, p75=5, p95=7, p99=23, max_ms=49).boundary_ms is not None
        )

    def test_the_module_contains_no_hand_picked_duration(self):
        """Parsed, so a "> 5 seconds" added later fails here rather than in review."""
        from aurora_pg_scenarios.agenteats import checkout_envelope

        source = inspect.getsource(checkout_envelope)
        for banned in ("5000", "10000", "30000", "seconds >", "> 5", "> 10"):
            assert banned not in source, f"{banned!r} would be an invented boundary"

    def test_payment_latency_is_not_in_the_arithmetic(self):
        """It is harness-emitted, so a boundary derived from it would be one the harness chose."""
        from aurora_pg_scenarios.agenteats import checkout_envelope

        assert "PaymentAuth" not in inspect.getsource(checkout_envelope.Envelope)


class TestAuthorityRefusesByName:
    def _approved(self, c):
        p = auth.propose(c, source_stop=source_stop())
        return p, approve(p, p.semantic_targets)

    def test_the_happy_path_resolves_identities_to_current_pids(self):
        c = classify()
        _, approval = self._approved(c)
        targets = auth.fresh_preflight(approval, c, source_stop=source_stop())
        assert len(targets) == 9
        assert all(t.pid for t in targets)

    def test_execution_is_refused_while_the_source_is_still_running(self):
        c = classify()
        _, approval = self._approved(c)
        with pytest.raises(auth.Refused, match="source-owned stop receipt"):
            auth.fresh_preflight(approval, c, source_stop=None)

    def test_approving_the_legitimate_session_is_refused_by_name(self):
        c = classify()
        proposal, _ = self._approved(c)
        wider = approve(
            proposal, [*proposal.semantic_targets, "checkout:checkout-2026.08.3:req-legit"]
        )
        with pytest.raises(auth.Refused, match=r"does not equal.*proposal"):
            auth.fresh_preflight(wider, c, source_stop=source_stop())

    def test_approving_the_analytics_session_is_refused(self):
        c = classify()
        proposal, _ = self._approved(c)
        with pytest.raises(auth.Refused, match=r"does not equal.*proposal"):
            auth.fresh_preflight(
                approve(proposal, ["nightly-revenue-rollup"]),
                c,
                source_stop=source_stop(),
            )

    def test_a_new_leak_appearing_after_approval_invalidates_it(self):
        """The race the set comparison exists for. Every approved identity still resolves and is still
        abandoned, so no per-session check fires; what changed is that the evidence now supports a
        *wider* set than the human saw, and the old approval must not authorise it."""
        c = classify()
        _, approval = self._approved(c)
        appeared = classify(
            rows=[*population(), session(50, "checkout:checkout-2026.08.3:req-new")]
        )
        assert len(appeared.leaked) == 10
        with pytest.raises(auth.Refused, match="no longer equals"):
            auth.fresh_preflight(approval, appeared, source_stop=source_stop())

    def test_an_identity_that_no_longer_resolves_is_refused(self):
        c = classify()
        proposal = auth.propose(c, source_stop=source_stop())
        stale = approve(proposal, ["checkout:checkout-2026.08.3:req-vanished"])
        with pytest.raises(auth.Refused, match=r"does not equal.*proposal"):
            auth.fresh_preflight(stale, c, source_stop=source_stop())

    def test_an_expired_proposal_is_refused(self):
        c = classify()
        proposal = auth.propose(c, source_stop=source_stop())
        proposal.taken_at -= auth.OBSERVATION_MAX_AGE_S + 1
        with pytest.raises(auth.Refused, match="re-observe and re-propose"):
            auth.fresh_preflight(
                approve(proposal, proposal.semantic_targets),
                c,
                source_stop=source_stop(),
            )

    def test_policy_is_an_independent_backstop(self):
        rows = population()
        c = classify(rows=rows)
        bad = [target_for(rows[0], age_ms=30_000.0)]
        with pytest.raises(auth.Refused, match="policy refuses"):
            auth.policy_allows(
                bad,
                checkout_role=ROLE,
                envelope=c.envelope,
                first_rows=rows,
                rows=rows,
            )

    def test_policy_refuses_the_legitimate_session_on_its_own_check(self):
        """Isolates the eligibility check from the outside-population one.

        The analytics session trips several policy conditions at once, so a mutation removing any one
        of them stayed invisible. The legitimate in-flight checkout satisfies every condition policy
        checks *except* forward progress, so only that condition can refuse it.
        """
        rows = population()
        c = classify(rows=rows)
        legit_row = next(row for row in rows if int(row["pid"]) == LEGIT_PID)
        legit = [target_for(legit_row, age_ms=7316.0)]
        first = [dict(row) for row in rows]
        next(row for row in first if int(row["pid"]) == LEGIT_PID)["state_change"] = (
            "2026-08-28 09:59:59+00"
        )
        with pytest.raises(auth.Refused, match="state_change advanced"):
            auth.policy_allows(
                legit,
                checkout_role=ROLE,
                envelope=c.envelope,
                first_rows=first,
                rows=rows,
            )

    def test_the_proposal_executes_nothing_and_names_no_sql(self):
        facts = auth.propose(classify(), source_stop=source_stop()).facts()
        assert facts["executed"] is False
        assert facts["requires_human_approval"] is True
        assert "pg_terminate_backend" not in repr(facts)
        assert "SELECT" not in repr(facts)

    def test_the_proposal_contains_no_pid_field_at_any_depth(self):
        facts = auth.propose(classify(), source_stop=source_stop()).facts()

        def keys(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    yield key
                    yield from keys(child)
            elif isinstance(value, list):
                for child in value:
                    yield from keys(child)

        assert not {str(key).lower() for key in keys(facts)} & {
            "pid",
            "current_pid",
            "resolved_pid",
        }


class TestApplicabilityGatesTheProposal:
    def test_no_proposal_when_the_skill_does_not_apply(self):
        """The headroom case. Sessions do satisfy the abandonment contract; the skill's own
        precondition was never established, so nothing is proposed."""
        c = classify()
        assert len(c.leaked) == 9
        assert auth.propose(c, source_stop=source_stop(), skill_applies=False) is None

    def test_no_proposal_when_nothing_is_abandoned(self):
        c = classify(progressed={LEGIT_PID, *range(10, 19)})
        assert c.leaked == []
        assert auth.propose(c, source_stop=source_stop()) is None

    def test_the_excluded_list_names_the_conjunct_each_session_failed(self):
        proposal = auth.propose(classify(), source_stop=source_stop())
        excluded = {e["semantic_identity"]: e["conjuncts_not_satisfied"] for e in proposal.excluded}
        assert excluded["nightly-revenue-rollup"] == ["in-the-affected-population"]
        assert excluded["checkout:checkout-2026.08.3:req-legit"] == [
            "no-forward-progress-between-two-readings"
        ]
