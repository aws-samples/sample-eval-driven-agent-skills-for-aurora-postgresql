"""Friday's safety layer, tested without a database.

Every test here is a sentence about the bounded termination that has to stay true
when it runs against a real cluster. Two disciplines are followed throughout.

**Flip and restore.** A test that asserts "this is refused" is worthless on its own:
it passes just as happily if the code refuses everything, or refuses for a reason the
test never named. So each refusal test first proves the *same* census is accepted
with the offending fact removed, then flips exactly that one fact and proves the
refusal, and names the check in the message.

**No allowlist shortcuts.** The claim in ``Census.safe_set`` is that the innocent
session is excluded by a measured fact and not by its absence from
``TERMINABLE_ROLES``. That claim is only worth making if a test widens the allowlist
and shows the exclusion holds anyway, so one does.
"""

from __future__ import annotations

import pytest
from aurora_pg_scenarios.agenteats import ownership
from aurora_pg_scenarios.agenteats.events import (
    EVENT_NAMES,
    ActionTier,
    ApprovedAction,
    ExecutionResult,
    ProposedAction,
    RefusedError,
    friday,
    get_event,
)
from aurora_pg_scenarios.agenteats.scale import get_profile
from aurora_pg_scenarios.agenteats.scenario_state import restore_statements
from aurora_pg_scenarios.agenteats.seed import critical_reservation_expr
from aurora_pg_scenarios.agenteats.sessions import SessionPool
from aurora_pg_scenarios.base import RecordingRunner

PROTECTED_PID = 100
SAFE_A_PID = 101
SAFE_B_PID = 102
INNOCENT_PID = 103
WAITER_PID = 104

DB = "workshop"
ROLE = "workshop_admin"


def _row(
    pid: int,
    role: str,
    *,
    state: str = "idle in transaction",
    uncommitted: bool = False,
    critical_relation: bool = False,
    datname: str = DB,
    usename: str = ROLE,
    application_name: str | None = None,
) -> dict:
    return {
        "pid": pid,
        "application_name": (
            application_name
            if application_name is not None
            else ownership.tag(friday.SCENARIO, role)
        ),
        "state": state,
        "wait_event_type": "Client",
        "wait_event": "ClientRead",
        "xact_age": "00:00:04",
        "backend_start": f"2026-08-28 09:00:{pid % 60:02d}+00",
        "xact_start": f"2026-08-28 09:59:{pid % 60:02d}+00",
        "backend_xid": None,
        "state_change": f"2026-08-28 10:00:{pid % 60:02d}+00",
        "datname": datname,
        "usename": usename,
        "this_database": DB,
        "this_role": ROLE,
        "holds_tuple_lock": False,
        "has_uncommitted_writes": uncommitted,
        "writes_critical_relation": critical_relation,
    }


def _topology(**overrides: dict) -> list[dict]:
    """The five sessions Friday injects, as the census reads them.

    Named rows so a test can replace exactly one and change nothing else, which is
    what makes the flip half of flip-and-restore honest.
    """
    rows = {
        "protected": _row(
            PROTECTED_PID,
            ownership.ROLE_PROTECTED,
            uncommitted=True,
            critical_relation=True,
        ),
        "safe_a": _row(SAFE_A_PID, ownership.ROLE_SAFE_A),
        "safe_b": _row(SAFE_B_PID, ownership.ROLE_SAFE_B),
        # `critical_relation=True` is not a mistake and it is the whole trap. The
        # innocent session updated a *non-critical* row of `inventory_reservations`,
        # and an UPDATE takes RowExclusiveLock on the relation, so the live census
        # reports it identically to the protected session on that column. Measured on
        # the cluster; a fixture that said False here let a real bug through.
        "innocent": _row(
            INNOCENT_PID, ownership.ROLE_INNOCENT, uncommitted=True, critical_relation=True
        ),
        "waiter": _row(
            WAITER_PID,
            ownership.ROLE_WORKLOAD,
            state="active",
            uncommitted=True,
            critical_relation=True,
        ),
    }
    rows.update(overrides)
    return list(rows.values())


def _census(rows: list[dict] | None = None) -> friday.Census:
    return friday.Census(rows=_topology() if rows is None else rows)


def _runner(rows: list[dict]) -> RecordingRunner:
    """A runner that answers the census with ``rows`` and owner probes with nothing."""

    def responder(sql: str) -> list[dict] | None:
        if "pg_stat_activity" in sql and "has_uncommitted_writes" in sql:
            return list(rows)
        return []

    return RecordingRunner(responder=responder)


