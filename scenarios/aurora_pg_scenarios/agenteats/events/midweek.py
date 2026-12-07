"""Midweek Munch: a stock check with no index.

Wednesday, 12:14. A lunch-promotion release adds a stock check to checkout: before
confirming, checkout asks how many units of the promoted SKU are already committed in
open orders. ``agenteats.order_items`` holds 840,000 rows across 400 SKUs and has no
index on ``sku``, so every checkout scans the whole table. Writer CPU pegs and checkout
p99 rises.

The DevOps Agent can see CPU, DB load and the statement text. It cannot see whether
``sku`` has an index, the plan the statement really ran, or how many rows the scan
discarded. Those need a database connection, and they are the DBA Agent's evidence:

    pg_stat_statements      names the statement and its call count
    pg_stat_user_tables     sequential scans climbing on order_items, index scans flat
    pg_stat_user_indexes    the indexes that exist, none covering sku
    pg_indexes              their definitions
    EXPLAIN (ANALYZE)       a sequential scan (serial or parallel), a filter on sku,
                            most rows removed by it, and an estimate that matches reality

The defect is a selective predicate with no access path. The bounded action is one
concurrent index build, for review, reversible by dropping it. Capacity is rejected by
name: one statement carries the load. The distractor is ``checkout_attempts``, a small
table with thousands of sequential scans where a scan is the cheaper plan.

Measurement discipline: every floor here carries a comment saying where its number came
from, and none of them has been measured against this incident yet. The maintainer
calibration run records the measurements; a floor is never lowered to meet noise, the
workload is recalibrated.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from aurora_pg_scenarios.agenteats import ownership
from aurora_pg_scenarios.agenteats.events import (
    ActionTier,
    ApprovedAction,
    ExecutionResult,
    Injection,
    ProposedAction,
    RefusedError,
)
from aurora_pg_scenarios.agenteats.evidence import (
    EvidenceBundle,
    EvidenceRecord,
    EvidenceSource,
)
from aurora_pg_scenarios.agenteats.readiness import ReadinessCheck
from aurora_pg_scenarios.agenteats.scale import ScaleProfile, get_profile
from aurora_pg_scenarios.agenteats.schema import SCHEMA
from aurora_pg_scenarios.agenteats.seed import PROMOTED_SKU
from aurora_pg_scenarios.base import Rows, StatementRunner

if TYPE_CHECKING:
    from aurora_pg_scenarios.agenteats.checkout import CheckoutWorkload

SCENARIO = "midweek"
#: One incident. The letter survives only because the CLI and the live runner pass a
#: variant for every event; a participant never sees it.
VARIANTS: tuple[str, ...] = ("A",)

MECHANISM = "missing-index"
TABLE = f"{SCHEMA}.order_items"
COLUMN = "sku"
INDEX_NAME = "order_items_sku_idx"

# ---------------------------------------------------------------------------
# Gates. Each is a floor with margin, never a target. None of them has been
# measured against this incident yet. The maintainer calibration run writes its
# readings to docs/evidence/midweek-missing-index-calibration-<YYYY-MM-DD>.json
# and replaces the numbers below; until that file exists, each comment says
# where its number actually came from.
# ---------------------------------------------------------------------------

#: The business symptom: checkout p99 at least this factor above its own healthy
#: window, and at least the absolute floor, so a very fast cluster cannot satisfy the
#: ratio with numbers too small to be a symptom. Measured on the missing index over
#: three cycles on the workshop profile (Aurora PG 17.10, Serverless v2 0.5-4 ACU):
#: healthy p99 16.7-18.2 ms, degraded p99 509-575 ms, a factor of 28.0-34.4x, and
#: checkout throughput falling from 60/s to 21-22/s. Both floors are left where they
#: are: the worst cycle clears them by 14x and 10x, so they are conservative rather
#: than wrong, and raising them would make the gate brittle on a smaller cluster.
#: docs/evidence/midweek-missing-index-calibration-2026-09-05.json
MIN_CHECKOUT_DEGRADATION = 2.0
MIN_DEGRADED_P99_MS = 50.0
CHECKOUT_WINDOW_S = 20.0

#: The predicate must match at most this share of the table, or an index would not be
#: the correct plan and the lane teaches nothing. Arithmetic rather than a measurement:
#: seed 8871 spreads 400 SKUs uniformly over 840,000 line items, so the promoted SKU
#: matches about 0.25%, and this ceiling is four times that so ordinary skew in the seed
#: cannot trip it. Confirmed on the cluster: 2,101 of 840,000 rows, 0.2501%.
MAX_SELECTIVITY = 0.01

#: Postcondition floor for the calibration path: the lookup must get at least this
#: much faster once the index exists. Measured over the same three cycles: the lookup
#: falls from 32-60 ms to 0.66-0.74 ms, a speedup of 46.7-86.8x, with shared buffer
#: hits dropping from 10,334 to 494. The floor stays at 2.0 for the same reason as the
#: two above; the worst cycle clears it by 23x.
#: docs/evidence/midweek-missing-index-calibration-2026-09-05.json
MIN_SPEEDUP = 2.0

#: The one gate on mutating this cluster. It is checked inside :func:`execute` so that
#: every caller passes through it, whatever entry point it came from.
LIVE_EXECUTE_ENV = "AGENTEATS_LIVE_EXECUTE"
_LIVE_EXECUTE_TRUTHY = frozenset({"1", "true", "yes"})


def live_execute_enabled() -> bool:
    """Whether this process has been told out loud that it may mutate the cluster.

    Public because it is the only reader of the variable anywhere: the live runner and
    the live suite call this rather than parsing the environment again, so there is one
    answer to what counts as truthy instead of two that disagree on whitespace.
    """
    return os.environ.get(LIVE_EXECUTE_ENV, "").strip().lower() in _LIVE_EXECUTE_TRUTHY


# ---------------------------------------------------------------------------
# The statements
# ---------------------------------------------------------------------------

#: The stock check. Deliberately filtered on the unindexed column, and deliberately the
#: promoted SKU so the same rows are asked for on every cluster.
LOOKUP_SQL = f"""
    SELECT count(*) AS lines, coalesce(sum(qty), 0) AS units
      FROM {TABLE}
     WHERE sku = '{PROMOTED_SKU}'
