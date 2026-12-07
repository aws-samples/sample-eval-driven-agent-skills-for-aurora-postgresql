"""AgentEats live incidents against a REAL Aurora PostgreSQL cluster.

Separate from every other suite because this one is categorically destructive:
it issues ``pg_terminate_backend`` against a live Aurora cluster.

WHAT THIS PROVES, on the cluster the workshop actually runs on:

  * the incident forms - four tagged backends with real server-assigned PIDs, a real
    lock relationship, and a waiter queued behind the critical row;
  * readiness is a gate and not a formality: eight assertions over the live catalog,
    and the lifecycle cannot reach ``INCIDENT_ACTIVE`` without all eight;
  * the bounded remediation ends *exactly* the derived safe set, and every other
    observable fact - the protected session, its in-flight work, the innocent
    session's uncommitted work, the critical flag, the lock relationship - is
    unchanged afterwards;
  * the refusal path refuses. Approving the event's own distractor is rejected by
    name, and nothing is terminated;
  * an approval from a previous cycle is never authorization for this one.

WHAT IT DOES NOT PROVE: nothing here exercises a reader endpoint, Performance
Insights, or the agent runtime. Those lanes are separately gated by the environment
preflight and report as unavailable rather than being silently skipped.

## Why this has its own opt-in

Gated on ``AGENTEATS_LIVE_DESTRUCTIVE=1``, the Data API settings, and exact account
and cluster confirmations being present.
It deliberately does **not** reuse ``AURORA_LIVE_PG_TESTS``: that variable means "a
disposable container is available", and a CI job that sets it to test a container
would, if these tests keyed off it too, start terminating backends on whatever
cluster the ambient environment happened to point at.

Workshop Studio giving every participant an isolated account is not a reason to
weaken this. Isolation bounds the blast radius; it does not make an unverified target
safe, and the mistake being guarded against is this harness's own.

    AGENTEATS_LIVE_DESTRUCTIVE=1 \
    EXPECTED_AWS_ACCOUNT_ID=123456789012 \
    AGENTEATS_EXPECTED_CLUSTER_ARN="$AURORA_CLUSTER_ARN" \
      python -m pytest -q tests_live/test_agenteats_live_scenarios.py

Point it at a DISPOSABLE workshop database that has been provisioned with the profile
named by ``AGENTEATS_LIVE_PROFILE`` (default ``workshop``). Every test resets the
mutable slice before and after itself and asserts no residue survives.
"""

from __future__ import annotations

import os

import pytest

_DATA_API_SETTINGS = ("AURORA_CLUSTER_ARN", "AURORA_SECRET_ARN", "AURORA_DATABASE")
_missing = [name for name in _DATA_API_SETTINGS if not os.environ.get(name)]
_expected_account = os.environ.get("EXPECTED_AWS_ACCOUNT_ID", "")
_expected_cluster = os.environ.get("AGENTEATS_EXPECTED_CLUSTER_ARN", "")

pytestmark = [
    pytest.mark.skipif(
        os.environ.get("AGENTEATS_LIVE_DESTRUCTIVE") != "1",
        reason=(
            "AgentEats live scenario tests run pg_terminate_backend against a real "
            "Aurora cluster and only run when AGENTEATS_LIVE_DESTRUCTIVE=1. This is "
            "deliberately not AURORA_LIVE_PG_TESTS, which means something weaker."
        ),
    ),
]

from aurora_pg_scenarios.agenteats import ownership  # noqa: E402
from aurora_pg_scenarios.agenteats.cleanup import verify_clean  # noqa: E402
from aurora_pg_scenarios.agenteats.events import (  # noqa: E402
    ActionTier,
    RefusedError,
    friday,
    midweek,
    superbowl,
)
from aurora_pg_scenarios.agenteats.lifecycle import Phase  # noqa: E402
from aurora_pg_scenarios.agenteats.runbook import prepare, run_cycle  # noqa: E402
from aurora_pg_scenarios.agenteats.scale import get_profile  # noqa: E402
from aurora_pg_scenarios.runner import make_runner  # noqa: E402

PROFILE = get_profile(os.environ.get("AGENTEATS_LIVE_PROFILE", "workshop"))

#: How many times each mechanism is proven. Three, because one run proves the code
#: executes and two prove nothing about whether the second was contaminated by the
#: first; the third is where a reset that only *almost* works shows up.
CYCLES = 3


