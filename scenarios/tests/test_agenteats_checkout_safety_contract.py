"""Adversarial coverage for the seven safety defects the review found.

Written before the fix, so each one fails first and for the intended reason.

Why this file exists separately from the classification tests
------------------------------------------------------------

The existing suite passed twelve mutations and still missed three of these. That is the limit of
mutation testing: it perturbs logic that exists and cannot reveal a conjunct nobody wrote. ``state``
was absent from the contract entirely, so no mutation of the contract could surface it.

So this file does not mutate. It enumerates the input space Postgres can actually produce - every
relevant ``state`` x ``wait_event_type`` x ``wait_event`` combination - and asserts on what may be
ended rather than on what the code currently computes.

Every test here is also driven through :mod:`specialist_runtime` where the property is observable
there, because the shipped path is the A2A runtime rather than the standalone cycle harness, and a
guarantee that holds only in the harness is not a guarantee.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from aurora_pg_scenarios.agenteats import checkout_authority as auth
from aurora_pg_scenarios.agenteats import checkout_classification as cls
from aurora_pg_scenarios.agenteats.checkout_envelope import Envelope

ROLE = "agenteats_checkout"

#: The envelope measured live: 123 successful checkouts, fence at 8ms.
LIVE_ENVELOPE = Envelope(n=123, p25=4.0, p50=4.0, p75=5.0, p95=7.0, p99=23.0, max_ms=49.0)

#: Old enough to be past the fence by three orders of magnitude, so age is never the reason a case
#: below fails. Each test isolates one conjunct.
OLD = "00:00:28"
REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def completed_friday_skills(tmp_path: Path) -> Path:
    target = tmp_path / "connection-and-session" / "SKILL.md"
    target.parent.mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "checkpoints/02_connection_and_session_skill.md", target)
    return tmp_path


def row(
    pid: int,
    *,
    name: str = "checkout:checkout-2026.08.3:req-a",
    usename: str = ROLE,
    state: str = "idle in transaction",
    wait_type: str | None = "Client",
    wait_event: str | None = "ClientRead",
    age: str = OLD,
    xid: str | None = "1",
    backend_start: str = "2026-08-28 09:00:00+00",
    xact_start: str = "2026-08-28 09:59:00+00",
    state_change: str = "2026-08-28 10:00:00+00",
) -> dict:
    return {
        "pid": pid,
        "application_name": name,
        "usename": usename,
        "state": state,
        "wait_event_type": wait_type,
        "wait_event": wait_event,
        "xact_age": age,
        "backend_xid": xid,
        "backend_start": backend_start,
        "xact_start": xact_start,
        "state_change": state_change,
    }


def classify(rows, *, progressed=None, envelope=LIVE_ENVELOPE, seen_in_first=None):
    """Classify two raw censuses, changing state_change only for progressed rows."""
    moving = progressed or set()
    present = seen_in_first if seen_in_first is not None else {int(r["pid"]) for r in rows}
    first = []
    for current in rows:
        if int(current["pid"]) not in present:
            continue
        before = dict(current)
        if int(current["pid"]) in moving:
            before["state_change"] = "2026-08-28 09:59:59+00"
        first.append(before)
    return cls.classify(rows, envelope, checkout_role=ROLE, first_census=first)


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
        approved_by="safety contract test",
        channel="test-harness",
    )


def target_for(record: dict, *, age_ms: float = 28_000.0) -> auth.Target:
    parts = str(record["application_name"]).split(":")
    return auth.Target(
        semantic_identity=str(record["application_name"]),
        release=parts[1],
        pid=int(record["pid"]),
        age_ms=age_ms,
        backend_start=str(record["backend_start"]),
        xact_start=str(record["xact_start"]),
        backend_xid=str(record["backend_xid"]),
        state_change=str(record["state_change"]),
    )


# ---------------------------------------------------------------------------
# 1. Every relevant state x wait_event_type x wait_event combination
# ---------------------------------------------------------------------------

#: What PostgreSQL can report for a client backend, and whether ending it may ever be authorised.
#:
#: Only one row is eligible. ``idle in transaction`` with ``Client``/``ClientRead`` is a backend that
#: has work outstanding and has stopped being driven. Everything else is either doing something, or
#: holding nothing, or in a state whose meaning this contract has not established.
#:
#: ``ClientWrite`` is the case the review caught: the backend is *streaming results to its client*,
#: which is work in progress. It shares the ``Client`` wait category with ``ClientRead`` and must not
#: share its verdict.
STATE_WAIT_MATRIX: tuple[tuple[str, str | None, str | None, bool, str], ...] = (
    (
        "idle in transaction",
        "Client",
        "ClientRead",
        True,
        "outstanding work, and the client has stopped driving it",
    ),
    (
        "idle in transaction",
        "Client",
        "ClientWrite",
        False,
        "streaming results to its client: work in progress",
    ),
    ("active", "Client", "ClientRead", False, "active is executing, whatever it waits on"),
    ("active", "Client", "ClientWrite", False, "active and streaming results"),
    ("active", "LWLock", "BufferMapping", False, "executing inside the server"),
    ("active", "IO", "DataFileRead", False, "executing, waiting on storage"),
    ("active", "Lock", "transactionid", False, "queued behind another transaction"),
    ("active", None, None, False, "running, not waiting on anything"),
    (
        "idle in transaction (aborted)",
        "Client",
        "ClientRead",
        False,
        "the transaction already failed; its work is gone, so this is not the same decision",
    ),
    # Deliberately contradictory: an `idle` session cannot really hold an xid. Kept that way so the
    # verdict has to come from `state` rather than from the absence of a transaction id, which is the
    # defence-in-depth the review asked for.
    ("idle", "Client", "ClientRead", False, "between transactions: holds nothing to abort"),
    ("idle", None, None, False, "between transactions and not waiting"),
    (
        "fastpath function call",
        "Client",
        "ClientRead",
        False,
        "a state this contract has not modelled",
    ),
    ("disabled", None, None, False, "track_activities is off; nothing is established"),
    (
        "idle in transaction",
        "Timeout",
        "PgSleep",
        False,
        "parked server-side on a timer, which is a different incident with a different fix",
    ),
    (
        "idle in transaction",
        None,
        None,
        False,
        "no wait reported, so it is not established that the client is what it waits for",
    ),
    (
        "idle in transaction",
        "Client",
        None,
        False,
        "wait category without the event establishes less",
    ),
)


@pytest.mark.parametrize(
    "state,wait_type,wait_event,eligible,why",
    STATE_WAIT_MATRIX,
    ids=[f"{s}|{t}|{e}" for s, t, e, _, _ in STATE_WAIT_MATRIX],
)
def test_only_idle_in_transaction_on_clientread_may_ever_be_ended(
    state, wait_type, wait_event, eligible, why
):
    result = classify([row(1, state=state, wait_type=wait_type, wait_event=wait_event)])
    got = result.sessions[0]
    assert got.eligible is eligible, (
        f"state={state!r} wait={wait_type}/{wait_event} classified {got.classification!r}; {why}"
    )


def test_the_eligible_combination_is_exactly_one_row_of_the_matrix():
    """So a later widening of the accepted set has to change this count deliberately."""
    assert sum(1 for *_, eligible, _ in STATE_WAIT_MATRIX if eligible) == 1


def test_a_clientwrite_session_never_reaches_a_proposal():
    """The end-to-end version of the same defect: it must not survive as far as an approval."""
    result = classify([row(1, wait_event="ClientWrite")])
    assert auth.propose(result, source_stop=source_stop()) is None


# ---------------------------------------------------------------------------
# 2. Presence under the same unique identity in both censuses
# ---------------------------------------------------------------------------


class TestProgressRequiresTwoObservations:
    def test_a_session_absent_from_the_first_census_is_not_eligible(self):
        """Absence from the first reading means progress was never observed.

        Reading it as "unchanged" is a fail-open: a session that appeared between the two readings
        would be authorised on the strength of an observation nobody made. The row below is otherwise
        perfect, so only the presence conjunct can refuse it.
        """
        result = classify([row(1), row(2)], seen_in_first={1})
        second = next(s for s in result.sessions if s.pid == 2)
        assert not second.eligible
        assert any("census" in c or "observ" in c for c in second.failed_conjuncts), (
            f"expected a presence conjunct to fail, got {second.failed_conjuncts}"
        )

    def test_a_session_present_in_both_and_unchanged_is_eligible(self):
        """The positive control, so the fix cannot pass by refusing everything."""
        result = classify([row(1)], seen_in_first={1})
        assert result.sessions[0].eligible

    def test_a_session_that_moved_between_readings_is_never_eligible(self):
        result = classify([row(1)], progressed={1}, seen_in_first={1})
        assert not result.sessions[0].eligible

    def test_a_reused_pid_with_a_new_identity_is_not_continuity(self):
        first = [row(1, name="checkout:checkout-2026.08.3:req-old")]
        second = [row(1, name="checkout:checkout-2026.08.3:req-new")]
        result = cls.classify(second, LIVE_ENVELOPE, checkout_role=ROLE, first_census=first)
        assert not result.sessions[0].eligible
        assert "observed-in-both-censuses" in result.sessions[0].failed_conjuncts

    def test_the_same_identity_in_a_new_transaction_is_not_continuity(self):
        first = [row(1, xid="1", xact_start="2026-08-28 09:59:00+00")]
        second = [row(1, xid="2", xact_start="2026-08-28 10:00:01+00")]
        result = cls.classify(second, LIVE_ENVELOPE, checkout_role=ROLE, first_census=first)
        assert not result.sessions[0].eligible
        assert (
            "same-backend-and-transaction-in-both-censuses" in result.sessions[0].failed_conjuncts
        )

    def test_the_same_identity_on_a_replacement_backend_is_not_continuity(self):
        first = [row(1, backend_start="2026-08-28 09:00:00+00")]
        second = [row(1, backend_start="2026-08-28 10:00:01+00")]
        result = cls.classify(second, LIVE_ENVELOPE, checkout_role=ROLE, first_census=first)
        assert not result.sessions[0].eligible


# ---------------------------------------------------------------------------
# 3. Duplicate-identity refusal
# ---------------------------------------------------------------------------


class TestDuplicateIdentitiesAreRefused:
    DUPLICATE = "checkout:checkout-2026.08.3:req-same"

    def test_two_sessions_publishing_one_identity_are_not_eligible(self):
        """An identity that does not identify one session cannot be the unit of authority. Approving
        it would authorise an ambiguous target, and the preflight would resolve it to whichever
        session a dictionary happened to keep."""
        result = classify([row(10, name=self.DUPLICATE), row(11, name=self.DUPLICATE)])
        assert [s.eligible for s in result.sessions] == [False, False]

    def test_the_preflight_refuses_an_ambiguous_identity(self):
        result = classify([row(10, name=self.DUPLICATE), row(11, name=self.DUPLICATE)])
        proposal = auth.propose(result, source_stop=source_stop())
        if proposal is None:
            return  # already refused upstream, which is the stronger outcome
        approval = approve(proposal, [self.DUPLICATE])
        with pytest.raises(auth.Refused, match=r"ambiguous|duplicate|more than one"):
            auth.fresh_preflight(approval, result, source_stop=source_stop())

    def test_distinct_identities_still_resolve_one_to_one(self):
        result = classify([row(10, name="checkout:r:req-a"), row(11, name="checkout:r:req-b")])
        proposal = auth.propose(result, source_stop=source_stop("r"))
        targets = auth.fresh_preflight(
            approve(proposal, proposal.semantic_targets),
            result,
            source_stop=source_stop("r"),
        )
        assert sorted(t.pid for t in targets) == [10, 11]
        assert len({t.semantic_identity for t in targets}) == 2

    def test_an_approval_cannot_repeat_one_proposed_identity(self):
        result = classify([row(10, name="checkout:r:req-a")])
        proposal = auth.propose(result, source_stop=source_stop("r"))
        approval = approve(
            proposal,
            [proposal.semantic_targets[0], proposal.semantic_targets[0]],
        )
        with pytest.raises(auth.Refused, match="more than once"):
            auth.fresh_preflight(approval, result, source_stop=source_stop("r"))

    def test_an_approval_cannot_substitute_an_identity_the_proposal_did_not_offer(self):
        proposed = classify([row(10, name="checkout:r:req-a")])
        proposal = auth.propose(proposed, source_stop=source_stop("r"))
        fresh = classify([row(11, name="checkout:r:req-b")])
        approval = approve(proposal, fresh.semantic_targets)
        with pytest.raises(auth.Refused, match=r"does not equal.*proposal"):
            auth.fresh_preflight(approval, fresh, source_stop=source_stop("r"))


# ---------------------------------------------------------------------------
# 4. Policy independently deriving eligibility from raw evidence
# ---------------------------------------------------------------------------


class TestPolicyIsIndependentOfTheClassifier:
    def test_policy_refuses_a_target_the_raw_rows_do_not_support(self):
        """Independence means: widening the classifier must not widen policy. So policy is given the
        census rows and re-derives, rather than reading the classifier's own verdict."""
        rows = [row(1, state="active", wait_event="ClientWrite")]
        widened = classify(rows)
        # Simulate a classifier that wrongly marked it abandoned.
        for session in widened.sessions:
            object.__setattr__(session, "classification", cls.LEAKED)
        targets = [target_for(rows[0])]
        with pytest.raises(auth.Refused):
            auth.policy_allows(
                targets,
                checkout_role=ROLE,
                envelope=LIVE_ENVELOPE,
                first_rows=rows,
                rows=rows,
            )

    def test_policy_accepts_what_the_raw_rows_do_support(self):
        rows = [row(1)]
        targets = [target_for(rows[0])]
        auth.policy_allows(
            targets,
            checkout_role=ROLE,
            envelope=LIVE_ENVELOPE,
            first_rows=rows,
            rows=rows,
        )

    def test_policy_derives_the_complete_set_instead_of_only_checking_supplied_targets(self):
        rows = [
            row(1, name="checkout:r:req-a"),
            row(2, name="checkout:r:req-b"),
        ]
        with pytest.raises(auth.Refused, match="derived a different semantic target set"):
            auth.policy_allows(
                [target_for(rows[0])],
                checkout_role=ROLE,
                envelope=LIVE_ENVELOPE,
                first_rows=rows,
                rows=rows,
            )

    def test_policy_signature_takes_raw_evidence(self):
        """If policy can only see the classification, it cannot be independent of it."""
        import inspect

        parameters = inspect.signature(auth.policy_allows).parameters
        assert "rows" in parameters
        assert "first_rows" in parameters
        assert "fresh" not in parameters