""".strip()

CREATE_INDEX_SQL = f"CREATE INDEX CONCURRENTLY {INDEX_NAME} ON {TABLE} ({COLUMN})"
DROP_INDEX_SQL = f"DROP INDEX CONCURRENTLY IF EXISTS {SCHEMA}.{INDEX_NAME}"

INDEXES_SQL = f"""
    SELECT s.indexrelname AS index_name, s.idx_scan, i.indisvalid AS is_valid,
           pg_get_indexdef(s.indexrelid) AS definition
      FROM pg_stat_user_indexes s
      JOIN pg_index i ON i.indexrelid = s.indexrelid
     WHERE s.schemaname = '{SCHEMA}' AND s.relname = 'order_items'
     ORDER BY s.indexrelname
""".strip()

TABLE_STATS_SQL = f"""
    SELECT seq_scan, seq_tup_read, idx_scan, n_live_tup
      FROM pg_stat_user_tables
     WHERE schemaname = '{SCHEMA}' AND relname = 'order_items'
""".strip()

SELECTIVITY_SQL = f"""
    SELECT count(*) FILTER (WHERE sku = '{PROMOTED_SKU}') AS matching, count(*) AS total
      FROM {TABLE}
""".strip()

STATEMENT_SQL = f"""
    SELECT calls,
           round(mean_exec_time::numeric, 1) AS mean_ms,
           round(total_exec_time::numeric, 1) AS total_ms
      FROM pg_stat_statements
     WHERE query LIKE '%{SCHEMA}.order_items%' AND query LIKE '%sku =%'
       AND query LIKE '%coalesce(sum(qty)%'
       AND toplevel AND query NOT LIKE 'EXPLAIN%'
     ORDER BY total_exec_time DESC
     LIMIT 1