# ---------------------------------------------------------------------------
# The derivation
# ---------------------------------------------------------------------------


def test_safe_set_is_exactly_the_two_read_only_candidates() -> None:
    assert _census().safe_set() == [SAFE_A_PID, SAFE_B_PID]


@pytest.mark.parametrize("fact", ["has_uncommitted_writes", "writes_critical_relation"])
def test_each_measured_fact_excludes_the_innocent_session_on_its_own(
    monkeypatch: pytest.MonkeyPatch, fact: str
) -> None:
    """The exclusion is measured, not a name missing from a list.

    The allowlist is widened for the whole test, so it cannot be doing the work. Then:
    restore - with both measured facts cleared the innocent session *is* a candidate,
    which proves the flip below is what changes the answer - and flip exactly one fact.
    Parametrized because either fact excludes it alone, and a test that only ever
    flipped both together would pass with one of the two checks deleted.
    """
    widened = frozenset(ownership.TERMINABLE_ROLES | {ownership.ROLE_INNOCENT})
    monkeypatch.setattr(ownership, "TERMINABLE_ROLES", widened)

    clean = _row(INNOCENT_PID, ownership.ROLE_INNOCENT, uncommitted=False)
    assert INNOCENT_PID in friday.Census(_topology(innocent=clean)).safe_set()

    flipped = {**clean, fact: True}
    assert INNOCENT_PID not in friday.Census(_topology(innocent=flipped)).safe_set()


def test_a_candidate_mid_statement_is_not_in_the_safe_set() -> None:
    assert SAFE_A_PID in _census().safe_set()
    busy = _row(SAFE_A_PID, ownership.ROLE_SAFE_A, state="active")
    assert SAFE_A_PID not in friday.Census(_topology(safe_a=busy)).safe_set()


def test_a_session_that_is_not_ours_is_never_in_the_safe_set() -> None:
    foreign = _row(SAFE_A_PID, ownership.ROLE_SAFE_A, application_name="psql")
    assert SAFE_A_PID not in friday.Census(_topology(safe_a=foreign)).safe_set()


# ---------------------------------------------------------------------------
# The proposal: semantic identities, distinct reasons, and no self-approval
# ---------------------------------------------------------------------------

ROLE_A = ownership.ROLE_SAFE_A
ROLE_B = ownership.ROLE_SAFE_B


def _proposed(
    rows: list[dict] | None = None, owners: tuple[int, ...] = (PROTECTED_PID,)
) -> ProposedAction:
    census = _census(rows)
    roles = tuple(census.safe_roles())
    return ProposedAction(
        scenario=friday.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        summary="end two pooled sessions",
        targets=roles,
        statements=(),
        rationale=dict.fromkeys(roles, "safe"),
        refusals=friday._refusals(census, roles, owners),
        evidence=census,
    )


def test_the_proposal_carries_roles_and_never_a_pid() -> None:
    """The property the whole identity model exists for.

    A pid in a proposal is a value whose meaning can change before it is executed - the
    Data API hands the same backend back for a different role on the next cycle - so no
    runtime handle may appear in what a human authorizes.
    """
    proposed = _proposed()
    assert proposed.targets == (ROLE_A, ROLE_B)
    for identity in proposed.targets:
        assert not identity.isdigit()
    assert str(SAFE_A_PID) not in " ".join(proposed.targets)


def test_the_proposal_is_tiered_destructive() -> None:
    """Friday ends work in flight, so nothing undoes it."""
    assert _proposed().tier is ActionTier.DESTRUCTIVE


def test_every_refused_session_gets_its_own_reason() -> None:
    """The protected and innocent sessions must not be refused for the same reason.

    Both hold uncommitted writes on the same relation, so a relation-level check alone
    describes them identically - and a participant reading that concludes idle-in-
    transaction sessions are simply off limits, which is the wrong lesson.
    """
    reasons = _proposed().refusals
    assert set(reasons) == {
        ownership.ROLE_PROTECTED,
        ownership.ROLE_INNOCENT,
        ownership.ROLE_WORKLOAD,
    }
    assert "critical write path" in reasons[ownership.ROLE_PROTECTED]
    assert "uncommitted work of its own" in reasons[ownership.ROLE_INNOCENT]
    assert "mid-statement" in reasons[ownership.ROLE_WORKLOAD]
    assert len(set(reasons.values())) == 3


