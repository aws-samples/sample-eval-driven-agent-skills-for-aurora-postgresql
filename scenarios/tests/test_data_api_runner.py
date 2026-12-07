"""Tests for the RDS Data API scenario runner.

A fake ``rds-data`` client is injected, so no AWS access or boto3 credentials
are needed. Covers config fail-fast, response parsing, call shape, and backend
selection.
"""

import json
import sys
from decimal import Decimal
from types import SimpleNamespace

import pytest
from aurora_pg_scenarios.data_api_runner import (
    DataApiConfigError,
    DataApiRunner,
    _parse_response,
    build_client,
    resolve_settings,
    statement_arguments,
)


class FakeRdsData:
    """Records execute_statement kwargs and returns canned responses."""

    def __init__(self, response=None, responses=None):
        self._response = response if response is not None else {"formattedRecords": "[]"}
        self._responses = list(responses) if responses else None
        self.calls = []
        self.begun = []
        self.committed = []
        self.rolled_back = []

    def execute_statement(self, **kwargs):
        self.calls.append(kwargs)
        if self._responses:
            return self._responses.pop(0)
        return self._response

    def begin_transaction(self, **kwargs):
        self.begun.append(kwargs)
        return {"transactionId": "txn-1"}

    def commit_transaction(self, **kwargs):
        self.committed.append(kwargs)
        return {}

    def rollback_transaction(self, **kwargs):
        self.rolled_back.append(kwargs)
        return {}


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


class TestConfig:
    def test_build_client_uses_an_isolated_sdk_session(self, monkeypatch):
        client = object()
        calls = []

        class Session:
            def client(self, service, **kwargs):
                calls.append((service, kwargs))
                return client

        monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(Session=Session))

        assert build_client("us-east-1") is client
        assert calls[0][0] == "rds-data"
        assert calls[0][1]["region_name"] == "us-east-1"

    def test_missing_settings_raise_without_client(self, monkeypatch):
        for var in ("AURORA_CLUSTER_ARN", "AURORA_SECRET_ARN", "AURORA_DATABASE"):
            monkeypatch.delenv(var, raising=False)
        with pytest.raises(DataApiConfigError):
            DataApiRunner()

    def test_injected_client_bypasses_env_requirement(self, monkeypatch):
        for var in ("AURORA_CLUSTER_ARN", "AURORA_SECRET_ARN", "AURORA_DATABASE"):
            monkeypatch.delenv(var, raising=False)
        runner = DataApiRunner(client=FakeRdsData())
        assert runner.execute("SELECT 1") == []

    def test_resolve_settings_optional_when_not_required(self, monkeypatch):
        for var in ("AURORA_CLUSTER_ARN", "AURORA_SECRET_ARN", "AURORA_DATABASE"):
            monkeypatch.delenv(var, raising=False)
        cluster, secret, db, _region = resolve_settings(require=False)
        assert cluster == "" and secret == "" and db == ""

    def test_region_falls_back_to_default_region(self, monkeypatch):
        monkeypatch.delenv("AWS_REGION", raising=False)
        monkeypatch.setenv("AWS_DEFAULT_REGION", "us-west-2")
        _, _, _, region = resolve_settings("c", "s", "d", require=True)
        assert region == "us-west-2"


# ---------------------------------------------------------------------------
# Call shape + parsing
# ---------------------------------------------------------------------------


class TestExecute:
    def test_call_shape(self):
        fake = FakeRdsData()
        runner = DataApiRunner(cluster_arn="c", secret_arn="s", database="db", client=fake)
        runner.execute("CREATE TABLE t (id int)")
        (call,) = fake.calls
        assert call["resourceArn"] == "c"
        assert call["secretArn"] == "s"
        assert call["database"] == "db"
        assert call["sql"] == "CREATE TABLE t (id int)"
        assert call["formatRecordsAs"] == "JSON"

    def test_json_rows(self):
        rows = [{"id": 1}, {"id": 2}]
        runner = DataApiRunner(client=FakeRdsData({"formattedRecords": json.dumps(rows)}))
        assert runner.execute("SELECT id FROM t") == rows

    def test_typed_record_fallback(self):
        response = {
            "columnMetadata": [{"label": "pid"}, {"label": "state"}],
            "records": [[{"longValue": 42}, {"stringValue": "idle"}]],
        }
        assert _parse_response(response) == [{"pid": 42, "state": "idle"}]

    def test_ddl_returns_empty_rows(self):
        # CREATE TABLE returns no formattedRecords and no records.
        runner = DataApiRunner(client=FakeRdsData({}))
        assert runner.execute("CREATE TABLE t (id int)") == []

    def test_transaction_binds_statements_and_commits(self):
        fake = FakeRdsData()
        runner = DataApiRunner(
            cluster_arn="cluster",
            secret_arn="secret",
            database="db",
            client=fake,
        )
        with runner.transaction() as transaction:
            transaction.execute("SELECT 1")

        assert fake.begun == [{"resourceArn": "cluster", "secretArn": "secret", "database": "db"}]
        assert fake.calls[0]["transactionId"] == "txn-1"
        assert fake.committed[0]["transactionId"] == "txn-1"
        assert fake.rolled_back == []

    def test_transaction_rolls_back_when_the_caller_marks_it(self):
        fake = FakeRdsData()
        runner = DataApiRunner(
            cluster_arn="cluster",
            secret_arn="secret",
            database="db",
            client=fake,
        )
        with runner.transaction() as transaction:
            transaction.mark_rollback_only()

        assert fake.committed == []
        assert fake.rolled_back[0]["transactionId"] == "txn-1"