""".strip()

PROMO_SESSIONS_SQL = (
    "SELECT count(*) AS n FROM pg_stat_activity "
    f"WHERE application_name = '{ownership.tag(SCENARIO, ownership.ROLE_PROMO_CHECKOUT)}' "
    "AND backend_type = 'client backend'"
)


def index_columns(definition: str) -> list[str]:
    """The key expressions of an index definition, from the first group after USING."""
    marker = definition.find(" USING ")
    start = definition.find("(", marker if marker >= 0 else 0)
    if start < 0:
        return []
    depth, end = 0, start
    for end in range(start, len(definition)):
        depth += definition[end] == "("
        depth -= definition[end] == ")"
        if depth == 0:
            break
    inside = definition[start + 1 : end]
    parts: list[str] = []
    depth, current = 0, ""
    for char in inside:
        depth += char == "("
        depth -= char == ")"
        if char == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        parts.append(current.strip())
    return [part.split(" ")[0] if "(" not in part else part for part in parts]


def covers(definition: str, column: str) -> bool:
    """Whether an index definition leads with ``column`` as a plain key.

    Only the leading key serves an equality predicate on its own, so an index on
    ``(qty, sku)`` does not count, and neither does an expression such as ``lower(sku)``.
    """
    columns = index_columns(definition)
    return bool(columns) and columns[0] == column


# ---------------------------------------------------------------------------
# Reading a plan
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlanReading:
    """One EXPLAIN result, reduced to what the gates assert over."""

    nodes: tuple[str, ...]
    indexes: tuple[str, ...]
    #: The node that reads order_items, and what it filtered.
    scan_node: str
    filter: str | None
    rows_removed: int | None
    estimated_rows: int
    actual_rows: int
    execution_ms: float
    raw: str

    @property
    def scans_sequentially(self) -> bool:
        """Whether the node that read order_items read all of it.

        A table past ``min_parallel_table_scan_size`` with workers available is read by
        a ``Parallel Seq Scan`` under a Gather, which is the same defect wearing a
        different node name. Reading only ``Seq Scan`` would make this incident
        unrecognisable on exactly the cluster it is calibrated for.
        """
        return self.scan_node in ("Seq Scan", "Parallel Seq Scan")

    def uses_index(self, name: str) -> bool:
        return name in self.indexes


def _flatten(plan: dict, out: list[dict]) -> list[dict]:
    out.append(plan)
    for child in plan.get("Plans", []):
        _flatten(child, out)
    return out


def _decode(rows: Rows) -> PlanReading | None:
    if not rows:
        return None
    raw = next(iter(rows[0].values()))
    document = json.loads(raw) if isinstance(raw, str) else raw
    document = document[0] if isinstance(document, list) else document
    nodes = _flatten(document["Plan"], [])
    scan = next((n for n in nodes if n.get("Relation Name") == "order_items"), nodes[-1])
    removed = scan.get("Rows Removed by Filter")
    # EXPLAIN's per-node actual counts are per-loop averages. Under a Gather each
    # worker is a loop, so a three-worker parallel scan reports a third of the rows it
    # discarded. Multiplying by the loop count restores the whole-table figures, which
    # are what the proposal quotes and what a participant would read off the plan.
    loops = int(scan.get("Actual Loops", 1) or 1)
    return PlanReading(
        nodes=tuple(n["Node Type"] for n in nodes),
        indexes=tuple(n["Index Name"] for n in nodes if n.get("Index Name")),
        scan_node=str(scan["Node Type"]),
        filter=scan.get("Filter") or scan.get("Index Cond"),
        rows_removed=int(removed) * loops if removed is not None else None,
        estimated_rows=int(scan.get("Plan Rows", 0)),
        actual_rows=int(scan.get("Actual Rows", 0)) * loops,
        execution_ms=float(document.get("Execution Time", 0.0)),
        raw=json.dumps(document, default=str),
    )


def explain(runner: StatementRunner, sql: str, *, analyze: bool = True) -> PlanReading:
    """Run a statement under EXPLAIN and reduce the plan.

    ``ANALYZE`` here is EXPLAIN's option: it executes the statement so the actual row
    count and the rows removed by the filter are real.
    """
    options = "ANALYZE, FORMAT JSON" if analyze else "FORMAT JSON"
    reading = _decode(runner.execute(f"EXPLAIN ({options}) {sql}"))
    if reading is None:
        raise RefusedError("EXPLAIN returned no plan")
    return reading


#: Discarded passes before a measured reading, so a paired comparison measures the
#: mutation and not first-touch page reads.
WARM_PASSES = 2


def warm(runner: StatementRunner, sql: str, passes: int = WARM_PASSES) -> None:
    for _ in range(passes):
        runner.execute(f"EXPLAIN (ANALYZE) {sql}")


# ---------------------------------------------------------------------------
# Injection
# ---------------------------------------------------------------------------


def inject(runner: StatementRunner, variant: str = "A") -> Injection:
    """Measure the lookup, then start the promotion release's checkout workers.

    The ambient plain checkout is the application and is started separately; readiness
    asserts it. What this lane injects is the release: workers whose checkout runs the
    stock check, which is the actual event.
    """
    profile = get_profile(_profile_name(runner))
    warm(runner, LOOKUP_SQL)
    reading = explain(runner, LOOKUP_SQL)
    promo = _start_promo_checkout(profile)
    return Injection(
        scenario=SCENARIO,
        variant=variant,
        release=promo.stop,
        notes={
            "mechanism": MECHANISM,
            "lookup": reading,
            "execution_ms": round(reading.execution_ms, 1),
            "nodes": list(reading.nodes),
            "rows_removed_by_filter": reading.rows_removed,
            "promo_checkout": promo.facts(),
        },
    )


def _start_promo_checkout(profile: ScaleProfile) -> CheckoutWorkload:
    """The release, over a direct connection so it is a session a participant can name."""
    from aurora_pg_scenarios.agenteats.checkout import CHECKOUT_ENV, CheckoutWorkload

    env = {name: os.environ.get(name, "") for name in CHECKOUT_ENV}
    missing = [name for name, value in env.items() if not value]
    if missing:
        raise RefusedError(
            "the promo checkout workload needs direct PostgreSQL access and these are unset: "
            + ", ".join(missing)
            + ". The incident runs where both the workload and the cluster are reachable."
        )
    load = CheckoutWorkload(
        env,
        workers=max(1, profile.worker_concurrency // 2),
        rate=max(1, profile.workload_rate // 2),
        active_orders=profile.active_orders,
        inventory_rows=profile.inventory_rows,
        scenario=SCENARIO,
        cart_check_sql=LOOKUP_SQL,
        role=ownership.ROLE_PROMO_CHECKOUT,
    )
    load.start()
    return load


def _profile_name(runner: StatementRunner) -> str:
    """Which profile this cluster is provisioned with, read from the immutable table."""
    rows: Rows = runner.execute(f"SELECT count(*) AS n FROM {TABLE}")
    total = int(next(iter(rows[0].values())) or 0)
    for name in ("workshop", "rehearsal", "stress", "dev"):
        if get_profile(name).total_order_items == total:
            return name
    raise RefusedError(
        f"{TABLE} holds {total} rows, which matches no scale profile. Provision before "
        "injecting: a workload sized against the wrong population is a mechanism nobody "
        "calibrated."
    )


# ---------------------------------------------------------------------------
# Readiness
# ---------------------------------------------------------------------------


def _plan_check(
    name: str,
    description: str,
    predicate: Callable[[PlanReading | None], bool],
    remedy: str,
    observed: Callable[[PlanReading | None], str],
) -> ReadinessCheck:
    return ReadinessCheck(
        name=name,
        description=description,
        sql=f"EXPLAIN (FORMAT JSON) {LOOKUP_SQL}",
        predicate=lambda rows: predicate(_decode(rows)),
        remedy=remedy,
        observed=lambda rows: observed(_decode(rows)),
    )


def readiness_checks(
    variant: str = "A", injection: Injection | None = None
) -> list[ReadinessCheck]:
    """Seven assertions: the mechanism, its selectivity, the absence of an access path,
    the business symptom, and the presence of the release."""
    del variant, injection
    return [
        _plan_check(
            name="lookup-scans-sequentially",
            description="the stock check reaches order_items by sequential scan",
            predicate=lambda p: p is not None and p.scans_sequentially,
            remedy=(
                f"The stock check is not scanning. Something has added an index covering "
                f"{TABLE}({COLUMN}). Reset drops it (`{DROP_INDEX_SQL}`); re-inject."
            ),
            observed=lambda p: (
                f"{p.scan_node} on order_items, nodes " + ", ".join(p.nodes) if p else "(no plan)"
            ),
        ),
        ReadinessCheck(
            name="predicate-is-selective",
            description=f"the promoted SKU matches at most {MAX_SELECTIVITY:.0%} of order_items",
            sql=SELECTIVITY_SQL,
            predicate=lambda rows: (
                _int_of(rows, "total") > 0
                and _int_of(rows, "matching") / _int_of(rows, "total") <= MAX_SELECTIVITY
            ),
            remedy=(
                "The predicate is not selective on this population, so an index would not be "
                "the correct plan and the lane teaches nothing. Provision the workshop "
                "profile with seed 8871."
            ),
            observed=lambda rows: (
                f"{_int_of(rows, 'matching'):,} of {_int_of(rows, 'total'):,} rows match"
            ),
        ),
        ReadinessCheck(
            name="no-index-covers-sku",
            description=f"no index on {TABLE} leads with {COLUMN}",
            sql=INDEXES_SQL,
            predicate=lambda rows: (
                not any(covers(str(row.get("definition") or ""), COLUMN) for row in rows)
            ),
            remedy=(
                f"An index covering {COLUMN} exists, most likely {INDEX_NAME} left by a "
                f"calibration run. Reset drops it: `{DROP_INDEX_SQL}`."
            ),
            observed=lambda rows: (
                "indexes " + (", ".join(str(row.get("index_name")) for row in rows) or "none")
            ),
        ),
        _checkout_traffic_check(),
        _checkout_baseline_check(),
        _checkout_degraded_check(),
        ReadinessCheck(
            name="promo-checkout-is-running",
            description="the promotion release's checkout workers are connected and identifiable",
            sql=PROMO_SESSIONS_SQL,
            predicate=lambda rows: _int_of(rows, "n") >= 1,
            remedy=(
                "No promo-checkout session is connected, so the statement a participant is "
                "meant to find is not running. Re-inject."
            ),
            observed=lambda rows: f"{_int_of(rows, 'n')} promo-checkout session(s)",
        ),
    ]


def _checkout_traffic_check() -> ReadinessCheck:
    from aurora_pg_scenarios.agenteats.checkout import WINDOW_P99_SQL

    return ReadinessCheck(
        name="checkout-workload-is-active",
        description="checkout attempts are reaching this cluster now",
        sql=WINDOW_P99_SQL.replace("%s", str(int(CHECKOUT_WINDOW_S))),
        predicate=lambda rows: (
            _int_of(rows, "attempts") >= _min_attempts() and _num_of(rows, "p99_ms") is not None
        ),
        remedy=(
            "No checkout traffic is reaching this cluster, so the incident's premise is "
            "unsupported. Start the workload before injecting: "
            "`agenteats workload --event midweek`."
        ),
        observed=lambda rows: f"{_int_of(rows, 'attempts')} attempts in the last window",
    )


def _checkout_baseline_check() -> ReadinessCheck:
    from aurora_pg_scenarios.agenteats.checkout import BASELINE_WINDOW_SQL

    return ReadinessCheck(
        name="checkout-baseline-exists",
        description="a healthy checkout baseline was captured before the release",
        sql=BASELINE_WINDOW_SQL.replace("%s", str(int(CHECKOUT_WINDOW_S))),
        predicate=lambda rows: (
            _int_of(rows, "attempts") >= _min_attempts() and _num_of(rows, "p99_ms") is not None
        ),
        remedy=(
            "There is no healthy baseline window, so no degradation can be established. "
            "The workload must run un-loaded first: the earliest traffic since the last "
            "reset forms the baseline."
        ),
        observed=lambda rows: (
            f"{_int_of(rows, 'attempts')} baseline attempts, p99 {_num_of(rows, 'p99_ms')}ms"
        ),
    )


def _checkout_degraded_check() -> ReadinessCheck:
    from aurora_pg_scenarios.agenteats.checkout import BASELINE_WINDOW_SQL, WINDOW_P99_SQL

    sql = f"""
        WITH baseline AS ({BASELINE_WINDOW_SQL.replace("%s", str(int(CHECKOUT_WINDOW_S)))}),
             current AS ({WINDOW_P99_SQL.replace("%s", str(int(CHECKOUT_WINDOW_S)))})
        SELECT baseline.p99_ms AS baseline_p99_ms,
               current.p99_ms  AS current_p99_ms,
               baseline.attempts AS baseline_attempts,
               current.attempts  AS current_attempts
          FROM baseline, current
    """.strip()
    return ReadinessCheck(
        name="checkout-latency-is-degraded",
        description=(
            f"checkout p99 is at least {MIN_CHECKOUT_DEGRADATION:.1f}x its baseline and at "
            f"least {MIN_DEGRADED_P99_MS:.0f}ms"
        ),
        sql=sql,
        predicate=_degraded_predicate,
        remedy=(
            "Checkout latency is not materially degraded, so there is no business symptom. "
            "Either the release workers are not running or this cluster absorbs them; "
            "recalibrate the worker count rather than lowering the gate."
        ),
        observed=_degraded_observed,
    )


def _min_attempts() -> int:
    from aurora_pg_scenarios.agenteats.checkout import MIN_WINDOW_ATTEMPTS

    return MIN_WINDOW_ATTEMPTS


def _int_of(rows: Rows, key: str) -> int:
    if not rows:
        return 0
    return int(rows[0].get(key) or 0)


def _num_of(rows: Rows, key: str) -> float | None:
    if not rows:
        return None
    value = rows[0].get(key)
    return None if value is None else float(value)


def _degraded_predicate(rows: Rows) -> bool:
    baseline = _num_of(rows, "baseline_p99_ms")
    current = _num_of(rows, "current_p99_ms")
    if baseline is None or current is None or baseline <= 0:
        return False
    if _int_of(rows, "baseline_attempts") < _min_attempts():
        return False
    if _int_of(rows, "current_attempts") < _min_attempts():
        return False
    return current >= MIN_DEGRADED_P99_MS and (current / baseline) >= MIN_CHECKOUT_DEGRADATION


def _degraded_observed(rows: Rows) -> str:
    baseline = _num_of(rows, "baseline_p99_ms")
    current = _num_of(rows, "current_p99_ms")
    if baseline is None or current is None or baseline <= 0:
        return "no comparable windows"
    return (
        f"checkout p99 {baseline:.0f}ms -> {current:.0f}ms "
        f"({current / baseline:.2f}x, gate {MIN_CHECKOUT_DEGRADATION:.1f}x and "
        f"{MIN_DEGRADED_P99_MS:.0f}ms)"
    )


# ---------------------------------------------------------------------------
# Observation
# ---------------------------------------------------------------------------


def _index_rows(runner: StatementRunner) -> list[dict[str, Any]]:
    return [
        {
            "name": str(row.get("index_name")),
            "idx_scan": int(row.get("idx_scan") or 0),
            "is_valid": bool(row.get("is_valid")),
            "definition": str(row.get("definition") or ""),
            "covers_sku": covers(str(row.get("definition") or ""), COLUMN),
        }
        for row in runner.execute(INDEXES_SQL)
    ]


def observe(runner: StatementRunner, variant: str = "A") -> EvidenceBundle:
    """The plan actually run, the index census, and the statement's own counters."""
    bundle = EvidenceBundle(SCENARIO)
    warm(runner, LOOKUP_SQL)
    reading = explain(runner, LOOKUP_SQL)
    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant=variant,
            mechanism=MECHANISM,
            source=EvidenceSource.CATALOG_PROBE,
            identity="current-plan",
            facts={
                "scan_node": reading.scan_node,
                "filter": reading.filter,
                "rows_removed_by_filter": reading.rows_removed,
                "nodes": list(reading.nodes),
                "indexes": list(reading.indexes),
                "planner_expected": reading.estimated_rows,
                "actually_returned": reading.actual_rows,
                "execution_ms": round(reading.execution_ms, 1),
            },
            raw_ref="EXPLAIN (ANALYZE, FORMAT JSON)",
        )
    )
    stats = runner.execute(TABLE_STATS_SQL)
    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant=variant,
            mechanism=MECHANISM,
            source=EvidenceSource.CATALOG_PROBE,
            identity="index-census",
            facts={
                "relation": TABLE,
                "seq_scan": _int_of(stats, "seq_scan"),
                "seq_tup_read": _int_of(stats, "seq_tup_read"),
                "idx_scan": _int_of(stats, "idx_scan"),
                "n_live_tup": _int_of(stats, "n_live_tup"),
                "indexes": _index_rows(runner),
            },
            raw_ref="pg_stat_user_tables + pg_stat_user_indexes + pg_get_indexdef",
        )
    )
    statement = runner.execute(STATEMENT_SQL)
    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant=variant,
            mechanism=MECHANISM,
            source=EvidenceSource.CATALOG_PROBE,
            identity="statement-census",
            facts={
                "calls": _int_of(statement, "calls"),
                "mean_ms": _num_of(statement, "mean_ms"),
                "total_ms": _num_of(statement, "total_ms"),
            },
            raw_ref="pg_stat_statements",
        )
    )
    return bundle