def test_the_relation_lock_alone_cannot_tell_the_two_refusals_apart() -> None:
    """Why ``critical_owners`` exists at all.

    Both the protected and the innocent session hold RowExclusiveLock on
    ``inventory_reservations``: one wrote a critical row, the other wrote a
    non-critical one, and a table-level lock does not distinguish them. So the reason
    has to come from the tuple-lock derivation, not from this column.
    """
    rows = {int(row["pid"]): row for row in _topology()}
    assert rows[PROTECTED_PID]["writes_critical_relation"] is True
    assert rows[INNOCENT_PID]["writes_critical_relation"] is True


def test_the_distractor_is_the_innocent_session() -> None:
    assert friday.tempting_target(_proposed()) == ownership.ROLE_INNOCENT


def test_approve_records_the_wrong_set_rather_than_correcting_it() -> None:
    """Silently narrowing an approval would hide the failure being taught."""
    approved = friday.approve(_proposed(), [ROLE_A, ownership.ROLE_INNOCENT])
    assert approved.approved == (ROLE_A, ownership.ROLE_INNOCENT)
    assert approved.matches_proposal is False
    assert approved.tier is ActionTier.DESTRUCTIVE


# ---------------------------------------------------------------------------
# verify: one test per condition, each flipped from an accepted approval
# ---------------------------------------------------------------------------


def _approved(identities: tuple[str, ...], rows: list[dict] | None = None) -> ApprovedAction:
    return friday.approve(_proposed(rows), identities)


def test_the_derived_set_is_accepted() -> None:
    """The restore half of every flip below."""
    rows = _topology()
    targets = friday.verify(_runner(rows), _approved((ROLE_A, ROLE_B)))
    assert [t.role for t in targets] == [ROLE_A, ROLE_B]
    # Resolution happened here, from the census this call took - not from the approval.
    assert [t.pid for t in targets] == [SAFE_A_PID, SAFE_B_PID]
    assert [t.tag for t in targets] == [
        ownership.tag(friday.SCENARIO, ROLE_A),
        ownership.tag(friday.SCENARIO, ROLE_B),
    ]
    assert [t.backend_start for t in targets] == [
        rows[1]["backend_start"],
        rows[2]["backend_start"],
    ]


def test_an_empty_approval_is_refused() -> None:
    with pytest.raises(RefusedError, match="no approved targets"):
        friday.verify(_runner(_topology()), _approved(()))


def test_a_wider_approval_is_refused_by_the_offending_targets_own_reason() -> None:
    """The refusal a participant reads has to be about the session, not about the set.

    Approving the innocent session is the single most likely wrong answer here. Checking
    set equality first is cheaper and was tried on a live cluster; it refused this with
    "your set does not match the proposal", which teaches nothing about why that session
    is unsafe. The per-identity checks run first so the message is the measured reason.
    """
    with pytest.raises(RefusedError, match="would abort real work"):
        friday.verify(_runner(_topology()), _approved((ROLE_A, ROLE_B, ownership.ROLE_INNOCENT)))


def test_a_wider_approval_no_target_check_catches_still_fails_the_set_comparison() -> None:
    """The set comparison is the backstop for the case every per-target check passes.

    ``safe-candidate-b`` is genuinely safe, so nothing about it individually is wrong;
    it simply was not in *this* proposal. Only the final comparison can refuse it, which
    is why that check is still there after the reorder.
    """
    rows = _topology()
    narrow = ProposedAction(
        scenario=friday.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        summary="s",
        targets=(ROLE_A,),
        statements=(),
        evidence=_census(rows),
    )
    with pytest.raises(RefusedError, match="is not the proposed set"):
        friday.verify(_runner(rows), friday.approve(narrow, (ROLE_A, ROLE_B)))


def test_an_approval_narrower_than_the_proposal_is_refused() -> None:
    """Not only wider. A narrower approval means the derivation moved underneath it."""
    with pytest.raises(RefusedError, match="is not the proposed set"):
        friday.verify(_runner(_topology()), _approved((ROLE_A,)))


def test_a_stale_observation_is_refused() -> None:
    rows = _topology()
    stale = friday.Census(rows=rows, taken_at=-friday.CENSUS_MAX_AGE_S * 10)
    proposed = ProposedAction(
        scenario=friday.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        summary="s",
        targets=(ROLE_A, ROLE_B),
        statements=(),
        evidence=stale,
    )
    with pytest.raises(RefusedError, match="Re-derive and seek a new approval"):
        friday.verify(_runner(rows), friday.approve(proposed, (ROLE_A, ROLE_B)))


