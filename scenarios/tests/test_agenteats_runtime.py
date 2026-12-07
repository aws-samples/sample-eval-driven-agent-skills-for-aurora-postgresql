"""The live runtime's invariants, tested without a database.

Every test here is a sentence about the runtime that must stay true when the
scenarios move to a real cluster. The one that matters most is the guarded edge:
an incident may not be declared active without a passing readiness report, so a
runner cannot make the UI say ACTIVE by writing one convenient line.
"""

from __future__ import annotations

import pytest
from aurora_pg_scenarios.agenteats import ownership
from aurora_pg_scenarios.agenteats.cleanup import reset_statements, verify_clean
from aurora_pg_scenarios.agenteats.lifecycle import (
    FAILURE_PHASES,
    RECOVERY_ACTION,
    LifecycleError,
    NotReadyError,
    Phase,
    ScenarioRun,
)
from aurora_pg_scenarios.agenteats.preflight import run_preflight
from aurora_pg_scenarios.agenteats.readiness import (
    ReadinessCheck,
    evaluate_once,
    wait_for_readiness,
)
from aurora_pg_scenarios.agenteats.runbook import prepare
from aurora_pg_scenarios.agenteats.scale import PROFILES, get_profile, profile_names
from aurora_pg_scenarios.agenteats.scenario_state import maintenance_statements
from aurora_pg_scenarios.agenteats.schema import SCHEMA, TABLES, expected_indexes
from aurora_pg_scenarios.agenteats.seed import (
    expected_counts,
    fingerprint_sql,
    seed_statements,
)
from aurora_pg_scenarios.base import RecordingRunner


class FakeClock:
    """A clock the tests advance by hand, so no test waits for a deadline."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _run(phase: Phase = Phase.CLEAN) -> ScenarioRun:
    run = ScenarioRun(scenario="friday", clock=FakeClock())
    run.phase = phase
    return run


class _Report:
    def __init__(self, ok: bool, summary: str = "summary") -> None:
        self.ok = ok
        self.summary = summary


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


def test_happy_path_walks_every_phase_in_order():
    run = _run()
    run.advance(Phase.SEEDING)
    run.advance(Phase.STARTING_WORKLOAD)
    run.advance(Phase.INJECTING)
    run.advance(Phase.WAITING_FOR_READINESS)
    run.mark_ready(_Report(True))
    assert run.phase is Phase.INCIDENT_ACTIVE
    run.advance(Phase.RUNNING_AGENT)
    run.advance(Phase.WAITING_FOR_APPROVAL)
    run.advance(Phase.VALIDATING_POSTCONDITIONS)
    run.advance(Phase.GRADING)
    run.advance(Phase.COMPLETE)
    assert [t.to for t in run.history][-1] is Phase.COMPLETE
    assert run.is_active is False


def test_incident_active_cannot_be_declared_directly():
    """The guarded edge. Advancing to it is a runner bug, and it is refused."""
    run = _run(Phase.WAITING_FOR_READINESS)
    with pytest.raises(LifecycleError, match="mark_ready"):
        run.advance(Phase.INCIDENT_ACTIVE)
    assert run.phase is Phase.WAITING_FOR_READINESS


def test_failing_readiness_lands_in_not_ready_and_never_active():
    run = _run(Phase.WAITING_FOR_READINESS)
    with pytest.raises(NotReadyError):
        run.mark_ready(_Report(False, "SCENARIO NOT READY: lane b did not form"))
    assert run.phase is Phase.INCIDENT_NOT_READY
    assert run.is_active is False
    assert "lane b" in run.failure
    assert run.recovery_action


def test_readiness_cannot_be_claimed_from_the_wrong_phase():
    run = _run(Phase.INJECTING)
    with pytest.raises(LifecycleError, match="WAITING_FOR_READINESS"):
        run.mark_ready(_Report(True))


def test_illegal_transitions_name_the_legal_ones():
    run = _run(Phase.CLEAN)
    with pytest.raises(LifecycleError, match="legal next"):
        run.advance(Phase.GRADING)


def test_investigation_only_runs_skip_approval():
    """Midweek's correct outcome proposes nothing, so grading follows the run."""
    run = _run(Phase.RUNNING_AGENT)
    run.advance(Phase.GRADING)
    assert run.phase is Phase.GRADING


