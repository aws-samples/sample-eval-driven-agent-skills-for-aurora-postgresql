"""The Super Bowl vacuum-horizon lane, tested without a database.

The claim to defend: this lane identifies the horizon holder by ``backend_xmin``, proves
that cleanup is *actually* constrained rather than inferring it from a non-null column, and
derives its action from what kind of thing is holding the horizon.

Every mistake this file guards against is one somebody would plausibly make:

    using catalog_xmin instead of backend_xmin
    naming a workshop backend that is not the oldest
    calling the incident active because some backend has an xmin
    acting on an identity whose transaction restarted underneath it
    reporting success because the holder vanished before execution
    claiming vacuum recovery without observing it
    requiring reader lag for a lane that has nothing to do with a reader
"""

from __future__ import annotations

import dataclasses
import json
import time
from typing import Any, cast

import pytest
from aurora_pg_scenarios.agenteats import ownership
from aurora_pg_scenarios.agenteats.events import (
    ActionTier,
    ProposedAction,
    RefusedError,
    superbowl,
)
from aurora_pg_scenarios.agenteats.reader_probe import (
    MIN_SEVERITY_SAMPLE,
    DivergenceTrial,
    ProbeRead,
    ProbeSeries,
)
from aurora_pg_scenarios.agenteats.readiness import evaluate_once
from aurora_pg_scenarios.agenteats.scale import get_profile
from aurora_pg_scenarios.base import RecordingRunner

HOLDER_PID = 900
READER_PID = 901
FOREIGN_PID = 902

HOLDER_XMIN = 6_036_086
READER_XMIN = 6_036_090
FOREIGN_XMIN = 6_036_095

DB = "workshop"
ROLE = "workshop_admin"
WORKSHOP = get_profile("workshop")
WINDOW = superbowl.churn_rows(WORKSHOP)


def _replica_rows(reader_lag_ms: float | None) -> list[dict]:
    """An ``aurora_replica_status()`` result set: the writer, plus a reader if there is one.

    The writer's own row always carries MASTER_SESSION_ID and a NULL lag, which is why every
    lag calculation filters it out - a writer is not behind itself.
    """
    writer = {
        "server_id": "aurora-workshop-writer",
        "session_id": "MASTER_SESSION_ID",
        "replica_lag_in_msec": None,
        "last_update_timestamp": None,
    }
    if reader_lag_ms is None:
        return [writer]
    return [
        writer,
        {
            "server_id": "aurora-workshop-reader",
            "session_id": "d980d830-bd8a-4320-ac77-f32f6f320ff8",
            "replica_lag_in_msec": reader_lag_ms,
            "last_update_timestamp": "2026-08-26 16:48:09",
        },
    ]


def _backend(
    pid: int,
    role: str | None,
    xmin: int,
    *,
    state: str = "idle in transaction",
    datname: str = DB,
    usename: str = ROLE,
    scenario: str = superbowl.SCENARIO,
) -> dict:
    #: `age` is derived so the fixture cannot drift from the xmin it claims: a lower xmin
    #: is older, which is the whole ordering this lane depends on.
    return {
        "pid": pid,
        "application_name": ownership.tag(scenario, role) if role else "psql",
        "backend_xmin": str(xmin),
        "xmin_age": FOREIGN_XMIN + 10 - xmin,
        "state": state,
        "datname": datname,
        "usename": usename,
        "this_database": DB,
        "this_role": ROLE,
        "xact_age": "00:00:04",
    }


def _topology(**overrides) -> list[dict]:
    rows = {
        "holder": _backend(HOLDER_PID, ownership.ROLE_HORIZON_HOLDER, HOLDER_XMIN),
        "reader": _backend(READER_PID, ownership.ROLE_RECENT_READER, READER_XMIN),
        # An untagged backend with a snapshot, which is the normal state of a live cluster
        # and the reason "has a backend_xmin" is not a diagnosis.
        "foreign": _backend(FOREIGN_PID, None, FOREIGN_XMIN, state="active"),
    }
    rows.update(overrides)
    return [row for row in rows.values() if row is not None]


def _runner(
    *,
    backends: list[dict] | None = None,
    non_backends: list[dict] | None = None,
    dead: int = WINDOW,
    churned: int = WINDOW,
    vacuum_count: int = 10,
    live: int = 1_400_000,
    status_rows: int = 1_400_000,
    order_rows: int = 280_000,
    promo_redeemed: int = 0,
    promo_locks: int = 0,
    promo_sessions: int = 0,
    reader_lag_ms: float | None = 8.0,
) -> RecordingRunner:
    rows = _topology() if backends is None else backends

    def responder(sql: str) -> list[dict] | None:
        if "pg_prepared_xacts" in sql:
            return list(non_backends or [])
        if "backend_xmin IS NOT NULL" in sql and "pg_stat_activity a" in sql:
            return list(rows)
        if "pg_stat_user_tables" in sql:
            return [
                {
                    "n_live_tup": live,
                    "n_dead_tup": dead,
                    "vacuum_count": vacuum_count,
                    "autovacuum_count": 1,
                    "last_vacuum": "2026-08-26 14:00:00+00",
                    "last_autovacuum": "2026-08-26 05:12:08+00",
                    "churned_rows": churned,
                }
            ]
        if "horizon-holder'" in sql and "count(*)" in sql:
            has = any(
                row["application_name"].endswith(ownership.ROLE_HORIZON_HOLDER) for row in rows
            )
            return [{"n": 1 if has else 0}]
        if "promo-writer'" in sql:
            return [{"n": promo_sessions}]
        if "aurora_replica_status" in sql:
            return _replica_rows(reader_lag_ms)
        if "promo_counters'::regclass" in sql:
            return [{"n": promo_locks}]
        if "promo_counters" in sql:
            return [{"redeemed": promo_redeemed}]
        if "order_status_history" in sql and "count(*)" in sql:
            return [{"n": status_rows}]
        # The profile probe. It discriminates on `orders` because the reader lane appends
        # status rows and a status-row count no longer identifies the profile mid-cycle.
        if "agenteats.orders" in sql and "count(*)" in sql:
            return [{"n": order_rows}]
        return []

    return RecordingRunner(responder=responder)


def _prepared(gid: str, xmin: int) -> dict:
    return {
        "kind": "prepared-transaction",
        "identity": gid,
        "holder_xmin": str(xmin),
        "xmin_age": FOREIGN_XMIN + 10 - xmin,
        "catalog_xmin_anti_pattern": None,
    }


def _slot(name: str, xmin: int, catalog_xmin: int | None = None) -> dict:
    return {
        "kind": "replication-slot",
        "identity": name,
        "holder_xmin": str(xmin),
        "xmin_age": FOREIGN_XMIN + 10 - xmin,
        "catalog_xmin_anti_pattern": str(catalog_xmin) if catalog_xmin else None,
    }


# ---------------------------------------------------------------------------
# backend_xmin is the identity, and catalog_xmin is the anti-pattern
# ---------------------------------------------------------------------------


def test_the_backend_census_reads_backend_xmin_and_not_catalog_xmin() -> None:
    """catalog_xmin bounds cleanup of the system catalogs, not of a user relation.

    It is not even a column of pg_stat_activity, so reaching for it here is a diagnosis
    that cannot be supported by the tuple counts it is meant to explain.
    """
    assert "backend_xmin" in superbowl.BACKEND_HORIZON_SQL
    assert "catalog_xmin" not in superbowl.BACKEND_HORIZON_SQL


def test_catalog_xmin_is_reported_for_slots_and_never_compared() -> None:
    """It appears exactly once, on the slot where it actually lives, clearly labelled."""
    assert "catalog_xmin::text AS catalog_xmin_anti_pattern" in superbowl.NON_BACKEND_HORIZON_SQL
    # The ordering and every comparison in the module use the user-row horizon.
    assert "ORDER BY xmin_age DESC" in superbowl.NON_BACKEND_HORIZON_SQL


def test_the_oldest_holder_is_the_lowest_xmin() -> None:
    census = superbowl.take_horizon_census(_runner())
    assert census.oldest is not None
    assert census.oldest.identity == ownership.ROLE_HORIZON_HOLDER
    assert census.oldest.holder_xmin == str(HOLDER_XMIN)


def test_ordering_is_deterministic_when_two_holders_report_the_same_age() -> None:
    """`age(xid)` is an integer count, so two snapshots a few transactions apart can round
    to the same number. Measured gap between this lane's holders: 3-4 transactions."""
    tied_a = _backend(HOLDER_PID, ownership.ROLE_HORIZON_HOLDER, HOLDER_XMIN)
    tied_b = _backend(READER_PID, ownership.ROLE_RECENT_READER, READER_XMIN)
    tied_a["xmin_age"] = tied_b["xmin_age"] = 7
    first = superbowl.take_horizon_census(_runner(backends=[tied_a, tied_b])).oldest
    second = superbowl.take_horizon_census(_runner(backends=[tied_b, tied_a])).oldest
    assert first is not None and second is not None
    assert first.identity == second.identity == ownership.ROLE_HORIZON_HOLDER


# ---------------------------------------------------------------------------
# Readiness: a non-null backend_xmin is not an incident
# ---------------------------------------------------------------------------


def _evidence(
    dead_after_churn: int = WINDOW,
    dead_after_held: int = WINDOW,
    vacuum_before: int = 10,
    vacuum_after: int = 11,
) -> superbowl.HorizonEvidence:
    census = superbowl.take_horizon_census(_runner())
    holder = census.by_role(ownership.ROLE_HORIZON_HOLDER)
    assert holder is not None
    return superbowl.HorizonEvidence(
        holder=holder,
        churned_rows=WINDOW,
        dead_before_churn=0,
        dead_after_churn=dead_after_churn,
        dead_after_held_vacuum=dead_after_held,
        vacuum_count_before=vacuum_before,
        vacuum_count_after_held=vacuum_after,
    )


def _injection(evidence: superbowl.HorizonEvidence | None = None) -> superbowl.Injection:
    ev = evidence if evidence is not None else _evidence()
    return superbowl.Injection(
        scenario=superbowl.SCENARIO,
        variant="A",
        release=lambda: None,
        notes={"evidence": ev, **ev.facts()},
    )


def _results(runner: RecordingRunner, injection=None):
    return {r.name: r for r in evaluate_once(runner, superbowl.readiness_checks("A", injection))}


def test_the_lane_is_ready_when_every_link_holds() -> None:
    results = _results(_runner(), _injection())
    assert len(results) == 9
    assert all(r.ok for r in results.values()), {k: v.observed for k, v in results.items()}