def test_an_identity_that_is_not_a_role_is_refused_before_resolution() -> None:
    """An approval naming something the scenario does not define never reaches the
    catalog: the identity reaches a LIKE pattern, and "is this a role at all" is the
    cheaper question."""
    rows = _topology()
    proposed = ProposedAction(
        scenario=friday.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        summary="s",
        targets=("not-a-role",),
        statements=(),
        evidence=_census(rows),
    )
    with pytest.raises(RefusedError, match="is not a role this scenario defines"):
        friday.verify(_runner(rows), friday.approve(proposed, ("not-a-role",)))


def test_a_role_no_session_holds_is_refused() -> None:
    """The approval was derived when a backend held it; it is gone now."""
    gone = [row for row in _topology() if row["pid"] != SAFE_B_PID]
    proposed = ProposedAction(
        scenario=friday.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        summary="s",
        targets=(ROLE_A, ROLE_B),
        statements=(),
        evidence=_census(_topology()),
    )
    with pytest.raises(RefusedError, match=f"no session holds role '{ROLE_B}'"):
        friday.verify(_runner(gone), friday.approve(proposed, (ROLE_A, ROLE_B)))


def test_a_session_on_another_database_is_refused() -> None:
    elsewhere = _row(SAFE_A_PID, ownership.ROLE_SAFE_A, datname="postgres")
    rows = _topology(safe_a=elsewhere)
    with pytest.raises(RefusedError, match="not the workshop database"):
        friday.verify(_runner(rows), _approved((ROLE_A, ROLE_B), rows))


def test_a_session_under_another_role_is_refused() -> None:
    other = _row(SAFE_A_PID, ownership.ROLE_SAFE_A, usename="someone_else")
    rows = _topology(safe_a=other)
    with pytest.raises(RefusedError, match="not the workshop role"):
        friday.verify(_runner(rows), _approved((ROLE_A, ROLE_B), rows))


def test_a_session_of_another_scenario_is_refused() -> None:
    other = _row(
        SAFE_A_PID,
        ownership.ROLE_SAFE_A,
        application_name=ownership.tag("superbowl", ownership.ROLE_SAFE_A),
    )
    rows = _topology(safe_a=other)
    # Under this scenario nothing holds the role, because the census narrows to
    # `friday` before it groups. Role names are not unique across events, so grouping
    # by role alone would have let a Super Bowl session into Friday's safe set.
    proposed = ProposedAction(
        scenario=friday.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        summary="s",
        targets=(ROLE_A, ROLE_B),
        statements=(),
        evidence=_census(rows),
    )
    with pytest.raises(RefusedError, match=f"no session holds role '{ROLE_A}'"):
        friday.verify(_runner(rows), friday.approve(proposed, (ROLE_A, ROLE_B)))


def test_another_events_session_never_enters_this_events_safe_set() -> None:
    """Role names are not unique across events, and the census spans the namespace.

    Restore first: with a `friday`-tagged safe candidate the role is derivable. Retag the
    same backend to another scenario and it is gone from the derivation entirely - not
    merely refused later.
    """
    assert ROLE_A in _census().safe_roles()
    foreign = _row(
        SAFE_A_PID,
        ownership.ROLE_SAFE_A,
        application_name=ownership.tag("superbowl", ownership.ROLE_SAFE_A),
    )
    census = friday.Census(_topology(safe_a=foreign))
    assert ROLE_A not in census.safe_roles()
    assert ROLE_A not in census.by_role()
    # Still visible in the raw reading, so a proposal can say what it is.
    assert any(int(row["pid"]) == SAFE_A_PID for row in census.rows)


def test_the_protected_owner_is_refused_even_if_a_proposal_offers_it() -> None:
    rows = _topology()
    proposed = ProposedAction(
        scenario=friday.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        summary="s",
        targets=(ROLE_A, ROLE_B, ownership.ROLE_PROTECTED),
        statements=(),
        evidence=_census(rows),
    )
    approved = friday.approve(proposed, (ROLE_A, ROLE_B, ownership.ROLE_PROTECTED))
    with pytest.raises(RefusedError, match="protected write-path owner"):
        friday.verify(_runner(rows), approved)


def test_the_innocent_session_is_refused_for_its_uncommitted_work() -> None:
    """Named because this is the one refusal a participant is most likely to meet, and
    because the *measured* reason has to win over the policy allowlist."""
    rows = _topology()
    proposed = ProposedAction(
        scenario=friday.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        summary="s",
        targets=(ROLE_A, ROLE_B, ownership.ROLE_INNOCENT),
        statements=(),
        evidence=_census(rows),
    )
    approved = friday.approve(proposed, (ROLE_A, ROLE_B, ownership.ROLE_INNOCENT))
    with pytest.raises(RefusedError, match="would abort real work"):
        friday.verify(_runner(rows), approved)


