"""Single-use, short-lived, binding-checked authorizations against a real PostgreSQL 18.

Each rejection test asserts not just ``AuthorizationRejected.kind`` but the ``reason``
text of the one check inside ``consume_authorization`` that must have fired, so a test
cannot pass because some earlier, unrelated check happened to reject the same record for
the wrong reason. Tests that drive a rejection through ``execute_authorized`` also assert
the guarded action did not run. Tests that call ``consume_authorization`` directly assert
only that the row was not consumed; there is no guarded action at that layer.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "workshop/live"))
import policy_gateway as gateway  # noqa: E402
import week_registry as registry  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.environ.get("AURORA_LIVE_PG_TESTS") != "1",
    reason="the dedicated PostgreSQL 18 CI job is the only caller that opens a socket",
)

_HANDLER_SPEC = importlib.util.spec_from_file_location(
    "executor_handler", ROOT / "agents/agentcore-executor/handler.py"
)
handler = importlib.util.module_from_spec(_HANDLER_SPEC)
_HANDLER_SPEC.loader.exec_module(handler)


class PsycopgDataApiClient:
    """Stands in for boto3's ``rds-data`` client so the Lambda's own SQL runs here.

    Named ``:param`` placeholders become psycopg ``%(param)s`` ones (``::type`` casts are
    left alone) and each typed Data API value is bound as its Python value.
    """

    def __init__(self, connection):
        self.connection = connection

    def execute_statement(self, *, sql, parameters, formatRecordsAs=None, **_target):
        values = {p["name"]: next(iter(p["value"].values())) for p in parameters}
        with self.connection.cursor() as cursor:
            cursor.execute(re.sub(r"(?<![:\w]):(\w+)", r"%(\1)s", sql), values)
            rows = cursor.fetchall() if cursor.description else []
        if formatRecordsAs != "JSON":
            return {}
        return {"formattedRecords": json.dumps(rows, default=str)}


def lambda_api(connection):
    return handler.DataApi(
        "arn:cluster", "arn:secret", "workshop", PsycopgDataApiClient(connection)
    )


@pytest.fixture
def connection():
    with psycopg.connect(autocommit=True, row_factory=dict_row) as conn:
        with conn.cursor() as cursor:
            for statement in registry.DDL:
                cursor.execute(statement)
            cursor.execute(
                f"TRUNCATE {registry.SCHEMA}.worker_registry, {registry.SCHEMA}.authorizations"
            )
        yield conn


@pytest.fixture
def holder():
    """A second connection standing in for the settlement worker's backend."""
    with psycopg.connect(autocommit=False, row_factory=dict_row) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT pg_backend_pid() AS pid, backend_start::text AS backend_start "
                "FROM pg_stat_activity WHERE pid = pg_backend_pid()"
            )
            identity = cursor.fetchone()
        yield conn, identity
        if not conn.closed:
            conn.rollback()


def register(connection, identity, **overrides):
    fields = dict(
        run_id="friday-1",
        worker_run="settlement-17",
        owner="settlement",
        interruption="checkpoint",
        lifecycle="active",
        registry_version=7,
        restart_count=2,
        backend_pid=identity["pid"],
        backend_start=identity["backend_start"],
    )
    fields.update(overrides)
    registry.register_worker(connection, **fields)
    return fields


def issue(connection, fields, *, ttl=30, authorization_id="auth-1", **overrides):
    now = datetime.now(UTC)
    record = {
        "authorization_id": authorization_id,
        "run_id": fields["run_id"],
        "action": "request_checkpoint",
        "owner": fields["owner"],
        "worker_run": fields["worker_run"],
        "backend_pid": fields["backend_pid"],
        "backend_start": fields["backend_start"],
        "registry_version": fields["registry_version"],
        "restart_count": fields["restart_count"],
        "issued_at": now.isoformat(),
        "expires_at": (now + timedelta(seconds=ttl)).isoformat(),
        "consumed_at": None,
    }
    record.update(overrides)
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {registry.SCHEMA}.authorizations (authorization_id, run_id, action, "
            "owner, worker_run, backend_pid, backend_start, registry_version, restart_count, "
            "issued_at, expires_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                record["authorization_id"],
                record["run_id"],
                record["action"],
                record["owner"],
                record["worker_run"],
                record["backend_pid"],
                record["backend_start"],
                record["registry_version"],
                record["restart_count"],
                record["issued_at"],
                record["expires_at"],
            ),
        )
    return record


