"""Tests for input validators and the GuardedExecutor chokepoint."""

import pytest
from aurora_pg_guardrails import (
    GuardedExecutor,
    RecordingExecutor,
    SqlBlockedError,
)
from aurora_pg_guardrails.validation import (
    InvalidIdentifierError,
    is_non_transactional,
    validate_column_list,
    validate_identifier,
    validate_index_type,
    validate_vacuum_type,
)


class TestValidateIdentifier:
    @pytest.mark.parametrize("name", ["orders", "public.orders", "_x", "col$1", "a1_b2"])
    def test_valid(self, name):
        assert validate_identifier(name, qualified=True) == name

    @pytest.mark.parametrize(
        "name",
        [
            "orders; DROP TABLE x",
            "public.orders.extra",  # two dots — not a simple schema.table
            "1abc",  # leading digit
            "has space",
            'quo"te',
            "",
            "orders\n",
            "public.orders\n",
        ],
    )
    def test_invalid(self, name):
        with pytest.raises(InvalidIdentifierError):
            validate_identifier(name, qualified=True)

    def test_unqualified_rejects_dot(self):
        with pytest.raises(InvalidIdentifierError):
            validate_identifier("public.orders", qualified=False)

    def test_non_string(self):
        with pytest.raises(InvalidIdentifierError):
            validate_identifier(None)


class TestValidateColumnList:
    def test_string_form_normalises(self):
        assert validate_column_list("a, b ,c") == "a, b, c"

    def test_list_form(self):
        assert validate_column_list(["a", "b"]) == "a, b"

    def test_rejects_injection(self):
        with pytest.raises(InvalidIdentifierError):
            validate_column_list("a, b); DROP TABLE x --")

    def test_rejects_empty(self):
        with pytest.raises(InvalidIdentifierError):
            validate_column_list("")


class TestValidateVacuumType:
    @pytest.mark.parametrize(
        "v,expected",
        [
            ("analyze", "ANALYZE"),
            ("freeze", "FREEZE"),
            ("analyze_only", "ANALYZE_ONLY"),
            ("", ""),
        ],
    )
    def test_valid(self, v, expected):
        assert validate_vacuum_type(v) == expected

    @pytest.mark.parametrize("v", ["DROP", "FULL", "FULL; DROP TABLE x", "reindex"])
    def test_invalid(self, v):
        with pytest.raises(InvalidIdentifierError):
            validate_vacuum_type(v)


class TestValidateIndexType:
    def test_builtin_access_methods(self):
        assert validate_index_type("BTREE") == "btree"
        assert validate_index_type("gin") == "gin"

    def test_custom_access_method_rejected(self):
        with pytest.raises(InvalidIdentifierError):
            validate_index_type("custom_am")


class TestIdentifierLength:
    def test_postgresql_identifier_limit_is_enforced_per_segment(self):
        assert validate_identifier("a" * 63) == "a" * 63
        assert validate_identifier(
            f"{'s' * 63}.{'t' * 63}",
            qualified=True,
        )
        with pytest.raises(InvalidIdentifierError, match="at most 63 bytes"):
            validate_identifier("a" * 64)
        with pytest.raises(InvalidIdentifierError, match="at most 63 bytes"):
            validate_identifier(f"public.{'t' * 64}", qualified=True)


class TestIsNonTransactional:
    @pytest.mark.parametrize(
        "sql",
        [
            "VACUUM orders",
            "VACUUM (ANALYZE) orders",
            "CREATE INDEX CONCURRENTLY idx ON orders (id)",
            "CREATE UNIQUE INDEX CONCURRENTLY idx ON orders (id)",
            "DROP INDEX CONCURRENTLY idx",
            "REINDEX INDEX CONCURRENTLY idx",
        ],
    )
    def test_non_transactional(self, sql):
        assert is_non_transactional(sql) is True

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT 1",
            "ANALYZE orders",
            "CREATE INDEX idx ON orders (id)",  # non-concurrent CAN run in a txn
        ],
    )
    def test_transactional(self, sql):
        assert is_non_transactional(sql) is False


class TestGuardedExecutorChokepoint:
    def test_allowed_passes_through_to_inner(self):
        inner = RecordingExecutor(default_rows=[{"n": 1}])
        guard = GuardedExecutor(inner)
        rows = guard.run("SELECT 1")
        assert rows == [{"n": 1}]
        assert inner.executed == ["SELECT 1"]

    def test_blocked_never_reaches_inner(self):
        inner = RecordingExecutor()
        guard = GuardedExecutor(inner)
        with pytest.raises(SqlBlockedError) as exc:
            guard.run("DROP TABLE orders")
        # The inner executor must NOT have seen the dangerous statement.
        assert inner.executed == []
        assert exc.value.sql == "DROP TABLE orders"
        assert "allowlist" in str(exc.value).lower()

    @pytest.mark.parametrize(
        "sql",
        [
            "COPY orders TO PROGRAM 'id'",
            "SELECT pg_read_file('/etc/passwd')",
            "SELECT 1; DROP TABLE x",
            "GRANT ALL ON orders TO public",
        ],
    )
    def test_bypass_attempts_blocked_at_chokepoint(self, sql):
        inner = RecordingExecutor()
        guard = GuardedExecutor(inner)
        with pytest.raises(SqlBlockedError):
            guard.run(sql)
        assert inner.executed == []
