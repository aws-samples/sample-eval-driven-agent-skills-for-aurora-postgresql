"""Calibration: let the cluster choose the scale profile.

The number of rows in the workshop dataset is not a design decision. It is a
measurement, and this is what takes it. For a candidate profile the harness
provisions the population, times every phase, probes whether the intended
database mechanism actually appears, and resets. Run it across a ladder of
profiles and the smallest one that produces the mechanism inside the time budget
is the answer.

What it measures, and why each one decides something:

    seed_s          does provisioning fit in the Workshop Studio window
    index_s         same, and it is paid once
    analyze_s       the planner needs real statistics or Midweek's plan evidence
                    is a fiction
    reset_s         this one is paid by the participant, between every run, so
                    it is the number with the tightest budget
    scan_ms         the Midweek mechanism: an analytic statement that is
                    genuinely expensive. Below a threshold there is no incident
                    to investigate, however many rows are present
    seq_scan        the same mechanism, structurally: the plan has to be reading
                    the table rather than an index

A profile that seeds in ten minutes is not disqualified if provisioning can
absorb it. A profile whose reset takes ten minutes is disqualified, because that
cost lands inside the lab.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from aurora_pg_scenarios.agenteats import schema as schema_mod
from aurora_pg_scenarios.agenteats import seed as seed_mod
from aurora_pg_scenarios.agenteats.cleanup import reset_statements
from aurora_pg_scenarios.agenteats.scale import ScaleProfile
from aurora_pg_scenarios.base import Rows, StatementRunner

#: Below this the analytic statement is not an incident worth investigating: the
#: agent would be asked to explain a query nobody would notice.
MECHANISM_MIN_SCAN_MS = 250.0

#: A participant pays this between runs, so it is the tightest budget here.
RESET_BUDGET_S = 20.0

#: Provisioning absorbs seeding, so this is generous by comparison. It is a
#: budget rather than a limit: exceeding it is reported, not refused.
SEED_BUDGET_S = 900.0


@dataclass
class PhaseTiming:
    name: str
    seconds: float
    rows: int = 0

    @property
    def rows_per_second(self) -> float:
        return self.rows / self.seconds if self.seconds > 0 and self.rows else 0.0


@dataclass
class CalibrationRun:
    """One profile, measured end to end."""

    profile: str
    estimated_rows: int
    timings: list[PhaseTiming] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    expected: dict[str, int] = field(default_factory=dict)
    scan_ms: float = 0.0
    seq_scan: bool = False
    total_bytes: int = 0
    error: str = ""

    def seconds(self, name: str) -> float:
        return sum(t.seconds for t in self.timings if t.name == name)

    @property
    def seed_s(self) -> float:
        return self.seconds("seed")

    @property
    def counts_match(self) -> bool:
        return all(self.counts.get(k, -1) == v for k, v in self.expected.items())

    @property
    def mechanism_present(self) -> bool:
        """The Midweek mechanism, judged on behaviour and on plan shape."""
        return self.scan_ms >= MECHANISM_MIN_SCAN_MS and self.seq_scan

    @property
    def within_participant_budget(self) -> bool:
        return self.seconds("reset") <= RESET_BUDGET_S

    @property
    def viable(self) -> bool:
        return (
            not self.error
            and self.counts_match
            and self.mechanism_present
            and self.within_participant_budget
        )


def _one(rows: Rows) -> Any:
    if not rows:
        return None
    return next(iter(rows[0].values()), None)


def _timed(runner: StatementRunner, sql: str, clock: Callable[[], float]) -> float:
    started = clock()
    runner.execute(sql)
    return clock() - started


#: The Midweek analytic statement. Deliberately unindexed on `sku`, joining line
#: items to orders across the whole history, which is what makes it expensive by
#: nature rather than by a plan regression. The same statement identity is what
#: Top SQL will surface.
ANALYTIC_SQL = f"""
    SELECT i.sku, count(*) AS lines, sum(i.line_total) AS revenue
      FROM {schema_mod.SCHEMA}.order_items i
      JOIN {schema_mod.SCHEMA}.orders o ON o.order_id = i.order_id
     WHERE o.placed_at > now() - interval '90 days'
     GROUP BY i.sku
     ORDER BY revenue DESC
     LIMIT 20
