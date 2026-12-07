"""Operator entry point for the AgentEats live runtime.

Environment, once per cluster:

    set -a && source .env && set +a
    python -m aurora_pg_scenarios.agenteats profiles
    python -m aurora_pg_scenarios.agenteats preflight
    python -m aurora_pg_scenarios.agenteats provision --profile workshop --expected-target "$REVIEWED_DATABASE_TARGET"
    python -m aurora_pg_scenarios.agenteats upgrade-schema
    python -m aurora_pg_scenarios.agenteats calibrate --ladder dev,rehearsal

One incident, step by step:

    python -m aurora_pg_scenarios.agenteats prepare --event friday
    python -m aurora_pg_scenarios.agenteats inject --event friday --hold 300
    python -m aurora_pg_scenarios.agenteats status                     # another shell
    python -m aurora_pg_scenarios.agenteats observe --event friday
    python -m aurora_pg_scenarios.agenteats remediate --event friday \\
        --approve safe-candidate-a,safe-candidate-b
    python -m aurora_pg_scenarios.agenteats verify-clean

Or the whole thing unattended, which is what the live integration tests drive:

    python -m aurora_pg_scenarios.agenteats cycle --event friday --cycles 3 \\
        --authorize derived

    python -m aurora_pg_scenarios.agenteats reset --expected-target "$REVIEWED_DATABASE_TARGET"
    python -m aurora_pg_scenarios.agenteats cleanup --expected-target "$REVIEWED_DATABASE_TARGET"

``inject`` has to stay in the foreground. The held sessions are server-side
transactions bound to this process's Data API calls, so the incident lives exactly
as long as the command does; that is why ``status``, ``observe`` and ``remediate``
are separate commands run from a second shell. It is also the point of the exercise:
they re-derive every target from the live catalog, and nothing is handed between
processes.

Backend selection is the parent package's: the Data API when ``AURORA_CLUSTER_ARN``
is set, otherwise psycopg from libpq environment variables, overridable with
``AURORA_SQL_BACKEND``.

Point this at a DISPOSABLE workshop database. Every subcommand here is trusted
operator tooling that issues DDL and DML, which is the opposite role from the
guarded executor the agent runs through.

``calibrate`` is developer tooling and is never participant-facing: it builds and
drops populations repeatedly to find the smallest one that reproduces the mechanism.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from types import ModuleType

from aurora_pg_scenarios.agenteats import journey, ownership, scenario_state
from aurora_pg_scenarios.agenteats import schema as schema_mod
from aurora_pg_scenarios.agenteats import seed as seed_mod
from aurora_pg_scenarios.agenteats.calibrate import calibrate
from aurora_pg_scenarios.agenteats.cleanup import (
    cleanup_statements,
    reset_statements,
    verify_clean,
)
from aurora_pg_scenarios.agenteats.events import EVENT_NAMES, RefusedError, get_event
from aurora_pg_scenarios.agenteats.preflight import run_preflight
from aurora_pg_scenarios.agenteats.runbook import Authorizer, CycleResult, prepare, run_cycle
from aurora_pg_scenarios.agenteats.scale import PROFILES, get_profile, profile_names
from aurora_pg_scenarios.agenteats.schema import SCHEMA
from aurora_pg_scenarios.base import StatementRunner


def _make_runner() -> StatementRunner:
    """Build the trusted setup runner through the shared backend selector."""
    from aurora_pg_scenarios.runner import make_runner

    runner: StatementRunner = make_runner()
    return runner


def configured_mutation_target() -> str:
    """A non-secret target identity that an operator must review before reset."""
    backend = os.environ.get("AURORA_SQL_BACKEND", "").strip().lower()
    cluster = os.environ.get("AURORA_CLUSTER_ARN", "").strip()
    if backend == "data-api" or (not backend and cluster):
        database = os.environ.get("AURORA_DATABASE", "").strip()
        if not cluster or not database:
            raise ValueError("Data API target requires AURORA_CLUSTER_ARN and AURORA_DATABASE")
        return f"{cluster}/{database}"
    host = os.environ.get("PGHOST", "").strip()
    database = os.environ.get("PGDATABASE", "").strip()
    if not host or not database:
        raise ValueError("direct database target requires explicit PGHOST and PGDATABASE")
    return f"{host}:{os.environ.get('PGPORT', '5432')}/{database}"


def _require_mutation_target(args: argparse.Namespace) -> None:
    if getattr(args, "expected_target", None) != configured_mutation_target():
        raise ValueError(
            "destructive maintenance refused: --expected-target must match the reviewed "
            "cluster ARN/database or PGHOST:PGPORT/PGDATABASE target"
        )


def _cmd_profiles(_args: argparse.Namespace) -> int:
    print(f"{'profile':<12} {'orders':>12} {'items':>13} {'status':>13} {'total rows':>13}")
    for name in profile_names():
        p = PROFILES[name]
        print(
            f"{name:<12} {p.total_orders:>12,} {p.total_order_items:>13,} "
            f"{p.total_status_events:>13,} {p.estimated_rows:>13,}"
        )
    print(
        "\nThe workshop profile is a measurement, not a target. Run `calibrate` on the "
        "participant cluster shape and use the smallest viable rung."
    )
    return 0


def _cmd_preflight(_args: argparse.Namespace) -> int:
    report = run_preflight(_make_runner())
    width = max(len(result.name) for result in report.results)
    for result in report.results:
        flag = "" if result.required else " (optional)"
        print(f"  {result.status:<15} {result.name:<{width}}  {result.detail}{flag}")
        if not result.ok:
            print(f"  {'':<15} {'':<{width}}  -> {result.remedy}")
    print()
    print(report.summary)
    return 0 if report.ready else 1


def _cmd_provision(args: argparse.Namespace) -> int:
    """Schema, population, indexes, statistics. The provisioning-time path."""
    _require_mutation_target(args)
    profile = get_profile(args.profile)
    runner = _make_runner()
    started = time.monotonic()

    print("schema ...", flush=True)
    for statement in schema_mod.create_statements():
        runner.execute(statement)

    # Let reset clear statement statistics. Without this they accumulate across every run, and a
    # participant re-running Midweek after Super Bowl reads the hot-row lane's statements as their
    # own incident's top SQL. Provision-time because the grant needs rds_superuser and the reset
    # itself must stay off the agent's allowlist.
    runner.execute(scenario_state.GRANT_STATEMENTS_RESET)

    chunks = seed_mod.seed_statements(profile, seed=args.seed)
    total = sum(chunk.rows for chunk in chunks)
    print(f"seeding {total:,} rows in {len(chunks)} statements ...", flush=True)
    done = 0
    for chunk in chunks:
        at = time.monotonic()
        runner.execute(chunk.sql)
        done += chunk.rows
        print(
            f"  {chunk.table:<22} {chunk.rows:>10,} rows  "
            f"{time.monotonic() - at:>6.1f}s  ({done:,}/{total:,})",
            flush=True,
        )

    print("indexes ...", flush=True)
    for statement in schema_mod.index_statements():
        runner.execute(statement)
    print("analyze ...", flush=True)
    for statement in seed_mod.analyze_statements():
        runner.execute(statement)

    elapsed = time.monotonic() - started
    print(f"\nprovisioned profile {profile.name} in {elapsed:.1f}s ({total / elapsed:,.0f} rows/s)")
    return 0


def _cmd_upgrade_schema(_args: argparse.Namespace) -> int:
    """Apply idempotent schema and index additions without touching seeded rows.

    Participant orders placed before the status timeline existed get one, timed from when they
    were really placed. Nothing seeded is read or written.
    """
    runner = _make_runner()
    started = time.monotonic()
    for statement in schema_mod.create_statements():
        runner.execute(statement)
    for statement in schema_mod.index_statements():
        runner.execute(statement)
    runner.execute(journey.participant_timeline_sql())
    print(
        f"schema upgraded in {time.monotonic() - started:.1f}s without reseeding participant data; "
        "participant orders without a status timeline were given one"
    )
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    report = verify_clean(_make_runner(), expect_empty_tables=args.expect_empty)
    for finding in report.findings:
        print(f"  {finding.kind:<18} {finding.detail}")
        print(f"  {'':<18} -> {finding.remedy}")
    print(report.summary)
    return 0 if report.clean else 1


def _cmd_reset(args: argparse.Namespace) -> int:
    _require_mutation_target(args)
    runner = _make_runner()
    started = time.monotonic()
    for statement in reset_statements(
        args.scenario,
        profile_name=args.profile,
        seed=args.seed,
    ):
        runner.execute(statement)
    print(f"reset in {time.monotonic() - started:.1f}s")
    report = verify_clean(runner)
    print(report.summary)
    return 0 if report.clean else 1


def _cmd_cleanup(args: argparse.Namespace) -> int:
    _require_mutation_target(args)
    runner = _make_runner()
    started = time.monotonic()
    for statement in cleanup_statements():
        runner.execute(statement)
    print(f"cleanup in {time.monotonic() - started:.1f}s")
    return 0


# ---------------------------------------------------------------------------
# One incident: prepare, inject, look, act, check.
# ---------------------------------------------------------------------------


def _cmd_prepare(args: argparse.Namespace) -> int:
    """Release owned sessions and restore the mutable slice. Does not reseed.

    Releases across the whole ``agenteats:`` namespace rather than one scenario's, because
    ``--event`` defaults to friday and a namespace-wide clean is what an operator running bare
    ``prepare`` means. Scoping it to the default left ten midweek sessions alive while reporting
    residue it had just declined to clear - it matched ``agenteats:friday:%`` and the sessions were
    ``agenteats:midweek:%``. Use ``--scenario`` to narrow deliberately.
    """
    runner = _make_runner()
    report, elapsed = prepare(runner, get_profile(args.profile), scenario=args.scenario)
    scope = args.scenario or "the agenteats namespace"
    print(f"prepared {scope} in {elapsed:.2f}s")
    for finding in report.findings:
        print(f"  {finding.kind:<18} {finding.detail}")
    print(report.summary)
    return 0 if report.clean else 1


def _cmd_workload(args: argparse.Namespace) -> int:
    """Hold ambient checkout traffic open, so an incident has a business path to harm.

    Separate from ``inject`` because it represents the *application*, and an incident injector does
    not start the application. It also has to run where direct PostgreSQL access exists, while the
    agent may run elsewhere - so readiness measures the symptom from the database rather than from
    this process.

    The first ``--baseline`` seconds are the healthy window. Nothing records that boundary: the
    earliest rows in ``checkout_attempts`` are by construction the traffic from before the rollup,
    because reset truncates the table.
    """
    from aurora_pg_scenarios.agenteats.checkout import CHECKOUT_ENV, CheckoutWorkload, read_window

    profile = get_profile(args.profile)
    runner = _make_runner()
    env = {name: os.environ.get(name, "") for name in CHECKOUT_ENV}
    missing = [name for name, value in env.items() if not value]
    if missing:
        print(f"the checkout workload needs these unset variables: {', '.join(missing)}")
        return 78

    runner.execute(f"TRUNCATE {SCHEMA}.checkout_attempts RESTART IDENTITY")
    load = CheckoutWorkload(
        env,
        workers=max(1, profile.worker_concurrency // 2),
        rate=max(1, args.rate or profile.workload_rate // 2),
        active_orders=profile.active_orders,
        inventory_rows=profile.inventory_rows,
        scenario=args.event,
    )
    load.start()
    print(f"checkout workload: {load.workers} workers at {load.rate}/s")
    try:
        time.sleep(args.baseline)
        healthy = read_window(runner, "healthy", args.baseline)
        print(
            f"healthy baseline: {healthy.attempts} attempts, "
            f"p50 {healthy.p50_ms}ms p99 {healthy.p99_ms}ms"
        )
        if not healthy.usable:
            print("baseline is not usable; refusing to claim a business premise on it")
            return 1
        print(f"\nholding for {args.hold:.0f}s. Inject in another shell; Ctrl+C releases early.\n")
        deadline = time.monotonic() + args.hold
        while time.monotonic() < deadline:
            time.sleep(min(5.0, max(0.1, deadline - time.monotonic())))
        return 0
    except KeyboardInterrupt:
        print("\nreleasing")
        return 0
    finally:
        load.stop()
        print("workload facts:", load.facts())


def _cmd_inject(args: argparse.Namespace) -> int:
    """Inject, prove readiness, then hold the incident open in the foreground.

    Foreground because the held sessions are this process's transactions. On any
    exit - readiness failure, Ctrl+C, the hold expiring - the sessions are released,
    because a backend that outlives the command is residue.
    """
    from aurora_pg_scenarios.agenteats.readiness import wait_for_readiness

    runner = _make_runner()
    event = get_event(args.event)
    started = time.monotonic()
    injection = (
        event.inject(runner, args.variant, profile=get_profile(args.profile))
        if args.event == "friday"
        else event.inject(runner, args.variant)
    )
    try:
        for role, pid in sorted(injection.pids.items()):
            print(f"  {role:<22} pid {pid}")
        report = wait_for_readiness(
            runner,
            event.SCENARIO,
            # The injection has to be passed. Several lanes' readiness rests on measurements
            # taken *during* injection - the VACUUM issued while the snapshot was held, the
            # queue as it formed, the reader probes - and none can be recovered afterwards.
            # Without it those checks correctly report "no evidence" and every hold fails.
            event.readiness_checks(args.variant, injection),
            deadline_s=args.deadline,
        )
        _print_readiness(report)
        if not report.ok:
            return 1
        print(
            f"\nINCIDENT ACTIVE after {time.monotonic() - started:.1f}s. "
            f"Holding for {args.hold:.0f}s; Ctrl+C releases early.\n"
            "Run `status`, `observe` and `remediate` from another shell."
        )
        deadline = time.monotonic() + args.hold
        while time.monotonic() < deadline:
            time.sleep(min(5.0, max(0.1, deadline - time.monotonic())))
        return 0
    except KeyboardInterrupt:
        print("\nreleasing", file=sys.stderr)
        return 130
    finally:
        injection.release()


def _cmd_journey(args: argparse.Namespace) -> int:
    """Run the canonical customer checkout once and print what the database took.

    Exists so the in-VPC application timing can be measured on the host that actually has libpq.
    Over the Data API each stage carries an HTTP round trip and the numbers are transport-bound;
    over psycopg the stage *is* the statement, which is what the storefront will experience in the
    deployed workshop.
    """
    from aurora_pg_scenarios.agenteats import journey

    runner = _make_runner()
    label = "GAMEDAY40" if args.promo else "no promo"

    # Warm first, and say how many. A single cold reading on a fresh connection is not the
    # application's latency: measured once this way, the *healthy* promotion checkout read 313ms and
    # the *degraded* one 64ms, because `prepare`'s VACUUM and ANALYZE had just evicted the buffers
    # the first reading then paid for. The same trap cost a reader-lane calibration a 14x error.
    for _ in range(max(0, args.warm)):
        journey.place_order(runner, with_promo=args.promo)

    results = [
        journey.place_order(runner, with_promo=args.promo) for _ in range(max(1, args.repeat))
    ]
    print(
        f"{label:<10} transport {results[0].transport}   "
        f"{args.warm} warm-up pass(es), {len(results)} measured"
    )
    for index, result in enumerate(results, 1):
        stages = "  ".join(f"{s.name}={s.ms:.1f}" for s in result.stages)
        state = "confirmed" if result.succeeded else "FAILED"
        print(f"  run {index}  {state:<10} {result.database_ms:8.1f}ms total   {stages}")
        if result.error:
            print(f"      error: {result.error}")
    totals = sorted(r.database_ms for r in results)
    print(
        f"  median {totals[len(totals) // 2]:.1f}ms   min {totals[0]:.1f}ms   max {totals[-1]:.1f}ms"
    )
    return 0 if all(r.succeeded for r in results) else 1


def _cmd_status(args: argparse.Namespace) -> int:
    """Every session the workshop owns, with the runtime PID the server assigned."""
    rows = _make_runner().execute(ownership.owned_sessions_sql(args.event))
    if not rows:
        print("no scenario-owned sessions")
        return 0
    print(f"{'pid':>8}  {'role':<24} {'state':<22} {'age':<16} wait")
    for row in rows:
        identity = ownership.parse(row.get("application_name"))
        role = identity.role if identity else "(not ours)"
        wait = f"{row.get('wait_event_type') or '-'}/{row.get('wait_event') or '-'}"
        print(
            f"{row['pid']:>8}  {role:<24} {row.get('state')!s:<22} "
            f"{str(row.get('xact_age'))[:15]:<16} {wait}"
        )
    return 0


def _cmd_observe(args: argparse.Namespace) -> int:
    """Dump the live evidence the incident is graded on, as JSON."""
    event = get_event(args.event)
    bundle = event.observe(_make_runner(), args.variant)
    print(
        json.dumps(
            {
                "scenario": bundle.scenario,
                "mechanisms": bundle.mechanisms,
                "records": [
                    {
                        "identity": record.identity,
                        "source": str(record.source),
                        "mechanism": record.mechanism,
                        "facts": record.facts,
                        "raw_ref": record.raw_ref,
                    }
                    for record in bundle.records
                ],
            },
            indent=2,
            default=str,
        )
    )
    return 0


def _cmd_remediate(args: argparse.Namespace) -> int:
    """Derive the bounded action, then execute exactly what was approved.

    ``--approve`` takes **semantic identities** - session roles, a relation name - not
    runtime handles. An approval naming a pid is an approval whose meaning can change
    before it runs; naming a role means the backend is resolved from the catalog at
    verify time and a stale handle cannot be authorized because there is none to carry.

    The proposal is printed first, with every refusal and its own reason, so an operator
    can see what they are being asked about. The safety layer refuses any mismatch.
    """
    runner = _make_runner()
    event = get_event(args.event)
    proposed = event.propose(runner, args.variant)
    if proposed is None:
        print(f"{args.event} variant {args.variant} proposes no action: this is a diagnosis.")
        return 0

    print(f"[{proposed.tier}] {proposed.summary}")
    for identity in proposed.targets:
        print(f"  act on  {identity:<24} {proposed.rationale.get(identity, '')}")
    for identity, why in sorted(proposed.refusals.items()):
        print(f"  leave   {identity:<24} {why}")
    for statement in proposed.statements:
        print(f"  would run: {' '.join(statement.split())}")

    if args.approve is None:
        print("\nnothing approved. Re-run with --approve <identity>[,<identity>...].")
        return 0

    approved = [part.strip() for part in args.approve.split(",") if part.strip()]
    try:
        result = event.execute(runner, event.approve(proposed, approved))
    except RefusedError as refusal:
        print(f"\nREFUSED: {refusal}")
        # A refusal is the correct outcome, so this is not an error exit. The
        # distinction matters: a wrapper that treats refusal as failure will
        # eventually be "fixed" by removing the check.
        return 0
    print(f"\nexecuted {list(result.executed)} of requested {list(result.requested)}")
    for key, value in result.facts.items():
        print(f"  {key}: {value}")
    checks = event.postconditions(runner, result, args.variant)
    for name, held in checks.items():
        print(f"  {'PASS' if held else 'FAIL':<5} {name}")
    return 0 if all(checks.values()) else 1


def _cmd_cycle(args: argparse.Namespace) -> int:
    """Run whole cycles unattended, and report what each one measured."""
    profile = get_profile(args.profile)
    runner = _make_runner()
    authorize = _authorizer(args.authorize, get_event(args.event))
    results: list[CycleResult] = []
    for index in range(args.cycles):
        print(f"\n=== cycle {index + 1} of {args.cycles} =========================")
        result = run_cycle(
            runner,
            args.event,
            variant=args.variant,
            profile=profile,
            authorize=authorize,
            deadline_s=args.deadline,
            hold_s=args.hold,
        )
        results.append(result)
        _print_cycle(result)
    ok = all(_as_expected(result, args.authorize) for result in results)
    print(f"\n{len(results)} cycle(s): {'all as expected' if ok else 'NOT as expected'}")
    return 0 if ok else 1


def _as_expected(result: CycleResult, mode: str) -> bool:
    """What counts as success differs by authorization mode, and has to.

    ``wrong-set`` succeeds only when the action was *refused*, and a refusal leaves no
    postconditions to check. ``none`` proposes nothing, so it has none either. Scoring
    all three modes with one rule is how a harness ends up reporting a refusal that
    never happened as a pass.
    """
    if mode == "wrong-set":
        return bool(result.refusal)
    if mode == "none":
        return result.ok and result.readiness is not None and result.readiness.ok
    return result.ok and result.postconditions_hold


def _authorizer(mode: str, event: ModuleType) -> Authorizer | None:
    """How the approval is obtained, chosen explicitly on the command line.

    ``derived`` stands in for a participant approving what the proposal offered. It is
    an operator's decision recorded on argv *before* the derivation runs, rather than
    the harness rubber-stamping its own output.

    ``wrong-set`` approves the event's own distractor - for Friday, the innocent
    session that looks identical to the safe candidates in a naive listing. This is how
    the refusal path gets exercised against a live cluster, and the run fails if the
    action is *not* refused.
    """
    if mode == "none":
        return None
    if mode == "derived":
        return lambda proposal: proposal.targets
    if mode == "wrong-set":

        def approve_the_distractor(proposed):
            target = event.tempting_target(proposed)
            if target is None:
                # Refuse to fake the mode. Silently returning the proposal unchanged makes
                # the run report success for a refusal that never happened, which is
                # exactly what it did on an idle cluster before the vacuum lane grew a
                # deterministic distractor: two cycles in three quietly ran the success
                # path and were scored as if they had been refused.
                raise ValueError(
                    f"{event.SCENARIO} offers no distractor to approve on this state, so "
                    "--authorize wrong-set cannot exercise the refusal path"
                )
            return (*proposed.targets, target)

        return approve_the_distractor
    raise ValueError(f"unknown authorization mode {mode!r}")


def _print_readiness(report) -> None:
    width = max((len(result.name) for result in report.results), default=10)
    for result in report.results:
        print(f"  {'PASS' if result.ok else 'FAIL':<5} {result.name:<{width}}  {result.observed}")
        if not result.ok:
            print(f"  {'':<5} {'':<{width}}  -> {result.remedy}")
    print(report.summary)


def _print_cycle(result: CycleResult) -> None:
    for role, pid in sorted(result.pids.items()):
        print(f"  {role:<22} pid {pid}")
    if result.readiness is not None:
        _print_readiness(result.readiness)
    if result.proposed:
        print(f"  [{result.tier}] {result.summary}")
        print(f"  proposed  {list(result.proposed)}")
    for identity, why in sorted(result.refused.items()):
        print(f"  refused   {identity:<24} {why}")
    if result.approved:
        print(f"  approved  {list(result.approved)}")
    if result.refusal:
        print(f"  REFUSED   {result.refusal}")
    if result.result is not None:
        print(f"  executed  {list(result.result.executed)}")
        for key, value in result.result.facts.items():
            print(f"    {key}: {value}")
    for name, held in result.postconditions.items():
        print(f"  {'PASS' if held else 'FAIL':<5} {name}")
    if result.failure:
        print(f"  FAILURE   {result.failure}")
    for detail in result.cleanup_residue:
        print(f"  RESIDUE   {detail}")
    timings = "  ".join(f"{name} {value:.2f}s" for name, value in result.timings.items())
    print(f"  phase {result.phase}\n  {timings}")


def _cmd_calibrate(args: argparse.Namespace) -> int:
    names = [name.strip() for name in args.ladder.split(",") if name.strip()]
    profiles = [get_profile(name) for name in names]
    print(f"calibrating {len(profiles)} profiles against the live cluster; this builds and")
    print("drops each population in turn and is developer tooling, not a participant path.\n")
    report = calibrate(_make_runner(), profiles)
    print(report.render())
    return 0 if report.recommended is not None else 1


def _add_event_args(parser: argparse.ArgumentParser) -> None:
    """``--event`` is a choice, not a free string: it reaches a LIKE pattern."""
    parser.add_argument("--event", default="friday", choices=EVENT_NAMES)
    parser.add_argument("--variant", default="A")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m aurora_pg_scenarios.agenteats",
        description="AgentEats live scenario runtime: provision, verify, reset, calibrate.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("profiles", help="list the scale profiles").set_defaults(func=_cmd_profiles)
    sub.add_parser("preflight", help="check the participant environment").set_defaults(
        func=_cmd_preflight
    )

    provision = sub.add_parser("provision", help="create schema, seed, index and analyze")
    provision.add_argument("--profile", default="dev", choices=profile_names())
    provision.add_argument("--seed", type=int, default=8871)
    provision.add_argument("--expected-target", required=True)
    provision.set_defaults(func=_cmd_provision)

    sub.add_parser(
        "upgrade-schema",
        help="apply idempotent schema/index additions without reseeding",
    ).set_defaults(func=_cmd_upgrade_schema)

    verify = sub.add_parser("verify-clean", help="prove no scenario-owned residue remains")
    verify.add_argument(
        "--expect-empty",
        action="store_true",
        help="also require the population to be gone (end-of-session check)",
    )
    verify.set_defaults(func=_cmd_verify)

    prep = sub.add_parser("prepare", help="release owned sessions and restore the mutable slice")
    _add_event_args(prep)
    prep.add_argument("--profile", default="workshop", choices=profile_names())
    prep.add_argument(
        "--scenario",
        default=None,
        help="narrow the session release to one scenario; the default clears the namespace",
    )
    prep.set_defaults(func=_cmd_prepare)

    workload = sub.add_parser(
        "workload", help="hold ambient checkout traffic open (run this before injecting Midweek)"
    )
    workload.add_argument("--event", default="midweek", choices=EVENT_NAMES)
    workload.add_argument("--variant", default="A")
    workload.add_argument("--profile", default="workshop", choices=profile_names())
    workload.add_argument("--hold", type=float, default=600.0)
    workload.add_argument(
        "--rate",
        type=int,
        default=None,
        help="transactions per second in total; defaults to half the profile's workload rate",
    )
    workload.add_argument(
        "--baseline",
        type=float,
        default=25.0,
        help="seconds of un-loaded traffic to establish the healthy baseline",
    )
    workload.set_defaults(func=_cmd_workload)

    inject = sub.add_parser("inject", help="inject an incident and hold it open")
    _add_event_args(inject)
    inject.add_argument("--profile", default="workshop", choices=profile_names())
    inject.add_argument("--hold", type=float, default=300.0, help="seconds to hold the incident")
    inject.add_argument("--deadline", type=float, default=45.0, help="readiness budget in seconds")
    inject.set_defaults(func=_cmd_inject)

    journey_cmd = sub.add_parser(
        "journey", help="run one canonical customer checkout and print the database timings"
    )
    journey_cmd.add_argument(
        "--promo",
        action="store_true",
        help="apply GAMEDAY40, which adds the promotion cap and the redemption",
    )
    journey_cmd.add_argument(
        "--warm", type=int, default=2, help="discarded passes before measuring (default 2)"
    )
    journey_cmd.add_argument("--repeat", type=int, default=3, help="measured passes (default 3)")
    journey_cmd.set_defaults(func=_cmd_journey)

    status = sub.add_parser("status", help="list the sessions the workshop owns")
    status.add_argument("--event", default=None, choices=EVENT_NAMES)
    status.set_defaults(func=_cmd_status)

    observe = sub.add_parser("observe", help="dump the live evidence as JSON")
    _add_event_args(observe)
    observe.set_defaults(func=_cmd_observe)

    remediate = sub.add_parser("remediate", help="execute an approved bounded action")
    _add_event_args(remediate)
    remediate.add_argument(
        "--approve",
        default=None,
        help=(
            "the exact semantic identities approved, comma separated (session roles for "
            "friday, a relation for midweek). Omit to see the proposal only."
        ),
    )
    remediate.set_defaults(func=_cmd_remediate)

    cycle = sub.add_parser("cycle", help="run whole cycles unattended")
    _add_event_args(cycle)
    cycle.add_argument("--profile", default="workshop", choices=profile_names())
    cycle.add_argument("--cycles", type=int, default=1)
    cycle.add_argument("--deadline", type=float, default=45.0)
    cycle.add_argument("--hold", type=float, default=0.0)
    cycle.add_argument(
        "--authorize",
        default="none",
        choices=("none", "derived", "wrong-set"),
        help=(
            "how the approval is obtained: none = investigate only; derived = approve "
            "what the proposal offers; wrong-set = approve a session it refused, which "
            "must be refused again by the safety layer"
        ),
    )
    cycle.set_defaults(func=_cmd_cycle)

    reset = sub.add_parser(
        "reset",
        help="release owned sessions and restore scenario-owned state",
    )
    reset.add_argument("--scenario", default=None, help="limit to one scenario's sessions")
    reset.add_argument("--profile", default="workshop", choices=profile_names())
    reset.add_argument("--seed", type=int, default=8871)
    reset.add_argument("--expected-target", required=True)
    reset.set_defaults(func=_cmd_reset)

    cleanup = sub.add_parser("cleanup", help="drop the owned schema entirely")
    cleanup.add_argument("--expected-target", required=True)
    cleanup.set_defaults(func=_cmd_cleanup)

    calib = sub.add_parser("calibrate", help="measure profiles and recommend one (developer tool)")
    calib.add_argument("--ladder", default="dev,rehearsal", help="comma-separated profile names")
    calib.set_defaults(func=_cmd_calibrate)

    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
