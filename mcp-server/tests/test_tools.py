"""Tests for the diagnostic and remediation tools.

Every tool is exercised through a fake executor, so no database or AWS access
is needed. Where a tool composes SQL, we assert on the statements it issued and
confirm they all pass the allowlist (the same guard the real server enforces).
"""

import pgparse
import pytest
from aurora_pg_guardrails import (
    GuardedExecutor,
    RecordingExecutor,
    is_allowed,
    queued_executor,
    tools,
)
from aurora_pg_guardrails.validation import InvalidIdentifierError
from workshop_repository import require_workshop_repository


def _guarded(inner):
    """Wrap a recording executor in the real allowlist chokepoint."""
    return GuardedExecutor(inner), inner


# ---------------------------------------------------------------------------
# Read-only diagnostics
# ---------------------------------------------------------------------------


class TestGetVacuumStatus:
    def test_shape_and_summary(self):
        ex = queued_executor(
            [
                [  # tables
                    {"table_name": "orders", "dead_tuple_ratio": 42.0, "n_dead_tup": 5000},
                    {"table_name": "lookup", "dead_tuple_ratio": 1.0, "n_dead_tup": 3},
                ],
                [{"datname": "app", "pct_toward_wraparound": 80.0}],  # wraparound
                [{"name": "autovacuum", "setting": "on"}],  # settings
            ]
        )
        result = tools.get_vacuum_status(ex)
        assert result["summary"]["tables_with_high_bloat"] == 1
        assert result["summary"]["wraparound_risk"] == "HIGH"
        assert len(result["tables"]) == 2
        assert result["autovacuum_settings"][0]["name"] == "autovacuum"

    def test_low_risk_when_below_thresholds(self):
        ex = queued_executor(
            [
                [{"table_name": "t", "dead_tuple_ratio": 5.0}],
                [{"pct_toward_wraparound": 10.0}],
                [],
            ]
        )
        result = tools.get_vacuum_status(ex)
        assert result["summary"]["tables_with_high_bloat"] == 0
        assert result["summary"]["wraparound_risk"] == "LOW"

    def test_all_statements_allowlisted(self):
        guard, inner = _guarded(queued_executor([[], [], []]))
        tools.get_vacuum_status(guard)
        assert len(inner.executed) == 3
        assert all(is_allowed(s) for s in inner.executed)


class TestGetIndexUsage:
    def test_shape_and_per_table_index_definitions(self):
        ex = queued_executor(
            [
                [{"index_name": "idx_unused"}],
                [{"schemaname": "agenteats", "table_name": "order_items", "seq_scan": 4210}],
                [{"index1": "a", "index2": "b"}],
                [
                    {
                        "index_name": "order_items_order_idx",
                        "idx_scan": 0,
                        "is_valid": True,
                        "definition": (
                            "CREATE INDEX order_items_order_idx ON agenteats.order_items "
                            "USING btree (order_id)"
                        ),
                    },
                    {
                        "index_name": "order_items_pkey",
                        "idx_scan": 12,
                        "is_valid": True,
                        "definition": (
                            "CREATE UNIQUE INDEX order_items_pkey ON agenteats.order_items "
                            "USING btree (order_item_id)"
                        ),
                    },
                ],
            ]
        )
        result = tools.get_index_usage(ex)
        assert result["unused_indexes"][0]["index_name"] == "idx_unused"
        flagged = result["tables_needing_indexes"][0]
        assert flagged["table_name"] == "order_items"
        assert flagged["indexes"] == [
            {
                "index_name": "order_items_order_idx",
                "columns": ["order_id"],
                "idx_scan": 0,
                "is_valid": True,
            },
            {
                "index_name": "order_items_pkey",
                "columns": ["order_item_id"],
                "idx_scan": 12,
                "is_valid": True,
            },
        ]
        assert result["duplicate_indexes"][0]["index1"] == "a"

    def test_a_table_with_a_secondary_index_is_still_flagged(self):
        guard, inner = _guarded(queued_executor([[], [], [], []]))
        tools.get_index_usage(guard)
        assert "NOT EXISTS" not in inner.executed[1]
        assert "seq_scan > 3" in inner.executed[1]
        assert all(is_allowed(s) for s in inner.executed)

    def test_index_columns_reads_the_leading_columns_in_order(self):
        assert tools.index_columns("CREATE INDEX x ON t USING btree (sku, qty)") == ["sku", "qty"]
        assert tools.index_columns("CREATE UNIQUE INDEX p ON t USING btree (id)") == ["id"]
        assert tools.index_columns("CREATE INDEX x ON t USING btree (lower(sku))") == ["lower(sku)"]
        assert tools.index_columns("CREATE INDEX i ON s.t USING btree (sku) INCLUDE (qty)") == [
            "sku"
        ]
        assert tools.index_columns("CREATE INDEX i ON s.t USING btree (sku) WHERE (qty > 0)") == [
            "sku"
        ]
        assert tools.index_columns(
            "CREATE INDEX reservations_critical_idx ON "
            "agenteats.inventory_reservations USING btree (critical) WHERE (critical)"
        ) == ["critical"]
        assert tools.index_columns("CREATE INDEX i ON s.t USING btree (sku DESC NULLS LAST)") == [
            "sku"
        ]
        assert tools.index_columns("CREATE INDEX i ON s.t USING btree (lower(sku) DESC, qty)") == [
            "lower(sku)",
            "qty",
        ]
        assert tools.index_columns("no parentheses here") == []