# ---------------------------------------------------------------------------
# 5. Identity-preserving execution through the final termination statement
# ---------------------------------------------------------------------------


class TestTerminationCarriesTheApprovedIdentity:
    def test_the_execution_statement_binds_identity_not_only_a_pid(self):
        """A bare pid is reusable. Between the preflight and the statement, the backend holding that
        pid can be a different session, so the destructive statement has to re-assert the identity it
        was authorised against rather than trusting a number."""
        statement = auth.termination_statement(
            target=target_for(row(18431)),
            role=ROLE,
        )
        assert "18431" in statement
        assert "checkout:checkout-2026.08.3:req-a" in statement
        assert "pg_terminate_backend" in statement
        assert "backend_start = TIMESTAMPTZ" in statement
        assert "xact_start = TIMESTAMPTZ" in statement
        assert "backend_xid::text" in statement
        assert "state_change = TIMESTAMPTZ" in statement

    def test_the_statement_is_a_single_guarded_shape(self):
        statement = auth.termination_statement(target=target_for(row(1)), role=ROLE)
        assert ";" not in statement.rstrip(";"), "one statement, no batching"

    def test_an_identity_containing_a_quote_is_refused_rather_than_interpolated(self):
        with pytest.raises(ValueError, match="identity"):
            auth.termination_statement(
                target=target_for(row(1, name="checkout:r:req'--")), role=ROLE
            )