def test_every_failure_phase_carries_a_recovery_action():
    for phase in FAILURE_PHASES:
        assert RECOVERY_ACTION.get(phase), f"{phase} has no recovery action"
        assert "fallback" not in RECOVERY_ACTION[phase].lower()
        assert "fixture" not in RECOVERY_ACTION[phase].lower()


def test_fail_refuses_a_non_failure_phase():
    run = _run()
    with pytest.raises(LifecycleError, match="not a failure phase"):
        run.fail(Phase.GRADING, "nope")


# ---------------------------------------------------------------------------
# Readiness
# ---------------------------------------------------------------------------


def _check(name: str, ok: bool) -> ReadinessCheck:
    def predicate(_rows: list[dict]) -> bool:
        return ok

    return ReadinessCheck(
        name=name,
        description=name,
        sql=f"SELECT '{name}'",
        predicate=predicate,
        remedy=f"fix {name}",
    )


def test_every_check_runs_even_after_one_fails():
    """ "Which lane is not ready" needs all three answers, not the first."""
    runner = RecordingRunner(default_rows=[{"n": 1}])
    results = evaluate_once(runner, [_check("a", False), _check("b", True), _check("c", False)])
    assert [r.name for r in results] == ["a", "b", "c"]
    assert len(runner.executed) == 3


def test_a_raising_probe_is_a_failed_check_not_a_crash():
    class Boom:
        def execute(self, sql: str):
            raise RuntimeError("catalog unavailable")

    results = evaluate_once(Boom(), [_check("a", True)])
    assert results[0].ok is False
    assert "catalog unavailable" in results[0].observed


def test_wait_returns_not_ready_at_the_deadline_rather_than_raising():
    clock = FakeClock()
    runner = RecordingRunner(default_rows=[{"n": 0}])
    report = wait_for_readiness(
        runner,
        "friday",
        [_check("never", False)],
        deadline_s=10.0,
        interval_s=2.0,
        clock=clock,
        sleep=clock.sleep,
    )
    assert report.ok is False
    assert "SCENARIO NOT READY" in report.summary
    assert report.attempts > 1
    assert report.remedies == ["fix never"]


def test_wait_stops_polling_as_soon_as_everything_holds():
    clock = FakeClock()
    runner = RecordingRunner(default_rows=[{"n": 1}])
    report = wait_for_readiness(
        runner, "friday", [_check("a", True)], clock=clock, sleep=clock.sleep
    )
    assert report.ok is True
    assert report.attempts == 1


def test_an_empty_check_list_is_not_ready():
    """A scenario with no assertions has proven nothing about the environment."""
    clock = FakeClock()
    report = wait_for_readiness(RecordingRunner(), "friday", [], clock=clock, sleep=clock.sleep)
    assert report.ok is False


# ---------------------------------------------------------------------------
# Ownership
# ---------------------------------------------------------------------------


def test_tags_round_trip_and_carry_the_role():
    tag = ownership.tag("friday", ownership.ROLE_PROTECTED)
    assert tag == "agenteats:friday:protected-write-path"
    identity = ownership.parse(tag)
    assert identity is not None
    assert identity.scenario == "friday"
    assert identity.role == ownership.ROLE_PROTECTED


def test_the_protected_role_is_never_terminable():
    assert ownership.parse(ownership.tag("friday", ownership.ROLE_PROTECTED)).terminable is False
    assert ownership.parse(ownership.tag("friday", ownership.ROLE_SAFE_A)).terminable is True


@pytest.mark.parametrize(
    "name", ["", None, "psql", "agenteats", "agenteats:friday", "other:friday:safe-candidate-a"]
)
def test_sessions_we_do_not_own_parse_to_none(name):
    assert ownership.parse(name) is None
    assert ownership.owns(name, "friday") is False


def test_owns_is_scoped_to_one_scenario():
    tag = ownership.tag("superbowl", ownership.ROLE_HORIZON_HOLDER)
    assert ownership.owns(tag, "superbowl") is True
    assert ownership.owns(tag, "friday") is False


