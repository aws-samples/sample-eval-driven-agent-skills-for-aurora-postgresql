"""Reader-targeted psycopg connections.

The compound replica-lag scenario needs evidence read from the *reader*: stale
order-status reads are only real if something actually queries the replica while
``AuroraReplicaLag`` climbs. Every executor so far resolves its host from libpq
environment variables, which means it can only ever reach the writer.

No live database is involved. A fake psycopg module records the connect kwargs,
because the only behaviour that matters here is which host the executor asked
for.
"""

from __future__ import annotations

import sys

import pytest
from aurora_pg_guardrails.psycopg_executor import PsycopgExecutor

READER_HOST = "cluster.cluster-ro-abc.us-east-1.rds.amazonaws.com"


class _FakeCursor:
    def __init__(self, connection: _FakeConnection):
        self._connection = connection
        self.description = None

    def execute(self, sql: str) -> None:
        self._connection.executed.append(sql)

    def fetchall(self) -> list[tuple]:
        return []

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc) -> None:
        return None


class _FakeConnection:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.executed: list[str] = []

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)

    def commit(self) -> None:
        return None

    def __enter__(self) -> _FakeConnection:
        return self

    def __exit__(self, *exc) -> None:
        return None


class _FakePsycopg:
    def __init__(self) -> None:
        self.connections: list[_FakeConnection] = []

    def connect(self, **kwargs) -> _FakeConnection:
        conn = _FakeConnection(**kwargs)
        self.connections.append(conn)
        return conn


@pytest.fixture
def fake_psycopg(monkeypatch):
    fake = _FakePsycopg()
    monkeypatch.setitem(sys.modules, "psycopg", fake)
    return fake


def test_writer_is_the_default_and_does_not_override_the_host(fake_psycopg, monkeypatch):
    """The existing behaviour is the default: libpq resolves the host."""
    monkeypatch.setenv("PGHOST_READER", READER_HOST)

    PsycopgExecutor().run("SELECT 1")

    assert "host" not in fake_psycopg.connections[0].kwargs


def test_reader_target_connects_to_the_reader_endpoint(fake_psycopg, monkeypatch):
    monkeypatch.setenv("PGHOST_READER", READER_HOST)

    PsycopgExecutor(target="reader").run("SELECT 1")

    assert fake_psycopg.connections[0].kwargs["host"] == READER_HOST


def test_reader_target_without_a_reader_endpoint_fails_fast(fake_psycopg, monkeypatch):
    """Silently falling back to the writer would fake the whole scenario.

    A reader query that quietly runs on the writer can never be stale, so the
    stale-read evidence would read as healthy and the scenario would look like it
    had been fixed. Refusing loudly is the only safe behaviour.
    """
    monkeypatch.delenv("PGHOST_READER", raising=False)

    with pytest.raises(ValueError, match="PGHOST_READER"):
        PsycopgExecutor(target="reader")


def test_an_unknown_target_is_rejected(fake_psycopg) -> None:
    with pytest.raises(ValueError, match="target"):
        PsycopgExecutor(target="standby")