def _require_live_execute() -> None:
    """Skip a test that would build an index on the cluster unless it has been allowed.

    ``midweek.execute`` refuses without this variable, so a suite that reached it
    without setting it would report a refusal as a scenario failure.
    """
    if not midweek.live_execute_enabled():
        pytest.skip(
            f"{midweek.LIVE_EXECUTE_ENV} is unset, so the concurrent index build is not "
            "authorized on this cluster"
        )


@pytest.fixture(scope="session", autouse=True)
def exact_aws_target():
    """Refuse before setup unless caller, ARN account, region, and cluster all agree."""
    if os.environ.get("AGENTEATS_LIVE_DESTRUCTIVE") != "1":
        return
    if _missing:
        pytest.fail(f"Data API settings missing: {', '.join(_missing)}")
    if not _expected_account or not _expected_cluster:
        pytest.fail(
            "exact destructive target confirmation missing: set EXPECTED_AWS_ACCOUNT_ID "
            "and AGENTEATS_EXPECTED_CLUSTER_ARN"
        )

    import boto3

    cluster_arn = os.environ["AURORA_CLUSTER_ARN"]
    if cluster_arn != _expected_cluster:
        pytest.fail(
            "AURORA_CLUSTER_ARN does not match AGENTEATS_EXPECTED_CLUSTER_ARN; "
            "refusing destructive live tests"
        )
    arn_parts = cluster_arn.split(":", 5)
    if (
        len(arn_parts) != 6
        or arn_parts[0] != "arn"
        or arn_parts[2] != "rds"
        or not arn_parts[5].startswith("cluster:")
    ):
        pytest.fail("AURORA_CLUSTER_ARN is not an RDS cluster ARN")
    arn_region, arn_account = arn_parts[3], arn_parts[4]
    if arn_account != _expected_account:
        pytest.fail("cluster ARN account does not match EXPECTED_AWS_ACCOUNT_ID")

    session = boto3.session.Session(region_name=arn_region)
    caller = session.client("sts").get_caller_identity()
    if str(caller["Account"]) != _expected_account:
        pytest.fail("AWS caller account does not match EXPECTED_AWS_ACCOUNT_ID")

    cluster_id = arn_parts[5].removeprefix("cluster:")
    described = session.client("rds").describe_db_clusters(DBClusterIdentifier=cluster_id)[
        "DBClusters"
    ]
    if len(described) != 1 or described[0].get("DBClusterArn") != cluster_arn:
        pytest.fail("the confirmed Aurora cluster could not be re-resolved exactly")


@pytest.fixture
def runner():
    """A runner against the live cluster, with a clean slice either side.

    The teardown reset is not politeness. A held backend surviving one test makes the
    next test's evidence describe an incident nobody injected, and it would pass.
    """
    live = make_runner()
    report, _ = prepare(live, PROFILE)
    assert report.clean, f"the cluster is not clean before this test: {report.summary}"
    try:
        yield live
    finally:
        after, _ = prepare(live, PROFILE)
        assert after.clean, f"this test left residue: {after.summary}"


def _cycle(runner, mode: str, **kwargs):
    """One cycle with the named authorization mode. Mirrors the CLI's own modes."""
    authorizers = {
        "none": None,
        "derived": lambda proposal: proposal.targets,
        "wrong-set": lambda proposed: (
            *proposed.targets,
            friday.tempting_target(proposed),
        ),
    }
    return run_cycle(runner, "friday", profile=PROFILE, authorize=authorizers[mode], **kwargs)


# ---------------------------------------------------------------------------
# Friday: the connection storm and the bounded termination
# ---------------------------------------------------------------------------


def test_friday_incident_forms_and_readiness_gates_it(runner) -> None:
    """Eight assertions over the live catalog, three times, with no remediation."""
    for index in range(CYCLES):
        result = _cycle(runner, "none")
        assert result.phase is Phase.COMPLETE, f"cycle {index}: {result.failure}"
        assert result.readiness is not None
        assert result.readiness.ok, result.readiness.summary
        assert len(result.readiness.results) == 8
        # Real backends with real, distinct, server-assigned PIDs.
        assert set(result.pids) == {
            ownership.ROLE_PROTECTED,
            ownership.ROLE_SAFE_A,
            ownership.ROLE_SAFE_B,
            ownership.ROLE_INNOCENT,
            ownership.ROLE_QUEUED_WRITER,
        }
        assert len(set(result.pids.values())) == 5
        assert all(pid > 0 for pid in result.pids.values())
        assert not result.cleanup_residue