class TestGetTableStatsIndexes:
    def test_table_stats_lists_the_tables_indexes(self):
        ex = queued_executor(
            [
                [
                    {
                        "schemaname": "agenteats",
                        "table_name": "order_items",
                        "seq_scan": 4210,
                        "idx_scan": 12,
                    }
                ],
                [{"attname": "sku"}],
                [
                    {
                        "index_name": "order_items_order_idx",
                        "idx_scan": 0,
                        "is_valid": True,
                        "definition": (
                            "CREATE INDEX order_items_order_idx ON agenteats.order_items "
                            "USING btree (order_id)"
                        ),
                    }
                ],
            ]
        )
        result = tools.get_table_stats(ex, "agenteats.order_items")
        assert result["indexes"] == [
            {
                "index_name": "order_items_order_idx",
                "columns": ["order_id"],
                "idx_scan": 0,
                "is_valid": True,
            }
        ]
        assert result["summary"]["index_count"] == 1


class TestGetInvalidIndexes:
    def test_reports_covered_parent_with_attached_dependencies(self):
        ex = RecordingExecutor(
            default_rows=[
                {
                    "table_name": "events",
                    "index_name": "idx_events_created_at",
                    "indisvalid": False,
                    "on_partitioned_parent": True,
                    "partition_count": 3,
                    "children_with_matching_local_index": 3,
                    "attached_child_index_count": 2,
                    "unattached_matching_indexes": "events_p2_created_at_idx",
                }
            ]
        )
        result = tools.get_invalid_indexes(ex)
        assert result["summary"]["total_invalid"] == 1
        assert result["summary"]["on_partitioned_parents"] == 1
        assert result["summary"]["fully_covered_partitioned_parents"] == 1
        assert result["summary"]["parents_with_attached_child_indexes"] == 1
        assert "attached" in result["drop_warning"].lower()
        assert "independent" in result["drop_warning"].lower()

    def test_partial_child_coverage_is_not_fully_covered(self):
        ex = RecordingExecutor(
            default_rows=[
                {
                    "table_name": "events",
                    "index_name": "idx_events_created_at",
                    "indisvalid": False,
                    "on_partitioned_parent": True,
                    "partition_count": 3,
                    "children_with_matching_local_index": 1,
                    "attached_child_index_count": 0,
                }
            ]
        )
        result = tools.get_invalid_indexes(ex)
        assert result["summary"]["on_partitioned_parents"] == 1
        assert result["summary"]["fully_covered_partitioned_parents"] == 0
        assert result["summary"]["parents_with_attached_child_indexes"] == 0

    def test_statement_allowlisted(self):
        guard, inner = _guarded(RecordingExecutor())
        tools.get_invalid_indexes(guard)
        assert len(inner.executed) == 1
        assert is_allowed(inner.executed[0]), inner.executed[0]


class TestGetFkIndexGaps:
    def test_shape_and_summary(self):
        ex = RecordingExecutor(
            default_rows=[
                {
                    "table_name": "orders",
                    "constraint_name": "fk_orders_customer",
                    "fk_columns": "customer_id",
                    "n_live_tup": 10000,
                }
            ]
        )
        result = tools.get_fk_index_gaps(ex)
        assert result["foreign_key_index_gaps"][0]["fk_columns"] == "customer_id"
        assert result["summary"]["gaps"] == 1
        assert result["summary"]["large_table_gaps"] == 1

    def test_statement_allowlisted(self):
        guard, inner = _guarded(RecordingExecutor())
        tools.get_fk_index_gaps(guard)
        assert len(inner.executed) == 1
        assert is_allowed(inner.executed[0])