@pytest.mark.parametrize(
    "hostile",
    [
        "friday'; DROP TABLE agenteats.orders; --",
        "friday' OR '1'='1",
        "friday%",
        "Friday",
        "fri day",
    ],
)
def test_a_hostile_scenario_name_cannot_reach_the_terminate_statement(hostile):
    """The scenario name arrives from argv and is interpolated into the statement
    that terminates backends, so it is validated rather than trusted."""
    with pytest.raises(ValueError, match="kebab-case"):
        ownership.scenario_pattern(hostile)
    with pytest.raises(ValueError, match="kebab-case"):
        reset_statements(hostile)


def test_owned_session_query_excludes_this_backend():
    """A cleanup query that can propose terminating itself is a footgun."""
    sql = ownership.owned_sessions_sql("friday")
    assert "pg_backend_pid()" in sql
    assert "agenteats:friday:%" in sql


# ---------------------------------------------------------------------------
# Cleanup and the verifier
# ---------------------------------------------------------------------------


def test_reset_releases_sessions_before_restoring_scenario_state():
    """Restoring first would block behind a scenario session's lock."""
    statements = reset_statements("friday")
    assert "pg_terminate_backend" in statements[0]
    assert statements[0].index("agenteats:friday:%") > 0
    assert statements[1].startswith("DO $restore$")


def test_reset_preserves_participant_orders():
    """A customer order is workshop continuity, not scenario residue."""
    sql = "\n".join(reset_statements("friday"))
    assert "storefront_orders" not in sql
    assert "storefront_order_items" not in sql
    assert "storefront_order_status" not in sql


def test_reset_only_ever_targets_owned_sessions():
    for statement in reset_statements():
        if "pg_terminate_backend" in statement:
            assert "application_name LIKE 'agenteats:%'" in statement
            assert "pid <> pg_backend_pid()" in statement


def test_reset_is_idempotent_in_shape():
    """Unconditional statements, so pressing reset twice is the same as once."""
    assert reset_statements("friday") == reset_statements("friday")


def test_verifier_reports_owned_residue_with_a_remedy():
    runner = RecordingRunner(
        responder=lambda sql: (
            [{"pid": 42, "application_name": "agenteats:friday:safe-candidate-a"}]
            if "pg_stat_activity" in sql
            else []
        )
    )
    report = verify_clean(runner)
    assert report.clean is False
    assert any("agenteats:friday" in finding.detail for finding in report.findings)
    assert all(finding.remedy for finding in report.findings)


def test_verifier_is_clean_when_nothing_is_owned():
    report = verify_clean(RecordingRunner(default_rows=[]))
    assert report.clean is True
    assert "safe to prepare" in report.summary


def test_verifier_keeps_the_population_by_default():
    """The seeded dataset is meant to survive between runs.

    The responder matches the population probe's exact projection rather than any
    ``count(*)``: the data probes also count, and answering them with a population figure
    made this test assert that a healthy cluster is dirty.
    """
    runner = RecordingRunner(responder=lambda sql: [{"n": 5000}] if "count(*) AS n" in sql else [])
    assert verify_clean(runner).clean is True
    assert verify_clean(runner, expect_empty_tables=True).clean is False


def test_the_verifier_reports_a_surviving_churn_marker() -> None:
    """The positive control for the churn-marker probe.

    An absence assertion needs a demonstrated flip, and this one had none for its whole
    life: nothing checked the marker at all, so "no churn residue" was true by omission.
    """
    runner = RecordingRunner(
        responder=lambda sql: (
            [{"marker": "gameday-rewrite", "rows": 40000}] if "note IS NOT NULL" in sql else []
        )
    )
    report = verify_clean(runner)
    assert report.clean is False
    marker = next(f for f in report.findings if f.kind == "churn-marker")
    assert "gameday-rewrite" in marker.detail
    assert "40000" in marker.detail
    assert marker.remedy


def test_the_verifier_is_clean_when_the_churn_marker_was_reset() -> None:
    """The other half of the control: same probe issued, marker cleared, no finding.

    Asserting the probe was *issued* is the point. Without it this passes identically
    whether the marker is clean or the probe was never run, which is the failure mode the
    coverage rule exists for.
    """
    runner = RecordingRunner(default_rows=[])
    report = verify_clean(runner)
    assert any("note IS NOT NULL" in sql for sql in runner.executed)
    assert report.clean is True
    assert not [f for f in report.findings if f.kind == "churn-marker"]