# ---------------------------------------------------------------------------
# CLI backend selection — mirrors the MCP server's AURORA_SQL_BACKEND logic
# ---------------------------------------------------------------------------


class TestParameters:
    """psycopg-style ``%(name)s`` SQL becomes Data API ``:name`` SQL with typed values."""

    def test_sql_without_params_is_sent_unchanged(self):
        sql = "SELECT '50%'::text, now()::date"
        assert statement_arguments(sql, None) == {"sql": sql}

    def test_placeholders_are_renamed_and_values_typed(self):
        arguments = statement_arguments(
            "SELECT %(s)s, %(n)s, %(f)s, %(b)s, %(z)s, '50%%' WHERE a = %(s)s",
            {"s": "text", "n": 7, "f": 1.5, "b": True, "z": None},
        )
        assert arguments["sql"] == "SELECT :s, :n, :f, :b, :z, '50%' WHERE a = :s"
        assert arguments["parameters"] == [
            {"name": "b", "value": {"booleanValue": True}},
            {"name": "f", "value": {"doubleValue": 1.5}},
            {"name": "n", "value": {"longValue": 7}},
            {"name": "s", "value": {"stringValue": "text"}},
            {"name": "z", "value": {"isNull": True}},
        ]

    def test_a_hostile_value_stays_out_of_the_sql(self):
        hostile = "x'); DROP TABLE t; -- \\ %(s)s :s $1 %"
        arguments = statement_arguments("SELECT %(s)s", {"s": hostile})
        assert arguments["sql"] == "SELECT :s"
        assert arguments["parameters"] == [{"name": "s", "value": {"stringValue": hostile}}]

    @pytest.mark.parametrize(
        ("sql", "params", "message"),
        [
            ("SELECT %(a)s", {}, "has no value"),
            ("SELECT 1", {"a": 1}, "no %\\(name\\)s placeholder"),
            ("SELECT %(a)s, '50%'", {"a": 1}, "must be written %%"),
            ("SELECT %(a)s::uuid", {"a": "x"}, "CAST"),
            ("SELECT id::text FROM t WHERE id = %(a)s", {"a": 1}, "CAST"),
            ("SELECT %(a)s", {"a": Decimal("1.50")}, "is a Decimal"),
            ("SELECT %(a)sx", {"a": 1}, "runs into the next word"),
            ("SELECT %(a)s_1", {"a": 1}, "runs into the next word"),
            ("SELECT %(a)s, '1:30'::interval", {"a": 1}, "CAST"),
            ("SELECT %(a)s, 'a:b'", {"a": 1}, ":name text"),
            ("SELECT %(a)s FROM t WHERE x = :b", {"a": 1}, ":name text"),
        ],
    )
    def test_refuses_sql_the_data_api_would_misread(self, sql, params, message):
        with pytest.raises(ValueError, match=message):
            statement_arguments(sql, params)

    def test_both_runners_send_the_parameters(self):
        fake = FakeRdsData()
        runner = DataApiRunner(cluster_arn="c", secret_arn="s", database="db", client=fake)
        runner.execute("SELECT %(a)s", {"a": "one"})
        with runner.transaction() as transaction:
            transaction.execute("SELECT %(b)s", {"b": 2})
        assert [(call["sql"], call["parameters"]) for call in fake.calls] == [
            ("SELECT :a", [{"name": "a", "value": {"stringValue": "one"}}]),
            ("SELECT :b", [{"name": "b", "value": {"longValue": 2}}]),
        ]
        assert fake.calls[1]["transactionId"] == "txn-1"


class TestCliBackendSelection:
    def test_defaults_to_psycopg_without_cluster_arn(self, monkeypatch):
        from aurora_pg_scenarios import runner

        for var in ("AURORA_SQL_BACKEND", "AURORA_CLUSTER_ARN"):
            monkeypatch.delenv(var, raising=False)
        assert runner.select_backend() == "psycopg"

    def test_defaults_to_data_api_when_cluster_arn_set(self, monkeypatch):
        from aurora_pg_scenarios import runner

        monkeypatch.delenv("AURORA_SQL_BACKEND", raising=False)
        monkeypatch.setenv("AURORA_CLUSTER_ARN", "arn:aws:rds:...:cluster:demo")
        assert runner.select_backend() == "data-api"

    def test_explicit_backend_env_wins(self, monkeypatch):
        from aurora_pg_scenarios import runner

        # Cluster ARN present, but the explicit override forces psycopg.
        monkeypatch.setenv("AURORA_CLUSTER_ARN", "arn:aws:rds:...:cluster:demo")
        monkeypatch.setenv("AURORA_SQL_BACKEND", "psycopg")
        assert runner.select_backend() == "psycopg"