class TestGetLockInfo:
    def test_counts_and_idle_txns(self):
        ex = queued_executor(
            [
                [  # blocking chains
                    {"blocked_pid": 10, "blocking_pid": 20},
                ],
                [  # idle-in-transaction — the vacuum-blocked signal
                    {
                        "pid": 20,
                        "backend_xmin": 12345,
                        "backend_xmin_age": 900,
                        "idle_seconds": 600,
                    },
                ],
            ]
        )
        result = tools.get_lock_info(ex)
        assert result["total_blocked_sessions"] == 1
        assert result["total_idle_in_transaction"] == 1
        assert result["idle_in_transaction_sessions"][0]["backend_xmin"] == 12345
        assert result["idle_in_transaction_sessions"][0]["backend_xmin_age"] == 900

    def test_all_statements_allowlisted(self):
        guard, inner = _guarded(queued_executor([[], []]))
        tools.get_lock_info(guard)
        assert len(inner.executed) == 2
        assert all(is_allowed(s) for s in inner.executed)


class TestGetSlowQueries:
    def test_shape_and_numeric_coercion(self):
        ex = RecordingExecutor(default_rows=[{"query": "SELECT ...", "mean_exec_time_ms": 2500.0}])
        result = tools.get_slow_queries(ex, min_avg_time_ms="1500", limit="5")
        assert result["source"] == "pg_stat_statements"
        assert result["min_avg_time_ms"] == 1500.0
        # The composed statement must be a fixed, allowlisted read.
        assert len(ex.executed) == 1
        sql = ex.executed[0]
        assert "pg_stat_statements" in sql
        assert "1500.0" in sql and "LIMIT 5" in sql

    def test_bad_limit_defaults(self):
        ex = RecordingExecutor()
        tools.get_slow_queries(ex, limit=0)
        assert "LIMIT 10" in ex.executed[0]

    def test_limit_is_capped_and_threshold_must_be_finite(self):
        ex = RecordingExecutor()
        tools.get_slow_queries(ex, limit=100000)
        assert "LIMIT 100" in ex.executed[0]
        with pytest.raises(ValueError):
            tools.get_slow_queries(ex, min_avg_time_ms=float("nan"))

    def test_statement_allowlisted(self):
        guard, inner = _guarded(RecordingExecutor())
        tools.get_slow_queries(guard)
        assert is_allowed(inner.executed[0])


class TestGetTableStats:
    def test_shape(self):
        ex = queued_executor(
            [
                [{"table_name": "shipments", "n_mod_since_analyze": 4000}],
                [{"attname": "status", "most_common_vals": "{delivered}"}],
            ]
        )
        result = tools.get_table_stats(ex, "shipments")
        assert result["summary"]["found"] is True
        assert result["summary"]["columns_with_stats"] == 1
        assert result["summary"]["n_mod_since_analyze"] == 4000

    def test_all_statements_allowlisted(self):
        guard, inner = _guarded(queued_executor([[], [], []]))
        tools.get_table_stats(guard, "shipments")
        assert len(inner.executed) == 3
        assert all(is_allowed(s) for s in inner.executed), inner.executed

    def test_rejects_bad_table(self):
        ex = RecordingExecutor()
        with pytest.raises(InvalidIdentifierError):
            tools.get_table_stats(ex, "orders; DROP TABLE x")
        assert ex.executed == []


class TestExplainQueryPlan:
    def test_shape_and_escaping(self):
        ex = RecordingExecutor(default_rows=[{"QUERY PLAN": [{"Plan": {"Node Type": "Seq Scan"}}]}])
        result = tools.explain_query_plan(
            ex,
            "shipments",
            "status",
            "pending",
            limit=50,
        )
        assert result["action"] == "explain_query_plan"
        assert "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)" in result["sql_executed"]
        assert "WHERE status = E'pending'" in result["sql_executed"]
        assert "LIMIT 50" in result["sql_executed"]
        assert result["plan"][0]["QUERY PLAN"][0]["Plan"]["Node Type"] == "Seq Scan"

    def test_all_statements_allowlisted(self):
        guard, inner = _guarded(RecordingExecutor())
        tools.explain_query_plan(guard, "shipments", "status", "pending")
        assert len(inner.executed) == 1
        assert is_allowed(inner.executed[0]), inner.executed[0]

    def test_rejects_bad_identifier(self):
        ex = RecordingExecutor()
        with pytest.raises(InvalidIdentifierError):
            tools.explain_query_plan(ex, "orders", "status; DROP TABLE x", "pending")
        assert ex.executed == []

    @pytest.mark.parametrize(
        "value", ["it's", "C:\\orders\\", "x\\' OR true", "\\'\\\\''", "50% off", "é"]
    )
    def test_the_guard_parses_exactly_the_value_given(self, value):
        guard, inner = _guarded(RecordingExecutor())
        tools.explain_query_plan(guard, "shipments", "status", value)
        (sql,) = inner.executed
        (statement,) = pgparse.parse(sql)
        assert _string_constants(statement) == [value]

    def test_a_nul_character_is_refused_before_any_sql(self):
        ex = RecordingExecutor()
        with pytest.raises(ValueError, match="NUL"):
            tools.explain_query_plan(ex, "shipments", "status", "a\x00b")
        assert ex.executed == []