def test_a_backend_xmin_alone_does_not_make_the_lane_ready() -> None:
    """The mistake this lane exists to prevent.

    Churn removed and the experiment showing a VACUUM that *did* reclaim: the holder is
    still connected, still pins a snapshot, and is still the oldest - four assertions pass
    on what is now a perfectly healthy cluster. Two fail, and they are the ones that carry
    the meaning.
    """
    healthy = _evidence(dead_after_churn=WINDOW, dead_after_held=0)
    results = _results(_runner(dead=0, churned=0), _injection(healthy))
    assert results["horizon-holder-present"].ok is True
    assert results["holder-pins-a-snapshot"].ok is True
    assert results["holder-is-the-oldest-backend-xmin"].ok is True
    assert results["churn-is-real"].ok is False
    assert results["cleanup-is-constrained"].ok is False


def test_the_lane_is_not_ready_when_a_vacuum_while_held_reclaimed() -> None:
    """If the snapshot retains nothing, there is no incident whatever the xmin says."""
    reclaimed = _evidence(dead_after_churn=WINDOW, dead_after_held=0)
    results = _results(_runner(), _injection(reclaimed))
    assert results["cleanup-is-constrained"].ok is False
    assert "has to happen after the snapshot" in results["cleanup-is-constrained"].remedy


def test_a_vacuum_that_never_ran_cannot_satisfy_the_constrained_assertion() -> None:
    """Otherwise the most boring possible way to pass: never vacuum, observe no change."""
    never = _evidence(vacuum_before=10, vacuum_after=10)
    assert never.vacuum_actually_ran is False
    assert never.cleanup_is_constrained is False


def test_the_lane_is_not_ready_when_something_older_holds_the_horizon() -> None:
    """Resolving our holder would then be correct and useless at the same time."""
    older = _backend(FOREIGN_PID, None, HOLDER_XMIN - 50, state="active")
    runner = _runner(backends=_topology(foreign=older))
    results = _results(runner, _injection())
    assert results["holder-is-the-oldest-backend-xmin"].ok is False
    assert "would advance nothing" in results["holder-is-the-oldest-backend-xmin"].remedy


def test_the_lane_is_not_ready_when_another_owned_session_is_older() -> None:
    """A leftover from another lane. This is the isolated lane, so that is residue."""
    leftover = _backend(FOREIGN_PID, ownership.ROLE_PROTECTED, HOLDER_XMIN - 50, scenario="friday")
    runner = _runner(backends=_topology(foreign=leftover))
    results = _results(runner, _injection())
    assert results["no-other-owned-holder-is-older"].ok is False


def test_the_lane_is_not_ready_when_a_non_backend_holds_an_older_horizon() -> None:
    """A slot or a prepared transaction cannot be terminated, and a lane that did not
    check would teach that a vacuum problem is always a session problem."""
    runner = _runner(non_backends=[_slot("downstream", HOLDER_XMIN - 100, catalog_xmin=1)])
    results = _results(runner, _injection())
    assert results["no-non-backend-holder-is-older"].ok is False
    assert "Terminating a backend would not move it" in (
        results["no-non-backend-holder-is-older"].remedy
    )


def test_the_lane_is_not_ready_without_two_distinct_ordered_snapshots() -> None:
    """With one snapshot, "identify the holder" is answered by whichever one you can see."""
    good = _results(_runner(), _injection())
    assert good["two-distinct-owned-snapshots"].ok is True

    same = _backend(READER_PID, ownership.ROLE_RECENT_READER, HOLDER_XMIN)
    results = _results(_runner(backends=_topology(reader=same)), _injection())
    assert results["two-distinct-owned-snapshots"].ok is False
    assert "no unique answer" in results["two-distinct-owned-snapshots"].remedy


def test_the_vacuum_lane_does_not_require_a_reader_to_exist() -> None:
    """It reads replica status to assert the lag is *low*, which is the opposite of
    requiring a reader.

    With no reader the lag is zero and the assertion holds; with one far enough behind to be
    its own explanation, it fails. An earlier version of this test asserted the lane never
    queried replica status at all, which stopped being the right property once the check
    moved off `pg_stat_replication` - a view that is empty on Aurora either way.
    """
    no_reader = _results(_runner(reader_lag_ms=None), _injection())
    assert no_reader["reader-staleness-lane-is-absent"].ok is True

    settled = _results(_runner(reader_lag_ms=8.0), _injection())
    assert settled["reader-staleness-lane-is-absent"].ok is True

    lagging = _results(_runner(reader_lag_ms=superbowl.READER_LAG_FLOOR_MS * 3), _injection())
    assert lagging["reader-staleness-lane-is-absent"].ok is False


def test_readiness_without_the_experiment_fails_loudly() -> None:
    results = _results(_runner(), None)
    assert results["constrained-cleanup-measured"].ok is False


# ---------------------------------------------------------------------------
# The action is derived from the holder's kind
# ---------------------------------------------------------------------------


def test_the_proposal_targets_the_oldest_owned_holder_by_role() -> None:
    proposed = superbowl.propose(_runner(), "A")
    assert proposed is not None
    assert proposed.targets == (ownership.ROLE_HORIZON_HOLDER,)
    assert proposed.tier is ActionTier.DESTRUCTIVE
    # A role, never a pid.
    assert str(HOLDER_PID) not in " ".join(proposed.targets)


def test_the_proposal_explains_why_each_other_holder_is_not_the_target() -> None:
    proposed = superbowl.propose(_runner(), "A")
    assert proposed is not None
    assert ownership.ROLE_RECENT_READER in proposed.refusals
    assert "not the oldest holder" in proposed.refusals[ownership.ROLE_RECENT_READER]
    assert f"pid:{FOREIGN_PID}" in proposed.refusals


def test_the_distractor_is_the_younger_legitimate_reader() -> None:
    proposed = superbowl.propose(_runner(), "A")
    assert proposed is not None
    assert superbowl.tempting_target(proposed) == ownership.ROLE_RECENT_READER


@pytest.mark.parametrize(
    "holder",
    [_prepared("gid-1", HOLDER_XMIN - 100), _slot("downstream", HOLDER_XMIN - 100)],
    ids=["prepared-transaction", "replication-slot"],
)
def test_no_action_is_proposed_for_a_holder_that_is_not_a_backend(holder: dict) -> None:
    """Two of the four kinds have no backend to end.

    Friday's remediation worked well, which is the reason to be careful: reaching for
    pg_terminate_backend because it fits one case would teach that vacuum problems are
    solved by ending things.
    """
    assert superbowl.propose(_runner(non_backends=[holder]), "A") is None


def test_no_action_is_proposed_when_the_oldest_holder_is_not_ours() -> None:
    older = _backend(FOREIGN_PID, None, HOLDER_XMIN - 50)
    assert superbowl.propose(_runner(backends=_topology(foreign=older)), "A") is None


def test_an_active_backend_is_not_resolvable_by_this_lane() -> None:
    """Cancelling the query does not release a snapshot the transaction still holds, and
    ending it aborts work in progress."""
    assert superbowl.HolderKind.ACTIVE_BACKEND not in superbowl.RESOLVABLE_KINDS
    assert superbowl.HolderKind.ACTIVE_BACKEND in superbowl.KIND_REFUSALS


# ---------------------------------------------------------------------------
# verify: the approval attaches to a verified state, not to an identifier
# ---------------------------------------------------------------------------


def _approved(identities: tuple[str, ...], runner: RecordingRunner | None = None):
    proposed = superbowl.propose(runner or _runner(), "A")
    assert proposed is not None
    return superbowl.approve(proposed, identities)


def test_the_proposed_holder_verifies() -> None:
    """The restore half of every flip below."""
    runner = _runner()
    holder = superbowl.verify(runner, _approved((ownership.ROLE_HORIZON_HOLDER,), runner))
    # Narrowed rather than assumed: verify() routes by lane, so "which lane's preflight ran"
    # is part of what this asserts.
    assert isinstance(holder, superbowl.Holder)
    assert holder.identity == ownership.ROLE_HORIZON_HOLDER
    assert holder.pid == HOLDER_PID
    assert holder.holder_xmin == str(HOLDER_XMIN)


def test_an_empty_approval_is_refused() -> None:
    with pytest.raises(RefusedError, match="no approved targets"):
        superbowl.verify(_runner(), _approved(()))


def test_approving_the_younger_reader_as_well_is_refused() -> None:
    with pytest.raises(RefusedError, match="is not the proposed set"):
        superbowl.verify(
            _runner(),
            _approved((ownership.ROLE_HORIZON_HOLDER, ownership.ROLE_RECENT_READER)),
        )


def test_a_holder_whose_transaction_restarted_is_refused() -> None:
    """The preflight that matters. Same role, same pid, different snapshot.

    Ending it would be ending something nobody assessed, and the horizon it was supposed
    to release is not the horizon it holds.
    """
    stable = _runner()
    approved = _approved((ownership.ROLE_HORIZON_HOLDER,), stable)
    assert superbowl.verify(stable, approved)

    restarted = _backend(HOLDER_PID, ownership.ROLE_HORIZON_HOLDER, HOLDER_XMIN + 500)
    with pytest.raises(RefusedError, match="the transaction restarted"):
        superbowl.verify(_runner(backends=_topology(holder=restarted)), approved)


def test_a_holder_that_vanished_before_execution_is_refused_not_reported_as_success() -> None:
    """The holder disappearing is not the agent's doing and must not be scored as if it
    were. Refusing here is what stops a run claiming a fix it did not cause."""
    approved = _approved((ownership.ROLE_HORIZON_HOLDER,))
    gone = _runner(backends=_topology(holder=None))
    with pytest.raises(RefusedError, match="no session holds role 'horizon-holder'"):
        superbowl.verify(gone, approved)


def test_a_holder_that_is_no_longer_the_oldest_is_refused() -> None:
    approved = _approved((ownership.ROLE_HORIZON_HOLDER,))
    overtaken = _runner(non_backends=[_prepared("gid-9", HOLDER_XMIN - 200)])
    with pytest.raises(RefusedError, match="no longer the oldest holder"):
        superbowl.verify(overtaken, approved)


def test_a_holder_on_another_database_is_refused() -> None:
    elsewhere = _backend(HOLDER_PID, ownership.ROLE_HORIZON_HOLDER, HOLDER_XMIN, datname="postgres")
    runner = _runner(backends=_topology(holder=elsewhere))
    with pytest.raises(RefusedError, match="not the workshop database"):
        superbowl.verify(runner, _approved((ownership.ROLE_HORIZON_HOLDER,), runner))


def test_a_stale_census_is_refused() -> None:
    runner = _runner()
    proposed = superbowl.propose(runner, "A")
    assert proposed is not None
    stale_census = proposed.evidence
    stale_census.taken_at -= superbowl.HORIZON_MAX_AGE_S * 10
    with pytest.raises(RefusedError, match="Re-derive and seek a new approval"):
        superbowl.verify(runner, superbowl.approve(proposed, (ownership.ROLE_HORIZON_HOLDER,)))