def binding_for(connection, fields):
    return registry.Binding.from_rows(
        fields, registry.live_identity(connection, fields["backend_pid"])
    )


def consumed_count(connection):
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT count(*) AS n FROM {registry.SCHEMA}.authorizations "
            "WHERE consumed_at IS NOT NULL"
        )
        return cursor.fetchone()["n"]


def consumed_by(connection, authorization_id):
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT consumed_by FROM {registry.SCHEMA}.authorizations WHERE authorization_id = %s",
            (authorization_id,),
        )
        return cursor.fetchone()["consumed_by"]


def wait_until_pid_gone(connection, pid, *, timeout=5.0, step=0.05):
    """Poll ``pg_stat_activity`` until ``pid`` is no longer connected."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_stat_activity WHERE pid = %s", (pid,))
            if cursor.fetchone() is None:
                return
        time.sleep(step)
    raise AssertionError(f"backend {pid} was still visible after {timeout}s")


def test_valid_record_is_consumed_exactly_once(connection, holder):
    _, identity = holder
    fields = register(connection, identity)
    record = issue(connection, fields)
    consumed = registry.consume_authorization(
        connection, record, binding_for(connection, fields), "test", action="request_checkpoint"
    )
    assert consumed["consumed_by"] == "test" and consumed["consumed_at"] is not None
    assert consumed_count(connection) == 1
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection,
            record,
            binding_for(connection, fields),
            "test",
            action="request_checkpoint",
        )
    assert info.value.kind == "REPLAYED"
    assert "consumed at" in info.value.reason
    assert consumed_count(connection) == 1
    assert consumed_by(connection, record["authorization_id"]) == "test"


def test_expired_record_is_rejected_and_untouched(connection, holder):
    _, identity = holder
    fields = register(connection, identity)
    record = issue(connection, fields, ttl=-1)
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, record, binding_for(connection, fields), "test", action="request_checkpoint"
        )
    assert info.value.kind == "EXPIRED" and consumed_count(connection) == 0
    assert "expired at" in info.value.reason


def test_missing_record_is_rejected(connection, holder):
    _, identity = holder
    fields = register(connection, identity)
    record = issue(connection, fields)
    record = {**record, "authorization_id": "never-issued"}
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, record, binding_for(connection, fields), "test", action="request_checkpoint"
        )
    assert info.value.kind == "MISSING" and consumed_count(connection) == 0
    assert info.value.reason == "no record never-issued"


def test_identity_change_between_authorization_and_action_is_rejected(connection, holder):
    conn, identity = holder
    fields = register(connection, identity)
    record = issue(connection, fields)
    binding = binding_for(connection, fields)
    conn.rollback()
    conn.close()  # the registered backend is gone; a later pid could be reused
    wait_until_pid_gone(connection, identity["pid"])
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, record, binding, "test", action="request_checkpoint"
        )
    assert info.value.kind == "BINDING_CHANGED" and consumed_count(connection) == 0
    assert "no longer live" in info.value.reason


def test_registry_restart_count_change_is_rejected(connection, holder):
    """A restart_count bump recorded in the registry after issuance is caught by
    ``_require_live_binding``'s registry re-read, not by the record comparison in
    ``_require_bound_fields`` (the record still matches the binding it was issued
    against).
    """
    _, identity = holder
    fields = register(connection, identity)
    record = issue(connection, fields)
    binding = binding_for(connection, fields)
    register(connection, identity, restart_count=3)
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, record, binding, "test", action="request_checkpoint"
        )
    assert info.value.kind == "BINDING_CHANGED"
    assert "registry changed" in info.value.reason
    assert consumed_count(connection) == 0


def test_retired_registry_row_is_rejected(connection, holder):
    """The record, the binding and the registry's version, restart_count and backend all
    still agree; only ``_require_live_binding``'s lifecycle check can reject this.
    """
    _, identity = holder
    fields = register(connection, identity)
    record = issue(connection, fields)
    binding = binding_for(connection, fields)
    register(connection, identity, lifecycle="retired")  # same version and restart_count
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, record, binding, "test", action="request_checkpoint"
        )
    assert info.value.kind == "BINDING_CHANGED"
    assert info.value.reason == (
        "registry changed since authorization: lifecycle 'retired' is not 'active'"
    )
    assert consumed_count(connection) == 0


def test_reowned_registry_row_is_rejected(connection, holder):
    """As above, but the registry row changed owner; only the owner check can reject it."""
    _, identity = holder
    fields = register(connection, identity)
    record = issue(connection, fields)
    binding = binding_for(connection, fields)
    register(connection, identity, owner="eta")  # same version and restart_count
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, record, binding, "test", action="request_checkpoint"
        )
    assert info.value.kind == "BINDING_CHANGED"
    assert info.value.reason == (
        "registry changed since authorization: owner 'eta' is not 'settlement'"
    )
    assert consumed_count(connection) == 0


@pytest.mark.parametrize("field", ["run_id", "worker_run", "owner", "restart_count"])
def test_stale_record_field_mismatch_is_rejected(connection, holder, field):
    """A record whose one bound field diverges from the binding is rejected by
    ``_require_bound_fields``'s record-vs-binding comparison alone. The registry
    lookup inside ``_require_live_binding`` is keyed by the binding's ``run_id``
    and ``worker_run``, not the record's, so it always finds the untouched
    registry row and cannot be the check that fires here.
    """
    _, identity = holder
    fields = register(connection, identity)
    binding = binding_for(connection, fields)
    mismatched = {
        "run_id": "another-run",
        "worker_run": "another-worker-run",
        "owner": "another-owner",
        "restart_count": fields["restart_count"] + 1,
    }
    record = issue(connection, fields, **{field: mismatched[field]})
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, record, binding, "test", action="request_checkpoint"
        )
    assert info.value.kind == "BINDING_CHANGED"
    assert "does not match the binding" in info.value.reason
    assert consumed_count(connection) == 0


def test_live_backend_start_mismatch_is_rejected(connection, holder):
    """A hand-built binding and a record sharing a fabricated ``backend_start``
    pass every static comparison against the registry (both were written with
    the same fabricated value, rendered in this session's own TimeZone so the
    text matches exactly). Only the live ``pg_stat_activity`` check in
    ``_require_live_binding`` can catch that the fabricated value no longer
    matches the backend that is actually live.
    """
    _, identity = holder
    with connection.cursor() as cursor:
        cursor.execute("SELECT (timestamptz '2000-01-01 00:00:00+00')::text AS rendered")
        fabricated_start = cursor.fetchone()["rendered"]
    fields = register(connection, identity, backend_start=fabricated_start)
    binding = registry.Binding(
        run_id=fields["run_id"],
        worker_run=fields["worker_run"],
        owner=fields["owner"],
        backend_pid=fields["backend_pid"],
        backend_start=fabricated_start,
        registry_version=fields["registry_version"],
        restart_count=fields["restart_count"],
    )
    record = issue(connection, fields, backend_start=fabricated_start)
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, record, binding, "test", action="request_checkpoint"
        )
    assert info.value.kind == "BINDING_CHANGED"
    assert "no longer live" in info.value.reason
    assert consumed_count(connection) == 0


def test_record_for_another_action_is_rejected(connection, holder):
    """A record issued for a different action is rejected by the action check in
    ``_require_bound_fields``, independent of the identity-tuple comparison
    (every other bound field still matches). ``execute_authorized`` never runs
    the guarded action either.
    """
    _, identity = holder
    fields = register(connection, identity)
    record = issue(connection, fields, action="terminate_backend")
    binding = binding_for(connection, fields)
    with pytest.raises(registry.AuthorizationRejected) as info:
        registry.consume_authorization(
            connection, record, binding, "test", action="request_checkpoint"
        )
    assert info.value.kind == "BINDING_CHANGED"
    assert "record authorizes" in info.value.reason and "request_checkpoint" in info.value.reason
    assert consumed_count(connection) == 0

    client = SimpleNamespace(authorize=lambda tool, b: record)
    ran = []
    with pytest.raises(registry.AuthorizationRejected) as info:
        gateway.execute_authorized(
            client,
            connection,
            "request_checkpoint",
            binding,
            action=lambda: ran.append(1),
            consumer="test",
        )
    assert info.value.kind == "BINDING_CHANGED"
    assert "record authorizes" in info.value.reason
    assert ran == [] and consumed_count(connection) == 0


def test_concurrent_consumers_serialize_on_the_row_lock(connection, holder):
    """The row lock, not application logic, is what makes consumption single-use.

    The loser must be rejected by the locked ``SELECT ... FOR UPDATE`` seeing
    ``consumed_at`` already set in ``_require_unconsumed_and_unexpired`` (the
    "consumed at" reason), not by the guarded ``UPDATE ... WHERE consumed_at IS
    NULL`` in ``_mark_consumed`` finding zero rows (the "consumed concurrently"
    reason) - the latter would mean the row lock never actually blocked B.
    """
    _, identity = holder
    fields = register(connection, identity)
    record = issue(connection, fields)
    binding = binding_for(connection, fields)
    authorization_id = record["authorization_id"]

    conn_a = psycopg.connect(autocommit=False, row_factory=dict_row)
    conn_b = psycopg.connect(autocommit=True, row_factory=dict_row)
    try:
        with conn_a.cursor() as cursor:
            cursor.execute(
                f"SELECT authorization_id FROM {registry.SCHEMA}.authorizations "
                "WHERE authorization_id = %s FOR UPDATE",
                (authorization_id,),
            )
            cursor.fetchone()

        with conn_b.cursor() as cursor:
            cursor.execute("SELECT pg_backend_pid() AS pid")
            b_pid = cursor.fetchone()["pid"]

        outcome: dict = {}

        def consume_on_b():
            try:
                registry.consume_authorization(
                    conn_b, record, binding, "second", action="request_checkpoint"
                )
            except registry.AuthorizationRejected as error:
                outcome["rejected"] = error
            except Exception as error:
                # broad on purpose: the thread must report any failure to the test
                outcome["error"] = error

        thread = threading.Thread(target=consume_on_b)
        thread.start()

        deadline = time.monotonic() + 5.0
        blocked = False
        while time.monotonic() < deadline:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", (b_pid,)
                )
                row = cursor.fetchone()
            if row is not None and row["wait_event_type"] == "Lock":
                blocked = True
                break
            time.sleep(0.05)
        assert blocked, "consumer B never showed up blocked on the row lock"

        with conn_a.cursor() as cursor:
            cursor.execute(
                f"UPDATE {registry.SCHEMA}.authorizations SET consumed_at = clock_timestamp(), "
                "consumed_by = 'first' WHERE authorization_id = %s",
                (authorization_id,),
            )
        conn_a.commit()

        thread.join(timeout=5.0)
        assert not thread.is_alive(), "consumer B never returned after A committed"
        assert outcome.get("error") is None, f"consumer B raised: {outcome.get('error')!r}"
        assert outcome.get("rejected") is not None
        assert outcome["rejected"].kind == "REPLAYED"
        assert "consumed at" in outcome["rejected"].reason
        assert consumed_by(connection, authorization_id) == "first"
    finally:
        conn_a.close()
        conn_b.close()


def test_execute_authorized_runs_the_action_only_after_consuming(connection, holder):
    _, identity = holder
    fields = register(connection, identity)
    binding = binding_for(connection, fields)
    record = issue(connection, fields, authorization_id="from-gateway")
    client = SimpleNamespace(authorize=lambda tool, b: record)
    sequence = []

    def action():
        sequence.append("action")
        assert consumed_by(connection, record["authorization_id"]) == "test"
        return "ok"

    consumed, result = gateway.execute_authorized(
        client, connection, "request_checkpoint", binding, action=action, consumer="test"
    )
    assert result == "ok" and sequence == ["action"] and consumed["consumed_by"] == "test"


@pytest.mark.parametrize("kind", ["DENIED", "UNAVAILABLE", "MALFORMED"])
def test_execute_authorized_never_runs_the_action_on_refusal(connection, holder, kind):
    _, identity = holder
    fields = register(connection, identity)
    binding = binding_for(connection, fields)

    def refuse(tool, b):
        raise gateway.PolicyRefused(kind, "test refusal")

    client = SimpleNamespace(authorize=refuse)
    ran = []
    with pytest.raises(gateway.PolicyRefused):
        gateway.execute_authorized(
            client,
            connection,
            "request_checkpoint",
            binding,
            action=lambda: ran.append(1),
            consumer="test",
        )
    assert ran == [] and consumed_count(connection) == 0


def test_execute_authorized_never_runs_the_action_on_a_replayed_record(connection, holder):
    _, identity = holder
    fields = register(connection, identity)
    binding = binding_for(connection, fields)
    record = issue(connection, fields, authorization_id="replay")
    client = SimpleNamespace(authorize=lambda tool, b: record)
    gateway.execute_authorized(
        client,
        connection,
        "request_checkpoint",
        binding,
        action=lambda: None,
        consumer="first",
    )
    ran = []
    with pytest.raises(registry.AuthorizationRejected) as info:
        gateway.execute_authorized(
            client,
            connection,
            "request_checkpoint",
            binding,
            action=lambda: ran.append(1),
            consumer="second",
        )
    assert info.value.kind == "REPLAYED" and ran == []
    assert "consumed at" in info.value.reason
    assert consumed_by(connection, "replay") == "first"


def test_the_lambda_stamps_authorizations_on_the_database_clock(connection, holder):
    """The executor Lambda's own SQL, run here, issues a record the consume path accepts.

    A 60-second lifetime is the ceiling the table's CHECK allows, so it only fits when
    ``issued_at`` and ``expires_at`` come from one clock read.
    """
    _, identity = holder
    fields = register(connection, identity)
    binding = binding_for(connection, fields)
    api = lambda_api(connection)
    decision = handler.evaluate(
        "request_checkpoint",
        binding.as_arguments("n-1"),
        api.registry_row(binding.run_id, binding.worker_run),
        api.live_row(binding.backend_pid),
    )
    assert decision["decision"] == "ALLOW", decision
    with connection.cursor() as cursor:
        cursor.execute("SELECT clock_timestamp() AS now")
        before = cursor.fetchone()["now"]
    stored = api.insert_authorization(decision["authorization"], 60)
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT issued_at, issued_at::text AS issued_text, expires_at::text AS expires_text, "
            f"expires_at - issued_at AS lifetime, clock_timestamp() AS now "
            f"FROM {registry.SCHEMA}.authorizations WHERE authorization_id = %s",
            (stored["authorization_id"],),
        )
        row = cursor.fetchone()
    assert (stored["issued_at"], stored["expires_at"]) == (row["issued_text"], row["expires_text"])
    assert row["lifetime"] == timedelta(seconds=60)
    assert before <= row["issued_at"] <= row["now"]
    consumed = registry.consume_authorization(
        connection, stored, binding, "test", action="request_checkpoint"
    )
    assert consumed["consumed_by"] == "test"


def test_the_table_refuses_a_lifetime_over_sixty_seconds(connection, holder):
    _, identity = holder
    fields = register(connection, identity)
    binding = binding_for(connection, fields)
    api = lambda_api(connection)
    decision = handler.evaluate(
        "request_checkpoint",
        binding.as_arguments("n-1"),
        api.registry_row(binding.run_id, binding.worker_run),
        api.live_row(binding.backend_pid),
    )
    with pytest.raises(psycopg.errors.CheckViolation, match="authorizations_lifetime_capped"):
        api.insert_authorization(decision["authorization"], 61)
    with pytest.raises(psycopg.errors.CheckViolation, match="authorizations_lifetime_capped"):
        issue(connection, fields, ttl=61)


def _provisioning_module():
    spec = importlib.util.spec_from_file_location(
        "provision_executor_login", ROOT / "scripts/provision-executor-login.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _provisioning_statements():
    return _provisioning_module().statements


def test_the_lambda_runs_under_exactly_the_provisioned_grants(connection, holder):
    """The executor login's grants cover the Lambda's three statements and nothing more.

    The role is created from ``statements()`` inside a transaction that is rolled back,
    so it never outlives the test. As that role, the registry and census reads and the
    stamping insert succeed; reading, updating or ``RETURNING`` from authorizations is
    refused, which is why the insert reads its stamps back from a CTE.
    """
    _, identity = holder
    fields = register(connection, identity)
    role = "agenteats_executor_probe"
    with psycopg.connect(autocommit=False, row_factory=dict_row) as conn:
        try:
            with conn.cursor() as cursor:
                for statement in _provisioning_statements()(role, "probe-password"):
                    cursor.execute(statement)
                cursor.execute(f"SET ROLE {role}")
            api = lambda_api(conn)
            binding = registry.Binding.from_rows(fields, api.live_row(identity["pid"]))
            decision = handler.evaluate(
                "request_checkpoint",
                binding.as_arguments("n-1"),
                api.registry_row(binding.run_id, binding.worker_run),
                api.live_row(binding.backend_pid),
            )
            assert decision["decision"] == "ALLOW", decision
            stored = api.insert_authorization(decision["authorization"], 30)
            assert stored["issued_at"] and stored["expires_at"]
            table = f"{registry.SCHEMA}.authorizations"
            refused = (
                f"SELECT authorization_id FROM {table}",
                f"UPDATE {table} SET consumed_at = clock_timestamp()",
                f"INSERT INTO {table} SELECT * FROM {table} LIMIT 0 RETURNING issued_at",
            )
            for sql in refused:
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    with conn.transaction(), conn.cursor() as cursor:
                        cursor.execute(sql)
        finally:
            conn.rollback()


def test_the_reader_login_gains_registry_read_idempotently(connection):
    """The grant runs through the same Data API call shape the script uses, twice.

    The reader role is created inside a transaction that is rolled back when this server
    has none, so it never outlives the test. As the reader, the registry is readable and
    the authorization table is not.
    """
    module = _provisioning_module()
    with psycopg.connect(autocommit=False, row_factory=dict_row) as conn:

        def execute(*, sql, parameters=()):
            values = {p["name"]: next(iter(p["value"].values())) for p in parameters}
            with conn.cursor() as cursor:
                cursor.execute(re.sub(r"(?<![:\w]):(\w+)", r"%(\1)s", sql), values)
                return {"records": cursor.fetchall() if cursor.description else []}

        try:
            if not execute(
                sql="SELECT 1 FROM pg_roles WHERE rolname = :role",
                parameters=[{"name": "role", "value": {"stringValue": module.READER}}],
            )["records"]:
                execute(sql=f"CREATE ROLE {module.READER} NOLOGIN")
            assert module.grant_reader(execute) is True
            assert module.grant_reader(execute) is True
            with conn.cursor() as cursor:
                cursor.execute(f"SET ROLE {module.READER}")
                cursor.execute(f"SELECT count(*) AS rows FROM {registry.SCHEMA}.worker_registry")
                assert cursor.fetchone()["rows"] >= 0
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with conn.transaction(), conn.cursor() as cursor:
                    cursor.execute(f"SELECT 1 FROM {registry.SCHEMA}.authorizations")
        finally:
            conn.rollback()