def _string_constants(node: object) -> list[str]:
    """Every string constant in a parse tree, in order."""
    if isinstance(node, dict):
        constant = node.get("A_Const")
        if isinstance(constant, dict) and isinstance(constant.get("sval"), dict):
            return [constant["sval"]["sval"]]
        return [found for child in node.values() for found in _string_constants(child)]
    if isinstance(node, list):
        return [found for child in node for found in _string_constants(child)]
    return []


# ---------------------------------------------------------------------------
# Mutations
# ---------------------------------------------------------------------------


class TestCreateIndex:
    def _happy_executor(self):
        # table check, column check, name check, CREATE, verify, ANALYZE
        return queued_executor(
            [
                [{"relkind": "r"}],
                [{"attname": "customer_id"}],
                [],
                [],
                [{"indexname": "idx_orders_customer_id", "indexdef": "CREATE INDEX ..."}],
                [],
            ]
        )

    def test_happy_path_uses_concurrently_and_returns_rollback(self):
        ex = self._happy_executor()
        result = tools.create_index(ex, "orders", "customer_id")
        assert result["executed"] is True
        assert result["index_name"] == "idx_orders_customer_id"
        assert "CONCURRENTLY" in result["sql_executed"]
        assert result["rollback_command"].startswith("DROP INDEX CONCURRENTLY")
        assert result["verification"][0]["indexname"] == "idx_orders_customer_id"

    def test_all_statements_allowlisted(self):
        guard, inner = _guarded(self._happy_executor())
        tools.create_index(guard, "orders", "customer_id")
        assert all(is_allowed(s) for s in inner.executed), inner.executed

    def test_preflight_missing_table(self):
        ex = queued_executor([[]])  # table check returns nothing
        result = tools.create_index(ex, "ghost", "id")
        assert result["executed"] is False
        assert result["preflight_failed"] is True
        assert "does not exist" in result["error"]

    def test_preflight_missing_column(self):
        ex = queued_executor(
            [
                [{"relkind": "r"}],
                [],  # column check returns nothing → column missing
            ]
        )
        result = tools.create_index(ex, "orders", "nope")
        assert result["preflight_failed"] is True
        assert "not found" in result["error"]

    def test_rejects_bad_table_before_touching_executor(self):
        ex = RecordingExecutor()
        with pytest.raises(InvalidIdentifierError):
            tools.create_index(ex, "orders; DROP TABLE x", "id")
        assert ex.executed == []

    def test_rejects_bad_column_before_touching_executor(self):
        ex = RecordingExecutor()
        with pytest.raises(InvalidIdentifierError):
            tools.create_index(ex, "orders", "id); DROP TABLE x --")
        assert ex.executed == []

    def test_unique_index(self):
        ex = queued_executor(
            [
                [{"relkind": "r"}],
                [{"attname": "id"}],
                [],
                [],
                [{"indexname": "idx_orders_id"}],
                [],
            ]
        )
        result = tools.create_index(ex, "orders", "id", unique=True)
        assert result["sql_executed"].startswith("CREATE UNIQUE INDEX CONCURRENTLY")

    def test_rejects_unknown_access_method_and_non_btree_unique(self):
        ex = RecordingExecutor()
        with pytest.raises(InvalidIdentifierError):
            tools.create_index(ex, "orders", "id", index_type="custom_am")
        with pytest.raises(ValueError):
            tools.create_index(ex, "orders", "id", index_type="gin", unique=True)
        assert ex.executed == []

    def test_schema_qualified_rollback_and_verification(self):
        ex = queued_executor(
            [
                [{"relkind": "r"}],
                [{"attname": "customer_id"}],
                [],
                [],
                [{"indexname": "idx_orders_customer_id"}],
                [],
            ]
        )
        result = tools.create_index(ex, "tenant.orders", "customer_id")
        assert result["rollback_command"].startswith(
            "DROP INDEX CONCURRENTLY IF EXISTS tenant.idx_orders_customer_id"
        )

    def test_matching_existing_index_is_a_safe_noop_without_rollback(self):
        existing = {
            "object_relkind": "i",
            "table_schema": "public",
            "table_name": "orders",
            "indisvalid": True,
            "indisready": True,
            "indisunique": False,
            "index_type": "btree",
            "index_columns": "customer_id",
            "is_partial": False,
            "has_expressions": False,
            "indexdef": (
                "CREATE INDEX idx_orders_customer_id ON public.orders USING btree (customer_id)"
            ),
        }
        ex = queued_executor(
            [
                [{"relkind": "r"}],
                [{"attname": "customer_id"}],
                [existing],
            ]
        )
        result = tools.create_index(ex, "orders", "customer_id")
        assert result["executed"] is False
        assert result["already_exists"] is True
        assert result["rollback_command"] is None
        assert len(ex.executed) == 3
        assert not any(sql.startswith("CREATE INDEX") for sql in ex.executed)

    def test_index_name_collision_fails_before_ddl(self):
        collision = {
            "object_relkind": "i",
            "table_schema": "public",
            "table_name": "other_table",
            "indisvalid": True,
            "indisready": True,
            "indisunique": False,
            "index_type": "btree",
            "index_columns": "customer_id",
            "is_partial": False,
            "has_expressions": False,
            "indexdef": ("CREATE INDEX idx_orders_customer_id ON public.other_table (customer_id)"),
        }
        ex = queued_executor(
            [
                [{"relkind": "r"}],
                [{"attname": "customer_id"}],
                [collision],
            ]
        )
        result = tools.create_index(ex, "orders", "customer_id")
        assert result["executed"] is False
        assert result["preflight_failed"] is True
        assert "does not match" in result["error"]
        assert not any(sql.startswith("CREATE INDEX") for sql in ex.executed)


