"""The week participant schema (C5) and owner self-registration (C3).

The live tests need ``AURORA_LIVE_PG_TESTS=1`` and a disposable PostgreSQL 18 named by the
libpq ``PG*`` variables. They create ``weekend`` there and may drop and recreate
``user_sessions``; everything else runs inside transactions they roll back.
"""

import importlib.util
import os
import re
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import week_registry as registry  # noqa: E402
import week_schema  # noqa: E402

LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"
live = pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and a PostgreSQL 18")


class Untouchable:
    """A connection that fails the test if anything uses it."""

    def __getattr__(self, name):
        pytest.fail(f"register_self used the connection ({name}) before validating")


def owner_fields(**overrides):
    fields = dict(
        run_id="friday-20260926T201500Z-1a2b3c4d",
        worker_run="settlement-0a1b2c3d",
        owner="settlement",
        interruption="checkpoint",
        registry_version=1,
        restart_count=1,
    )
    fields.update(overrides)
    return fields


@pytest.mark.parametrize(
    "overrides",
    [
        {"worker_run": "settlement-17"},
        {"worker_run": "eta-0a1b2c3d"},
        {"owner": "payments", "worker_run": "payments-0a1b2c3d"},
        {"interruption": "permitted"},
        {"registry_version": 0},
        {"restart_count": True},
        {"run_id": ""},
    ],
)
def test_register_self_refuses_a_row_that_breaks_the_owner_table(overrides):
    with pytest.raises(ValueError):
        registry.register_self(Untouchable(), **owner_fields(**overrides))


def test_each_owner_has_the_interruption_the_owner_table_names():
    assert registry.OWNER_INTERRUPTION == {
        "settlement": "checkpoint",
        "eta": "permitted",
        "orders_cdc": "resume",
        "kitchen": "resume",
        "reporting": "release",
    }


def test_a_new_worker_run_is_the_owner_and_eight_hex():
    runs = {registry.new_worker_run("kitchen") for _ in range(20)}
    assert len(runs) == 20
    assert all(re.fullmatch(r"kitchen-[0-9a-f]{8}", run) for run in runs)


def test_the_schema_holds_the_week_tables_the_registry_and_user_sessions():
    text = "\n".join(week_schema.STATEMENTS)
    for table in (
        "merchants",
        "checkout_orders",
        "settlement_obligations",
        "settlement_completions",
        "worker_registry",
        "authorizations",
        "user_sessions",
    ):
        assert f"CREATE TABLE IF NOT EXISTS weekend.{table} " in text
    assert all(statement in week_schema.STATEMENTS for statement in registry.DDL)


# --- live PostgreSQL 18 ---------------------------------------------------------------


def connect(**options):
    import psycopg
    from psycopg.rows import dict_row

    options.setdefault("row_factory", dict_row)
    return psycopg.connect(**options)


@pytest.fixture
def admin():
    with connect(autocommit=True) as connection:
        week_schema.ensure_schema(connection)
        yield connection