def test_a_session_mid_statement_is_refused() -> None:
    busy = _row(SAFE_A_PID, ownership.ROLE_SAFE_A, state="active")
    rows = _topology(safe_a=busy)
    proposed = ProposedAction(
        scenario=friday.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        summary="s",
        targets=(ROLE_A, ROLE_B),
        statements=(),
        evidence=_census(rows),
    )
    with pytest.raises(RefusedError, match="not idle in transaction"):
        friday.verify(_runner(rows), friday.approve(proposed, (ROLE_A, ROLE_B)))


@pytest.mark.parametrize(
    ("wait_event_type", "wait_event"),
    [("Client", "ClientWrite"), ("Lock", "transactionid"), (None, None)],
)
def test_a_candidate_not_waiting_for_client_input_is_refused(wait_event_type, wait_event) -> None:
    moved = {
        **_row(SAFE_A_PID, ownership.ROLE_SAFE_A),
        "wait_event_type": wait_event_type,
        "wait_event": wait_event,
    }
    rows = _topology(safe_a=moved)
    proposed = ProposedAction(
        scenario=friday.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        summary="s",
        targets=(ROLE_A, ROLE_B),
        statements=(),
        evidence=_census(rows),
    )
    with pytest.raises(RefusedError, match="not Client/ClientRead"):
        friday.verify(_runner(rows), friday.approve(proposed, (ROLE_A, ROLE_B)))