class TestRunVacuum:
    def _executor(self):
        # pre-state, the VACUUM itself, post-state
        return queued_executor(
            [
                [{"n_dead_tup": 5000, "n_live_tup": 10000}],
                [],
                [{"n_dead_tup": 0, "n_live_tup": 10000}],
            ]
        )

    def test_analyze_default(self):
        ex = self._executor()
        result = tools.run_vacuum(ex, "orders")
        assert result["sql_executed"] == "VACUUM ANALYZE orders"
        assert result["pre_state"][0]["n_dead_tup"] == 5000
        assert result["post_state"][0]["n_dead_tup"] == 0

    def test_analyze_only_uses_plain_analyze(self):
        ex = self._executor()
        result = tools.run_vacuum(ex, "orders", vacuum_type="ANALYZE_ONLY")
        assert result["executed"] is True
        assert result["sql_executed"] == "ANALYZE orders"

    def test_full_is_rejected(self):
        ex = RecordingExecutor()
        with pytest.raises(InvalidIdentifierError):
            tools.run_vacuum(ex, "orders", vacuum_type="full")
        assert ex.executed == []

    def test_all_statements_allowlisted(self):
        guard, inner = _guarded(self._executor())
        tools.run_vacuum(guard, "orders")
        assert all(is_allowed(s) for s in inner.executed), inner.executed

    def test_rejects_bad_table(self):
        ex = RecordingExecutor()
        with pytest.raises(InvalidIdentifierError):
            tools.run_vacuum(ex, "orders; DROP TABLE x")
        assert ex.executed == []

    def test_rejects_bad_vacuum_type(self):
        ex = RecordingExecutor()
        with pytest.raises(InvalidIdentifierError):
            tools.run_vacuum(ex, "orders", vacuum_type="DROP")
        assert ex.executed == []


# ---------------------------------------------------------------------------
# Escalation-only
# ---------------------------------------------------------------------------