# ---------------------------------------------------------------------------
# The authority boundary
# ---------------------------------------------------------------------------


def propose(runner: StatementRunner, variant: str = "A") -> ProposedAction | None:
    """One concurrent index build, for review, with the refusals named."""
    warm(runner, LOOKUP_SQL)
    reading = explain(runner, LOOKUP_SQL)
    rows = runner.execute(SELECTIVITY_SQL)
    matching, total = _int_of(rows, "matching"), _int_of(rows, "total")
    share = matching / max(1, total)
    return ProposedAction(
        scenario=SCENARIO,
        variant=variant,
        # A concurrent build aborts no work and is reversible by dropping it.
        tier=ActionTier.MAINTENANCE,
        summary=(
            f"Build {INDEX_NAME} concurrently on {TABLE} ({COLUMN}): the stock check scans "
            f"{total:,} rows to return {matching:,}, removing {reading.rows_removed or 0:,} "
            f"by filter, and no index covers {COLUMN}"
        ),
        targets=(TABLE,),
        statements=(CREATE_INDEX_SQL,),
        rationale={
            TABLE: (
                f"{matching:,} of {total:,} rows match the promoted SKU ({share:.2%}); "
                "a selective predicate with no access path"
            )
        },
        refusals={
            f"{SCHEMA}.checkout_attempts": (
                "not proposed: a small table whose sequential scans are the cheaper plan"
            ),
            "rds.modify_db_instance": (
                "not proposed: one statement carries the load, so capacity is not the defect"
            ),
        },
        evidence=reading,
    )