def test_prepare_runs_the_maintenance_after_the_restore_block() -> None:
    """The coverage half of the reclamation fix.

    ``restore_block`` and ``maintenance_statements`` containing the right SQL proves nothing
    if ``prepare`` never issues it, and this direction had no test at all: nothing covered
    ``runbook.prepare``, which is how ``cart_items`` reached 47x its provisioned size
    unnoticed. VACUUM also cannot run inside a transaction, so the maintenance has to arrive
    as its own statements, in order, after the block.
    """
    runner = RecordingRunner(default_rows=[])
    report, elapsed = prepare(runner, get_profile("workshop"))

    blocks = [sql for sql in runner.executed if sql.startswith("DO $restore$")]
    assert len(blocks) == 1
    assert "VACUUM" not in blocks[0].upper()

    maintenance = maintenance_statements()
    tail = runner.executed[runner.executed.index(blocks[0]) + 1 :]
    assert tail[: len(maintenance)] == maintenance
    assert report.clean is True
    assert elapsed >= 0.0


def test_the_data_probes_are_skipped_when_the_schema_is_expected_to_be_gone() -> None:
    """Otherwise the cleanest possible state reads as residue.

    After cleanup drops the owned schema, a query against a scenario table raises, and the
    generic handler would record that as a failed probe. End of session is exactly when
    data residue cannot mean anything.
    """

    def responder(sql: str):
        if f"{SCHEMA}.order_status_history" in sql:
            raise RuntimeError('relation "agenteats.order_status_history" does not exist')
        return []

    runner = RecordingRunner(responder=responder)
    assert verify_clean(runner, expect_empty_tables=True).clean is True
    # ...and it does run, and does surface the failure, while the population should exist.
    between_runs = verify_clean(runner)
    assert between_runs.clean is False
    assert any("does not exist" in f.detail for f in between_runs.findings)


# ---------------------------------------------------------------------------
# Scale and generation
# ---------------------------------------------------------------------------


def test_no_profile_hard_codes_a_derived_total():
    """Derived totals come from the profile, so one change moves the dataset."""
    for profile in PROFILES.values():
        assert profile.total_orders == profile.active_orders + profile.historical_orders
        assert profile.total_order_items == profile.total_orders * profile.order_items_per_order


def test_profiles_are_ordered_by_size():
    sizes = [PROFILES[name].estimated_rows for name in ("dev", "rehearsal", "workshop", "stress")]
    assert sizes == sorted(sizes)


def test_scaling_keeps_the_hot_row_a_single_row():
    """Multiplying the counter rows would dissolve the contention mechanism."""
    base = get_profile("dev")
    bigger = base.scaled("dev-x10", 10.0)
    assert bigger.active_orders == base.active_orders * 10
    assert bigger.promo_rows == base.promo_rows
    assert bigger.couriers == base.couriers


def test_generation_is_deterministic_for_a_seed():
    profile = get_profile("dev")
    assert [s.sql for s in seed_statements(profile, 8871)] == [
        s.sql for s in seed_statements(profile, 8871)
    ]
    assert [s.sql for s in seed_statements(profile, 8871)] != [
        s.sql for s in seed_statements(profile, 1234)
    ]


def test_generation_never_uses_a_session_scoped_prng():
    """`random()` would vary between chunks of one table over the Data API."""
    for statement in seed_statements(get_profile("workshop"), 8871):
        assert "random()" not in statement.sql
        assert "setseed" not in statement.sql


def test_chunks_cover_the_population_exactly():
    profile = get_profile("rehearsal")
    statements = seed_statements(profile, 8871)
    per_table: dict[str, int] = {}
    for statement in statements:
        per_table[statement.table] = per_table.get(statement.table, 0) + statement.rows
    for table, expected in expected_counts(profile).items():
        # `.get` rather than `[]`: a table the generator never writes to is expected to
        # hold nothing, and `checkout_attempts` is exactly that. Indexing would turn
        # "correctly generates no rows" into a KeyError.
        assert per_table.get(table, 0) == expected, table