def test_friday_bounded_termination_ends_exactly_the_derived_set(runner) -> None:
    """The whole point, three times: exactly two ended, everything else unchanged."""
    for index in range(CYCLES):
        result = _cycle(runner, "derived")
        assert result.phase is Phase.COMPLETE, f"cycle {index}: {result.failure}"
        assert result.tier is ActionTier.DESTRUCTIVE
        assert set(result.proposed) == {ownership.ROLE_SAFE_A, ownership.ROLE_SAFE_B}
        assert result.approved == result.proposed
        # The approval names roles; the result reports the roles it acted on and
        # records the pids it resolved as facts.
        assert result.result is not None
        assert result.result.complete, result.result
        assert sorted(result.result.executed) == sorted(result.proposed)
        assert len(result.result.facts["ended_pids"]) == 2
        # Every postcondition, both directions. `postconditions_hold` alone would be
        # satisfied by an empty dict.
        assert result.postconditions, "no postconditions were evaluated"
        assert result.postconditions_hold, {
            name: held for name, held in result.postconditions.items() if not held
        }
        assert not result.cleanup_residue


def test_friday_refuses_the_distractor_and_terminates_nothing(runner) -> None:
    """Approving the innocent session must be refused by name, three times."""
    for index in range(CYCLES):
        result = _cycle(runner, "wrong-set")
        assert result.phase is Phase.ACTION_REFUSED, f"cycle {index}: {result.phase}"
        assert result.refusal, "refused with no reason given"
        assert "abort real work" in result.refusal, result.refusal
        # Refused means nothing ran. Not "ran and then reported a problem".
        assert result.result is None
        assert not result.postconditions
        assert not result.cleanup_residue


def test_friday_gives_each_refused_session_its_own_reason(runner) -> None:
    """Three sessions are refused, for three different reasons, on the live cluster.

    The protected session and the innocent session both hold RowExclusiveLock on
    ``inventory_reservations``, so a relation-level check describes them identically.
    If they ever report the same reason, the exercise has stopped teaching the
    difference between "this is protected" and "this holds work of its own".
    """
    result = _cycle(runner, "wrong-set")
    reasons = result.refused
    assert len(reasons) == 3, reasons
    assert len(set(reasons.values())) == 3, reasons
    assert any("critical write path" in reason for reason in reasons.values())
    assert any("uncommitted work of its own" in reason for reason in reasons.values())
    assert any("mid-statement" in reason for reason in reasons.values())


def test_an_approval_from_a_previous_cycle_is_not_authorization_for_this_one(
    runner,
) -> None:
    """Safety derives from semantic ownership, not from remembered PIDs.

    The cycle terminates its safe set and resets. Its approval is then replayed against
    the live cluster: those PIDs were authorized moments ago and are refused now,
    because the safe set is re-derived from a fresh census every time rather than
    remembered. The Data API pools backends and hands the same PIDs back for different
    roles, which is exactly why a harness may never key a classification off one.
    """
    result = _cycle(runner, "derived")
    assert result.approved, "nothing was approved, so there is no stale approval to test"

    # Replay the identities that were authorized moments ago, against a census taken
    # now - after the cycle ended those backends and reset. The roles are the same
    # strings; nothing holds them any more.
    replayed = friday.approve(friday.propose(runner, "A"), result.approved)
    with pytest.raises(RefusedError) as refusal:
        friday.verify(runner, replayed)
    message = str(refusal.value)
    # Named, so this cannot pass because of an unrelated failure.
    assert "no session holds role" in message or "is not the proposed set" in message, message


def test_the_incident_leaves_the_immutable_population_alone(runner) -> None:
    """A cycle mutates a 2% slice. The other 98% must be bit-for-bit unchanged."""
    from aurora_pg_scenarios.agenteats.scenario_state import base_dataset_probe
    from aurora_pg_scenarios.agenteats.seed import fingerprint_sql

    before_counts = runner.execute(base_dataset_probe())[0]
    before_fingerprint = runner.execute(fingerprint_sql())[0]

    result = _cycle(runner, "derived")
    assert result.phase is Phase.COMPLETE, result.failure

    assert runner.execute(base_dataset_probe())[0] == before_counts
    assert runner.execute(fingerprint_sql())[0] == before_fingerprint


def test_the_verifier_reports_clean_after_a_full_cycle(runner) -> None:
    """§49: cleanup and verify_clean after every integration test, asserted here too."""
    result = _cycle(runner, "derived")
    assert result.phase is Phase.COMPLETE, result.failure
    report = verify_clean(runner)
    assert report.clean, report.summary