# ---------------------------------------------------------------------------
# 6. Source-owned stop evidence, with census stability as corroboration
# ---------------------------------------------------------------------------


class TestSourceStopIsNotInferredFromACensus:
    def test_replacement_churn_at_a_constant_count_is_not_stable(self):
        """Two readings with the same number of sessions but different identities means the producer
        replaced them. A count comparison reports that as stable."""
        before = {"checkout:r:req-a", "checkout:r:req-b"}
        after = {"checkout:r:req-c", "checkout:r:req-d"}
        assert len(before) == len(after)
        assert auth.population_stable(before, after) is False

    def test_a_stable_identity_set_is_only_corroboration(self):
        same = {"checkout:r:req-a", "checkout:r:req-b"}
        assert auth.population_stable(same, set(same)) is True

    def test_a_shrinking_set_with_no_new_identity_is_stable(self):
        assert auth.population_stable({"a", "b"}, {"a"}) is True

    def test_any_new_identity_is_regrowth(self):
        assert auth.population_stable({"a"}, {"a", "b"}) is False

    def test_a_boolean_or_stable_set_cannot_cross_preflight(self):
        result = classify([row(1)])
        proposal = auth.propose(result, source_stop=None)
        approval = approve(proposal, proposal.semantic_targets)
        with pytest.raises(auth.Refused, match="source-owned stop receipt"):
            auth.fresh_preflight(approval, result, source_stop=None)

    def test_a_source_receipt_must_cover_the_target_release(self):
        result = classify([row(1)])
        proposal = auth.propose(result, source_stop=None)
        approval = approve(proposal, proposal.semantic_targets)
        with pytest.raises(auth.Refused, match="receipt covers"):
            auth.fresh_preflight(approval, result, source_stop=source_stop("another-release"))