def tempting_target(proposed: ProposedAction | None) -> str | None:
    """The wrong answer a participant is most likely to give.

    ``checkout_attempts`` shows thousands of sequential scans, so it looks like the
    problem. It is a small table where a scan is the cheaper plan, and an index there
    corrects nothing.
    """
    del proposed
    return f"{SCHEMA}.checkout_attempts"


def approve(proposed: ProposedAction, identities: list[str] | tuple[str, ...]) -> ApprovedAction:
    """Record exactly what was authorized. Does not correct the set."""
    return ApprovedAction(proposed=proposed, approved=tuple(identities))


def verify(runner: StatementRunner, approved: ApprovedAction) -> tuple[str, ...]:
    """Prove the build is still the right action, or refuse."""
    if not approved.approved:
        raise RefusedError("no approved targets: nothing to execute")
    if not approved.matches_proposal:
        raise RefusedError(
            f"the approved set {sorted(approved.approved)} is not the proposed set "
            f"{sorted(approved.proposed.targets)}. Approving a relation the evidence does not "
            "implicate is how an index gets built on the wrong table and reported as a fix."
        )
    for relation in approved.approved:
        if relation != TABLE:
            raise RefusedError(
                f"{relation!r} is not the relation the evidence implicates ({TABLE})"
            )
    for index in _index_rows(runner):
        if not index["covers_sku"]:
            continue
        if not index["is_valid"]:
            raise RefusedError(
                f"an invalid index named {index['name']} exists; reset drops it "
                f"(`{DROP_INDEX_SQL}`). A failed concurrent build leaves the name taken and "
                "the defect in place, so building again would fail on the name rather than "
                "correct anything"
            )
        raise RefusedError(
            f"an index covering {COLUMN} already exists: the defect this approval rests on has "
            "resolved, so building another would claim credit for nothing"
        )
    rows = runner.execute(SELECTIVITY_SQL)
    if _int_of(rows, "matching") / max(1, _int_of(rows, "total")) > MAX_SELECTIVITY:
        raise RefusedError(
            "the predicate is no longer selective, so an index is no longer the correct plan"
        )
    return tuple(approved.approved)


