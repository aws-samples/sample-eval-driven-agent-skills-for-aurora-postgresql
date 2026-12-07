"""Registry schema, binding equality and rejection kinds shared by the live lanes."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import week_registry as registry  # noqa: E402


def test_ddl_creates_the_two_tables_in_the_week_schema():
    text = "\n".join(registry.DDL)
    assert f"CREATE SCHEMA IF NOT EXISTS {registry.SCHEMA}" in text
    assert f"{registry.SCHEMA}.worker_registry" in text
    assert f"{registry.SCHEMA}.authorizations" in text
    assert "PRIMARY KEY (run_id, worker_run)" in text
    assert "consumed_at timestamptz" in text
    assert "CHECK (expires_at <= issued_at + interval '60 seconds')" in text


def test_binding_is_built_from_registry_and_live_rows():
    registry_row = {
        "run_id": "friday-1",
        "worker_run": "settlement-17",
        "owner": "settlement",
        "registry_version": 7,
        "restart_count": 2,
        "backend_pid": 4127,
        "backend_start": "2026-09-26T18:40:00+00:00",
    }
    live_row = {"pid": 4127, "backend_start": "2026-09-26T18:40:00+00:00"}
    binding = registry.Binding.from_rows(registry_row, live_row)
    assert binding.backend_pid == 4127
    assert binding.as_arguments("nonce-1") == {
        "run_id": "friday-1",
        "worker_run": "settlement-17",
        "owner": "settlement",
        "backend_pid": 4127,
        "backend_start": "2026-09-26T18:40:00+00:00",
        "registry_version": 7,
        "restart_count": 2,
        "nonce": "nonce-1",
    }


def test_binding_refuses_a_live_row_for_a_different_backend():
    registry_row = {
        "run_id": "r",
        "worker_run": "w",
        "owner": "eta",
        "registry_version": 1,
        "restart_count": 1,
        "backend_pid": 10,
        "backend_start": "2026-09-26T18:40:00+00:00",
    }
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.Binding.from_rows(registry_row, {"pid": 11, "backend_start": "x"})
    assert info.value.kind == "BINDING_CHANGED"


def test_rejection_kinds_are_closed():
    assert registry.REJECTION_KINDS == frozenset(
        {"EXPIRED", "REPLAYED", "BINDING_CHANGED", "MISSING", "UNVERIFIABLE"}
    )
    with pytest.raises(ValueError):
        registry.AuthorizationRejected("OTHER", "not a kind")


BINDING = registry.Binding("friday-1", "settlement-17", "settlement", 4127, "2026-09-26", 7, 2)


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def execute(self, sql, params=None):
        self.connection.events.append("execute")
        if self.connection.execute_error is not None:
            raise self.connection.execute_error

    def fetchone(self):
        return None


class FakeConnection:
    """Records what consume_authorization does to a connection; fails where told to."""

    def __init__(self, *, execute_error=None, rollback_error=None):
        self._autocommit = True
        self.execute_error = execute_error
        self.rollback_error = rollback_error
        self.events = []

    @property
    def autocommit(self):
        return self._autocommit

    @autocommit.setter
    def autocommit(self, value):
        self.events.append(f"autocommit={value}")
        self._autocommit = value

    def cursor(self):
        self.events.append("cursor")
        return FakeCursor(self)

    def commit(self):
        self.events.append("commit")

    def rollback(self):
        self.events.append("rollback")
        if self.rollback_error is not None:
            raise self.rollback_error


@pytest.mark.parametrize("authorization", [{}, {"authorization_id": ""}], ids=["absent", "empty"])
def test_an_authorization_without_an_id_is_missing_before_any_database_work(authorization):
    connection = FakeConnection()
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, authorization, BINDING, "test", action="request_checkpoint"
        )
    assert info.value.kind == "MISSING"
    assert info.value.reason == "authorization has no id"
    assert connection.events == []


def test_an_unanticipated_failure_is_unverifiable_rolled_back_and_restored():
    failure = ConnectionError("server closed the connection unexpectedly")
    connection = FakeConnection(execute_error=failure)
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, {"authorization_id": "a-1"}, BINDING, "test", action="request_checkpoint"
        )
    assert info.value.kind == "UNVERIFIABLE"
    assert info.value.reason == "ConnectionError: server closed the connection unexpectedly"
    assert info.value.__cause__ is failure
    assert "commit" not in connection.events
    assert connection.events[-2:] == ["rollback", "autocommit=True"]
    assert connection.autocommit is True


def test_a_failing_rollback_cannot_mask_the_original_failure():
    failure = TimeoutError("statement timeout")
    connection = FakeConnection(
        execute_error=failure, rollback_error=OSError("connection already closed")
    )
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, {"authorization_id": "a-1"}, BINDING, "test", action="request_checkpoint"
        )
    assert info.value.kind == "UNVERIFIABLE" and info.value.__cause__ is failure
    assert "rollback failed: OSError: connection already closed" in info.value.__notes__
    assert connection.autocommit is True


def test_a_rejection_is_raised_unchanged_after_the_rollback():
    connection = FakeConnection()  # fetchone() finds no row, so the lock step rejects
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, {"authorization_id": "a-1"}, BINDING, "test", action="request_checkpoint"
        )
    assert info.value.kind == "MISSING" and info.value.reason == "no record a-1"
    assert connection.events[-2:] == ["rollback", "autocommit=True"]