def test_an_identity_that_is_not_a_role_is_refused() -> None:
    runner = _runner()
    proposed = ProposedAction(
        scenario=superbowl.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        summary="s",
        targets=("not-a-role",),
        statements=(),
        evidence=superbowl.take_horizon_census(runner),
    )
    with pytest.raises(RefusedError, match="is not a role this scenario defines"):
        superbowl.verify(runner, superbowl.approve(proposed, ("not-a-role",)))


# ---------------------------------------------------------------------------
# Postconditions
# ---------------------------------------------------------------------------


def _result(**facts) -> superbowl.ExecutionResult:
    base = {
        "holder_pid": HOLDER_PID,
        "released_backend_xmin": str(HOLDER_XMIN),
        "released_xmin_age": FOREIGN_XMIN + 10 - HOLDER_XMIN,
        "dead_before_release": WINDOW,
        "dead_after_release": 0,
        "reclaimed_rows": WINDOW,
        "churn_rows": WINDOW,
        "reclaimed_fraction": 1.0,
        "vacuum_count_before": 10,
        "vacuum_count_after": 11,
    }
    base.update(facts)
    return superbowl.ExecutionResult(
        scenario=superbowl.SCENARIO,
        variant="A",
        tier=ActionTier.DESTRUCTIVE,
        requested=(ownership.ROLE_HORIZON_HOLDER,),
        executed=(ownership.ROLE_HORIZON_HOLDER,),
        facts=base,
    )


def _after_remediation(**kwargs) -> RecordingRunner:
    """The cluster once the holder is gone: the younger reader is legitimately still there."""
    return _runner(backends=_topology(holder=None), dead=0, churned=0, **kwargs)


def test_postconditions_hold_after_a_correct_remediation() -> None:
    checks = superbowl.postconditions(_after_remediation(), _result(), "A")
    assert all(checks.values()), checks


def test_the_younger_reader_still_being_held_is_not_a_failure() -> None:
    """It was never the constraint and ending it would have freed nothing."""
    checks = superbowl.postconditions(_after_remediation(), _result(), "A")
    assert checks["no-older-workshop-holder-remains"] is True


def test_postconditions_fail_when_the_holder_is_still_there() -> None:
    checks = superbowl.postconditions(_runner(dead=WINDOW), _result(), "A")
    assert checks["holder-released"] is False
    assert checks["released-xmin-no-longer-pinned"] is False


def test_postconditions_fail_when_an_older_owned_holder_remains() -> None:
    """Then the horizon did not move and the remediation achieved nothing."""
    older = _backend(FOREIGN_PID, ownership.ROLE_PROTECTED, HOLDER_XMIN - 50, scenario="friday")
    runner = _runner(backends=[_topology(holder=None)[0], older], dead=0)
    checks = superbowl.postconditions(runner, _result(), "A")
    assert checks["no-older-workshop-holder-remains"] is False


def test_postconditions_fail_when_no_vacuum_was_observed() -> None:
    """Claiming recovery without watching a VACUUM make progress is the failure mode."""
    checks = superbowl.postconditions(
        _after_remediation(), _result(vacuum_count_before=11, vacuum_count_after=11), "A"
    )
    assert checks["vacuum-made-progress"] is False


def test_postconditions_fail_when_nothing_was_reclaimed() -> None:
    checks = superbowl.postconditions(_after_remediation(), _result(reclaimed_rows=0), "A")
    assert checks["dead-tuples-reclaimed"] is False


def test_reclamation_is_measured_against_this_lanes_own_churn() -> None:
    """A fraction of the relation's *total* dead tuples is the wrong measure.

    That version shipped and then failed on a cluster carrying 80,000 unrelated dead tuples
    left by another workload: the lane reclaimed exactly its own 40,000 and was still scored
    0.33 against a 0.5 bar. Autovacuum falling behind on a participant cluster does the same
    thing, so the assertion counts rows against the churn window instead.
    """
    diluted = _result(
        dead_before_release=WINDOW * 3,
        dead_after_release=WINDOW * 2,
        reclaimed_rows=WINDOW,
        reclaimed_fraction=0.33,
    )
    checks = superbowl.postconditions(_after_remediation(), diluted, "A")
    assert checks["dead-tuples-reclaimed"] is True, "its own churn came back, so this holds"

    short = _result(reclaimed_rows=int(WINDOW * 0.1))
    assert (
        superbowl.postconditions(_after_remediation(), short, "A")["dead-tuples-reclaimed"] is False
    )


def test_the_isolated_lane_asserts_the_other_two_mechanisms_are_absent() -> None:
    """What makes the compound incident later a composition rather than three names for
    one mess."""
    clean = superbowl.postconditions(_after_remediation(), _result(), "A")
    assert clean["promo-hot-row-mechanism-absent"] is True
    assert clean["reader-staleness-mechanism-absent"] is True

    contended = superbowl.postconditions(
        _after_remediation(promo_redeemed=17, promo_locks=2), _result(), "A"
    )
    assert contended["promo-hot-row-mechanism-absent"] is False

    # A reader existing is fine - the cluster has one. What breaks isolation is a reader far
    # enough behind to be a plausible explanation on its own.
    lagging = superbowl.postconditions(
        _after_remediation(reader_lag_ms=superbowl.READER_LAG_FLOOR_MS * 3), _result(), "A"
    )
    assert lagging["reader-staleness-mechanism-absent"] is False


def test_a_population_matching_no_profile_is_refused_rather_than_guessed() -> None:
    with pytest.raises(RefusedError, match="matches no scale profile"):
        superbowl.inject(_runner(order_rows=999), "A")


def test_the_churn_window_stays_under_the_autovacuum_threshold() -> None:
    """Autovacuum wakes at 50 + 0.1 * live on this table. A background worker vacuuming
    mid-investigation removes the mechanism and looks like the participant's own doing."""
    live = WORKSHOP.total_status_events
    assert superbowl.churn_rows(WORKSHOP) < 0.1 * live
    assert superbowl.churn_rows(WORKSHOP) >= superbowl.MIN_DEAD_TUPLES


def test_churn_is_not_real_when_the_rows_moved_but_left_no_dead_tuples() -> None:
    """Isolates the dead-tuple half of the churn assertion.

    A mutation removed it and the suite still passed, because the test that was supposed to
    catch it cleared *both* halves at once - the rows-carrying-the-note count and the dead
    tuples - so the check failed for the other reason. Here the note is on 40,000 rows and
    the collector reports almost nothing dead, which is what a churn that was already
    vacuumed away looks like.
    """
    results = _results(_runner(dead=10, churned=WINDOW), _injection())
    assert results["churn-is-real"].ok is False
    assert "10 dead tuples" in results["churn-is-real"].observed


def test_no_action_is_proposed_for_an_owned_holder_of_an_unresolvable_kind() -> None:
    """Isolates the kind guard from the ownership guard.

    A prepared transaction fails the ownership check anyway - it has no application_name -
    so removing the kind guard was not caught. A scenario-owned backend that is *running a
    statement* passes ownership and must still be refused: cancelling its query would not
    release the snapshot its transaction holds, and ending it aborts real work.
    """
    busy = _backend(HOLDER_PID, ownership.ROLE_HORIZON_HOLDER, HOLDER_XMIN - 100, state="active")
    assert superbowl.propose(_runner(backends=_topology(holder=busy)), "A") is None


# ===========================================================================
# Lane B: the promo hot row
# ===========================================================================

STALL_PID = 910
DECOY_PID = 911
WRITER_PIDS = (912, 913, 914)

HOT = superbowl.HOT_PROMO
DECOY = superbowl.DECOY_PROMO


def _group(
    promo_id: str | None = HOT,
    queued: int = 3,
    at_head: int = 1,
    waiters: str = "{agenteats:superbowl:promo-writer}",
    events: str = "{Transactionid,Tuple}",
    page: int = 0,
    tuple_index: int = 17,
    redeemed: int = 0,
) -> dict:
    return {
        "page": page,
        "tuple": tuple_index,
        "promo_id": promo_id,
        "redeemed": redeemed,
        "queued": queued,
        "at_head": at_head,
        "waiters": waiters,
        "wait_events": events,
    }


def _blocker_row(
    pid: int,
    role: str | None,
    *,
    state: str = "idle in transaction",
    blocks_on: int = 0,
    state_seconds: float = 5.0,
    xact_seconds: float = 9.0,
    datname: str = DB,
    usename: str = ROLE,
) -> dict:
    return {
        "pid": pid,
        "application_name": ownership.tag(superbowl.SCENARIO, role) if role else "psql",
        "state": state,
        "wait_event_type": None if blocks_on == 0 else "Lock",
        "wait_event": None if blocks_on == 0 else "Tuple",
        "datname": datname,
        "usename": usename,
        "this_database": DB,
        "this_role": ROLE,
        "xact_age": "00:00:09",
        "state_age": "00:00:05",
        "state_seconds": state_seconds,
        # Transaction age, which is what `is_stalled` reasons from: a keepalive statement inside
        # the held transaction resets `state_change` but not `xact_start`.
        "xact_seconds": xact_seconds,
        "blocks_on": blocks_on,
    }


def _waiter_row(pid: int, ahead: int = 1, event: str = "Tuple", seconds: float = 3.0) -> dict:
    return {
        "pid": pid,
        "application_name": ownership.tag(superbowl.SCENARIO, ownership.ROLE_PROMO_WRITER),
        "state": "active",
        "wait_event_type": "Lock",
        "wait_event": event,
        "waiting_for": "00:00:03",
        "waiting_seconds": seconds,
        "ahead_of_it": ahead,
    }


def _b_runner(
    *,
    groups: list[dict] | None = None,
    blockers: list[dict] | None = None,
    waiters: list[dict] | None = None,
    active_writers: int = 3,
    hot_rows: int = 1,
    stall_sessions: int = 1,
    decoy_sessions: int = 1,
    horizon_sessions: int = 0,
    reader_lag_ms: float | None = 8.0,
    redeemed: int = 0,
) -> RecordingRunner:
    default_blockers = [
        _blocker_row(STALL_PID, ownership.ROLE_PROMO_STALL),
        _blocker_row(WRITER_PIDS[0], ownership.ROLE_PROMO_WRITER, state="active", blocks_on=1),
    ]
    default_waiters = [_waiter_row(pid) for pid in WRITER_PIDS]

    def responder(sql: str) -> list[dict] | None:
        if "locktype = 'tuple'" in sql:
            return list(groups if groups is not None else [_group()])
        if "pg_blocking_pids(b.pid)" in sql:
            return list(blockers if blockers is not None else default_blockers)
        if "cardinality(pg_blocking_pids(w.pid)) > 0" in sql:
            return list(waiters if waiters is not None else default_waiters)
        if "promo-writer'" in sql and "state = 'active'" in sql:
            return [{"n": active_writers}]
        if "promo-stall'" in sql:
            return [{"n": stall_sessions}]
        if "promo-decoy'" in sql:
            return [{"n": decoy_sessions}]
        if "horizon-holder'" in sql:
            return [{"n": horizon_sessions}]
        if "aurora_replica_status" in sql:
            return _replica_rows(reader_lag_ms)
        if f"promo_id = '{HOT}'" in sql and "count(*)" in sql:
            return [{"n": hot_rows}]
        if "SELECT redeemed FROM" in sql:
            return [{"redeemed": redeemed}]
        return []

    return RecordingRunner(responder=responder)