def catalog(connection, tables=None):
    """Columns and constraints of the week schema, in a stable order."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT table_name, column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_schema = 'weekend' "
            "ORDER BY table_name, ordinal_position"
        )
        columns = [tuple(row.values()) for row in cursor.fetchall()]
        cursor.execute(
            "SELECT c.relname, x.conname, pg_get_constraintdef(x.oid) FROM pg_constraint x "
            "JOIN pg_class c ON c.oid = x.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'weekend' ORDER BY 1, 2"
        )
        constraints = [tuple(row.values()) for row in cursor.fetchall()]
    if tables is not None:
        columns = [c for c in columns if c[0] in tables]
        constraints = [c for c in constraints if c[0] in tables]
    return columns, constraints


@pytest.fixture
def empty():
    """A transaction in which the week schema does not exist; rolled back afterwards."""
    with connect(autocommit=False) as connection:
        connection.execute("DROP SCHEMA IF EXISTS weekend CASCADE")
        try:
            yield connection
        finally:
            connection.rollback()


@live
def test_ensure_schema_is_idempotent(empty):
    week_schema.ensure_schema(empty)
    first = catalog(empty)
    week_schema.ensure_schema(empty)
    week_schema.ensure_schema(empty)
    assert catalog(empty) == first
    assert {row[0] for row in first[0]} == {
        "merchants",
        "checkout_orders",
        "settlement_obligations",
        "settlement_completions",
        "worker_registry",
        "authorizations",
        "user_sessions",
    }


@live
def test_a_cluster_with_the_old_generation_column_is_renamed_and_keeps_rows_and_grants(empty):
    week_schema.ensure_schema(empty)
    for table in ("worker_registry", "authorizations"):
        empty.execute(f"ALTER TABLE weekend.{table} RENAME COLUMN restart_count TO generation")
    empty.execute(
        "INSERT INTO weekend.worker_registry (run_id, worker_run, owner, interruption, lifecycle, "
        "registry_version, generation, backend_pid, backend_start) "
        "VALUES ('r', 'settlement-1a2b3c4d', 'settlement', 'checkpoint', 'active', 3, 2, 1, now())"
    )
    empty.execute("CREATE ROLE executor_rename_probe")
    empty.execute("GRANT USAGE ON SCHEMA weekend TO executor_rename_probe")
    empty.execute("GRANT SELECT ON weekend.worker_registry TO executor_rename_probe")
    empty.execute("GRANT INSERT ON weekend.authorizations TO executor_rename_probe")

    week_schema.ensure_schema(empty)
    week_schema.ensure_schema(empty)

    names = {
        (row["table_name"], row["column_name"])
        for row in empty.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'weekend' AND column_name IN ('generation', 'restart_count')"
        ).fetchall()
    }
    assert names == {("worker_registry", "restart_count"), ("authorizations", "restart_count")}
    kept = empty.execute("SELECT registry_version, restart_count FROM weekend.worker_registry")
    assert [tuple(row.values()) for row in kept.fetchall()] == [(3, 2)]
    privileges = empty.execute(
        "SELECT has_table_privilege('executor_rename_probe', 'weekend.worker_registry', 'SELECT') "
        "AS reads_registry, "
        "has_table_privilege('executor_rename_probe', 'weekend.authorizations', 'INSERT') "
        "AS inserts_rows, "
        "has_table_privilege('executor_rename_probe', 'weekend.authorizations', 'SELECT') "
        "AS reads_rows"
    ).fetchone()
    assert privileges == {"reads_registry": True, "inserts_rows": True, "reads_rows": False}


@live
def test_a_table_that_already_has_restart_count_is_left_alone(empty):
    week_schema.ensure_schema(empty)
    empty.execute("ALTER TABLE weekend.worker_registry ADD COLUMN generation integer")
    week_schema.ensure_schema(empty)
    columns = [
        row["column_name"]
        for row in empty.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'weekend' "
            "AND table_name = 'worker_registry' AND column_name IN ('generation', 'restart_count')"
        ).fetchall()
    ]
    assert sorted(columns) == ["generation", "restart_count"]


@live
def test_user_sessions_has_exactly_the_contract_columns(empty):
    week_schema.ensure_schema(empty)
    columns, constraints = catalog(empty, {"user_sessions"})
    assert [(c[1], c[2]) for c in columns] == [
        ("run_id", "text"),
        ("session_id", "uuid"),
        ("user_id", "text"),
        ("connected_at", "timestamp with time zone"),
        ("last_seen_at", "timestamp with time zone"),
        ("heartbeat", "bigint"),
    ]
    # PostgreSQL 18 catalogs the primary key's implied NOT NULL constraints.
    assert {c[2] for c in constraints} == {
        "PRIMARY KEY (run_id, session_id)",
        "NOT NULL run_id",
        "NOT NULL session_id",
    }


def load_live_week_database():
    spec = importlib.util.spec_from_file_location(
        "live_week_database", ROOT / "experiments/scenarios/live-week/database.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@live
def test_week_tables_match_the_live_week_lane_exactly(empty):
    tables = {"merchants", "checkout_orders", "settlement_obligations", "settlement_completions"}
    empty.execute(load_live_week_database().SCHEMA_SQL)
    expected = catalog(empty, tables)
    empty.execute("DROP SCHEMA weekend CASCADE")
    week_schema.ensure_schema(empty)
    assert catalog(empty, tables) == expected
    assert len(expected[0]) == 22


@live
def test_a_failed_statement_leaves_nothing_behind(admin, monkeypatch):
    admin.execute("DROP TABLE weekend.user_sessions")
    try:
        monkeypatch.setattr(week_schema, "STATEMENTS", (*week_schema.STATEMENTS, "SELECT 1 / 0"))
        with pytest.raises(Exception, match="division by zero"):
            week_schema.ensure_schema(admin)
        row = admin.execute("SELECT to_regclass('weekend.user_sessions') AS t").fetchone()
        assert row["t"] is None
    finally:
        monkeypatch.undo()
        week_schema.ensure_schema(admin)


@live
def test_concurrent_callers_are_serialized(admin):
    holder = connect(autocommit=False)
    holder.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (week_schema.LOCK_KEY,))
    finished = threading.Event()

    def ensure():
        with connect(autocommit=True) as other:
            week_schema.ensure_schema(other)
        finished.set()

    worker = threading.Thread(target=ensure)
    worker.start()
    try:
        assert not finished.wait(0.5), "ensure_schema ran while another caller held the lock"
    finally:
        holder.commit()
        holder.close()
    assert finished.wait(10)
    worker.join()


def identity_of(connection):
    row = connection.execute(
        "SELECT pid, backend_start FROM pg_stat_activity WHERE pid = pg_backend_pid()"
    ).fetchone()
    return row["pid"], row["backend_start"]


def registry_row(connection, fields):
    return connection.execute(
        "SELECT run_id, worker_run, owner, interruption, lifecycle, registry_version, "
        "restart_count, backend_pid, backend_start::text AS backend_start "
        "FROM weekend.worker_registry WHERE run_id = %s AND worker_run = %s",
        (fields["run_id"], fields["worker_run"]),
    ).fetchone()


@pytest.fixture
def fields(admin):
    fields = owner_fields(worker_run=registry.new_worker_run("settlement"))
    yield fields
    admin.execute(
        "DELETE FROM weekend.worker_registry WHERE run_id = %s AND worker_run = %s",
        (fields["run_id"], fields["worker_run"]),
    )


@live
@pytest.mark.parametrize("autocommit", [True, False], ids=["autocommit", "transactional"])
def test_an_owner_registers_its_own_backend_and_it_is_visible_at_once(admin, fields, autocommit):
    with connect(autocommit=autocommit) as owner:
        registered = registry.register_self(owner, **fields)
        pid, started = identity_of(owner)
        assert owner.info.transaction_status.name in {"IDLE", "INTRANS"}
        row = registry_row(admin, fields)
        assert row["backend_pid"] == pid == registered["backend_pid"]
        assert row["lifecycle"] == "active"
        assert (row["registry_version"], row["restart_count"]) == (1, 1)
        binding = registry.Binding.from_rows(row, registry.live_identity(admin, pid))
        assert binding.backend_pid == pid and binding.owner == "settlement"
        assert registered["backend_start"] == started


@live
def test_a_tuple_row_connection_registers_too(admin, fields):
    import psycopg

    with psycopg.connect(autocommit=True) as owner:
        registry.register_self(owner, **fields)
        assert registry_row(admin, fields)["backend_pid"] == owner.info.backend_pid


@live
def test_reregistering_moves_the_version_on_the_same_row(admin, fields):
    with connect(autocommit=True) as owner:
        registry.register_self(owner, **fields)
        registry.register_self(owner, **{**fields, "registry_version": 2})
    rows = admin.execute(
        "SELECT registry_version FROM weekend.worker_registry WHERE worker_run = %s",
        (fields["worker_run"],),
    ).fetchall()
    assert [r["registry_version"] for r in rows] == [2]


@live
def test_register_self_refuses_inside_an_open_transaction(admin, fields):
    with connect(autocommit=False) as owner:
        owner.execute("SELECT 1")
        with pytest.raises(ValueError, match="open transaction"):
            registry.register_self(owner, **fields)
        owner.rollback()
    assert registry_row(admin, fields) is None


@live
def test_the_executor_allows_a_self_registered_owner(admin, fields):
    spec = importlib.util.spec_from_file_location(
        "executor_handler", ROOT / "agents/agentcore-executor/handler.py"
    )
    handler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(handler)
    with connect(autocommit=True) as owner:
        registry.register_self(owner, **fields)
        pid = owner.info.backend_pid
        row = registry_row(admin, fields)
        live_row = admin.execute(
            "SELECT pid, backend_start::text AS backend_start FROM pg_stat_activity WHERE pid = %s",
            (pid,),
        ).fetchone()
        claim = {**fields, "backend_pid": pid, "backend_start": row["backend_start"]}
        decision = handler.evaluate("request_checkpoint", claim, row, live_row)
    assert decision["decision"] == "ALLOW" and decision["fresh"] is True


@live
def test_a_lower_registry_version_is_refused_and_the_row_kept(admin, fields):
    with connect(autocommit=True) as owner:
        registry.register_self(owner, **{**fields, "registry_version": 3})
        with pytest.raises(ValueError, match="lower than the registered version"):
            registry.register_self(owner, **{**fields, "registry_version": 2})
        registry.register_self(owner, **{**fields, "registry_version": 3})
    assert registry_row(admin, fields)["registry_version"] == 3


@live
def test_register_worker_enforces_the_same_order(admin, fields):
    with connect(autocommit=True) as owner:
        registered = registry.register_self(owner, **{**fields, "registry_version": 5})
        stale = {**registered, "registry_version": 4, "lifecycle": "retired"}
        with pytest.raises(ValueError, match="lower than the registered version"):
            registry.register_worker(admin, **stale)
    row = registry_row(admin, fields)
    assert (row["registry_version"], row["lifecycle"]) == (5, "active")
