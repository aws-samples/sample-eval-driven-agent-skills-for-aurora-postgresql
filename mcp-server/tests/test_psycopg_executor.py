"""Tests for the psycopg executor — the transport Workshop Studio runs on.

The Data API executor is the local-preview path; in the hosted workshop the
backend reaches Aurora over a direct TLS psycopg connection. That makes this
module event-critical, so it gets the same treatment as the Data API executor
rather than being trusted because it is short.

No live database is involved. A fake psycopg module records what the executor
asked the driver to do, which is exactly the behavior that matters here:

  * non-transactional statements (VACUUM, CREATE INDEX CONCURRENTLY) must run in
    autocommit mode, or PostgreSQL rejects them with SQLSTATE 25001;
  * everything else must run inside a transaction with the session-hygiene
    timeouts applied first, then be committed;
  * rows must come back as column-keyed dicts, and a statement with no result
    set must yield an empty list rather than raising.
"""

from __future__ import annotations

import sys

import pytest
from aurora_pg_guardrails.psycopg_executor import PsycopgExecutor


class _Column:
    def __init__(self, name: str):
        self.name = name


class _FakeCursor:
    def __init__(self, connection: _FakeConnection):
        self._connection = connection
        self.description: list[_Column] | None = None
        self._rows: list[tuple] = []

    def execute(self, sql: str) -> None:
        self._connection.executed.append(sql)
        plan = self._connection.result_plan
        if plan is None:
            self.description = None
            self._rows = []
            return
        columns, rows = plan
        self.description = [_Column(c) for c in columns]
        self._rows = list(rows)

    def fetchall(self) -> list[tuple]:
        return self._rows

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc) -> None:
        return None


class _FakeConnection:
    def __init__(self, autocommit: bool, connect_timeout: int, result_plan=None):
        self.autocommit = autocommit
        self.connect_timeout = connect_timeout
        self.result_plan = result_plan
        self.executed: list[str] = []
        self.commits = 0
        self.closed = False

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)

    def commit(self) -> None:
        self.commits += 1

    def __enter__(self) -> _FakeConnection:
        return self

    def __exit__(self, *exc) -> None:
        self.closed = True


class _FakePsycopg:
    """Stands in for the psycopg module, capturing every connect() call."""

    def __init__(self, result_plan=None):
        self.result_plan = result_plan
        self.connections: list[_FakeConnection] = []

    def connect(self, *, autocommit: bool, connect_timeout: int) -> _FakeConnection:
        conn = _FakeConnection(autocommit, connect_timeout, self.result_plan)
        self.connections.append(conn)
        return conn


@pytest.fixture
def fake_psycopg(monkeypatch):
    """Install a fake ``psycopg`` module for the executor's lazy import."""

    def _install(result_plan=None) -> _FakePsycopg:
        fake = _FakePsycopg(result_plan)
        monkeypatch.setitem(sys.modules, "psycopg", fake)
        return fake

    return _install


def test_dev_environment_installs_the_real_psycopg_driver():
    """CI must install the optional driver used by Workshop Studio."""
    PsycopgExecutor()


def test_read_runs_in_a_transaction_with_session_hygiene(fake_psycopg):
    """A plain read gets the timeouts, then the statement, then a commit."""
    fake = fake_psycopg((["version"], [("PostgreSQL 17.9",)]))
    rows = PsycopgExecutor().run("SELECT version()")

    assert rows == [{"version": "PostgreSQL 17.9"}]
    conn = fake.connections[0]
    assert conn.autocommit is False
    # Session hygiene is applied BEFORE the statement, in declared order.
    assert conn.executed[:-1] == list(PsycopgExecutor.SESSION_SETTINGS)
    assert conn.executed[-1] == "SELECT version()"
    assert conn.commits == 1


@pytest.mark.parametrize(
    "sql",
    [
        "VACUUM ANALYZE orders",
        "CREATE INDEX CONCURRENTLY idx_orders_customer ON orders (customer_id)",
    ],
)
def test_non_transactional_statements_run_in_autocommit(fake_psycopg, sql):
    """VACUUM / CREATE INDEX CONCURRENTLY cannot run inside a transaction block.

    PostgreSQL rejects them with SQLSTATE 25001 if wrapped in BEGIN/COMMIT, so
    the executor must open the connection in autocommit mode and must NOT issue
    the session-hygiene SETs (which would open a transaction) or commit.
    """
    fake = fake_psycopg(None)
    rows = PsycopgExecutor().run(sql)

    assert rows == []
    conn = fake.connections[0]
    assert conn.autocommit is True
    assert conn.executed == [sql]
    assert conn.commits == 0


def test_statement_without_a_result_set_returns_empty_rows(fake_psycopg):
    """``cur.description is None`` means no result set — not an error."""
    fake = fake_psycopg(None)
    assert PsycopgExecutor().run("SET application_name = 'x'") == []
    assert fake.connections[0].commits == 1


def test_multiple_rows_map_to_column_keyed_dicts(fake_psycopg):
    fake_psycopg((["pid", "state"], [(101, "active"), (102, "idle in transaction")]))
    assert PsycopgExecutor().run("SELECT pid, state FROM pg_stat_activity") == [
        {"pid": 101, "state": "active"},
        {"pid": 102, "state": "idle in transaction"},
    ]


def test_row_narrower_than_the_column_list_raises(fake_psycopg):
    """A row/description width mismatch means a broken driver contract.

    ``zip(..., strict=True)`` must raise rather than silently truncate a
    diagnostic result set, which is what the executor's docstring promises.
    """
    fake_psycopg((["pid", "state"], [(101,)]))
    with pytest.raises(ValueError):
        PsycopgExecutor().run("SELECT pid, state FROM pg_stat_activity")


def test_connect_timeout_is_passed_through(fake_psycopg):
    fake = fake_psycopg(None)
    PsycopgExecutor(connect_timeout=11).run("VACUUM orders")
    assert fake.connections[0].connect_timeout == 11


def test_session_settings_are_an_immutable_bound(fake_psycopg):
    """The timeouts are a fixed safety floor shared by every instance.

    A mutable class attribute would let any caller append a SET that loosens the
    timeouts process-wide, so the type itself has to prevent it.
    """
    assert isinstance(PsycopgExecutor.SESSION_SETTINGS, tuple)
    with pytest.raises(AttributeError):
        PsycopgExecutor.SESSION_SETTINGS.append("SET statement_timeout = 0")


def test_missing_psycopg_fails_at_construction_with_a_clear_error(monkeypatch):
    """The driver is imported lazily, so the module still imports without it.

    Constructing the executor is where the dependency becomes real. This is the
    behavior that let a psycopg-less CI environment import this module happily
    while never being able to exercise it.
    """
    monkeypatch.setitem(sys.modules, "psycopg", None)
    with pytest.raises(ImportError):
        PsycopgExecutor()


def test_guarded_executor_gates_psycopg_the_same_as_any_backend(fake_psycopg):
    """The allowlist wraps this executor exactly as it wraps the Data API one."""
    from aurora_pg_guardrails.executor import GuardedExecutor, SqlBlockedError

    fake = fake_psycopg(None)
    guarded = GuardedExecutor(PsycopgExecutor())

    with pytest.raises(SqlBlockedError):
        guarded.run("DROP DATABASE workshop")
    # Nothing reached the driver.
    assert fake.connections == []