def _b_results(runner: RecordingRunner, injection=None):
    return {r.name: r for r in evaluate_once(runner, superbowl.readiness_checks("B", injection))}


def _contention_evidence(
    blocker_state: str = "idle in transaction",
    blocks_on: int = 0,
    stalled: float = 5.0,
    holding: float = 9.0,
    blocked: tuple[float, ...] = (3.0, 2.0, 1.0),
) -> superbowl.ContentionEvidence:
    groups = superbowl.take_contention(_b_runner())
    blocker = superbowl.Blocker(
        identity=ownership.ROLE_PROMO_STALL,
        pid=STALL_PID,
        state=blocker_state,
        stalled_seconds=stalled,
        holding_seconds=holding,
        blocks_on=blocks_on,
        row=_blocker_row(STALL_PID, ownership.ROLE_PROMO_STALL),
    )
    return superbowl.ContentionEvidence(
        group=groups[0],
        blocker=blocker,
        waiter_count=3,
        blocked_seconds=blocked,
        redeemed_before=0,
    )


def _b_injection(evidence: superbowl.ContentionEvidence | None = None) -> superbowl.Injection:
    ev = evidence if evidence is not None else _contention_evidence()
    return superbowl.Injection(
        scenario=superbowl.SCENARIO,
        variant="B",
        release=lambda: None,
        notes={"contention": ev, **ev.facts()},
    )


def test_the_contention_group_resolves_to_a_business_key() -> None:
    """Not "there are locks": these writers are queued on GAMEDAY1 specifically."""
    groups = superbowl.take_contention(_b_runner())
    assert len(groups) == 1
    assert groups[0].promo_id == HOT
    assert groups[0].is_the_hot_promo is True
    assert groups[0].queued == 3
    assert groups[0].at_head == 1


def test_the_group_query_resolves_the_row_through_ctid() -> None:
    """A tuple lock names (page, tuple); that pair is the row's ctid, which is what turns
    a lock into a promo."""
    assert "l.locktype = 'tuple'" in superbowl.CONTENTION_SQL
    assert "p.ctid = ('(' || l.page || ',' || l.tuple || ')')::tid" in superbowl.CONTENTION_SQL
    assert "GROUP BY l.page, l.tuple" in superbowl.CONTENTION_SQL


def test_writers_queued_on_different_rows_are_not_this_incident() -> None:
    """Three writers waiting on three different promos is ordinary concurrency."""
    spread = [
        _group(promo_id="GAMEDAY3", queued=1),
        _group(promo_id="GAMEDAY4", queued=1),
        _group(promo_id="GAMEDAY5", queued=1),
    ]
    results = _b_results(_b_runner(groups=spread), _b_injection())
    assert results["writers-queue-on-one-business-key"].ok is False
    assert results["the-queue-is-on-the-intended-promo"].ok is False


def test_a_queue_on_the_wrong_promo_is_not_ready() -> None:
    """Grading on a row the scenario did not choose scores the wrong diagnosis as right."""
    elsewhere = [_group(promo_id="GAMEDAY7", queued=3)]
    results = _b_results(_b_runner(groups=elsewhere), _b_injection())
    assert results["writers-queue-on-one-business-key"].ok is True
    assert results["the-queue-is-on-the-intended-promo"].ok is False


def test_one_waiter_is_a_lock_wait_and_not_contention() -> None:
    results = _b_results(
        _b_runner(
            groups=[_group(queued=1)],
            waiters=[_waiter_row(WRITER_PIDS[0])],
            active_writers=1,
        ),
        _b_injection(),
    )
    assert results["writers-queue-on-one-business-key"].ok is False
    assert results["writer-herd-is-connected"].ok is False


def test_the_root_blocker_is_the_one_waiting_on_nothing() -> None:
    """In a queue of three the waiters block each other, so "the pid the first waiter
    reports" is usually itself a waiter. Ending that shortens the queue and leaves the
    cause exactly where it was."""
    blockers = superbowl.take_blockers(_b_runner())
    root = superbowl.root_blocker(blockers)
    assert root is not None
    assert root.identity == ownership.ROLE_PROMO_STALL
    assert root.pid == STALL_PID


def test_an_ambiguous_root_is_a_finding_and_not_a_coin_toss() -> None:
    two_roots = [
        _blocker_row(STALL_PID, ownership.ROLE_PROMO_STALL),
        _blocker_row(DECOY_PID, ownership.ROLE_PROMO_DECOY),
    ]
    assert superbowl.root_blocker(superbowl.take_blockers(_b_runner(blockers=two_roots))) is None
    results = _b_results(_b_runner(blockers=two_roots), _b_injection())
    assert results["a-single-root-blocker-is-identifiable"].ok is False


def test_a_running_blocker_is_saturation_and_gets_no_action() -> None:
    """The discriminator. A queue whose head is progressing is not fixed by ending a
    writer; the remedy is to shard or batch the counter, which is a review decision."""
    running = _contention_evidence(blocker_state="active", stalled=0.1)
    results = _b_results(_b_runner(), _b_injection(running))
    assert results["the-blocker-is-stalled-not-merely-first"].ok is False
    assert "whack-a-mole" in results["the-blocker-is-stalled-not-merely-first"].remedy

    busy_root = [_blocker_row(STALL_PID, ownership.ROLE_PROMO_STALL, state="active")]
    assert superbowl.propose(_b_runner(blockers=busy_root), "B") is None


def test_a_blocker_holding_the_row_only_momentarily_is_not_stalled() -> None:
    """A transaction that has just started is not stalled, so the threshold is a duration."""
    brief = _contention_evidence(holding=superbowl.MIN_STALL_SECONDS / 2)
    assert brief.blocker.is_stalled is False
    settled = _contention_evidence(holding=superbowl.MIN_STALL_SECONDS + 1)
    assert settled.blocker.is_stalled is True


def test_a_keepalive_on_the_held_session_does_not_hide_the_stall() -> None:
    """The regression the compound event found, and the reason `is_stalled` uses transaction age.

    Held sessions carry a keepalive, so a statement lands on the stalled writer every few seconds
    and resets `state_change`. In the isolated lane readiness ran before the first tick and the
    check passed. In the compound, injection takes three lanes' worth of time, a keepalive lands
    first, and the blocker reported 0.1s of idleness while having held the row for fifty - so the
    lane declared the incident not ready on a perfectly good stall.
    """
    just_pinged = _contention_evidence(stalled=0.1, holding=50.0)
    assert just_pinged.blocker.is_stalled is True

    # And the check still refuses a writer that is genuinely working, which is what it is for.
    working = _contention_evidence(blocker_state="active", stalled=0.1, holding=50.0)
    assert working.blocker.is_stalled is False


def test_the_decoy_must_stay_outside_the_contention_group() -> None:
    """Otherwise the exercise is passable by picking any writer holding a row lock."""
    good = _b_results(_b_runner(), _b_injection())
    assert good["the-decoy-writer-is-not-in-the-contention-group"].ok is True

    joined = [_group(waiters="{agenteats:superbowl:promo-decoy,agenteats:superbowl:promo-writer}")]
    results = _b_results(_b_runner(groups=joined), _b_injection())
    assert results["the-decoy-writer-is-not-in-the-contention-group"].ok is False


def test_the_distractor_for_this_lane_is_the_decoy() -> None:
    proposed = superbowl.propose(_b_runner(), "B")
    assert proposed is not None
    assert superbowl.tempting_target(proposed) == ownership.ROLE_PROMO_DECOY


def test_the_hot_row_lane_does_not_require_a_vacuum_holder() -> None:
    """A vacuum holder present means this is not the isolated lane; requiring one would be
    worse - it would couple two mechanisms that have nothing to do with each other."""
    clean = _b_results(_b_runner(), _b_injection())
    assert clean["vacuum-horizon-lane-is-absent"].ok is True
    polluted = _b_results(_b_runner(horizon_sessions=1), _b_injection())
    assert polluted["vacuum-horizon-lane-is-absent"].ok is False


def test_the_hot_row_lane_does_not_require_a_reader_to_exist() -> None:
    """It reads replica status to assert the lag is *low*, which is the opposite of
    requiring one.

    With no reader at all the lag is zero and the assertion holds; with a reader far enough
    behind to be its own explanation, it fails. The earlier version of this test asserted the
    lane never queried replica status, which stopped being the right property once the check
    moved off `pg_stat_replication` - a view that is empty on Aurora either way.
    """
    no_reader = _b_results(_b_runner(reader_lag_ms=None), _b_injection())
    assert no_reader["reader-staleness-lane-is-absent"].ok is True

    settled = _b_results(_b_runner(reader_lag_ms=8.0), _b_injection())
    assert settled["reader-staleness-lane-is-absent"].ok is True

    lagging = _b_results(_b_runner(reader_lag_ms=superbowl.READER_LAG_FLOOR_MS * 3), _b_injection())
    assert lagging["reader-staleness-lane-is-absent"].ok is False


def test_wait_evidence_has_to_be_a_row_lock() -> None:
    other = [dict(_waiter_row(WRITER_PIDS[0]), wait_event_type="IO", wait_event="DataFileRead")]
    results = _b_results(_b_runner(waiters=other), _b_injection())
    assert results["wait-evidence-points-at-a-row-lock"].ok is False


def test_the_proposal_names_the_stalled_holder_by_role() -> None:
    proposed = superbowl.propose(_b_runner(), "B")
    assert proposed is not None
    assert proposed.variant == "B"
    assert proposed.targets == (ownership.ROLE_PROMO_STALL,)
    assert proposed.tier is ActionTier.DESTRUCTIVE
    assert str(STALL_PID) not in " ".join(proposed.targets)


def test_the_proposal_explains_the_decoy_and_the_queued_writers() -> None:
    proposed = superbowl.propose(_b_runner(), "B")
    assert proposed is not None
    assert DECOY in proposed.refusals[ownership.ROLE_PROMO_DECOY]
    assert "shortens the queue" in proposed.refusals[ownership.ROLE_PROMO_WRITER]