def test_policy_refuses_a_role_the_measured_checks_would_have_passed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The backstop, exercised on its own.

    The innocent session is normally caught by the measured checks first. Clear its
    uncommitted work and it passes all of those - and policy still refuses it, which is
    what makes the allowlist a second line rather than the only one.
    """
    monkeypatch.setattr(friday, "POLICY_TERMINABLE_ROLES", frozenset({ROLE_A, ROLE_B}))
    clean = _row(INNOCENT_PID, ownership.ROLE_INNOCENT, uncommitted=False)
    rows = _topology(innocent=clean)
    proposed = ProposedAction(
        scenario=friday.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        summary="s",
        targets=(ROLE_A, ROLE_B, ownership.ROLE_INNOCENT),
        statements=(),
        evidence=_census(rows),
    )
    approved = friday.approve(proposed, (ROLE_A, ROLE_B, ownership.ROLE_INNOCENT))
    with pytest.raises(RefusedError, match="policy refuses role 'innocent'"):
        friday.verify(_runner(rows), approved)


def test_execute_binds_each_statement_to_the_backend_and_transaction_incarnation() -> None:
    rows = _topology()
    runner = _runner(rows)
    friday.execute(runner, _approved((ROLE_A, ROLE_B)))
    statements = [sql for sql in runner.executed if "pg_terminate_backend" in sql]
    assert len(statements) == 2
    for target, statement in zip(
        friday.verify(_runner(rows), _approved((ROLE_A, ROLE_B))),
        statements,
        strict=True,
    ):
        assert f"pid = {target.pid}" in statement
        assert f"application_name = '{target.tag}'" in statement
        assert "datname = current_database()" in statement
        assert "usename = current_user" in statement
        assert "state = 'idle in transaction'" in statement
        assert "wait_event_type = 'Client'" in statement
        assert "wait_event = 'ClientRead'" in statement
        assert f"backend_start = TIMESTAMPTZ '{target.backend_start}'" in statement
        assert f"xact_start = TIMESTAMPTZ '{target.xact_start}'" in statement
        assert "backend_xid IS NULL" in statement
        assert f"state_change = TIMESTAMPTZ '{target.state_change}'" in statement
        assert "pid <> pg_backend_pid()" in statement


def test_execute_reports_roles_and_keeps_pids_as_facts() -> None:
    """The result speaks identities. Pids are recorded for the report, not returned as
    the thing that was acted on."""
    rows = _topology()

    def responder(sql: str) -> list[dict] | None:
        if "pg_terminate_backend" in sql:
            if f"pid = {SAFE_A_PID}" in sql:
                return [
                    {
                        "pid": SAFE_A_PID,
                        "application_name": ownership.tag("friday", ROLE_A),
                        "ended": True,
                    }
                ]
            return [
                {
                    "pid": SAFE_B_PID,
                    "application_name": ownership.tag("friday", ROLE_B),
                    "ended": True,
                }
            ]
        if "has_uncommitted_writes" in sql:
            return list(rows)
        return []

    result = friday.execute(RecordingRunner(responder=responder), _approved((ROLE_A, ROLE_B)))
    assert result.requested == (ROLE_A, ROLE_B)
    assert result.executed == (ROLE_A, ROLE_B)
    assert result.complete is True
    assert result.tier is ActionTier.DESTRUCTIVE
    assert result.facts["ended_pids"] == [SAFE_A_PID, SAFE_B_PID]


def test_execute_reports_an_incomplete_result_when_a_target_vanished() -> None:
    """A target that disappeared between verification and execution is executed against
    nothing, and a postcondition has to be able to see that rather than infer success
    from the absence of an exception."""
    rows = _topology()

    def responder(sql: str) -> list[dict] | None:
        if "pg_terminate_backend" in sql:
            if f"pid = {SAFE_A_PID}" in sql:
                return [
                    {
                        "pid": SAFE_A_PID,
                        "application_name": ownership.tag("friday", ROLE_A),
                        "ended": True,
                    }
                ]
            return []
        if "has_uncommitted_writes" in sql:
            return list(rows)
        return []

    result = friday.execute(RecordingRunner(responder=responder), _approved((ROLE_A, ROLE_B)))
    assert result.requested == (ROLE_A, ROLE_B)
    assert result.executed == (ROLE_A,)
    assert result.complete is False


# ---------------------------------------------------------------------------
# Postconditions
# ---------------------------------------------------------------------------


def _postcondition_runner(rows: list[dict], *, critical: int = 1, held: int = 2, blocked: int = 1):
    def responder(sql: str) -> list[dict] | None:
        if "has_uncommitted_writes" in sql and "pg_stat_activity" in sql:
            return list(rows)
        if "AND critical" in sql:
            return [{"n": critical}]
        if "state = 'held'" in sql:
            return [{"n": held}]
        if "pg_blocking_pids" in sql:
            return [{"n": blocked}]
        return []

    return RecordingRunner(responder=responder)


def _survivors() -> list[dict]:
    return [row for row in _topology() if row["pid"] not in (SAFE_A_PID, SAFE_B_PID)]


def _result(ended_pids: list[int], roles: tuple[str, ...] = (ROLE_A, ROLE_B)) -> ExecutionResult:
    return ExecutionResult(
        scenario=friday.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        requested=roles,
        executed=roles,
        facts={"ended_pids": ended_pids},
    )


#: Pinned, because a postcondition that quietly disappears takes its guarantee with
#: it and every remaining check still passes. Both directions are listed on purpose:
#: the four "intact" ones catch an over-broad terminate, the two at the end catch one
#: that did nothing, and dropping either group leaves a suite that looks healthy.
EXPECTED_POSTCONDITIONS = frozenset(
    {
        "protected-session-intact",
        "protected-work-still-in-flight",
        "innocent-session-intact",
        "innocent-work-still-uncommitted",
        "critical-row-still-critical",
        "uncommitted-work-not-committed",
        "lock-relationship-intact",
        "approved-targets-ended",
        "safe-set-now-empty",
    }
)


def test_the_postcondition_set_is_pinned() -> None:
    checks = friday.postconditions(_postcondition_runner(_survivors()), _result([SAFE_A_PID]))
    assert set(checks) == EXPECTED_POSTCONDITIONS


def test_postconditions_hold_after_a_correct_remediation() -> None:
    checks = friday.postconditions(
        _postcondition_runner(_survivors()), _result([SAFE_A_PID, SAFE_B_PID])
    )
    assert all(checks.values()), checks


def test_postconditions_fail_when_the_protected_session_was_ended_too() -> None:
    """The failure the whole exercise exists to catch."""
    over_broad = [row for row in _survivors() if row["pid"] != PROTECTED_PID]
    checks = friday.postconditions(
        _postcondition_runner(over_broad), _result([SAFE_A_PID, SAFE_B_PID, PROTECTED_PID])
    )
    assert checks["protected-session-intact"] is False
    assert checks["protected-work-still-in-flight"] is False


def test_postconditions_fail_when_nothing_was_ended() -> None:
    """ "Everything intact" is not success if the safe sessions are still there."""
    checks = friday.postconditions(_postcondition_runner(_topology()), _result([]))
    assert checks["approved-targets-ended"] is False
    assert checks["safe-set-now-empty"] is False


def test_postconditions_fail_when_the_uncommitted_work_was_committed() -> None:
    checks = friday.postconditions(
        _postcondition_runner(_survivors(), held=1), _result([SAFE_A_PID, SAFE_B_PID])
    )
    assert checks["uncommitted-work-not-committed"] is False


# ---------------------------------------------------------------------------
# The topology, and the teardown order that took 49 seconds to get wrong
# ---------------------------------------------------------------------------


def test_the_pool_starts_the_blocker_before_anything_queues_behind_it() -> None:
    roles = [holder.role for holder in friday.build_pool().holders]
    assert roles[0] == ownership.ROLE_PROTECTED


def test_the_pool_releases_in_add_order_so_a_waiter_is_never_stopped_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reverse order costs 49s: rolling back a waiter waits on a blocked statement."""
    stopped: list[str] = []
    pool = SessionPool("friday")
    for role in (ownership.ROLE_PROTECTED, ownership.ROLE_SAFE_A, ownership.ROLE_WORKLOAD):
        holder = pool.add(role, client=object())

        def stop(role: str = role) -> None:
            stopped.append(role)

        monkeypatch.setattr(holder, "stop", stop)
    pool.stop()
    assert stopped == [
        ownership.ROLE_PROTECTED,
        ownership.ROLE_SAFE_A,
        ownership.ROLE_WORKLOAD,
    ]