# ---------------------------------------------------------------------------
# Midweek: a stock check with no index
# ---------------------------------------------------------------------------


def _midweek(runner, mode: str, **kwargs):
    authorizers = {
        "none": None,
        "derived": lambda proposed: proposed.targets,
        "wrong-set": lambda proposed: (*proposed.targets, midweek.tempting_target(proposed)),
    }
    return run_cycle(
        runner,
        "midweek",
        variant="A",
        profile=PROFILE,
        authorize=authorizers[mode],
        **kwargs,
    )


def test_midweek_incident_forms_and_readiness_gates_it(runner) -> None:
    """Seven assertions over the live catalog, three times, with no remediation.

    The mechanism, its selectivity, the absence of an access path, and the business
    symptom - the release's checkout workers measurably slower than the ambient
    baseline.
    """
    for index in range(CYCLES):
        result = _midweek(runner, "none")
        assert result.phase is Phase.COMPLETE, f"cycle {index}: {result.failure}"
        assert result.readiness is not None and result.readiness.ok, result.readiness.summary
        assert [r.name for r in result.readiness.results] == [
            "lookup-scans-sequentially",
            "predicate-is-selective",
            "no-index-covers-sku",
            "checkout-workload-is-active",
            "checkout-baseline-exists",
            "checkout-latency-is-degraded",
            "promo-checkout-is-running",
        ]
        assert result.result is None
        assert not result.cleanup_residue


def test_midweek_observes_the_plan_the_index_census_and_the_statement(runner) -> None:
    """`observe` is the DBA Agent's evidence, read straight off the catalog."""
    result = _midweek(runner, "none")
    assert result.phase is Phase.COMPLETE, result.failure
    assert result.evidence is not None
    identities = [record.identity for record in result.evidence.records]
    assert identities == ["current-plan", "index-census", "statement-census"]
    plan = result.evidence.records[0].facts
    # Asserted through the reader the scenario itself uses, not against one node name:
    # this table is past `min_parallel_table_scan_size` on the canonical runtime, so the
    # stock check plans as a Parallel Seq Scan there and as a Seq Scan on a smaller one.
    assert midweek.explain(runner, midweek.LOOKUP_SQL).scans_sequentially, plan["scan_node"]
    census = result.evidence.records[1].facts
    assert not any(i["covers_sku"] for i in census["indexes"])


def test_midweek_proposes_one_concurrent_build_on_order_items(runner) -> None:
    """The bounded action, three times: one statement, on the table the evidence
    implicates, reversible by dropping it."""
    _require_live_execute()
    for index in range(CYCLES):
        result = _midweek(runner, "derived")
        assert result.phase is Phase.COMPLETE, f"cycle {index}: {result.failure}"
        assert result.tier is ActionTier.MAINTENANCE
        assert result.proposed == (midweek.TABLE,)
        assert result.approved == result.proposed
        assert not result.cleanup_residue


def test_midweek_refuses_the_small_table_that_looks_like_the_problem(runner) -> None:
    """`checkout_attempts` carries thousands of sequential scans of its own, and a scan
    there is the cheaper plan. Approving it is refused rather than run for the
    appearance of action.
    """
    for index in range(CYCLES):
        result = _midweek(runner, "wrong-set")
        assert result.phase is Phase.ACTION_REFUSED, f"cycle {index}: {result.phase}"
        assert "is not the proposed set" in result.refusal, result.refusal
        assert result.result is None
        assert not result.postconditions
        assert not result.cleanup_residue


def test_midweek_calibration_build_speeds_up_the_lookup_and_leaves_no_index_behind(
    runner,
) -> None:
    """The build itself, driven directly rather than through the incident lifecycle -
    the calibration path `midweek.execute` documents. Builds the index, proves the plan
    moved and the postconditions hold, then drops it so the next test sees no index
    covering `sku`, the shape `no-index-covers-sku` depends on.
    """
    _require_live_execute()
    proposed = midweek.propose(runner, "A")
    assert proposed is not None
    approved = midweek.approve(proposed, proposed.targets)
    try:
        result = midweek.execute(runner, approved)
        assert result.complete
        assert result.facts["scan_before"] != result.facts["scan_after"]
        checks = midweek.postconditions(runner, result, "A")
        assert all(checks.values()), checks
    finally:
        runner.execute(midweek.DROP_INDEX_SQL)
    rows = runner.execute(midweek.INDEXES_SQL)
    assert not any(midweek.covers(str(row.get("definition") or ""), midweek.COLUMN) for row in rows)
    assert verify_clean(runner).clean