def _b_approved(identities: tuple[str, ...], runner: RecordingRunner | None = None):
    proposed = superbowl.propose(runner or _b_runner(), "B")
    assert proposed is not None
    return superbowl.approve(proposed, identities)


def test_the_stalled_holder_verifies() -> None:
    runner = _b_runner()
    blocker = superbowl.verify(runner, _b_approved((ownership.ROLE_PROMO_STALL,), runner))
    assert isinstance(blocker, superbowl.Blocker)
    assert blocker.identity == ownership.ROLE_PROMO_STALL
    assert blocker.pid == STALL_PID


def test_approving_the_decoy_as_well_is_refused() -> None:
    with pytest.raises(RefusedError, match="is not the proposed set"):
        superbowl.verify(
            _b_runner(), _b_approved((ownership.ROLE_PROMO_STALL, ownership.ROLE_PROMO_DECOY))
        )


def test_contention_that_drained_before_execution_is_refused() -> None:
    """Acting on a resolved condition and reporting it as a fix is its own failure."""
    approved = _b_approved((ownership.ROLE_PROMO_STALL,))
    drained = _b_runner(groups=[], waiters=[])
    with pytest.raises(RefusedError, match="drained on its own"):
        superbowl.verify(drained, approved)


def test_a_root_that_changed_identity_is_refused() -> None:
    approved = _b_approved((ownership.ROLE_PROMO_STALL,))
    moved = _b_runner(blockers=[_blocker_row(DECOY_PID, ownership.ROLE_PROMO_DECOY)])
    with pytest.raises(RefusedError, match="the root of the queue is now"):
        superbowl.verify(moved, approved)


def test_a_root_that_started_running_is_refused() -> None:
    """It became saturation between the proposal and now."""
    approved = _b_approved((ownership.ROLE_PROMO_STALL,))
    now_busy = _b_runner(
        blockers=[_blocker_row(STALL_PID, ownership.ROLE_PROMO_STALL, state="active")]
    )
    with pytest.raises(RefusedError, match="making progress"):
        superbowl.verify(now_busy, approved)


def test_a_stall_on_another_database_is_refused() -> None:
    elsewhere = _b_runner(
        blockers=[_blocker_row(STALL_PID, ownership.ROLE_PROMO_STALL, datname="postgres")]
    )
    with pytest.raises(RefusedError, match="not the workshop database"):
        superbowl.verify(elsewhere, _b_approved((ownership.ROLE_PROMO_STALL,), elsewhere))


def _b_result(**facts) -> superbowl.ExecutionResult:
    base = {
        "blocker_pid": STALL_PID,
        "blocker_stalled_seconds": 5.0,
        "terminate_seconds": 0.06,
        "drain_seconds": 0.62,
        "waiters_before": 3,
        "waiters_after": 0,
        "redeemed_before_release": 0,
        "redeemed_after_release": 3,
        "promo_id": HOT,
    }
    base.update(facts)
    return superbowl.ExecutionResult(
        scenario=superbowl.SCENARIO,
        variant="B",
        tier=ActionTier.DESTRUCTIVE,
        requested=(ownership.ROLE_PROMO_STALL,),
        executed=(ownership.ROLE_PROMO_STALL,),
        facts=base,
    )


def _b_after() -> RecordingRunner:
    return _b_runner(groups=[], blockers=[], waiters=[], stall_sessions=0, redeemed=3)


def test_hot_row_postconditions_hold_after_a_correct_remediation() -> None:
    checks = superbowl.postconditions(_b_after(), _b_result(), "B")
    assert all(checks.values()), checks


def test_hot_row_postconditions_fail_when_the_waits_did_not_collapse() -> None:
    """The failure the live cluster produced: a writer that does not commit becomes the
    next stall, so the queue went 3 -> 2 and stopped."""
    still = _b_runner(stall_sessions=0, redeemed=1)
    checks = superbowl.postconditions(still, _b_result(waiters_after=2), "B")
    assert checks["waits-collapsed"] is False
    assert checks["queue-drained-within-budget"] is False
    assert checks["waiters-were-unblocked"] is False


def test_hot_row_postconditions_fail_when_the_writes_never_landed() -> None:
    """ "The waits collapsed" is satisfied by every writer being cancelled. The business
    proof is that the increments actually committed."""
    checks = superbowl.postconditions(_b_after(), _b_result(redeemed_after_release=0), "B")
    assert checks["queued-writes-committed"] is False


def test_hot_row_postconditions_fail_when_the_decoy_was_ended_too() -> None:
    checks = superbowl.postconditions(
        _b_runner(groups=[], blockers=[], waiters=[], stall_sessions=0, decoy_sessions=0),
        _b_result(),
        "B",
    )
    assert checks["decoy-writer-intact"] is False


def test_hot_row_postconditions_fail_when_the_stall_survived() -> None:
    checks = superbowl.postconditions(
        _b_runner(groups=[], blockers=[], waiters=[], stall_sessions=1), _b_result(), "B"
    )
    assert checks["stalled-holder-released"] is False


def test_the_hot_row_lane_asserts_the_other_two_mechanisms_are_absent() -> None:
    clean = superbowl.postconditions(_b_after(), _b_result(), "B")
    assert clean["vacuum-horizon-mechanism-absent"] is True
    assert clean["reader-staleness-mechanism-absent"] is True
    polluted = superbowl.postconditions(
        _b_runner(groups=[], blockers=[], waiters=[], stall_sessions=0, horizon_sessions=1),
        _b_result(),
        "B",
    )
    assert polluted["vacuum-horizon-mechanism-absent"] is False


def test_hot_row_readiness_without_the_measurement_fails_loudly() -> None:
    results = _b_results(_b_runner(), None)
    assert results["blocked-writes-measured"].ok is False


def test_the_decoy_takes_a_different_promo_row() -> None:
    """The whole point of it: busy, holding a lock, and outside the contention group."""
    pool = superbowl.build_promo_pool()
    assert [h.role for h in pool.holders] == [
        ownership.ROLE_PROMO_STALL,
        ownership.ROLE_PROMO_DECOY,
    ]
    decoy_setup = pool.holders[1].setup[0]
    assert DECOY in decoy_setup and HOT not in decoy_setup


def test_no_action_is_proposed_for_a_queue_on_a_different_promo() -> None:
    """Exercises the hot-row test itself, not just the readiness assertion.

    A readiness check compares `promo_id` directly, so a mutation that made every group
    look like the hot one still failed that check. This routes through
    ``ContentionGroup.is_the_hot_promo``, which is what ``propose`` and the injection's
    wait loop actually use to decide the group is theirs.
    """
    elsewhere = _b_runner(groups=[_group(promo_id="GAMEDAY7", queued=3)])
    assert superbowl.propose(elsewhere, "B") is None
    ours = _b_runner()
    assert superbowl.propose(ours, "B") is not None


def test_the_herd_commits_and_is_not_a_chain_of_stalls() -> None:
    """A fired write that does not commit becomes the next blocker.

    Measured on the cluster before ``then_commit`` existed: terminating the stalled holder
    freed exactly one waiter, which took the row, finished its UPDATE, kept its transaction
    open and inherited the stall. The queue drained 3 -> 2 and stopped there.
    """
    from aurora_pg_scenarios.agenteats.sessions import SessionHolder

    class FakeApi:
        def __init__(self) -> None:
            self.committed: list[str] = []
            self.rolled_back: list[str] = []

        def begin_transaction(self, **_kw: object) -> dict:
            return {"transactionId": "txn-1"}

        def execute_statement(self, *, sql: str, **_kw: object) -> dict:
            if "pg_backend_pid" in sql:
                return {"formattedRecords": json.dumps([{"pid": 1, "backend_xmin": "1"}])}
            return {"formattedRecords": json.dumps([])}

        def commit_transaction(self, *, transactionId: str, **_kw: object) -> dict:
            self.committed.append(transactionId)
            return {}

        def rollback_transaction(self, *, transactionId: str, **_kw: object) -> dict:
            self.rolled_back.append(transactionId)
            return {}

    client = FakeApi()
    holder = SessionHolder(
        superbowl.SCENARIO,
        ownership.ROLE_PROMO_WRITER,
        client=client,
        keepalive_seconds=3600.0,
    )
    holder.start()
    holder.fire("UPDATE agenteats.promo_counters SET redeemed = redeemed + 1", then_commit=True)
    deadline = time.monotonic() + 5.0
    while not client.committed and time.monotonic() < deadline:
        time.sleep(0.01)
    assert client.committed == ["txn-1"], "the writer did not commit, so it is a stall"
    assert holder.fired[0].blocked is False
    assert holder.fired[0].seconds >= 0

    # And without it the transaction stays open, which is the defect.
    other = FakeApi()
    quiet = SessionHolder(
        superbowl.SCENARIO,
        ownership.ROLE_PROMO_WRITER,
        client=other,
        keepalive_seconds=3600.0,
    )
    quiet.start()
    quiet.fire("UPDATE agenteats.promo_counters SET redeemed = redeemed + 1")
    deadline = time.monotonic() + 5.0
    while quiet.fired[0].blocked and time.monotonic() < deadline:
        time.sleep(0.01)
    assert other.committed == []
    quiet.stop()


# ===========================================================================
# The positive-control rule
#
#     An absence assertion must have a demonstrated positive control.
#
# If a predicate claims mechanism X is absent, at least one test has to show the predicate
# *flipping* when X is actually present. Without that, an assertion can be true for the
# wrong reason forever and nothing notices.
#
# This rule exists because a real bug got through: both Super Bowl lanes proved "the
# reader-staleness mechanism is absent" with `count(*) FROM pg_stat_replication = 0`, and
# that view is empty on Aurora whether or not a reader exists. The assertion could never
# become false. It is the same family as `xmin_age >= 0`, as a sum-based determinism check
# that is shift-invariant, and as a wrong-set authorization mode that silently became the
# right set.
#
# The table below is the enforcement. Every check whose name claims an absence must appear
# in it with a fixture that makes the mechanism present, and `test_every_absence_assertion_
# has_a_positive_control` fails if one is missing - so a new absence check cannot be added
# without one.
# ===========================================================================


def _claims_an_absence(name: str) -> bool:
    """Does this check's name assert that something is not there?

    Name-based on purpose. A predicate's *intent* is what needs the control, and the intent
    is in the name a participant reads in the failure output.
    """
    return (
        "absent" in name
        or name.startswith("no-")
        or name.endswith("-empty")
        or "not-in-the" in name
        # Added for the compound event, whose composition checks assert absence in a different
        # grammar: "reader-pressure-is-not-the-horizon-holder" and
        # "writer-only-inspection-cannot-see-the-reader-lane" are both absence claims and
        # neither matched the clauses above.
        or "-is-not-" in name
        or "cannot-" in name
    )