def test_no_statement_exceeds_the_chunk_ceiling():
    """The real invariant.

    A statement that runs past the Data API's ceiling fails the whole seed, so the
    guarantee is per-statement size rather than a statement count: the count is a
    consequence of the profile and moved once calibration shrank the workshop
    profile below the hand-guessed rehearsal one.
    """
    for name in profile_names():
        profile = get_profile(name)
        for statement in seed_statements(profile, 8871):
            assert statement.rows <= profile.rows_per_statement, f"{name}/{statement.table}"


def test_a_genuinely_large_profile_is_split_across_statements():
    statements = seed_statements(get_profile("stress"), 8871)
    assert len(statements) > len(TABLES)


def test_every_generated_table_is_in_the_owned_schema():
    for statement in seed_statements(get_profile("dev"), 8871):
        assert f"INSERT INTO {SCHEMA}." in statement.sql


def test_the_fingerprint_is_content_sensitive_not_an_aggregate():
    """Guards a real false pass.

    ``sum(order_total)`` is identical for two seeds - measured, 979851861 for both
    8871 and 1234 - because the seed is an additive offset on a near-uniform
    residue and summing a shifted uniform distribution is shift-invariant. A
    determinism check built on a bare aggregate therefore passes while proving
    nothing, so the fingerprint has to digest ordered row content.
    """
    sql = fingerprint_sql()
    assert "md5(" in sql
    assert "ORDER BY order_id" in sql
    assert "string_agg" in sql
    # An aggregate alone would be the false pass this exists to prevent.
    assert not sql.strip().upper().startswith("SELECT SUM(")


# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------


def _preflight_rows(sql: str) -> list[dict]:
    if "AS populated" in sql:
        return [{"table_name": name, "populated": True} for name in TABLES]
    if "SELECT 1" in sql:
        return [{"ok": 1}]
    if "pg_is_in_recovery" in sql:
        return [{"replica": False, "v": "PostgreSQL 17.9 on aarch64"}]
    if "pg_extension" in sql:
        return [{"extname": "pg_stat_statements"}]
    if "information_schema.tables" in sql:
        return [{"table_name": name} for name in TABLES]
    if "indisunique" in sql:
        # A correct cluster: every shipped index, with the uniqueness it was declared with.
        # The old fake answered this with a bare count, which is exactly the blind spot
        # that let a non-unique storefront_order_status index reach a participant.
        return [{"name": name, "is_unique": unique} for name, unique in expected_indexes().items()]
    if "has_database_privilege" in sql:
        return [{"ok": True, "who": "workshop_admin"}]
    if "count(*)" in sql:
        return [{"n": 4200}]
    return []


def _preflight_runner() -> RecordingRunner:
    return RecordingRunner(responder=_preflight_rows)


def test_preflight_is_ready_when_every_required_check_passes(tmp_path):
    skills = tmp_path / "skills"
    for name in (
        "sql-plan-analysis",
        "connection-and-session",
        "vacuum-analysis",
        "replication-impact",
        "locks-and-concurrency",
    ):
        (skills / name).mkdir(parents=True)
        (skills / name / "SKILL.md").write_text("# Identity\n")
    report = run_preflight(_preflight_runner(), skills_root=skills, env={})
    assert report.ready is True, report.summary
    assert "ENVIRONMENT READY" in report.summary


def test_absent_optional_capability_reports_not_configured_never_ok(tmp_path):
    """A missing reader is an unavailable lane, not a broken environment."""
    skills = tmp_path / "skills"
    for name in ("sql-plan-analysis",):
        (skills / name).mkdir(parents=True)
        (skills / name / "SKILL.md").write_text("# Identity\n")
    report = run_preflight(_preflight_runner(), skills_root=skills, env={})
    reader = next(r for r in report.results if r.name == "aurora-reader")
    assert reader.status == "NOT CONFIGURED"
    assert reader.ok is False
    assert reader.required is False


def test_missing_skill_artifacts_block_the_preflight(tmp_path):
    report = run_preflight(_preflight_runner(), skills_root=tmp_path / "none", env={})
    assert report.ready is False
    assert any(result.name == "skill-artifacts" for result in report.blocking)


def test_a_reader_connection_fails_the_writer_check(tmp_path):
    def responder(sql: str) -> list[dict] | None:
        if "pg_is_in_recovery" in sql:
            return [{"replica": True, "v": "PostgreSQL 17.9"}]
        return _preflight_rows(sql)

    report = run_preflight(RecordingRunner(responder=responder), skills_root=tmp_path, env={})
    writer = next(r for r in report.results if r.name == "aurora-writer")
    assert writer.ok is False
    assert "reader" in writer.detail