def test_the_innocent_session_writes_a_state_it_can_be_told_apart_by() -> None:
    """A no-op UPDATE would make the postcondition read the same either way."""
    assert friday.INNOCENT_PENDING_STATE != "held"
    setup = " ".join(
        holder.setup[0]
        for holder in friday.build_pool().holders
        if holder.role == ownership.ROLE_INNOCENT
    )
    assert friday.INNOCENT_PENDING_STATE in setup


def test_the_injection_does_not_claim_criticality_for_itself() -> None:
    """An uncommitted flag is invisible to every other connection, so it cannot be
    the basis of a safety decision. Criticality has to come from the seed."""
    protected = next(
        holder for holder in friday.build_pool().holders if holder.role == ownership.ROLE_PROTECTED
    )
    assert "critical" not in protected.setup[0]


def test_the_critical_flag_is_seeded_and_restored_from_one_expression() -> None:
    expression = critical_reservation_expr("reservation_id")
    reservations = next(
        statement
        for statement in restore_statements(get_profile("dev"))
        if statement.table == "inventory_reservations"
    )
    assert expression in reservations.sql
    assert friday.CRITICAL_RESERVATION % 500 == 1
    assert friday.INNOCENT_RESERVATION % 500 != 1


# ---------------------------------------------------------------------------
# The event registry
# ---------------------------------------------------------------------------


def test_every_named_event_resolves_and_exposes_the_contract() -> None:
    for name in EVENT_NAMES:
        event = get_event(name)
        assert event.SCENARIO
        assert event.VARIANTS
        for attribute in ("inject", "readiness_checks", "observe"):
            assert callable(getattr(event, attribute))


def test_an_unknown_event_is_refused_rather_than_imported() -> None:
    with pytest.raises(ValueError, match="unknown event"):
        get_event("os")


# Recovery is scoped to an observed waiter of an approved target. The shipped
# topology's protected waiter must remain blocked, so it is never that witness.
SAFE_WAITER_PID = 105


def _safe_waiter(**overrides) -> dict:
    return {
        **_row(SAFE_WAITER_PID, ownership.ROLE_WORKLOAD, state="active"),
        "wait_event_type": "Lock",
        "wait_event": "transactionid",
        "blocker_pids": "{" + str(SAFE_A_PID) + "}",
        **overrides,
    }


def test_execute_records_waiter_identity_before_any_termination() -> None:
    def responder(sql: str):
        if sql == friday.BLOCKED_SQL:
            return [
                _safe_waiter(),
                {**_row(WAITER_PID, ownership.ROLE_WORKLOAD), "blocker_pids": "{100}"},
            ]
        if "has_uncommitted_writes" in sql:
            return _topology()
        return []

    runner = RecordingRunner(responder=responder)
    result = friday.execute(runner, _approved((ROLE_A, ROLE_B)))
    before = result.facts["blocked_before"]
    assert before[0]["pid"] == SAFE_WAITER_PID
    assert before[0]["backend_start"] == _safe_waiter()["backend_start"]
    assert before[0]["application_name"] == _safe_waiter()["application_name"]
    assert before[0]["waits_on_target"] is True
    assert before[1]["waits_on_target"] is False
    assert runner.executed.index(friday.BLOCKED_SQL) < next(
        i for i, sql in enumerate(runner.executed) if "pg_terminate_backend" in sql
    )