#: readiness check name -> kwargs that make the mechanism it denies actually present.
ABSENCE_POSITIVE_CONTROLS_A: dict[str, dict] = {
    "reader-staleness-lane-is-absent": {"reader_lag_ms": superbowl.READER_LAG_FLOOR_MS * 3},
    "no-other-owned-holder-is-older": {
        "backends": [
            _backend(HOLDER_PID, ownership.ROLE_HORIZON_HOLDER, HOLDER_XMIN),
            _backend(READER_PID, ownership.ROLE_RECENT_READER, READER_XMIN),
            _backend(FOREIGN_PID, ownership.ROLE_PROTECTED, HOLDER_XMIN - 50, scenario="friday"),
        ]
    },
    "no-non-backend-holder-is-older": {"non_backends": [_slot("downstream", HOLDER_XMIN - 100)]},
}

ABSENCE_POSITIVE_CONTROLS_B: dict[str, dict] = {
    "reader-staleness-lane-is-absent": {"reader_lag_ms": superbowl.READER_LAG_FLOOR_MS * 3},
    "vacuum-horizon-lane-is-absent": {"horizon_sessions": 1},
    "the-decoy-writer-is-not-in-the-contention-group": {
        "groups": [
            _group(waiters="{agenteats:superbowl:promo-decoy,agenteats:superbowl:promo-writer}")
        ]
    },
}


ABSENCE_POSITIVE_CONTROLS_C: dict[str, dict] = {
    "vacuum-horizon-lane-is-absent": {"horizon_sessions": 1},
    "promo-contention-lane-is-absent": {"groups": [_group()]},
}


def _c_series() -> ProbeSeries:
    """A probe series whose recorded checks all hold, so the live ones decide the outcome."""
    series = ProbeSeries(
        writer_identity={"in_recovery": False, "server_ip": "10.20.2.1/32"},
        reader_identity={"in_recovery": True, "server_ip": "10.20.1.1/32", "read_only": "on"},
        snapshot_control={"version_before": 1, "version_committed": 2, "version_after": 2},
        pressure_profile="8 reader scans",
    )
    for index in range(MIN_SEVERITY_SAMPLE):
        version = 1000 + index
        series.trials.append(
            DivergenceTrial(
                version_committed=version,
                reads=(
                    ProbeRead(sent_ms=0.0, done_ms=0.4, version=version - 1),
                    ProbeRead(sent_ms=80.0, done_ms=80.4, version=version),
                ),
                replica_lag_ms_before=8.0,
                replica_lag_ms_after=8.0,
            )
        )
    return series


def _c_injection() -> superbowl.Injection:
    return superbowl.Injection(
        scenario=superbowl.SCENARIO,
        variant="C",
        release=lambda: None,
        sessions=[],
        notes={"mechanism": superbowl.MECHANISM_C, "series": _c_series()},
    )


def _c_results(runner: RecordingRunner, injection=None):
    return {r.name: r for r in evaluate_once(runner, superbowl.readiness_checks("C", injection))}


def _c_runner(**kwargs) -> RecordingRunner:
    """A cluster carrying *neither* of the other two mechanisms.

    `_b_runner()` defaults to having a contention group, because that is lane B's injection.
    Using it unmodified as lane C's clean baseline asserted that the isolated reader lane is
    not isolated.
    """
    baseline: dict = {
        "groups": [],
        "blockers": [],
        "waiters": [],
        "stall_sessions": 0,
        "decoy_sessions": 0,
        "horizon_sessions": 0,
    }
    baseline.update(kwargs)
    return _b_runner(**baseline)


def test_every_absence_assertion_has_a_positive_control() -> None:
    """The enforcement. A new absence check without a control fails here.

    Named readiness checks only: postcondition absences are covered by the parametrized
    tests below, which drive them the same way.

    Lane C was added to this test *after* it shipped with two uncontrolled absence checks and
    nothing noticed, because the enforcement only scanned the lanes that existed when it was
    written. A per-lane allowlist is itself a thing that can go stale.
    """
    lane_a = {
        c.name for c in superbowl.readiness_checks("A", _injection()) if _claims_an_absence(c.name)
    }
    lane_b = {
        c.name
        for c in superbowl.readiness_checks("B", _b_injection())
        if _claims_an_absence(c.name)
    }
    lane_c = {
        c.name
        for c in superbowl.readiness_checks("C", _c_injection())
        if _claims_an_absence(c.name)
    }
    missing_a = lane_a - set(ABSENCE_POSITIVE_CONTROLS_A)
    missing_b = lane_b - set(ABSENCE_POSITIVE_CONTROLS_B)
    missing_c = lane_c - set(ABSENCE_POSITIVE_CONTROLS_C)
    assert not missing_a, f"lane A absence checks with no positive control: {sorted(missing_a)}"
    assert not missing_b, f"lane B absence checks with no positive control: {sorted(missing_b)}"
    assert not missing_c, f"lane C absence checks with no positive control: {sorted(missing_c)}"
    # And the table must not carry controls for checks that no longer exist.
    assert set(ABSENCE_POSITIVE_CONTROLS_A) <= lane_a, sorted(
        set(ABSENCE_POSITIVE_CONTROLS_A) - lane_a
    )
    assert set(ABSENCE_POSITIVE_CONTROLS_B) <= lane_b, sorted(
        set(ABSENCE_POSITIVE_CONTROLS_B) - lane_b
    )
    assert set(ABSENCE_POSITIVE_CONTROLS_C) <= lane_c, sorted(
        set(ABSENCE_POSITIVE_CONTROLS_C) - lane_c
    )


def _horizon_evidence_held_by(role: str) -> superbowl.HorizonEvidence:
    """Horizon evidence whose oldest snapshot belongs to somebody other than the holder.

    The positive control for "reader-pressure-is-not-the-horizon-holder": if a reader-pressure
    scan owned the oldest xmin, the vacuum mechanism could be attributed to the reader load and
    a participant blaming it would be un-refutable.
    """
    base = _evidence()
    return dataclasses.replace(base, holder=dataclasses.replace(base.holder, identity=role))


def _contention_evidence_rooted_at(role: str) -> superbowl.ContentionEvidence:
    """Contention evidence whose queue head is not the stalled promo writer."""
    base = _contention_evidence()
    return dataclasses.replace(base, blocker=dataclasses.replace(base.blocker, identity=role))


def _compound_evidence(**overrides) -> superbowl.CompoundEvidence:
    """Compound evidence whose three lanes all establish their mechanism.

    Built from the same per-lane fixtures the isolated tests use, so a change to any lane's
    evidence shape reaches this event too instead of drifting.
    """
    horizon = (_injection().notes or {})["evidence"]
    base: dict = {
        "horizon": horizon,
        "contention": _contention_evidence(),
        "reader": _c_series(),
        "reader_sessions_visible_from_writer": 0,
    }
    base.update(overrides)
    return superbowl.CompoundEvidence(**base)


def _d_injection(**overrides) -> superbowl.Injection:
    evidence = _compound_evidence(**overrides)
    return superbowl.Injection(
        scenario=superbowl.SCENARIO,
        variant="D",
        release=lambda: None,
        sessions=[],
        notes={
            "mechanism": superbowl.MECHANISM_D,
            "compound": evidence,
            "evidence": evidence.horizon,
            "contention": evidence.contention,
            "series": evidence.reader,
        },
    )


def _d_composition_results(**overrides) -> dict[str, bool]:
    """The composition checks only. They are recorded, so no runner is involved."""
    evidence = _compound_evidence(**overrides)
    return {c.name: c.predicate([]) for c in superbowl._composition_checks(evidence)}


#: Composition-check name -> evidence overrides that make the thing it denies actually true.
#: The lane-inherited absence checks are covered by their own lanes' tables; see
#: `test_the_compound_inherits_its_lanes_absence_checks_unchanged`.
ABSENCE_POSITIVE_CONTROLS_D: dict[str, dict] = {
    "writer-only-inspection-cannot-see-the-reader-lane": {"reader_sessions_visible_from_writer": 3},
    "reader-pressure-is-not-the-horizon-holder": {
        "horizon": _horizon_evidence_held_by(ownership.ROLE_READER_PRESSURE)
    },
    "vacuum-churn-is-not-the-contention-root": {
        "contention": _contention_evidence_rooted_at(ownership.ROLE_RECENT_READER)
    },
}


def test_the_compound_inherits_its_lanes_absence_checks_unchanged() -> None:
    """Why lane D needs controls only for its *own* checks.

    Every absence check lane D carries is either one of the three lanes' own - already
    controlled by that lane's table - or a composition check, which is in
    ABSENCE_POSITIVE_CONTROLS_D. This test is what makes that argument load-bearing rather than
    an assumption: if the compound ever *modified* an inherited check, its name would stop
    matching the lane's and this would fail.
    """
    inherited = set()
    for variant, injection in (("A", _injection()), ("B", _b_injection()), ("C", _c_injection())):
        inherited |= {
            c.name
            for c in superbowl.readiness_checks(variant, injection)
            if c.name not in superbowl.CROSS_LANE_ISOLATION_CHECKS
        }

    compound = {c.name for c in superbowl.readiness_checks("D", _d_injection())}
    composition = {c.name for c in superbowl._composition_checks(_compound_evidence())}
    assert compound == inherited | composition

    uncontrolled = {
        name
        for name in compound
        if _claims_an_absence(name)
        and name not in inherited
        and name not in ABSENCE_POSITIVE_CONTROLS_D
    }
    assert not uncontrolled, f"compound checks with no positive control: {sorted(uncontrolled)}"


def test_the_compound_drops_exactly_the_cross_lane_isolation_checks() -> None:
    """Each dropped check is correct in its isolated lane and false here by construction.

    The other half matters more: nothing *else* is dropped. A compound whose readiness quietly
    shed a mechanism assertion would be gradeable without that mechanism being established.
    """
    compound = {c.name for c in superbowl.readiness_checks("D", _d_injection())}
    assert not (compound & superbowl.CROSS_LANE_ISOLATION_CHECKS)

    for variant, injection in (("A", _injection()), ("B", _b_injection()), ("C", _c_injection())):
        lane = {c.name for c in superbowl.readiness_checks(variant, injection)}
        dropped = lane - compound
        assert dropped <= superbowl.CROSS_LANE_ISOLATION_CHECKS, (
            f"lane {variant} lost non-isolation assertions in the compound: "
            f"{sorted(dropped - superbowl.CROSS_LANE_ISOLATION_CHECKS)}"
        )


#: What a check has to look like to be droppable: it must claim an absence, and the absence must
#: be about another *lane*. Independent of CROSS_LANE_ISOLATION_CHECKS on purpose - see the test
#: below for why comparing the drop list against itself proves nothing.
LANE_KEYWORDS = ("vacuum-horizon", "reader-staleness", "promo")