class TestRecommendTerminateBackend:
    TARGET = {
        "pid": 4242,
        "usename": "agenteats_checkout",
        "application_name": "checkout:checkout-2026.08.3:req-a",
        "client_addr": "10.20.2.15",
        "backend_type": "client backend",
        "state": "idle in transaction",
        "wait_event_type": "Client",
        "wait_event": "ClientRead",
        "backend_xmin": "998",
        "backend_xid": "999",
        "backend_start": "2026-08-29 09:00:00+00",
        "xact_start": "2026-08-29 09:59:00+00",
        "state_change": "2026-08-29 10:00:00+00",
    }

    def test_returns_recommendation_never_executes(self):
        ex = RecordingExecutor(default_rows=[self.TARGET])
        result = tools.recommend_terminate_backend(ex, 4242, reason="pins vacuum horizon")
        assert result["found"] is True
        assert result["requires_human_approval"] is True
        assert result["executed"] is False
        assert "recommended_command" not in result
        assert result["approval_target"] == {
            "semantic_identity": "checkout:checkout-2026.08.3:req-a",
            "observed_pid": 4242,
            "role": "agenteats_checkout",
            "incarnation": {
                "backend_start": "2026-08-29 09:00:00+00",
                "xact_start": "2026-08-29 09:59:00+00",
                "backend_xid": "999",
                "state_change": "2026-08-29 10:00:00+00",
            },
        }
        assert "re-resolve" in " ".join(result["required_preflight"])
        # Exactly one statement ran, and it was a read — never the terminate.
        assert len(ex.executed) == 1
        assert "pg_stat_activity" in ex.executed[0]
        assert "pg_terminate_backend" not in ex.executed[0]

    def test_only_issues_allowlisted_read(self):
        guard, inner = _guarded(RecordingExecutor(default_rows=[self.TARGET]))
        tools.recommend_terminate_backend(guard, 1)
        assert is_allowed(inner.executed[0])

    def test_missing_pid(self):
        ex = RecordingExecutor(default_rows=[])
        result = tools.recommend_terminate_backend(ex, 4242)
        assert result["found"] is False

    def test_non_integer_pid_rejected(self):
        ex = RecordingExecutor()
        with pytest.raises(ValueError):
            tools.recommend_terminate_backend(ex, "not-a-pid")
        assert ex.executed == []

    @pytest.mark.parametrize("pid", [0, -1, 2_147_483_648, True])
    def test_out_of_range_pid_rejected(self, pid):
        ex = RecordingExecutor()
        with pytest.raises(ValueError):
            tools.recommend_terminate_backend(ex, pid)
        assert ex.executed == []

    @pytest.mark.parametrize(
        "missing",
        [
            "application_name",
            "usename",
            "backend_start",
            "xact_start",
            "backend_xid",
            "state_change",
        ],
    )
    def test_incomplete_identity_or_incarnation_is_not_recommended(self, missing):
        row = dict(self.TARGET)
        row[missing] = None
        ex = RecordingExecutor(default_rows=[row])
        result = tools.recommend_terminate_backend(ex, 4242)
        assert result["found"] is True
        assert result["proposal_ready"] is False
        assert result["requires_human_approval"] is False
        assert missing in result["refusal"]
        assert "recommended_command" not in result


# ---------------------------------------------------------------------------
# Incident-evidence diagnostics (docs/02 — Dinner Rush and Super Bowl arcs)
# ---------------------------------------------------------------------------


class TestGetSessionCensus:
    def test_shape_and_summary(self):
        ex = queued_executor(
            [
                [
                    {
                        "state": "idle in transaction",
                        "wait_event_type": "Client",
                        "wait_event": "ClientRead",
                        "sessions": 63,
                        "max_state_seconds": 501,
                    },
                    {
                        "state": "active",
                        "wait_event_type": "Lock",
                        "wait_event": "transactionid",
                        "sessions": 184,
                        "max_state_seconds": 130,
                    },
                    {
                        "state": "active",
                        "wait_event_type": None,
                        "wait_event": None,
                        "sessions": 12,
                        "max_state_seconds": 1,
                    },
                ]
            ]
        )
        result = tools.get_session_census(ex)
        assert result["census"][0]["sessions"] == 63
        assert result["summary"]["total_sessions"] == 259
        assert result["summary"]["idle_in_transaction"] == 63
        assert result["summary"]["top_wait_event"] == "Lock:transactionid"

    def test_no_wait_events_yields_no_top_wait(self):
        ex = queued_executor(
            [[{"state": "active", "wait_event_type": None, "wait_event": None, "sessions": 4}]]
        )
        result = tools.get_session_census(ex)
        assert result["summary"]["top_wait_event"] is None

    def test_all_statements_allowlisted(self):
        guard, inner = _guarded(queued_executor([[]]))
        tools.get_session_census(guard)
        assert len(inner.executed) == 1
        assert all(is_allowed(s) for s in inner.executed)


