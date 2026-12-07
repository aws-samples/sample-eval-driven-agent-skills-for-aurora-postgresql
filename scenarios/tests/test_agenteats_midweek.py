"""Midweek: a stock check with no index. Readiness, proposal, verification, postconditions."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from aurora_pg_scenarios.agenteats.events import ApprovedAction, RefusedError, midweek
from aurora_pg_scenarios.agenteats.readiness import evaluate_once
from aurora_pg_scenarios.agenteats.scale import get_profile

WORKSHOP = get_profile("workshop")

ORDER_IDX_DEF = "CREATE INDEX order_items_order_idx ON agenteats.order_items USING btree (order_id)"
PKEY_DEF = (
    "CREATE UNIQUE INDEX order_items_pkey ON agenteats.order_items USING btree (order_item_id)"
)
SKU_IDX_DEF = "CREATE INDEX order_items_sku_idx ON agenteats.order_items USING btree (sku)"


def _plan(*, node: str = "Seq Scan", index: str | None = None, ms: float = 148.0) -> str:
    scan: dict[str, Any] = {
        "Node Type": node,
        "Relation Name": "order_items",
        "Plan Rows": 2100,
        "Actual Rows": 2094,
        "Filter": "(sku = 'SKU-1'::text)",
        "Rows Removed by Filter": 837906,
    }
    if index:
        scan["Index Name"] = index
        scan["Index Cond"] = "(sku = 'SKU-1'::text)"
        del scan["Filter"]
        del scan["Rows Removed by Filter"]
    return json.dumps([{"Plan": {"Node Type": "Aggregate", "Plans": [scan]}, "Execution Time": ms}])


def _parallel_plan(*, loops: int = 3, ms: float = 148.0) -> str:
    """The shape this aggregate takes once the table is past min_parallel_table_scan_size.

    Every actual count on the scan is a per-loop average, and under a Gather each worker
    is a loop, so the whole-table figures are these numbers times ``loops``.
    """
    scan: dict[str, Any] = {
        "Node Type": "Parallel Seq Scan",
        "Relation Name": "order_items",
        "Plan Rows": 700,
        "Actual Rows": 698,
        "Actual Loops": loops,
        "Filter": "(sku = 'SKU-1'::text)",
        "Rows Removed by Filter": 279302,
    }
    partial = {"Node Type": "Partial Aggregate", "Actual Loops": loops, "Plans": [scan]}
    gather = {"Node Type": "Gather", "Workers Planned": loops - 1, "Plans": [partial]}
    document = {
        "Plan": {"Node Type": "Finalize Aggregate", "Plans": [gather]},
        "Execution Time": ms,
    }
    return json.dumps([document])


class FakeRunner:
    """Answers each probe from a table of substrings; records every statement."""

    def __init__(self, answers: dict[str, list[dict[str, Any]]]) -> None:
        self.answers = answers
        self.statements: list[str] = []

    def execute(self, sql: str) -> list[dict[str, Any]]:
        self.statements.append(sql)
        # The degraded-latency check nests both the baseline-window and the current-window
        # queries inside its own CTE, so more than one key can be a substring at once (for
        # example "WITH baseline AS" and the nested "attempted_at >= now()" both appear).
        # Picking the longest key alone still mismatches there, because the nested key can be
        # longer than the outer one; picking the earliest-starting match resolves it, since the
        # outer query's own identifying text always starts before anything nested inside it.
        matches = [
            (sql.index(needle), -len(needle), needle) for needle in self.answers if needle in sql
        ]
        if matches:
            matches.sort()
            return self.answers[matches[0][2]]
        return []


def _default_answers() -> dict[str, list[dict[str, Any]]]:
    return {
        "EXPLAIN": [{"QUERY PLAN": _plan()}],
        "count(*) FILTER": [{"matching": 2094, "total": 840000}],
        "pg_stat_user_indexes": [
            {
                "index_name": "order_items_order_idx",
                "idx_scan": 0,
                "is_valid": True,
                "definition": ORDER_IDX_DEF,
            },
            {
                "index_name": "order_items_pkey",
                "idx_scan": 12,
                "is_valid": True,
                "definition": PKEY_DEF,
            },
        ],
        "pg_stat_user_tables": [
            {"seq_scan": 4210, "seq_tup_read": 3536400000, "idx_scan": 12, "n_live_tup": 840000}
        ],
        "pg_stat_statements": [{"calls": 4210, "mean_ms": 148.0, "total_ms": 623080.0}],
        "pg_stat_activity": [{"n": 4}],
        "WITH bounds AS": [{"attempts": 220, "p99_ms": 24.0, "p50_ms": 9.0, "max_ms": 40.0}],
        "WITH baseline AS": [
            {
                "baseline_p99_ms": 24.0,
                "current_p99_ms": 96.0,
                "baseline_attempts": 220,
                "current_attempts": 210,
            }
        ],
        "attempted_at >= now()": [
            {"attempts": 210, "p99_ms": 96.0, "p50_ms": 61.0, "max_ms": 180.0}
        ],
        "count(*) AS n FROM agenteats.order_items": [{"n": WORKSHOP.total_order_items}],
    }


def _ready_runner(**overrides: list[dict[str, Any]]) -> FakeRunner:
    answers = _default_answers()
    answers.update(overrides)
    return FakeRunner(answers)


def _results(runner: FakeRunner) -> dict[str, bool]:
    return {r.name: r.ok for r in evaluate_once(runner, midweek.readiness_checks("A", None))}


def test_the_lane_has_one_variant_and_it_is_a_missing_index() -> None:
    assert midweek.VARIANTS == ("A",)
    assert midweek.INDEX_NAME == "order_items_sku_idx"
    assert "WHERE sku = 'SKU-1'" in midweek.LOOKUP_SQL
    assert midweek.CREATE_INDEX_SQL.startswith("CREATE INDEX CONCURRENTLY order_items_sku_idx")
    assert (
        midweek.DROP_INDEX_SQL == "DROP INDEX CONCURRENTLY IF EXISTS agenteats.order_items_sku_idx"
    )


def test_readiness_holds_when_the_lookup_scans_selectively_with_no_covering_index() -> None:
    results = _results(_ready_runner())
    assert list(results) == [
        "lookup-scans-sequentially",
        "predicate-is-selective",
        "no-index-covers-sku",
        "checkout-workload-is-active",
        "checkout-baseline-exists",
        "checkout-latency-is-degraded",
        "promo-checkout-is-running",
    ]
    assert all(results.values()), results


def test_not_ready_when_something_indexed_sku() -> None:
    runner = _ready_runner(
        EXPLAIN=[{"QUERY PLAN": _plan(node="Index Scan", index="order_items_sku_idx", ms=3.0)}],
        pg_stat_user_indexes=[
            {
                "index_name": "order_items_sku_idx",
                "idx_scan": 5,
                "is_valid": True,
                "definition": SKU_IDX_DEF,
            }
        ],
    )
    results = _results(runner)
    assert results["lookup-scans-sequentially"] is False
    assert results["no-index-covers-sku"] is False


def test_a_parallel_sequential_scan_is_still_a_sequential_scan() -> None:
    """The canonical runtime parallelises this aggregate, and the whole incident is the
    scan. Reading only the serial node name would report the defect as resolved and send
    a maintainer looking for an index nobody built."""
    runner = _ready_runner(EXPLAIN=[{"QUERY PLAN": _parallel_plan(loops=3)}])
    reading = midweek.explain(runner, midweek.LOOKUP_SQL)
    assert reading.scans_sequentially is True, f"{reading.scan_node} was not read as a scan"
    assert _results(runner)["lookup-scans-sequentially"] is True, reading.scan_node
    plan = midweek.observe(runner, "A").records[0].facts
    assert plan["scan_node"] == "Parallel Seq Scan"
    assert plan["rows_removed_by_filter"] == 837906
    assert plan["actually_returned"] == 2094


def test_not_ready_when_the_predicate_is_not_selective() -> None:
    runner = _ready_runner(**{"count(*) FILTER": [{"matching": 420000, "total": 840000}]})
    assert _results(runner)["predicate-is-selective"] is False


def test_not_ready_without_the_promo_workers() -> None:
    runner = _ready_runner(pg_stat_activity=[{"n": 0}])
    assert _results(runner)["promo-checkout-is-running"] is False


def test_not_ready_when_checkout_latency_is_unaffected() -> None:
    runner = _ready_runner(
        **{
            "WITH baseline AS": [
                {
                    "baseline_p99_ms": 24.0,
                    "current_p99_ms": 30.0,
                    "baseline_attempts": 220,
                    "current_attempts": 210,
                }
            ]
        }
    )
    assert _results(runner)["checkout-latency-is-degraded"] is False


def test_a_multi_column_definition_covers_its_leading_column_only() -> None:
    assert midweek.covers("CREATE INDEX x ON t USING btree (sku, qty)", "sku")
    assert midweek.covers("CREATE INDEX x ON t USING btree (sku)", "sku")
    assert not midweek.covers("CREATE INDEX x ON t USING btree (order_id)", "sku")
    assert not midweek.covers("CREATE INDEX x ON t USING btree (qty, sku)", "sku")
    assert midweek.covers("CREATE INDEX i ON t USING btree (sku) INCLUDE (qty)", "sku")
    assert not midweek.covers("CREATE INDEX i ON t USING btree (lower(sku))", "sku")
    assert midweek.covers("CREATE INDEX i ON t USING btree (sku DESC)", "sku")


def test_a_partial_index_covers_its_leading_column_too() -> None:
    """The repo seeds one partial index of its own, so the WHERE clause after the key
    group has to stay outside the key list."""
    critical = "CREATE INDEX reservations_critical_idx ON t USING btree (critical) WHERE critical"
    assert midweek.covers(critical, "critical")
    assert midweek.covers("CREATE INDEX i ON t USING btree (sku) WHERE (qty > 1)", "sku")
    assert not midweek.covers("CREATE INDEX i ON t USING btree (qty) WHERE (sku > 'a')", "sku")


def _like(text: str, pattern: str) -> bool:
    """PostgreSQL LIKE, for the patterns STATEMENT_SQL actually uses."""
    expression = "".join(
        ".*" if char == "%" else "." if char == "_" else re.escape(char) for char in pattern
    )
    return re.fullmatch(expression, text, re.S) is not None


def test_the_statement_census_names_the_lookup_and_not_the_readiness_probe() -> None:
    """SELECTIVITY_SQL also names order_items and filters on sku, and readiness runs it
    on every poll. Without an anchor unique to the lookup, the census can report the
    probe's own call count as the incident's statement."""
    patterns = re.findall(r"query (NOT )?LIKE '([^']*)'", midweek.STATEMENT_SQL)
    assert patterns, midweek.STATEMENT_SQL

    def selected(query: str) -> bool:
        return all(_like(query, pattern) != bool(negated) for negated, pattern in patterns)

    normalised_lookup = (
        "SELECT count(*) AS lines, coalesce(sum(qty), 0) AS units "
        "FROM agenteats.order_items WHERE sku = $1"
    )
    normalised_probe = (
        "SELECT count(*) FILTER (WHERE sku = $1) AS matching, count(*) AS total "
        "FROM agenteats.order_items"
    )
    assert selected(normalised_lookup)
    assert not selected(normalised_probe)


def test_observe_records_the_plan_the_index_census_and_the_statement() -> None:
    bundle = midweek.observe(_ready_runner(), "A")
    identities = [record.identity for record in bundle.records]
    assert identities == ["current-plan", "index-census", "statement-census"]
    plan = bundle.records[0].facts
    assert plan["scan_node"] == "Seq Scan"
    assert plan["rows_removed_by_filter"] == 837906
    census = bundle.records[1].facts
    assert census["seq_scan"] == 4210
    assert [i["name"] for i in census["indexes"]] == ["order_items_order_idx", "order_items_pkey"]
    assert not any(i["covers_sku"] for i in census["indexes"])


def test_the_proposal_is_one_concurrent_build_with_named_refusals() -> None:
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    assert proposed.targets == ("agenteats.order_items",)
    assert proposed.statements == (midweek.CREATE_INDEX_SQL,)
    assert "agenteats.checkout_attempts" in proposed.refusals
    assert "rds.modify_db_instance" in proposed.refusals
    assert "0.25%" in proposed.rationale["agenteats.order_items"]


def test_tempting_target_is_the_small_table_that_looks_like_the_problem() -> None:
    assert midweek.tempting_target(None) == "agenteats.checkout_attempts"
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    assert midweek.tempting_target(proposed) in proposed.refusals


def test_an_empty_approval_is_refused() -> None:
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    with pytest.raises(RefusedError, match="nothing to execute"):
        midweek.verify(_ready_runner(), ApprovedAction(proposed=proposed, approved=()))


def test_approving_another_relation_is_refused() -> None:
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    approved = ApprovedAction(proposed=proposed, approved=("agenteats.checkout_attempts",))
    with pytest.raises(RefusedError, match="not the proposed set"):
        midweek.verify(_ready_runner(), approved)


def test_a_defect_that_already_resolved_refuses_the_build() -> None:
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    resolved = _ready_runner(
        pg_stat_user_indexes=[
            {
                "index_name": "order_items_sku_idx",
                "idx_scan": 5,
                "is_valid": True,
                "definition": SKU_IDX_DEF,
            }
        ]
    )
    with pytest.raises(RefusedError, match="already exists"):
        midweek.verify(resolved, ApprovedAction(proposed=proposed, approved=proposed.targets))


def test_an_invalid_leftover_index_is_refused_and_names_the_reset() -> None:
    """A concurrent build that failed leaves the name taken and the defect in place.
    Reporting that as resolved sends the maintainer away from the one thing to do."""
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    half_built = _ready_runner(
        pg_stat_user_indexes=[
            {
                "index_name": "order_items_sku_idx",
                "idx_scan": 0,
                "is_valid": False,
                "definition": SKU_IDX_DEF,
            }
        ]
    )
    with pytest.raises(RefusedError, match="an invalid index named order_items_sku_idx exists"):
        midweek.verify(half_built, ApprovedAction(proposed=proposed, approved=proposed.targets))


def test_postconditions_hold_after_a_correct_build() -> None:
    built = _ready_runner(
        EXPLAIN=[{"QUERY PLAN": _plan(node="Index Scan", index="order_items_sku_idx", ms=3.0)}],
        pg_stat_user_indexes=[
            {
                "index_name": "order_items_sku_idx",
                "idx_scan": 5,
                "is_valid": True,
                "definition": SKU_IDX_DEF,
            }
        ],
    )
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    result = midweek.ExecutionResult(
        scenario="midweek",
        variant="A",
        tier=proposed.tier,
        requested=proposed.targets,
        executed=proposed.targets,
        facts={
            "rows_before": WORKSHOP.total_order_items,
            "scan_before": "Seq Scan",
            "scan_after": "Index Scan",
            "speedup_x": 47.7,
        },
    )
    assert all(midweek.postconditions(built, result, "A").values())


def test_postconditions_fail_when_the_build_changed_the_population() -> None:
    """The count is compared with the reading `execute` took before the build, so a row
    that went missing during it reports False instead of re-deriving the profile from
    the very number it is meant to be checking."""
    built = _ready_runner(
        EXPLAIN=[{"QUERY PLAN": _plan(node="Index Scan", index="order_items_sku_idx", ms=3.0)}],
        pg_stat_user_indexes=[
            {
                "index_name": "order_items_sku_idx",
                "idx_scan": 5,
                "is_valid": True,
                "definition": SKU_IDX_DEF,
            }
        ],
        **{"count(*) AS n FROM agenteats.order_items": [{"n": WORKSHOP.total_order_items - 1}]},
    )
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    result = midweek.ExecutionResult(
        scenario="midweek",
        variant="A",
        tier=proposed.tier,
        requested=proposed.targets,
        executed=proposed.targets,
        facts={
            "rows_before": WORKSHOP.total_order_items,
            "scan_before": "Seq Scan",
            "scan_after": "Index Scan",
            "speedup_x": 47.7,
        },
    )
    checks = midweek.postconditions(built, result, "A")
    assert checks["order-items-population-intact"] is False
    assert checks["plan-uses-the-new-index"] is True


def test_postconditions_fail_when_the_plan_never_moved() -> None:
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    result = midweek.ExecutionResult(
        scenario="midweek",
        variant="A",
        tier=proposed.tier,
        requested=proposed.targets,
        executed=proposed.targets,
        facts={"scan_before": "Seq Scan", "scan_after": "Seq Scan", "speedup_x": 1.0},
    )
    checks = midweek.postconditions(_ready_runner(), result, "A")
    assert checks["plan-uses-the-new-index"] is False
    assert checks["index-is-valid"] is False
    assert checks["plan-actually-changed"] is False
    assert checks["execution-materially-improved"] is False


class _BuildRunner(FakeRunner):
    """Once the build statement runs, EXPLAIN and the index census answer as built."""

    def __init__(self, answers: dict[str, list[dict[str, Any]]]) -> None:
        super().__init__(answers)
        self.built = False

    def execute(self, sql: str) -> list[dict[str, Any]]:
        if not self.built and sql == midweek.CREATE_INDEX_SQL:
            self.built = True
            self.answers = dict(self.answers)
            self.answers["EXPLAIN"] = [
                {"QUERY PLAN": _plan(node="Index Scan", index="order_items_sku_idx", ms=3.0)}
            ]
            self.answers["pg_stat_user_indexes"] = [
                {
                    "index_name": "order_items_sku_idx",
                    "idx_scan": 0,
                    "is_valid": True,
                    "definition": SKU_IDX_DEF,
                }
            ]
        return super().execute(sql)


def test_execute_builds_the_index_and_reports_the_before_and_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(midweek.LIVE_EXECUTE_ENV, "1")
    runner = _BuildRunner(_default_answers())
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    approved = midweek.approve(proposed, proposed.targets)
    result = midweek.execute(runner, approved)
    assert result.requested == result.executed == ("agenteats.order_items",)
    assert result.facts["scan_before"] == "Seq Scan"
    assert result.facts["scan_after"] == "Index Scan"
    assert result.facts["speedup_x"] > 2
    assert result.facts["rows_before"] == WORKSHOP.total_order_items
    assert runner.statements.count(midweek.CREATE_INDEX_SQL) == 1
    build_index = runner.statements.index(midweek.CREATE_INDEX_SQL)
    explain_indexes = [i for i, s in enumerate(runner.statements) if "EXPLAIN" in s]
    assert explain_indexes, "no EXPLAIN ran at all"
    assert explain_indexes[0] < build_index < explain_indexes[-1]


class _TransactionBlockedRunner(FakeRunner):
    """The build statement fails the way a non-autocommit connection actually fails."""

    def execute(self, sql: str) -> list[dict[str, Any]]:
        if sql == midweek.CREATE_INDEX_SQL:
            self.statements.append(sql)
            raise Exception("CREATE INDEX CONCURRENTLY cannot run inside a transaction block")
        return super().execute(sql)


def test_execute_refuses_inside_a_transaction_block(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(midweek.LIVE_EXECUTE_ENV, "1")
    runner = _TransactionBlockedRunner(_default_answers())
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    approved = midweek.approve(proposed, proposed.targets)
    with pytest.raises(RefusedError, match="transaction block"):
        midweek.execute(runner, approved)
    build_index = runner.statements.index(midweek.CREATE_INDEX_SQL)
    assert not any("EXPLAIN" in s for s in runner.statements[build_index + 1 :])


def test_execute_refuses_unless_the_live_execute_variable_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The gate lives inside `execute`, so the CLI, the runbook and the live suite all
    cross it. Without it, a maintainer path builds an index on Aurora unannounced."""
    monkeypatch.delenv(midweek.LIVE_EXECUTE_ENV, raising=False)
    runner = _BuildRunner(_default_answers())
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    approved = midweek.approve(proposed, proposed.targets)
    with pytest.raises(RefusedError, match=midweek.LIVE_EXECUTE_ENV):
        midweek.execute(runner, approved)
    assert midweek.CREATE_INDEX_SQL not in runner.statements

    for value in ("0", "no", "", "  "):
        monkeypatch.setenv(midweek.LIVE_EXECUTE_ENV, value)
        with pytest.raises(RefusedError, match=midweek.LIVE_EXECUTE_ENV):
            midweek.execute(runner, approved)
    for value in ("1", "true", "YES", "True"):
        monkeypatch.setenv(midweek.LIVE_EXECUTE_ENV, value)
        assert midweek.execute(_BuildRunner(_default_answers()), approved).complete


