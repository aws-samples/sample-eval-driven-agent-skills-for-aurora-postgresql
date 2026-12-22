"""Tests for the RDS Data API executor.

A fake ``rds-data`` client is injected, so no AWS access or boto3 credentials
are needed. The tests cover both response-parsing paths (the preferred
``formatRecordsAs="JSON"`` path and the typed-``records`` fallback), the config
resolution / fail-fast behavior, and the call shape sent to ``execute_statement``.
"""

import json

import pytest
from aurora_pg_guardrails.data_api_executor import (
    DataApiConfigError,
    DataApiExecutor,
    _field_value,
    _parse_response,
)


class FakeRdsData:
    """Records execute_statement kwargs and returns a canned response."""

    def __init__(self, response=None):
        self.response = response if response is not None else {"formattedRecords": "[]"}
        self.calls = []

    def execute_statement(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


# ---------------------------------------------------------------------------
# Configuration / fail-fast
# ---------------------------------------------------------------------------


class TestConfig:
    def test_missing_settings_raise_without_client(self, monkeypatch):
        for var in ("AURORA_CLUSTER_ARN", "AURORA_SECRET_ARN", "AURORA_DATABASE"):
            monkeypatch.delenv(var, raising=False)
        with pytest.raises(DataApiConfigError) as exc:
            DataApiExecutor()
        # The error names each missing setting so the operator knows what to set.
        assert "AURORA_CLUSTER_ARN" in str(exc.value)
        assert "AURORA_SECRET_ARN" in str(exc.value)
        assert "AURORA_DATABASE" in str(exc.value)

    def test_injected_client_bypasses_env_requirement(self, monkeypatch):
        for var in ("AURORA_CLUSTER_ARN", "AURORA_SECRET_ARN", "AURORA_DATABASE"):
            monkeypatch.delenv(var, raising=False)
        # No env set, but an injected client means we never need real settings.
        ex = DataApiExecutor(client=FakeRdsData())
        assert ex.run("SELECT 1") == []

    def test_reads_settings_from_env(self, monkeypatch):
        monkeypatch.setenv("AURORA_CLUSTER_ARN", "arn:aws:rds:us-east-1:cluster:demo")
        monkeypatch.setenv("AURORA_SECRET_ARN", "arn:aws:secretsmanager:secret")
        monkeypatch.setenv("AURORA_DATABASE", "workshop")
        monkeypatch.setenv("AWS_REGION", "us-east-1")
        fake = FakeRdsData()
        ex = DataApiExecutor(client=fake)
        assert ex.cluster_arn.endswith("cluster:demo")
        assert ex.database == "workshop"
        assert ex.region == "us-east-1"

    def test_explicit_args_override_env(self, monkeypatch):
        monkeypatch.setenv("AURORA_CLUSTER_ARN", "env-cluster")
        monkeypatch.setenv("AURORA_SECRET_ARN", "env-secret")
        monkeypatch.setenv("AURORA_DATABASE", "env-db")
        ex = DataApiExecutor(
            cluster_arn="arg-cluster",
            secret_arn="arg-secret",
            database="arg-db",
            region="eu-west-1",
            client=FakeRdsData(),
        )
        assert ex.cluster_arn == "arg-cluster"
        assert ex.secret_arn == "arg-secret"
        assert ex.database == "arg-db"


# ---------------------------------------------------------------------------
# Call shape
# ---------------------------------------------------------------------------


class TestCallShape:
    def test_passes_arns_database_and_json_format(self):
        fake = FakeRdsData({"formattedRecords": "[]"})
        ex = DataApiExecutor(cluster_arn="c-arn", secret_arn="s-arn", database="db", client=fake)
        ex.run("SELECT 1")
        (call,) = fake.calls
        assert call["resourceArn"] == "c-arn"
        assert call["secretArn"] == "s-arn"
        assert call["database"] == "db"
        assert call["sql"] == "SELECT 1"
        assert call["formatRecordsAs"] == "JSON"
        assert call["includeResultMetadata"] is True


# ---------------------------------------------------------------------------
# Response parsing — JSON path
# ---------------------------------------------------------------------------


class TestParseJsonPath:
    def test_formatted_records_parsed_as_dicts(self):
        rows = [
            {"table_name": "orders", "n_dead_tup": 5000},
            {"table_name": "lookup", "n_dead_tup": 3},
        ]
        fake = FakeRdsData({"formattedRecords": json.dumps(rows)})
        ex = DataApiExecutor(client=fake)
        assert ex.run("SELECT ...") == rows

    def test_empty_formatted_records(self):
        fake = FakeRdsData({"formattedRecords": "[]"})
        ex = DataApiExecutor(client=fake)
        assert ex.run("SELECT ...") == []


# ---------------------------------------------------------------------------
# Response parsing — typed-record fallback
# ---------------------------------------------------------------------------


class TestParseTypedRecords:
    def test_typed_records_with_metadata(self):
        response = {
            "columnMetadata": [{"label": "pid"}, {"name": "state"}, {"label": "active"}],
            "records": [
                [{"longValue": 18432}, {"stringValue": "idle"}, {"booleanValue": True}],
                [{"longValue": 9}, {"isNull": True}, {"booleanValue": False}],
            ],
        }
        assert _parse_response(response) == [
            {"pid": 18432, "state": "idle", "active": True},
            {"pid": 9, "state": None, "active": False},
        ]

    def test_no_records_returns_empty(self):
        assert _parse_response({"records": []}) == []
        assert _parse_response({}) == []

    def test_positional_keys_when_metadata_absent(self):
        response = {"records": [[{"longValue": 1}, {"stringValue": "x"}]]}
        assert _parse_response(response) == [{"col_0": 1, "col_1": "x"}]

    def test_double_and_blob_values(self):
        assert _field_value({"doubleValue": 3.5}) == 3.5
        assert _field_value({"blobValue": b"raw"}) == b"raw"
        assert _field_value({"isNull": True}) is None

    def test_array_value(self):
        response = {
            "columnMetadata": [{"label": "ids"}],
            "records": [[{"arrayValue": {"longValues": [1, 2, 3]}}]],
        }
        assert _parse_response(response) == [{"ids": [1, 2, 3]}]

    def test_json_path_preferred_over_records(self):
        # When both are present, formattedRecords wins (it is the requested form).
        response = {
            "formattedRecords": json.dumps([{"a": 1}]),
            "records": [[{"longValue": 999}]],
        }
        assert _parse_response(response) == [{"a": 1}]


def test_the_client_outwaits_the_data_apis_own_call_limit():
    """The Data API ends a call at 45 s. A client that gives up first has botocore send the statement
    again while the first may still run."""
    pytest.importorskip("botocore")
    from aurora_pg_guardrails.boto_config import boto_config

    assert boto_config().read_timeout > 45