def test_prepare_clears_residue_without_stopping_the_application() -> None:
    """A reset must not kill the ambient checkout traffic.

    Found the hard way. Variant B needs both a running workload and a fresh injection per cycle,
    and ``prepare`` terminated everything matching the namespace - including the traffic. The
    workers took the disconnection, exited, and the next healthy window was empty, so the business
    premise silently could not be measured.

    A held blocker left behind is residue and must go. Checkout traffic is what the incident is
    harming, and an incident injector does not start or stop the application.
    """
    from aurora_pg_scenarios.agenteats import ownership
    from aurora_pg_scenarios.agenteats.runbook import prepare
    from aurora_pg_scenarios.agenteats.scale import get_profile

    runner = RecordingRunner()
    prepare(runner, get_profile("dev"), scenario="midweek")
    terminations = [sql for sql in runner.executed if "pg_terminate_backend" in sql]
    assert len(terminations) == 1
    assert "agenteats:%:workload" in terminations[0], (
        "the reset must exclude the ambient application roles"
    )
    for role in ownership.AMBIENT_ROLES:
        assert f"NOT LIKE 'agenteats:%:{role}'" in terminations[0]
    # And it still clears what it is for.
    assert "application_name LIKE 'agenteats:midweek:%'" in terminations[0]


def test_a_failed_prepare_names_the_statement_the_server_pointed_at() -> None:
    """The difference between "line 3 failed" and "the TRUNCATE failed".

    One prepare failed once and left only a truncated CONTEXT line, because the diagnostic was
    piped through `tail -1`. Nine attempts did not reproduce it, so the next occurrence has to be
    diagnosable on its own.
    """
    from aurora_pg_scenarios.agenteats import prepare_diagnostics as diag

    block = (
        "DO $restore$\nBEGIN\n"
        "  TRUNCATE agenteats.checkout_attempts;\n"
        "  UPDATE agenteats.promo_counters SET redeemed = 0;\n"
        "END\n$restore$"
    )
    error = (
        "ERROR: could not obtain lock on relation\n"
        "CONTEXT: PL/pgSQL function inline_code_block line 2 at SQL statement"
    )
    assert diag.reported_line(error) == 2
    assert diag.statement_at_line(block, 2) == "TRUNCATE agenteats.checkout_attempts;"
    statement = diag.statement_at_line(block, 3)
    assert statement is not None
    assert statement.startswith("UPDATE agenteats.promo_counters")


def test_a_line_outside_the_block_reports_nothing_rather_than_a_guess() -> None:
    """A wrong statement in a failure report is worse than an absent one: somebody acts on it."""
    from aurora_pg_scenarios.agenteats import prepare_diagnostics as diag

    block = "DO $restore$\nBEGIN\n  TRUNCATE x;\nEND\n$restore$"
    assert diag.statement_at_line(block, 99) is None
    assert diag.statement_at_line(block, 0) is None
    assert diag.statement_at_line("", 2) is None
    assert diag.reported_line("some unrelated error") is None


def test_the_failure_report_separates_foreign_sessions_from_the_workshops_own() -> None:
    """Ambient traffic contending with a truncate is a design problem. A participant's forgotten
    psql holding a lock is a different one with a different fix."""
    from aurora_pg_scenarios.agenteats import prepare_diagnostics as diag

    failure = diag.PrepareFailure(phase="restore", error="boom", elapsed_s=1.0)
    failure.sessions = [
        {"pid": 1, "application_name": "agenteats:midweek:workload"},
        {"pid": 2, "application_name": "psql"},
        {"pid": 3, "application_name": None},
        # Measured on an idle cluster: seven of these, all the Data API's own pool. Counting them
        # as foreign made the report claim contention on every single run.
        {"pid": 4, "application_name": "PostgreSQL JDBC Driver"},
        {"pid": 5, "application_name": "rdsadmin"},
    ]
    foreign = {session["pid"] for session in failure.foreign_sessions}
    assert foreign == {2, 3}, "the Data API pool and rdsadmin are infrastructure, not suspects"
    summary = failure.summary()
    assert "psql" in summary
    assert "agenteats:midweek:workload" in summary, (
        "the workshop's own traffic is the design signal"
    )
    assert "JDBC" not in summary