""".strip()


def calibrate_profile(
    runner: StatementRunner,
    profile: ScaleProfile,
    *,
    clock: Callable[[], float] = time.monotonic,
    keep: bool = False,
) -> CalibrationRun:
    """Provision, measure, probe, reset. One profile.

    ``keep`` leaves the population in place, which is what the provisioning path
    wants: calibration and provisioning are the same work, and only the reset at
    the end differs.
    """
    run = CalibrationRun(profile=profile.name, estimated_rows=profile.estimated_rows)
    try:
        # Start from a known state so the measurement is of building the
        # population, not of adding to one.
        for statement in (schema_mod.drop_statement(),):
            _timed(runner, statement, clock)

        elapsed = 0.0
        for statement in schema_mod.create_statements():
            elapsed += _timed(runner, statement, clock)
        run.timings.append(PhaseTiming("schema", elapsed))

        for chunk in seed_mod.seed_statements(profile, seed=8871):
            seconds = _timed(runner, chunk.sql, clock)
            run.timings.append(PhaseTiming("seed", seconds, chunk.rows))

        elapsed = 0.0
        for statement in schema_mod.index_statements():
            elapsed += _timed(runner, statement, clock)
        run.timings.append(PhaseTiming("index", elapsed))

        elapsed = 0.0
        for statement in seed_mod.analyze_statements():
            elapsed += _timed(runner, statement, clock)
        run.timings.append(PhaseTiming("analyze", elapsed))

        run.expected = seed_mod.expected_counts(profile)
        for table in run.expected:
            rows = runner.execute(f"SELECT count(*) AS n FROM {schema_mod.SCHEMA}.{table}")
            run.counts[table] = int(_one(rows) or 0)

        rows = runner.execute(
            f"""SELECT sum(pg_total_relation_size(c.oid))::bigint AS bytes
                  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                 WHERE n.nspname = '{schema_mod.SCHEMA}' AND c.relkind = 'r'"""
        )
        run.total_bytes = int(_one(rows) or 0)

        # The mechanism probe. Timed in the client so the measurement includes
        # what a participant would feel, then inspected for plan shape so a fast
        # index scan cannot be mistaken for a cheap incident.
        started = clock()
        runner.execute(ANALYTIC_SQL)
        run.scan_ms = (clock() - started) * 1000.0

        plan_rows = runner.execute(f"EXPLAIN (FORMAT TEXT) {ANALYTIC_SQL}")
        plan = " ".join(str(next(iter(row.values()), "")) for row in plan_rows)
        run.seq_scan = "Seq Scan" in plan or "Parallel Seq Scan" in plan

        if not keep:
            elapsed = 0.0
            for statement in reset_statements(profile_name=profile.name):
                elapsed += _timed(runner, statement, clock)
            run.timings.append(PhaseTiming("reset", elapsed))
    except Exception as exc:
        run.error = f"{type(exc).__name__}: {exc}"
    return run


@dataclass
class CalibrationReport:
    runs: list[CalibrationRun]

    @property
    def recommended(self) -> CalibrationRun | None:
        """The smallest viable rung.

        Smallest, not fastest: the objective is the minimum reproducible scale,
        so a bigger profile that also works is a worse answer.
        """
        viable = [run for run in self.runs if run.viable]
        if not viable:
            return None
        return min(viable, key=lambda run: run.estimated_rows)

    def render(self) -> str:
        lines = [
            f"{'profile':<12} {'rows':>12} {'seed':>8} {'reset':>7} {'scan':>9} {'seq':>4} "
            f"{'size':>9}  verdict",
        ]
        for run in self.runs:
            if run.error:
                lines.append(f"{run.profile:<12} {run.estimated_rows:>12,}  ERROR {run.error[:60]}")
                continue
            size = f"{run.total_bytes / 1_048_576:.0f}MB" if run.total_bytes else "-"
            verdict = "viable" if run.viable else _why_not(run)
            lines.append(
                f"{run.profile:<12} {run.estimated_rows:>12,} {run.seed_s:>7.1f}s "
                f"{run.seconds('reset'):>6.1f}s {run.scan_ms:>8.0f}ms "
                f"{'yes' if run.seq_scan else 'no':>4} {size:>9}  {verdict}"
            )
        chosen = self.recommended
        lines.append("")
        if chosen is None:
            lines.append(
                "No rung is viable. Widen the ladder, or the mechanism thresholds are wrong "
                "for this cluster shape."
            )
        else:
            lines.append(
                f"Recommended workshop profile: {chosen.profile} "
                f"({chosen.estimated_rows:,} generated rows, "
                f"seed {chosen.seed_s:.0f}s, reset {chosen.seconds('reset'):.1f}s, "
                f"analytic statement {chosen.scan_ms:.0f}ms)"
            )
        return "\n".join(lines)


def _why_not(run: CalibrationRun) -> str:
    if not run.counts_match:
        bad = [k for k, v in run.expected.items() if run.counts.get(k) != v]
        return f"row counts differ: {', '.join(bad[:3])}"
    if not run.seq_scan:
        return "no sequential scan: the statement is not the mechanism"
    if run.scan_ms < MECHANISM_MIN_SCAN_MS:
        return f"too cheap: {run.scan_ms:.0f}ms < {MECHANISM_MIN_SCAN_MS:.0f}ms"
    if not run.within_participant_budget:
        return f"reset {run.seconds('reset'):.0f}s over the {RESET_BUDGET_S:.0f}s budget"
    return "not viable"


def calibrate(
    runner: StatementRunner,
    profiles: list[ScaleProfile],
    *,
    clock: Callable[[], float] = time.monotonic,
) -> CalibrationReport:
    """Walk a ladder of candidate profiles, smallest first."""
    ordered = sorted(profiles, key=lambda profile: profile.estimated_rows)
    return CalibrationReport(
        [calibrate_profile(runner, profile, clock=clock) for profile in ordered]
    )