class TestGetRelationLockCensus:
    def test_shape_and_summary(self):
        ex = queued_executor(
            [
                [
                    {
                        "pid": 4021,
                        "relation": "payments",
                        "mode": "RowExclusiveLock",
                        "sessions_blocked": 61,
                    },
                    {
                        "pid": 4187,
                        "relation": "payments",
                        "mode": "RowExclusiveLock",
                        "sessions_blocked": 74,
                    },
                    {
                        "pid": 4203,
                        "relation": "payments",
                        "mode": "RowExclusiveLock",
                        "sessions_blocked": 49,
                    },
                ]
            ]
        )
        result = tools.get_relation_lock_census(ex, "payments")
        assert result["relation"] == "payments"
        assert [h["pid"] for h in result["lock_holders"]] == [4021, 4187, 4203]
        assert result["summary"]["lock_holders"] == 3
        assert result["summary"]["total_sessions_blocked"] == 184

    def test_uses_pg_blocking_pids_and_the_relation_name(self):
        ex = RecordingExecutor()
        tools.get_relation_lock_census(ex, "payments")
        assert len(ex.executed) == 1
        sql = ex.executed[0]
        assert "pg_blocking_pids" in sql
        assert "GROUP BY holder.pid" in sql, "one row per session, however many modes it holds"
        assert "pg_locks" in sql and "pg_stat_activity" in sql and "pg_class" in sql
        assert "'payments'" in sql

    def test_rejects_bad_identifier_before_touching_executor(self):
        ex = RecordingExecutor()
        with pytest.raises(InvalidIdentifierError):
            tools.get_relation_lock_census(ex, "payments; DROP TABLE x")
        assert ex.executed == []

    def test_all_statements_allowlisted(self):
        guard, inner = _guarded(RecordingExecutor())
        tools.get_relation_lock_census(guard, "payments")
        assert all(is_allowed(s) for s in inner.executed)


class TestGetReplicationSlotStatus:
    def test_shape_and_summary(self):
        ex = queued_executor(
            [
                [
                    {"slot_name": "cdc_slot", "active": False, "catalog_xmin_age": 1_250_000},
                    {"slot_name": "replica_a", "active": True, "catalog_xmin_age": 40},
                ]
            ]
        )
        result = tools.get_replication_slot_status(ex)
        assert result["slots"][0]["slot_name"] == "cdc_slot"
        assert result["summary"]["slots"] == 2
        assert result["summary"]["inactive_slots"] == 1
        assert result["summary"]["max_catalog_xmin_age"] == 1_250_000

    def test_all_statements_allowlisted(self):
        guard, inner = _guarded(queued_executor([[]]))
        tools.get_replication_slot_status(guard)
        assert len(inner.executed) == 1
        assert all(is_allowed(s) for s in inner.executed)


class TestGetIndexBuildProgress:
    def test_shape_and_summary(self):
        ex = queued_executor(
            [
                [
                    {
                        "pid": 9001,
                        "phase": "waiting for old snapshots",
                        "index_name": "idx_orders_customer",
                        "indisvalid": False,
                        "blocks_pct": 100.0,
                        "current_locker_pid": 4187,
                    },
                    {
                        "pid": 9002,
                        "phase": "building index: scanning table",
                        "index_name": "idx_events_ts",
                        "indisvalid": False,
                        "blocks_pct": 40.0,
                        "current_locker_pid": None,
                    },
                ]
            ]
        )
        result = tools.get_index_build_progress(ex)
        assert result["builds"][0]["pid"] == 9001
        assert result["summary"]["builds_in_progress"] == 2
        assert result["summary"]["waiting_on_snapshots_or_lockers"] == 1

    def test_joins_progress_view_to_index_validity(self):
        ex = RecordingExecutor()
        tools.get_index_build_progress(ex)
        assert len(ex.executed) == 1
        sql = ex.executed[0]
        assert "pg_stat_progress_create_index" in sql
        assert "indisvalid" in sql

    def test_all_statements_allowlisted(self):
        guard, inner = _guarded(queued_executor([[]]))
        tools.get_index_build_progress(guard)
        assert all(is_allowed(s) for s in inner.executed)


def test_no_tool_returns_a_bare_interval() -> None:
    """The RDS Data API cannot serialise an INTERVAL, and the failure is invisible until it matters.

    `get_lock_info` selected ``now() - query_start`` as a column. That column only has a value when a
    blocking chain exists, so the tool passed every test against an idle cluster and raised
    ``UnsupportedResultException: The result contains the unsupported data type INTERVAL`` the first
    time a live agent needed it - during a connection storm, on the one read the lane depends on.

    Subtraction of two timestamps yields an interval, so every such expression that reaches a result
    column has to be cast: ``::text`` to show it, or ``extract(epoch from ...)`` to measure it.
    """
    import inspect
    import re

    from aurora_pg_guardrails import tools

    source = inspect.getsource(tools)
    offenders = []
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith("--") or " AS " not in stripped.upper():
            continue
        # A timestamp subtraction that is neither cast to text nor wrapped in extract().
        if not re.search(r"\b(now\(\)|clock_timestamp\(\))\s*-", stripped):
            continue
        if "::text" in stripped or "extract(" in stripped.lower():
            continue
        offenders.append(stripped[:120])
    assert not offenders, (
        "these result columns return a bare INTERVAL, which the Data API cannot serialise: "
        f"{offenders}"
    )