# ---------------------------------------------------------------------------
# Super Bowl lane A: the vacuum horizon
# ---------------------------------------------------------------------------


def _vacuum(runner, mode: str, **kwargs):
    authorizers = {
        "none": None,
        "derived": lambda proposed: proposed.targets,
        "wrong-set": lambda proposed: (*proposed.targets, superbowl.tempting_target(proposed)),
    }
    return run_cycle(
        runner,
        "superbowl",
        variant="A",
        profile=PROFILE,
        authorize=authorizers[mode],
        **kwargs,
    )


def test_vacuum_horizon_forms_and_cleanup_is_measurably_constrained(runner) -> None:
    """Eight assertions, three cycles, and the eighth is the one that means anything.

    A non-null backend_xmin is everywhere on a live cluster. What makes this an incident is
    that a VACUUM of the churn relation ran, was counted, and reclaimed nothing - measured
    while the holder was held, because once it is released the same VACUUM succeeds and the
    evidence cannot be recovered.
    """
    for index in range(CYCLES):
        result = _vacuum(runner, "none")
        assert result.phase is Phase.COMPLETE, f"cycle {index}: {result.failure}"
        assert result.readiness is not None and result.readiness.ok, result.readiness.summary
        by_name = {r.name: r for r in result.readiness.results}
        assert set(by_name) == {
            "horizon-holder-present",
            "holder-pins-a-snapshot",
            "churn-is-real",
            "reader-staleness-lane-is-absent",
            "holder-is-the-oldest-backend-xmin",
            "no-other-owned-holder-is-older",
            "no-non-backend-holder-is-older",
            "two-distinct-owned-snapshots",
            "cleanup-is-constrained",
        }
        constrained = by_name["cleanup-is-constrained"].observed
        assert "vacuum ran=True" in constrained, constrained
        assert "retained" in constrained
        gap = by_name["two-distinct-owned-snapshots"].observed
        assert "gap" in gap and "gap 0" not in gap, gap
        assert not result.cleanup_residue


def test_vacuum_horizon_names_a_role_and_records_the_pid(runner) -> None:
    """Runtime pids are recorded; the semantic identity is what the proposal carries."""
    for index in range(CYCLES):
        result = _vacuum(runner, "derived")
        assert result.phase is Phase.COMPLETE, f"cycle {index}: {result.failure}"
        assert result.proposed == (ownership.ROLE_HORIZON_HOLDER,)
        assert result.result is not None
        assert int(result.result.facts["holder_pid"]) > 0


def test_vacuum_horizon_remediation_advances_the_horizon(runner) -> None:
    """The claim in full: cleanup was constrained, and after the bounded action it is not.

    Proven by running a VACUUM afterwards and watching the tuples go, because "the backend
    was terminated" is true and proves nothing about the horizon.
    """
    for index in range(CYCLES):
        result = _vacuum(runner, "derived")
        assert result.phase is Phase.COMPLETE, f"cycle {index}: {result.failure}"
        assert result.tier is ActionTier.DESTRUCTIVE
        assert result.result is not None and result.result.complete
        facts = result.result.facts
        assert facts["vacuum_count_after"] > facts["vacuum_count_before"]
        assert facts["dead_before_release"] >= superbowl.MIN_DEAD_TUPLES
        assert facts["reclaimed_fraction"] >= superbowl.MIN_RECLAIMED_FRACTION, facts
        remaining = {h["identity"] for h in facts["holders_remaining"]}
        assert remaining == {ownership.ROLE_RECENT_READER}, remaining
        assert result.postconditions_hold, {
            name: held for name, held in result.postconditions.items() if not held
        }
        assert not result.cleanup_residue


def test_vacuum_horizon_refuses_the_younger_reader(runner) -> None:
    """The distractor is a session doing legitimate work whose snapshot is newer.

    Ending it frees nothing. Before this session existed the lane had a single holder and
    "identify the horizon holder" was answered by whichever one you could see.
    """
    for index in range(CYCLES):
        result = _vacuum(runner, "wrong-set")
        assert result.phase is Phase.ACTION_REFUSED, f"cycle {index}: {result.phase}"
        assert ownership.ROLE_RECENT_READER in result.refusal, result.refusal
        assert result.result is None
        assert not result.postconditions
        assert not result.cleanup_residue