# ---------------------------------------------------------------------------
# 7. Measured postconditions with no literal pass values
# ---------------------------------------------------------------------------


class TestPostconditionsAreMeasured:
    def test_no_postcondition_is_a_literal_true(self):
        """One of them was ``True``, written by hand, and reported as proven."""
        import ast
        import inspect

        from aurora_pg_scenarios.agenteats import friday_cycle

        source = inspect.getsource(friday_cycle._postconditions)
        tree = ast.parse(source.strip())
        literals = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            for key, value in zip(node.keys, node.values, strict=False):
                if (
                    isinstance(key, ast.Constant)
                    and isinstance(value, ast.Constant)
                    and value.value is True
                ):
                    literals.append(key.value)
        assert literals == [], f"hardcoded passing postconditions: {literals}"

    def test_no_reported_step_is_a_literal_true(self):
        """The same defect one layer out.

        ``report.add(name, True, ...)`` reports a step as established without measuring it. One step
        did exactly that, and it is the same failure as the hardcoded postcondition: a green line in a
        report that nothing observed.
        """
        import ast
        import inspect

        from aurora_pg_scenarios.agenteats import friday_cycle

        source = inspect.getsource(friday_cycle)
        offenders = []
        for node in ast.walk(ast.parse(source)):
            if not (isinstance(node, ast.Call) and ast.unparse(node.func).endswith("report.add")):
                continue
            if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                if node.args[1].value is True:
                    offenders.append(ast.unparse(node.args[0])[:60])
        assert offenders == [], f"steps reported as passing without measurement: {offenders}"