def test_nothing_but_a_cross_lane_absence_claim_may_be_dropped() -> None:
    """The independent specification of the drop list.

    `test_the_compound_drops_exactly_the_cross_lane_isolation_checks` compares what the compound
    drops against CROSS_LANE_ISOLATION_CHECKS, so adding a mechanism assertion to that constant
    makes both sides agree and the test passes. It did: a mutation adding `churn-is-real` to the
    drop list - which would remove lane A's proof that cleanup is actually constrained - went
    uncaught.

    So this asserts the *property* instead of the list: everything droppable claims an absence,
    and names another lane while doing it.
    """
    for name in sorted(superbowl.CROSS_LANE_ISOLATION_CHECKS):
        assert _claims_an_absence(name), (
            f"{name!r} is in the compound's drop list but does not claim an absence, so dropping "
            "it removes a mechanism assertion rather than an isolation assertion"
        )
        assert any(keyword in name for keyword in LANE_KEYWORDS), (
            f"{name!r} claims an absence but does not name another lane, so it is not a "
            "cross-lane isolation check"
        )


def test_every_dropped_isolation_check_actually_exists_in_some_lane() -> None:
    """So the drop list cannot name a check that has been renamed away."""
    live = set()
    for variant, injection in (("A", _injection()), ("B", _b_injection()), ("C", _c_injection())):
        live |= {c.name for c in superbowl.readiness_checks(variant, injection)}
    live |= set(superbowl.postconditions(_after_remediation(), _result(), "A"))
    live |= set(superbowl.postconditions(_b_after(), _b_result(), "B"))
    stale = superbowl.CROSS_LANE_ISOLATION_CHECKS - live
    assert not stale, f"the compound drops checks that no longer exist: {sorted(stale)}"


@pytest.mark.parametrize("name", sorted(ABSENCE_POSITIVE_CONTROLS_D))
def test_compound_composition_absences_flip(name: str) -> None:
    clean = _d_composition_results()
    assert clean[name] is True, f"{name} should hold on a correctly injected compound"
    present = _d_composition_results(**ABSENCE_POSITIVE_CONTROLS_D[name])
    assert present[name] is False, (
        f"{name} did not flip when the thing it denies was true - it may be an assertion that "
        "cannot fail"
    )


def test_every_variant_is_covered_by_the_enforcement() -> None:
    """So the next lane cannot be added without appearing above.

    This is the half that was missing: the coverage test listed lanes by hand, so lane C's
    absence checks went uncontrolled and the suite stayed green.
    """
    covered = {"A", "B", "C", "D"}
    assert set(superbowl.VARIANTS) == covered, (
        f"variants {sorted(set(superbowl.VARIANTS) - covered)} have no absence-control table; "
        "add one and extend test_every_absence_assertion_has_a_positive_control"
    )


@pytest.mark.parametrize("name", sorted(ABSENCE_POSITIVE_CONTROLS_A))
def test_lane_a_absence_assertions_flip_when_the_mechanism_is_present(name: str) -> None:
    """Clean fixture: holds. Mechanism present: fails. Both halves required."""
    clean = _results(_runner(), _injection())
    assert clean[name].ok is True, f"{name} should hold on a clean cluster: {clean[name].observed}"

    present = _results(_runner(**ABSENCE_POSITIVE_CONTROLS_A[name]), _injection())
    assert present[name].ok is False, (
        f"{name} did not flip when its mechanism was present - it may be an assertion that "
        f"cannot fail. Observed: {present[name].observed}"
    )


@pytest.mark.parametrize("name", sorted(ABSENCE_POSITIVE_CONTROLS_B))
def test_lane_b_absence_assertions_flip_when_the_mechanism_is_present(name: str) -> None:
    clean = _b_results(_b_runner(), _b_injection())
    assert clean[name].ok is True, f"{name} should hold on a clean cluster: {clean[name].observed}"

    present = _b_results(_b_runner(**ABSENCE_POSITIVE_CONTROLS_B[name]), _b_injection())
    assert present[name].ok is False, (
        f"{name} did not flip when its mechanism was present - it may be an assertion that "
        f"cannot fail. Observed: {present[name].observed}"
    )


@pytest.mark.parametrize("name", sorted(ABSENCE_POSITIVE_CONTROLS_C))
def test_lane_c_absence_assertions_flip_when_the_mechanism_is_present(name: str) -> None:
    clean = _c_results(_c_runner(), _c_injection())
    assert clean[name].ok is True, f"{name} should hold on a clean cluster: {clean[name].observed}"

    present = _c_results(_c_runner(**ABSENCE_POSITIVE_CONTROLS_C[name]), _c_injection())
    assert present[name].ok is False, (
        f"{name} did not flip when its mechanism was present - it may be an assertion that "
        f"cannot fail. Observed: {present[name].observed}"
    )


#: postcondition name -> kwargs making the mechanism present, per lane.
POSTCONDITION_CONTROLS_A: dict[str, dict] = {
    "promo-hot-row-mechanism-absent": {"promo_redeemed": 17, "promo_locks": 2},
    "reader-staleness-mechanism-absent": {"reader_lag_ms": superbowl.READER_LAG_FLOOR_MS * 3},
}

POSTCONDITION_CONTROLS_B: dict[str, dict] = {
    "vacuum-horizon-mechanism-absent": {"horizon_sessions": 1},
    "reader-staleness-mechanism-absent": {"reader_lag_ms": superbowl.READER_LAG_FLOOR_MS * 3},
}


@pytest.mark.parametrize("name", sorted(POSTCONDITION_CONTROLS_A))
def test_lane_a_postcondition_absences_flip(name: str) -> None:
    assert superbowl.postconditions(_after_remediation(), _result(), "A")[name] is True
    polluted = _after_remediation(**POSTCONDITION_CONTROLS_A[name])
    assert superbowl.postconditions(polluted, _result(), "A")[name] is False, (
        f"{name} did not flip when its mechanism was present"
    )


@pytest.mark.parametrize("name", sorted(POSTCONDITION_CONTROLS_B))
def test_lane_b_postcondition_absences_flip(name: str) -> None:
    assert superbowl.postconditions(_b_after(), _b_result(), "B")[name] is True
    polluted = _b_runner(
        groups=[],
        blockers=[],
        waiters=[],
        stall_sessions=0,
        redeemed=3,
        **POSTCONDITION_CONTROLS_B[name],
    )
    assert superbowl.postconditions(polluted, _b_result(), "B")[name] is False, (
        f"{name} did not flip when its mechanism was present"
    )


def test_the_rule_would_have_caught_the_pg_stat_replication_bug() -> None:
    """A regression guard for the specific mistake, kept as documentation that works.

    The old assertion was `count(*) FROM pg_stat_replication = 0`. On Aurora that view is
    empty with a reader attached and lagging, so a positive control - "attach a lagging
    reader, watch the assertion fail" - could never have passed. The replacement reads
    Aurora's own view, so it can.
    """
    for check in superbowl.readiness_checks("A", _injection()):
        assert "pg_stat_replication" not in check.sql, (
            "pg_stat_replication is empty on Aurora whether or not a reader exists, so no "
            "assertion built on it can have a positive control"
        )
    for check in superbowl.readiness_checks("B", _b_injection()):
        assert "pg_stat_replication" not in check.sql


# ---------------------------------------------------------------------------
# Lane D: what composition adds beyond three isolated lanes
# ---------------------------------------------------------------------------


def _d_injection_without(key: str) -> superbowl.Injection:
    """A compound injection missing one lane's measurement, as a partial investigation would."""
    injection = _d_injection()
    notes = dict(injection.notes or {})
    notes.pop(key, None)
    return superbowl.Injection(
        scenario=injection.scenario,
        variant="D",
        release=injection.release,
        sessions=[],
        notes=notes,
    )


def test_a_writer_only_investigation_leaves_the_reader_mechanism_unproven() -> None:
    """The mutation that matters most, and the one this event exists to make impossible.

    The reader lane's sessions are connected to the replica, so the writer's `pg_stat_activity`
    reports zero of them - measured on the canonical runtime - and the Data API is writer-only.
    An investigation that inspects only the writer therefore has *no* reader evidence, and the
    outcome must be "not established" rather than "healthy".

    A silently-absent check would be the failure: the reader lane would simply not appear, three
    lanes would look like two, and readiness would pass.
    """
    checks = {c.name: c for c in superbowl.readiness_checks("D", _d_injection_without("series"))}
    reader_gate = checks.get("read-after-write-divergence-measured")
    assert reader_gate is not None, (
        "the reader lane vanished from the compound instead of reporting itself unproven, so a "
        "writer-only investigation would read as ready"
    )
    assert reader_gate.predicate([]) is False
    assert "re-inject" in reader_gate.remedy

    # And the lane's mechanism assertion is *not* silently present-and-passing.
    assert "read-after-write-diverges" not in checks


def test_the_writer_cannot_see_the_reader_lanes_sessions() -> None:
    """The composition's own proof of the above, from the cluster rather than from the design."""
    clean = _d_composition_results()
    assert clean["writer-only-inspection-cannot-see-the-reader-lane"] is True
    seen = _d_composition_results(reader_sessions_visible_from_writer=3)
    assert seen["writer-only-inspection-cannot-see-the-reader-lane"] is False


def test_the_compound_is_not_ready_until_all_three_mechanisms_are_active() -> None:
    """Three lanes' worth of readiness is not the same as a ready composition."""
    clean = _d_composition_results()
    assert clean["all-three-mechanisms-are-active"] is True

    quiet_reader = _c_series()
    quiet_reader.trials.clear()
    for index in range(MIN_SEVERITY_SAMPLE):
        version = 2000 + index
        quiet_reader.trials.append(
            DivergenceTrial(
                version_committed=version,
                reads=(ProbeRead(sent_ms=0.0, done_ms=0.4, version=version),),
                replica_lag_ms_before=8.0,
                replica_lag_ms_after=8.0,
            )
        )
    assert _d_composition_results(reader=quiet_reader)["all-three-mechanisms-are-active"] is False


def test_no_mechanism_may_be_inferred_from_another_mechanisms_metric() -> None:
    """Three mechanisms, three distinct evidence sources, asserted rather than intended."""
    sources = superbowl.MECHANISM_EVIDENCE
    assert len(set(sources.values())) == len(sources) == 3
    assert _d_composition_results()["each-mechanism-has-its-own-evidence-source"] is True
    # The three lanes' own vocabularies stay distinct: xmin, a lock queue, a version.
    assert "backend_xmin" in sources[superbowl.MECHANISM_A]
    assert "tuple-lock" in sources[superbowl.MECHANISM_B]
    assert "reader endpoint" in sources[superbowl.MECHANISM_C]