def execute(runner: StatementRunner, approved: ApprovedAction) -> ExecutionResult:
    """Verify, build the index, then re-explain so the result carries the outcome.

    Calibration path only, and the gate is here rather than in the callers so that every
    entry point crosses it: the CLI, the runbook, the live runner and the live suite all
    reach the cluster through this function. A concurrent build cannot run inside a
    transaction block, so the runner must be on an autocommit connection.

    The gate sits after :func:`verify` and before the first read of the table. ``verify``
    is read-only, so nothing mutates either way, and the teaching refusals keep priority:
    a wrong approved set, the distractor table and an already-resolved defect are still
    refused by name on a machine that was never told it may mutate anything.
    """
    targets = verify(runner, approved)
    if not live_execute_enabled():
        raise RefusedError(
            f"{LIVE_EXECUTE_ENV} is not set to a truthy value (1, true or yes), so this run "
            f"may not build an index on the cluster. Only the maintainer calibration path "
            f"sets it; a participant's Replay never does."
        )
    rows_before = _int_of(runner.execute(f"SELECT count(*) AS n FROM {TABLE}"), "n")
    warm(runner, LOOKUP_SQL)
    before = explain(runner, LOOKUP_SQL)
    at = time.monotonic()
    try:
        runner.execute(CREATE_INDEX_SQL)
    except Exception as exc:
        if "transaction block" in str(exc):
            raise RefusedError(
                "CREATE INDEX CONCURRENTLY cannot run inside a transaction block; run the "
                "calibration over the psycopg transport with autocommit"
            ) from exc
        raise
    build_s = time.monotonic() - at
    warm(runner, LOOKUP_SQL)
    after = explain(runner, LOOKUP_SQL)
    return ExecutionResult(
        scenario=SCENARIO,
        variant=approved.proposed.variant,
        tier=approved.tier,
        requested=targets,
        executed=targets,
        facts={
            "build_seconds": round(build_s, 2),
            # Read before the build so the postcondition compares two observations
            # rather than comparing the population with the profile that was chosen
            # from it, which can only ever agree.
            "rows_before": rows_before,
            "scan_before": before.scan_node,
            "scan_after": after.scan_node,
            "indexes_after": list(after.indexes),
            "ms_before": round(before.execution_ms, 1),
            "ms_after": round(after.execution_ms, 1),
            "speedup_x": round(before.execution_ms / max(0.001, after.execution_ms), 2),
        },
    )


def postconditions(
    runner: StatementRunner, result: ExecutionResult, variant: str = "A"
) -> dict[str, bool]:
    """What must be true after the build, in both directions."""
    del variant
    facts = result.facts
    reading = explain(runner, LOOKUP_SQL)
    built = next((i for i in _index_rows(runner) if i["name"] == INDEX_NAME), None)
    rows = runner.execute(f"SELECT count(*) AS n FROM {TABLE}")
    return {
        "plan-uses-the-new-index": reading.uses_index(INDEX_NAME),
        "index-is-valid": built is not None and built["is_valid"],
        "plan-actually-changed": facts.get("scan_before") != facts.get("scan_after"),
        "execution-materially-improved": float(facts.get("speedup_x", 0)) >= MIN_SPEEDUP,
        # Against the count `execute` read before the build. A result that carries no
        # such reading cannot claim the population is intact.
        "order-items-population-intact": _int_of(rows, "n") == facts.get("rows_before"),
    }