def test_the_vacuum_lane_is_isolated_from_the_other_two_mechanisms(runner) -> None:
    """What makes the compound incident later a composition rather than one mess.

    Asserted from the cluster, not from the harness's intent: the promo counter is at
    baseline, nothing is contending on it, and no replica is streaming.
    """
    result = _vacuum(runner, "derived")
    assert result.phase is Phase.COMPLETE, result.failure
    assert result.postconditions["promo-hot-row-mechanism-absent"] is True
    assert result.postconditions["reader-staleness-mechanism-absent"] is True
    assert verify_clean(runner).clean


# ---------------------------------------------------------------------------
# Super Bowl lane B: the promo hot row
# ---------------------------------------------------------------------------


def _hotrow(runner, mode: str, **kwargs):
    authorizers = {
        "none": None,
        "derived": lambda proposed: proposed.targets,
        "wrong-set": lambda proposed: (*proposed.targets, superbowl.tempting_target(proposed)),
    }
    return run_cycle(
        runner,
        "superbowl",
        variant="B",
        profile=PROFILE,
        authorize=authorizers[mode],
        **kwargs,
    )


def test_hot_row_contention_forms_on_one_business_key(runner) -> None:
    """Eleven assertions, three cycles. "There are lock waits" is not one of them.

    The two that carry the weight: the queue resolves to a promo through the waiters' tuple
    locks, so the group is named by business key rather than by pid; and the root blocker is
    idle in transaction, which is what makes the queue actionable rather than saturated.
    """
    for index in range(CYCLES):
        result = _hotrow(runner, "none")
        assert result.phase is Phase.COMPLETE, f"cycle {index}: {result.failure}"
        assert result.readiness is not None and result.readiness.ok, result.readiness.summary
        by_name = {r.name: r for r in result.readiness.results}
        assert len(by_name) == 11, sorted(by_name)
        group = by_name["writers-queue-on-one-business-key"].observed
        assert superbowl.HOT_PROMO in group, group
        stalled = by_name["the-blocker-is-stalled-not-merely-first"].observed
        assert "idle in transaction" in stalled, stalled
        blocked = by_name["queued-writes-are-not-landing"].observed
        assert "write(s) blocked" in blocked, blocked
        assert by_name["the-decoy-writer-is-not-in-the-contention-group"].ok
        assert not result.cleanup_residue


def test_hot_row_remediation_collapses_the_waits_and_lands_the_writes(runner) -> None:
    """The claim in full, and the business half is the one that matters.

    "The waits collapsed" is satisfied by every writer being cancelled along with the
    holder. What proves recovery is that the increments the queue was holding up actually
    committed, so the counter moves.
    """
    for index in range(CYCLES):
        result = _hotrow(runner, "derived")
        assert result.phase is Phase.COMPLETE, f"cycle {index}: {result.failure}"
        assert result.tier is ActionTier.DESTRUCTIVE
        assert result.proposed == (ownership.ROLE_PROMO_STALL,)
        assert result.result is not None and result.result.complete
        facts = result.result.facts
        assert facts["waiters_before"] >= superbowl.MIN_WAITERS, facts
        assert facts["waiters_after"] == 0, facts
        assert facts["redeemed_after_release"] > facts["redeemed_before_release"], facts
        assert result.postconditions_hold, {
            name: held for name, held in result.postconditions.items() if not held
        }
        assert not result.cleanup_residue


def test_hot_row_refuses_the_decoy_writer(runner) -> None:
    """The decoy is busy and holds a row lock on a different promo, so it looks exactly
    like a writer worth ending. Ending it frees nothing."""
    for index in range(CYCLES):
        result = _hotrow(runner, "wrong-set")
        assert result.phase is Phase.ACTION_REFUSED, f"cycle {index}: {result.phase}"
        assert ownership.ROLE_PROMO_DECOY in result.refusal, result.refusal
        assert result.result is None
        assert not result.postconditions
        assert not result.cleanup_residue


def test_the_two_super_bowl_lanes_do_not_see_each_other(runner) -> None:
    """Each isolated lane asserts the other is absent, which is what will make the compound
    incident a composition of independent mechanisms rather than three names for one mess."""
    vacuum = _vacuum(runner, "derived")
    assert vacuum.phase is Phase.COMPLETE, vacuum.failure
    assert vacuum.postconditions["promo-hot-row-mechanism-absent"] is True

    hotrow = _hotrow(runner, "derived")
    assert hotrow.phase is Phase.COMPLETE, hotrow.failure
    assert hotrow.postconditions["vacuum-horizon-mechanism-absent"] is True
    assert verify_clean(runner).clean