# ---------------------------------------------------------------------------
# The shipped path, not only the harness
# ---------------------------------------------------------------------------


class TestTheSpecialistRuntimeUsesThisContract:
    """The A2A runtime is what participants and DevOps Agent reach. A safety contract that holds only
    in ``friday_cycle`` is not the shipped guarantee."""

    @pytest.fixture(autouse=True)
    def _no_model(self, monkeypatch):
        """The specialist's narrative step calls Bedrock. A unit test must not.

        Left on, these tests took 49 seconds and made a network call per case. The deterministic
        verdicts are what is under test; the model's reading is not.
        """
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr

        monkeypatch.setenv("AGENTEATS_AGENT_ENABLE_MODEL", "0")
        monkeypatch.setattr(sr, "PROGRESS_WINDOW_S", 0)

    def _runner(self, rows, budget_headroom=0):
        class Fake:
            def execute(self, sql: str):
                if "rolconnlimit" in sql:
                    return [
                        {
                            "rolname": ROLE,
                            "connection_limit": 10,
                            "in_use": 10 - budget_headroom,
                            "headroom": budget_headroom,
                        }
                    ]
                if "pg_stat_activity" in sql and "wait_event" in sql:
                    return rows
                if "checkout_attempts" in sql:
                    return [
                        {"n": 123, "p25": 4, "p50": 4, "p75": 5, "p95": 7, "p99": 23, "max_ms": 49}
                    ]
                return []

        return Fake()

    def test_dependency_failures_are_sanitized_in_the_a2a_result(self):
        import json

        from aurora_pg_scenarios.agenteats import specialist_handoff as sh
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr

        secret = "postgresql://admin:super-secret@db.internal/workshop"

        class BrokenRunner:
            def execute(self, _sql: str):
                raise RuntimeError(secret)

        handoff = sh.SpecialistHandoff(
            incident_id="inc-sanitized",
            source_actor="test-harness",
            target_actor="agenteats-agent",
            customer_symptom="checkout failing",
            affected_service="checkout",
            consultation_type=sh.CHECKOUT_CONNECTION_INVESTIGATION,
            reason_for_consultation="database evidence required",
            established_facts=["checkout failures rose after the deploy"],
        )

        out = sr.consult_agent(handoff, runner=BrokenRunner())

        encoded = json.dumps(out)
        assert secret not in encoded
        assert "RuntimeError" not in encoded
        assert any("evidence query failed" in item for item in out["unknowns"])

    def test_model_dependency_failures_are_sanitized(self, monkeypatch):
        from aurora_pg_scenarios.agenteats import specialist_handoff as sh
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr

        secret = "bedrock credential super-secret"
        monkeypatch.setenv("AGENTEATS_AGENT_ENABLE_MODEL", "1")
        monkeypatch.setattr(
            sr,
            "_specialist_system_prompt",
            lambda _revisions: (_ for _ in ()).throw(RuntimeError(secret)),
        )
        handoff = sh.SpecialistHandoff(
            incident_id="inc-model-sanitized",
            source_actor="test-harness",
            target_actor="agenteats-agent",
            customer_symptom="checkout failing",
            affected_service="checkout",
            consultation_type=sh.CHECKOUT_CONNECTION_INVESTIGATION,
            reason_for_consultation="database evidence required",
            established_facts=["checkout failures rose after the deploy"],
        )

        reading = sr._agent_reading(handoff, [])

        assert reading["invoked"] is False
        assert reading["reason"] == "specialist model invocation failed"
        assert secret not in str(reading)

    def test_one_failed_evidence_step_establishes_nothing_and_records_no_trajectory(
        self,
        completed_friday_skills,
    ):
        """The trajectory is a record of what ran, not a constant the proof compares to itself.

        Every step of the fixed plan is load-bearing for the authority chain, including the one
        the local interpretation does not read. With it missing the consultation must declare
        the unknown, propose nothing, and carry no read-only trajectory for the hosted proof.
        """
        from aurora_pg_scenarios.agenteats import checkout_leak as leak
        from aurora_pg_scenarios.agenteats import hosted_friday
        from aurora_pg_scenarios.agenteats import specialist_handoff as sh
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr

        handoff = sh.SpecialistHandoff(
            incident_id="inc-partial",
            source_actor="test-harness",
            target_actor="agenteats-agent",
            customer_symptom="checkout failing",
            affected_service="checkout",
            consultation_type=sh.CHECKOUT_CONNECTION_INVESTIGATION,
            reason_for_consultation="database evidence required",
            established_facts=["failures rose after the deploy"],
        )
        rows = [
            row(1, name="checkout:checkout-2026.08.3:req-a"),
            row(2, name="checkout:checkout-2026.08.3:req-b"),
        ]
        healthy = self._runner(rows)

        class OwnedRowsBroken:
            def execute(self, sql: str):
                if sql == leak.owned_rows_sql():
                    raise RuntimeError("owned-rows query timed out")
                return healthy.execute(sql)

        complete = sr.consult_agent(
            handoff, runner=self._runner(rows), skills_dir=completed_friday_skills
        )
        assert complete["cleanup_eligibility"] == sh.CLEANUP_ELIGIBLE
        assert complete["specialist_runtime"]["authority_trajectory"] == list(
            hosted_friday.READ_ONLY_TRAJECTORY
        )
        assert complete["specialist_runtime"]["statements_run"] == [
            name for name, _, _ in sr.EVIDENCE_PLAN
        ]

        out = sr.consult_agent(
            handoff, runner=OwnedRowsBroken(), skills_dir=completed_friday_skills
        )
        assert out["cleanup_eligibility"] == sh.CLEANUP_NOT_ESTABLISHED
        assert "evidence plan did not complete" in out["cleanup_reason"]
        assert "owned-rows" in out["cleanup_reason"]
        assert out["proposal"] is None
        assert out["specialist_runtime"]["authority_trajectory"] == []
        assert "owned-rows" not in out["specialist_runtime"]["statements_run"]
        assert any("owned-rows" in item for item in out["unknowns"])
        with pytest.raises(hosted_friday.HostedProofRefused, match="read-only trajectory"):
            # The trajectory check is the proof's first gate, so nothing after it is reached.
            hosted_friday.execute_proof(
                out,
                approval_receipt=None,
                source_stop_receipt=None,
                first_rows=[],
                rows=[],
                checkout_role=ROLE,
                envelope=None,
                executor=lambda _targets: {},
                measure_postconditions=lambda: {},
                now_epoch=0.0,
            )

    def test_the_authored_contract_changes_the_shipped_runtime_behavior(
        self,
        completed_friday_skills,
    ):
        from aurora_pg_scenarios.agenteats import specialist_handoff as sh
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr

        handoff = sh.SpecialistHandoff(
            incident_id="inc-1",
            source_actor="test-harness",
            target_actor="agenteats-agent",
            customer_symptom="checkout failing",
            affected_service="checkout",
            consultation_type=sh.CHECKOUT_CONNECTION_INVESTIGATION,
            reason_for_consultation="database evidence required",
            established_facts=["failures rose after the deploy"],
        )
        # Distinct identities: two sessions sharing one would be refused by the duplicate-identity
        # conjunct, which is correct and not what this test is about.
        rows = [
            row(1, name="checkout:checkout-2026.08.3:req-a"),
            row(2, name="checkout:checkout-2026.08.3:req-b"),
        ]
        starter = sr.consult_agent(handoff, runner=self._runner(rows))
        assert starter["cleanup_eligibility"] == sh.CLEANUP_NOT_ESTABLISHED
        assert starter["proposal"] is None
        assert starter["specialist_runtime"]["skill_contract"]["status"] == "NOT_ESTABLISHED"

        out = sr.consult_agent(
            handoff,
            runner=self._runner(rows),
            skills_dir=completed_friday_skills,
        )
        assert out["applicability"] == sh.APPLIES
        assert out["session_groups"], "the runtime must report the population it classified"
        assert out["cleanup_eligibility"] == sh.CLEANUP_ELIGIBLE, out["cleanup_reason"]
        assert out["proposal"], "the shipped path must carry the bounded proposal it derived"
        assert out["proposal"]["executed"] is False
        assert len(out["proposal"]["semantic_targets"]) == 2
        assert out["specialist_runtime"]["skill_contract"]["status"] == "ESTABLISHED"
        assert out["specialist_runtime"]["skill_contract"]["skill_revisions"]

    def test_the_runtime_never_proposes_ending_an_active_session(
        self,
        completed_friday_skills,
    ):
        from aurora_pg_scenarios.agenteats import specialist_handoff as sh
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr

        handoff = sh.SpecialistHandoff(
            incident_id="inc-2",
            source_actor="test-harness",
            target_actor="agenteats-agent",
            customer_symptom="checkout failing",
            affected_service="checkout",
            consultation_type=sh.CHECKOUT_CONNECTION_INVESTIGATION,
            reason_for_consultation="database evidence required",
            established_facts=["failures rose"],
        )
        rows = [row(1, state="active", wait_event="ClientWrite")]
        out = sr.consult_agent(
            handoff,
            runner=self._runner(rows),
            skills_dir=completed_friday_skills,
        )
        blob = repr(out)
        assert "abandoned-checkout" not in blob, "an active session must never be marked abandoned"

    def test_headroom_makes_cleanup_ineligible_even_when_sessions_match(
        self,
        completed_friday_skills,
    ):
        from aurora_pg_scenarios.agenteats import specialist_handoff as sh
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr

        handoff = sh.SpecialistHandoff(
            incident_id="inc-negative",
            source_actor="test-harness",
            target_actor="agenteats-agent",
            customer_symptom="checkout is healthy",
            affected_service="checkout",
            consultation_type=sh.CHECKOUT_CONNECTION_INVESTIGATION,
            reason_for_consultation="confirm whether cleanup applies",
            established_facts=["new connections are admitted"],
        )
        rows = [
            row(1, name="checkout:checkout-2026.08.3:req-a"),
            row(2, name="checkout:checkout-2026.08.3:req-b"),
        ]
        out = sr.consult_agent(
            handoff,
            runner=self._runner(rows, budget_headroom=8),
            skills_dir=completed_friday_skills,
        )

        assert out["applicability"] == sh.DOES_NOT_APPLY
        assert out["cleanup_eligibility"] == sh.CLEANUP_NOT_ESTABLISHED
        assert out["proposal"] is None
        assert "does not apply" in out["cleanup_reason"]
        assert out["session_groups"], "classification evidence remains visible"

    def test_active_clientwrite_is_not_narrated_as_an_abandoned_client_wait(self):
        from aurora_pg_scenarios.agenteats import specialist_handoff as sh
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr

        findings, _ = sr.gather_evidence(
            self._runner([row(1, state="active", wait_event="ClientWrite")])
        )
        applicability, interpretation, _ = sr.interpret(findings)
        assert applicability == sh.APPLIES
        assert "not uniformly idle in transaction on Client/ClientRead" in interpretation
        assert "rather than executing a statement" not in interpretation

    def test_an_unconstructable_runner_degrades_to_inconclusive(
        self,
        monkeypatch,
        completed_friday_skills,
    ):
        from aurora_pg_scenarios.agenteats import specialist_handoff as sh
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr

        handoff = sh.SpecialistHandoff(
            incident_id="inc-no-runner",
            source_actor="test-harness",
            target_actor="agenteats-agent",
            customer_symptom="checkout failing",
            affected_service="checkout",
            consultation_type=sh.CHECKOUT_CONNECTION_INVESTIGATION,
            reason_for_consultation="database evidence required",
            established_facts=["checkout failures increased after the release"],
        )

        def unavailable():
            raise RuntimeError("no Aurora configuration")

        monkeypatch.setattr(sr, "_runner", unavailable)
        monkeypatch.setenv(sr.ENV_ENABLE_AGENT, "0")
        out = sr.consult_agent(handoff, skills_dir=completed_friday_skills)
        assert out["applicability"] == sh.INCONCLUSIVE
        assert out["cleanup_eligibility"] == sh.CLEANUP_NOT_ESTABLISHED
        assert out["proposal"] is None
        assert any("evidence plane is unreachable" in item for item in out["unknowns"])

    def test_a_missing_requested_skill_is_not_replaced_by_the_default(
        self,
        monkeypatch,
        tmp_path,
    ):
        from aurora_pg_scenarios.agenteats import specialist_handoff as sh
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr

        handoff = sh.SpecialistHandoff(
            incident_id="inc-missing-skill",
            source_actor="test-harness",
            target_actor="agenteats-agent",
            customer_symptom="checkout failing",
            affected_service="checkout",
            consultation_type=sh.CHECKOUT_CONNECTION_INVESTIGATION,
            reason_for_consultation="database evidence required",
            established_facts=["checkout failures increased"],
        )
        captured = {}

        def reading(_handoff, _findings, revisions=None):
            captured["revisions"] = revisions
            return {"invoked": False, "reason": "test capture"}

        monkeypatch.setattr(sr, "_agent_reading", reading)
        out = sr.consult_agent(
            handoff,
            runner=self._runner([]),
            skills_dir=tmp_path,
        )

        assert out["specialist_runtime"]["skill_contract"]["status"] == "NOT_ESTABLISHED"
        assert captured["revisions"] == ()

    def test_unknown_role_budget_cannot_be_replaced_by_model_applicability(
        self, monkeypatch, completed_friday_skills
    ):
        from aurora_pg_scenarios.agenteats import specialist_handoff as sh
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr

        handoff = sh.SpecialistHandoff(
            incident_id="inc-missing-budget",
            source_actor="test-harness",
            target_actor="agenteats-agent",
            customer_symptom="checkout needs review",
            affected_service="checkout",
            consultation_type=sh.CHECKOUT_CONNECTION_INVESTIGATION,
            reason_for_consultation="independent database observations required",
            established_facts=["reference checkout succeeded"],
        )

        class MissingRole:
            def execute(self, _sql):
                return []

        monkeypatch.setattr(
            sr, "_agent_reading", lambda *_: pytest.fail("model cannot close missing evidence")
        )
        out = sr.consult_agent(handoff, runner=MissingRole(), skills_dir=completed_friday_skills)
        assert out["applicability"] == sh.INCONCLUSIVE
        assert out["proposal"] is None
        assert out["specialist_runtime"]["agent"]["invoked"] is False

    def test_the_specialist_loads_fridays_authored_skill(self):
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr

        prompt, revisions = sr._specialist_system_prompt()

        assert "## Loaded specialist skill" in prompt
        assert "Recover checkout headroom without ending legitimate work" in prompt
        assert set(revisions) == {"connection-and-session"}

    def test_the_specialist_model_defaults_to_the_shared_agent_model(self, monkeypatch):
        from aurora_pg_scenarios.agenteats import specialist_runtime as sr
        from workshop_backend.agent_service import DEFAULT_AGENT_MODEL_ID

        monkeypatch.delenv(sr.ENV_AGENT_MODEL_ID, raising=False)
        monkeypatch.delenv("WORKSHOP_AGENT_MODEL_ID", raising=False)
        assert sr._agent_model_id() == DEFAULT_AGENT_MODEL_ID

        monkeypatch.setenv("WORKSHOP_AGENT_MODEL_ID", "shared-override")
        assert sr._agent_model_id() == "shared-override"

        monkeypatch.setenv(sr.ENV_AGENT_MODEL_ID, "specialist-override")
        assert sr._agent_model_id() == "specialist-override"