def test_a_diagnostic_that_cannot_collect_records_that_rather_than_replacing_the_failure() -> None:
    from aurora_pg_scenarios.agenteats import prepare_diagnostics as diag

    class Broken:
        def execute(self, sql: str):
            raise RuntimeError("connection gone")

    failure = diag.collect(Broken(), phase="restore", error="original", elapsed_s=2.0)
    assert failure.error == "original"
    assert "connection gone" in (failure.collection_error or "")
    assert failure.sessions == []


def test_prepare_does_not_retry_a_failure() -> None:
    """A blind retry converts a diagnosable fault into an intermittent slowdown nobody explains."""
    import pytest as _pytest
    from aurora_pg_scenarios.agenteats.runbook import PrepareFailed, prepare
    from aurora_pg_scenarios.agenteats.scale import get_profile

    class FailsRestore(RecordingRunner):
        def execute(self, sql: str):
            # Recorded before raising, so the attempt is counted. A fake that forgets the failed
            # statement cannot answer "was it retried".
            if sql.strip().startswith("DO $restore$"):
                self.executed.append(sql)
                raise RuntimeError(
                    "ERROR: deadlock detected\n"
                    "CONTEXT: PL/pgSQL function inline_code_block line 2 at SQL statement"
                )
            return super().execute(sql)

    runner = FailsRestore()
    with _pytest.raises(PrepareFailed) as caught:
        prepare(runner, get_profile("dev"), scenario="midweek")
    restore_attempts = [s for s in runner.executed if s.strip().startswith("DO $restore$")]
    assert len(restore_attempts) == 1, "no retry"
    failure = caught.value.failure
    assert failure.phase == "restore"
    assert failure.release_completed is True
    assert "deadlock detected" in failure.error
    assert failure.reported_line == 2


def test_the_ambient_exclusion_does_not_cover_fridays_queued_writer() -> None:
    """Two different things must not share one role name.

    Friday's waiter used to reuse ``ROLE_WORKLOAD``, so the exclusion that keeps a reset from
    stopping the ambient checkout traffic silently covered it too - and left a session holding a
    blocked UPDATE alive across the reset, ready to make the next run produce evidence of a storm
    nobody injected.
    """
    from aurora_pg_scenarios.agenteats import ownership

    assert ownership.ROLE_QUEUED_WRITER not in ownership.AMBIENT_ROLES
    assert ownership.ROLE_WORKLOAD in ownership.AMBIENT_ROLES
    exclusion = ownership.ambient_exclusion_sql()
    assert ownership.tag("friday", ownership.ROLE_QUEUED_WRITER) == "agenteats:friday:queued-writer"
    # The exclusion pattern must not match the queued writer's tag.
    assert "queued-writer" not in exclusion


def test_only_the_application_is_ambient() -> None:
    """Everything the scenario holds is residue and must go. The checkout traffic is the business."""
    from aurora_pg_scenarios.agenteats import ownership

    held = {
        ownership.ROLE_PROTECTED,
        ownership.ROLE_SAFE_A,
        ownership.ROLE_SAFE_B,
        ownership.ROLE_INNOCENT,
        ownership.ROLE_QUEUED_WRITER,
        ownership.ROLE_HORIZON_HOLDER,
        ownership.ROLE_PROMO_CHECKOUT,
    }
    assert not (held & ownership.AMBIENT_ROLES)
    assert ownership.ROLE_WORKLOAD in ownership.AMBIENT_ROLES
    assert ownership.AMBIENT_ROLES <= ownership.KNOWN_ROLES


def test_the_checkout_workload_tags_itself_from_ownership() -> None:
    """The reset decides what to leave alone by matching this exact name, so a literal that drifts
    from `ownership` breaks the reset rather than the workload."""
    import inspect

    from aurora_pg_scenarios.agenteats import checkout, ownership

    source = inspect.getsource(checkout)
    assert 'f"agenteats:{self.scenario}:workload"' not in source
    assert "ownership.tag(self.scenario, self.role)" in source
    assert ownership.tag("midweek", ownership.ROLE_WORKLOAD) == "agenteats:midweek:workload"