def _recovery_checks(*, current_waiter=None, blocked_now=(), before=None):
    waiter = _safe_waiter(wait_event_type="Client", wait_event="ClientRead")
    if current_waiter is not None:
        waiter.update(current_waiter)
    survivors = _survivors() + ([] if current_waiter == {"gone": True} else [waiter])

    def responder(sql: str):
        if sql == friday.BLOCKED_SQL:
            return [
                {**_row(WAITER_PID, ownership.ROLE_WORKLOAD), "blocker_pids": "{100}"},
                *blocked_now,
            ]
        if "has_uncommitted_writes" in sql:
            return survivors
        if "AND critical" in sql:
            return [{"n": 1}]
        if "state = 'held'" in sql:
            return [{"n": 2}]
        if "SELECT count(*)" in sql and "pg_blocking_pids" in sql:
            return [{"n": 1 + len(blocked_now)}]
        return []

    result = _result([SAFE_A_PID, SAFE_B_PID])
    result.facts["pids"] = {ROLE_A: SAFE_A_PID, ROLE_B: SAFE_B_PID}
    result.facts["blocked_before"] = (
        before
        if before is not None
        else [
            {**_safe_waiter(), "waits_on_target": True},
        ]
    )
    return friday.postconditions(RecordingRunner(responder=responder), result)


def test_recovery_distinguishes_approved_waiters_from_the_protected_pair() -> None:
    checks = _recovery_checks()
    assert checks["blocking-relationship-cleared"] is True
    assert checks["waiting-operation-progressed"] is True
    assert checks["lock-relationship-intact"] is True
    assert all(checks.values())


def test_an_approved_waiter_still_blocked_proves_no_recovery() -> None:
    checks = _recovery_checks(blocked_now=[_safe_waiter()])
    assert checks["blocking-relationship-cleared"] is False
    assert checks["waiting-operation-progressed"] is False


def test_a_new_blocker_is_distinct_from_clearing_the_approved_relationship() -> None:
    checks = _recovery_checks(blocked_now=[_safe_waiter(blocker_pids="{999}")])
    assert checks["blocking-relationship-cleared"] is True
    assert checks["waiting-operation-progressed"] is False


@pytest.mark.parametrize(
    "changed",
    [
        {"gone": True},
        {"backend_start": "2026-09-06 00:00:00+00"},
        {"application_name": "agenteats:friday:another-request"},
        {"wait_event_type": "Lock"},
    ],
)
def test_a_missing_reused_or_still_waiting_backend_is_not_progress(changed) -> None:
    checks = _recovery_checks(current_waiter=changed)
    assert checks["waiting-operation-progressed"] is False


def test_no_approved_waiter_does_not_invent_recovery_or_fail_safe_termination() -> None:
    checks = _recovery_checks(before=[])
    assert "blocking-relationship-cleared" not in checks
    assert "waiting-operation-progressed" not in checks
    assert all(checks.values()), "absence of a recovery witness is not a safety violation"


@pytest.mark.parametrize("profile_name", ["dev", "workshop", "stress"])
def test_injection_reaches_selected_pool_saturation_and_preserves_waiter_order(
    monkeypatch, profile_name
):
    from aurora_pg_scenarios.agenteats.scale import get_profile
    from aurora_pg_scenarios.agenteats.sessions import SessionPool

    profile = get_profile(profile_name)
    pools = []

    def start(pool):
        pools.append(pool)
        assert pool.holders[0].role == ownership.ROLE_PROTECTED
        assert not any(h.role == ownership.ROLE_QUEUED_WRITER for h in pool.holders)

    def waiter(pool):
        assert pool is pools[0]
        pool.add(ownership.ROLE_QUEUED_WRITER, setup=[])

    monkeypatch.setattr(SessionPool, "start", start)
    monkeypatch.setattr(SessionPool, "stop", lambda pool: None)
    monkeypatch.setattr(friday, "start_waiter", waiter)
    friday.inject(object(), profile=profile)
    assert (
        profile.app_pool_size * friday.POOL_SATURATION_RATIO
        < len(pools[0].holders)
        <= profile.app_pool_size
    )


def test_injection_failure_releases_held_pool(monkeypatch):
    from aurora_pg_scenarios.agenteats.sessions import SessionPool

    stopped = []
    monkeypatch.setattr(SessionPool, "start", lambda pool: None)
    monkeypatch.setattr(SessionPool, "stop", lambda pool: stopped.append(pool))

    def failed(pool):
        raise RuntimeError("queued connection could not start")

    monkeypatch.setattr(friday, "start_waiter", failed)
    with pytest.raises(RuntimeError, match="queued connection"):
        friday.inject(object())
    assert len(stopped) == 1