class TestTheAdvisorySpecialistCannotWrite:
    """Read-only enforced at the seam, not by which tools happen to exist.

    The allowlist has to permit VACUUM/ANALYZE, CREATE INDEX and the exact identity-bound
    termination template, because the Executor runs those through the same chokepoint after a
    human approves them. So "the specialist cannot write" was true only because its tool inventory
    exposed no write - a property of an inventory, and one that stops holding the first time anyone
    adds a raw-SQL tool.
    """

    def _advisory(self):
        from aurora_pg_guardrails.executor import GuardedExecutor, ReadOnlyExecutor

        class Inner:
            def __init__(self):
                self.ran = []

            def run(self, sql):
                self.ran.append(sql)
                return [{"ok": 1}]

        inner = Inner()
        return ReadOnlyExecutor(GuardedExecutor(inner)), inner

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT 1",
            "SELECT * FROM pg_stat_activity",
            "EXPLAIN SELECT 1",
            # The one place ANALYZE appears in a read-only investigation, and it must keep working:
            # a plan with real row counts is the evidence half of every one of these lanes.
            "EXPLAIN (ANALYZE, BUFFERS) SELECT 1",
        ],
    )
    def test_investigation_still_works(self, sql):
        advisory, inner = self._advisory()
        advisory.run(sql)
        assert inner.ran == [sql]

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT pg_terminate_backend(12345)",
            "SELECT pg_cancel_backend(12345)",
            "ANALYZE agenteats.cart_items",
            "VACUUM agenteats.cart_items",
            "VACUUM (ANALYZE) agenteats.cart_items",
            "CREATE INDEX CONCURRENTLY idx ON agenteats.orders (placed_at)",
            "REINDEX INDEX idx",
            "DROP INDEX idx",
            "ALTER TABLE agenteats.orders ADD COLUMN x int",
            "SET statement_timeout = 8000",
        ],
    )
    def test_every_state_change_is_refused_and_never_reaches_the_database(self, sql):
        from aurora_pg_guardrails.executor import SqlBlockedError

        advisory, inner = self._advisory()
        with pytest.raises(SqlBlockedError):
            advisory.run(sql)
        assert inner.ran == [], "nothing may reach the database"

    def test_the_shapes_the_allowlist_permits_are_exactly_what_this_adds(self):
        """Proves the gap this closes rather than asserting it.

        Each identity-bound or bounded mutation shape passes the allowlist - it has to, for the
        Executor - and is refused in advisory mode.
        """
        from aurora_pg_guardrails.executor import GuardedExecutor, SqlBlockedError

        class Inner:
            def run(self, sql):
                return []

        guarded = GuardedExecutor(Inner())
        advisory, _ = self._advisory()
        for sql in (
            (
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE pid = 12345 "
                "AND application_name = 'checkout:checkout-2026.08.3:req-a' "
                "AND usename = 'agenteats_checkout' "
                "AND state = 'idle in transaction' "
                "AND wait_event_type = 'Client' "
                "AND wait_event = 'ClientRead' "
                "AND backend_start = TIMESTAMPTZ '2026-08-29 09:00:00+00' "
                "AND xact_start = TIMESTAMPTZ '2026-08-29 09:59:00+00' "
                "AND backend_xid::text = '42' "
                "AND state_change = TIMESTAMPTZ '2026-08-29 10:00:00+00'"
            ),
            "ANALYZE agenteats.cart_items",
            "CREATE INDEX CONCURRENTLY idx ON agenteats.orders (placed_at)",
        ):
            guarded.run(sql)  # permitted at the chokepoint, for the Executor
            with pytest.raises(SqlBlockedError):
                advisory.run(sql)

    def test_cancel_is_not_treated_more_harshly_than_terminate(self):
        """A policy that refuses the gentler action and permits the harsher one is backwards.

        The main allowlist blocks ``pg_cancel_backend`` while permitting ``pg_terminate_backend``.
        In advisory mode both are refused, and both belong to the Executor's explicit operation set.
        """
        from aurora_pg_guardrails.allowlist import read_only_block_reason

        cancel = read_only_block_reason("SELECT pg_cancel_backend(1)")
        terminate = read_only_block_reason("SELECT pg_terminate_backend(1)")
        assert cancel and terminate
        assert cancel == terminate, "the same reason, so neither is privileged over the other"


def test_the_evaluated_agent_gets_the_advisory_executor() -> None:
    """A run that could change the database it is diagnosing is not an evaluation of advice."""
    import inspect

    require_workshop_repository()
    from workshop_backend import live_run
    from workshop_backend.agent_service import AgentService

    assert "_build_advisory_executor" in inspect.getsource(live_run.run_once)
    assert "ReadOnlyExecutor" in inspect.getsource(live_run.run_once)
    assert "_build_advisory_executor" in inspect.getsource(AgentService)