def test_a_wrong_approved_set_is_refused_by_name_with_the_variable_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The teaching refusals keep priority over the mutation gate.

    A run that approved the distractor table must be told which relation the evidence
    implicates, not that the machine was never allowed to build anything. `verify` is
    read-only, so answering the question costs nothing on a cluster that may not mutate.
    """
    monkeypatch.delenv(midweek.LIVE_EXECUTE_ENV, raising=False)
    runner = _BuildRunner(_default_answers())
    proposed = midweek.propose(_ready_runner(), "A")
    assert proposed is not None
    distractor = midweek.tempting_target(proposed)
    assert distractor is not None
    approved = midweek.approve(proposed, [distractor])
    with pytest.raises(RefusedError, match="is not the proposed set"):
        midweek.execute(runner, approved)
    assert midweek.CREATE_INDEX_SQL not in runner.statements


def test_a_population_matching_no_profile_is_refused_rather_than_guessed() -> None:
    runner = _ready_runner(**{"count(*) AS n FROM agenteats.order_items": [{"n": 12345}]})
    with pytest.raises(RefusedError, match="matches no scale profile"):
        midweek.inject(runner, "A")


def test_reset_drops_the_calibration_index() -> None:
    from aurora_pg_scenarios.agenteats.scenario_state import maintenance_statements

    assert midweek.DROP_INDEX_SQL in maintenance_statements()


def test_the_storefront_promotion_checkout_runs_the_stock_check() -> None:
    from aurora_pg_scenarios.agenteats import journey

    assert journey.PROMO_CAP_SQL == midweek.LOOKUP_SQL