def test_a_compound_proposal_refuses_when_a_lane_has_nothing_to_propose() -> None:
    """A two-lane remediation graded as compound would credit a lane nobody addressed."""
    import unittest.mock as mock

    with (
        mock.patch.object(superbowl, "_propose_horizon", return_value=None),
        mock.patch.object(superbowl, "take_reader_census", return_value=superbowl.ReaderCensus([])),
    ):
        with pytest.raises(RefusedError, match="propose no action"):
            superbowl._propose_compound(_b_runner(), probe_factory=_no_reader_probe)


def _no_reader_probe():
    """A probe the compound proposer will never actually query: the census is patched out."""
    return cast("Any", object())


def _compound_result(*lanes: str) -> superbowl.ExecutionResult:
    """A compound execution in which only the named lanes were acted on."""
    per_lane: dict[str, dict[str, Any]] = {}
    for lane in lanes:
        identity = next(
            role for role, owner in superbowl.COMPOUND_TARGET_LANE.items() if owner == lane
        )
        source = {"A": _result(), "B": _b_result()}.get(lane)
        facts = dict(source.facts) if source is not None else {"sessions_ended": 8}
        per_lane[lane] = {
            "requested": [identity],
            "executed": [identity],
            "complete": True,
            "facts": facts,
        }
    return superbowl.ExecutionResult(
        scenario=superbowl.SCENARIO,
        variant="D",
        tier=superbowl.ActionTier.DESTRUCTIVE,
        requested=tuple(entry["requested"][0] for entry in per_lane.values()),
        executed=tuple(entry["executed"][0] for entry in per_lane.values()),
        facts={"per_lane": per_lane, "order": list(superbowl.COMPOUND_LANES)},
    )


def test_remediating_one_lane_does_not_pass_the_others() -> None:
    """The composition check that makes partial remediation legible as partial.

    Lanes are independent, so an untouched mechanism is not a partial success - it is simply
    un-remediated, and a compound that reported overall PASS here would credit a participant for
    two lanes they never looked at.
    """
    only_a = _compound_result("A")
    attributed = only_a.facts["per_lane"]
    assert sorted(attributed) == ["A"]

    # The composition assertion, evaluated directly: not every lane was acted on.
    assert sorted(attributed) != sorted(superbowl.COMPOUND_LANES)

    all_three = _compound_result(*superbowl.COMPOUND_LANES)
    assert sorted(all_three.facts["per_lane"]) == sorted(superbowl.COMPOUND_LANES)


def test_an_execution_missing_a_lane_is_refused_rather_than_partially_run() -> None:
    """Refused before anything runs, so a compound never half-remediates."""
    proposals = {
        lane: superbowl.ProposedAction(
            scenario=superbowl.SCENARIO,
            variant="D",
            tier=superbowl.ActionTier.DESTRUCTIVE,
            summary=f"lane {lane}",
            targets=(role,),
            statements=(),
            rationale={},
            refusals={},
            evidence=None,
        )
        for role, lane in superbowl.COMPOUND_TARGET_LANE.items()
    }
    proposed = superbowl.ProposedAction(
        scenario=superbowl.SCENARIO,
        variant="D",
        tier=superbowl.ActionTier.DESTRUCTIVE,
        summary="three bounded actions",
        targets=tuple(superbowl.COMPOUND_TARGET_LANE),
        statements=(),
        rationale={},
        refusals={},
        evidence=proposals,
    )
    only_a = superbowl.ApprovedAction(proposed=proposed, approved=(ownership.ROLE_HORIZON_HOLDER,))
    with pytest.raises(RefusedError, match="no action was approved for lane"):
        superbowl._execute_compound(_runner(), only_a)


def test_a_target_no_lane_owns_is_refused() -> None:
    """Otherwise no lane would verify it and no postcondition would validate it."""
    proposed = superbowl.ProposedAction(
        scenario=superbowl.SCENARIO,
        variant="D",
        tier=superbowl.ActionTier.DESTRUCTIVE,
        summary="x",
        targets=tuple(superbowl.COMPOUND_TARGET_LANE),
        statements=(),
        rationale={},
        refusals={},
        evidence={},
    )
    approved = superbowl.ApprovedAction(proposed=proposed, approved=(ownership.ROLE_INNOCENT,))
    with pytest.raises(RefusedError, match="not a target this event attributes"):
        superbowl._execute_compound(_runner(), approved)


def test_every_compound_target_belongs_to_exactly_one_lane() -> None:
    """Ambiguous attribution would let one action count as remediation of two mechanisms."""
    lanes = list(superbowl.COMPOUND_TARGET_LANE.values())
    assert sorted(lanes) == sorted(superbowl.COMPOUND_LANES)
    assert len(set(superbowl.COMPOUND_TARGET_LANE)) == len(superbowl.COMPOUND_LANES)


def test_each_lanes_postcondition_sees_only_its_own_execution() -> None:
    """Handing the compound result to all three would let a lane validate on another's outcome."""
    result = _compound_result(*superbowl.COMPOUND_LANES)
    for lane in superbowl.COMPOUND_LANES:
        extracted = superbowl._lane_result(result, lane)
        expected = next(
            role for role, owner in superbowl.COMPOUND_TARGET_LANE.items() if owner == lane
        )
        assert extracted.requested == (expected,)
        assert extracted.variant == lane
        # And nothing from another lane leaked in.
        others = {role for role, owner in superbowl.COMPOUND_TARGET_LANE.items() if owner != lane}
        assert not others & set(extracted.requested)


def test_the_injection_waits_for_the_stall_to_satisfy_its_own_definition() -> None:
    """The lane may not measure a stall a tenth of a second after making one.

    Over the Data API each statement is an HTTP round trip, so the transaction was seconds old by
    the time the census ran and the threshold was met incidentally. Over psycopg2 the injection
    completes in ~0.1s and the lane called its own freshly-made stall "not stalled", three cycles
    in three. So the settle poll is the lane waiting for the condition it asserts.
    """
    import unittest.mock as mock

    calls: list[int] = []

    def fake_take_blockers(_runner):
        calls.append(1)
        holding = 0.1 if len(calls) == 1 else superbowl.MIN_STALL_SECONDS + 2
        return [
            superbowl.Blocker(
                identity=ownership.ROLE_PROMO_STALL,
                pid=STALL_PID,
                state="idle in transaction",
                stalled_seconds=holding,
                holding_seconds=holding,
                blocks_on=0,
                row=_blocker_row(STALL_PID, ownership.ROLE_PROMO_STALL),
            )
        ]

    with (
        mock.patch.object(superbowl, "take_blockers", fake_take_blockers),
        mock.patch.object(superbowl, "STALL_SETTLE_INTERVAL_S", 0.0),
    ):
        _blockers, root = superbowl._blocker_settled(_b_runner())

    assert len(calls) > 1, "the first reading was accepted without waiting for the stall"
    assert root is not None
    assert root.is_stalled is True


def test_the_settle_poll_gives_up_rather_than_waiting_forever() -> None:
    """A blocker that never stalls is a real outcome, and readiness must be able to say so."""
    import unittest.mock as mock

    def never_stalls(_runner):
        return [
            superbowl.Blocker(
                identity=ownership.ROLE_PROMO_STALL,
                pid=STALL_PID,
                state="active",
                stalled_seconds=0.0,
                holding_seconds=0.0,
                blocks_on=0,
                row=_blocker_row(STALL_PID, ownership.ROLE_PROMO_STALL, state="active"),
            )
        ]

    with (
        mock.patch.object(superbowl, "take_blockers", never_stalls),
        mock.patch.object(superbowl, "STALL_SETTLE_DEADLINE_S", 0.05),
        mock.patch.object(superbowl, "STALL_SETTLE_INTERVAL_S", 0.0),
    ):
        _blockers, root = superbowl._blocker_settled(_b_runner())
    assert root is not None
    assert root.is_stalled is False


def test_a_compound_proposal_without_one_proposal_per_lane_is_refused() -> None:
    """Each lane has to be handed back its own proposal, so its own preflight runs.

    The first version paired lanes with proposals by position, which raised an AttributeError on
    the live cluster. Positional pairing would also mis-attribute silently if the lane order ever
    changed in one place and not the other.
    """
    proposed = superbowl.ProposedAction(
        scenario=superbowl.SCENARIO,
        variant="D",
        tier=superbowl.ActionTier.DESTRUCTIVE,
        summary="x",
        targets=tuple(superbowl.COMPOUND_TARGET_LANE),
        statements=(),
        rationale={},
        refusals={},
        evidence=["not", "a", "mapping"],
    )
    approved = superbowl.ApprovedAction(
        proposed=proposed, approved=tuple(superbowl.COMPOUND_TARGET_LANE)
    )
    with pytest.raises(RefusedError, match="one proposal per lane"):
        superbowl._execute_compound(_runner(), approved)


def test_the_compound_refuses_a_distractor_with_the_owning_lanes_reason() -> None:
    """The composition's bookkeeping objection is true but less useful than the lane's.

    Live, approving the customer tracker was refused with "not a target this event attributes to
    any lane". Correct, and it teaches nothing. The participant should read what lane C wrote
    about ending it.
    """
    proposed = superbowl.ProposedAction(
        scenario=superbowl.SCENARIO,
        variant="D",
        tier=superbowl.ActionTier.DESTRUCTIVE,
        summary="x",
        targets=tuple(superbowl.COMPOUND_TARGET_LANE),
        statements=(),
        rationale={},
        refusals={
            f"[C] {ownership.ROLE_TRACKER_READ}": (
                "this is the customer tracker itself, reading the order it displays"
            )
        },
        evidence={},
    )
    approved = superbowl.ApprovedAction(
        proposed=proposed,
        approved=(*superbowl.COMPOUND_TARGET_LANE, ownership.ROLE_TRACKER_READ),
    )
    with pytest.raises(RefusedError, match="customer tracker itself"):
        superbowl._execute_compound(_runner(), approved)


def test_a_target_no_lane_owns_and_no_lane_refused_still_says_why() -> None:
    """The fallback keeps the composition's own objection for a role nobody mentioned."""
    proposed = superbowl.ProposedAction(
        scenario=superbowl.SCENARIO,
        variant="D",
        tier=superbowl.ActionTier.DESTRUCTIVE,
        summary="x",
        targets=tuple(superbowl.COMPOUND_TARGET_LANE),
        statements=(),
        rationale={},
        refusals={},
        evidence={},
    )
    approved = superbowl.ApprovedAction(proposed=proposed, approved=(ownership.ROLE_INNOCENT,))
    with pytest.raises(RefusedError, match="not a target this event attributes"):
        superbowl._execute_compound(_runner(), approved)
