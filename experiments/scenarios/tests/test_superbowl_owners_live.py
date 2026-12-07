"""Sunday's owners and observations on a real PostgreSQL 18 with wal2json.

Needs ``AURORA_LIVE_PG_TESTS=1``, a disposable database named by the libpq ``PG*``
variables, ``wal_level=logical`` and the wal2json plugin. The tests create
``weekend`` there, create and drop the cluster-wide ``orders_cdc`` slot in that
database, and churn ``user_sessions`` for one run ID each. They run the owner classes in
this process on their own sessions; authorizations are issued and consumed through the
real ``week_registry.consume_authorization`` path, as the lane does after the Gateway.
"""

import os
import secrets
import sys
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"
pytestmark = pytest.mark.skipif(
    not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and a PostgreSQL 18 with wal2json"
)
if LIVE:
    import psycopg
    import superbowl_evidence as evidence
    import superbowl_observe as observe
    import superbowl_runtime as runtime
    import week_schema
    from psycopg.rows import dict_row
    from superbowl_churn import Churn
    from superbowl_consumer import Consumer
    from superbowl_export import Export
    from superbowl_kitchen import Kitchen
    from superbowl_owner import Refused
    from week_registry import Binding, consume_authorization, live_identity, new_worker_run

KEY = "k" * 40
SLOT = "orders_cdc"


def connect(name="superbowl-test"):
    return psycopg.connect(autocommit=True, application_name=name, row_factory=dict_row)


def run_id():
    return f"superbowl-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{secrets.token_hex(4)}"


@pytest.fixture
def observer():
    connection = connect("sunday-observer")
    week_schema.ensure_schema(connection)
    yield connection
    connection.close()


@pytest.fixture
def run(tmp_path):
    identity = run_id()
    folder = tmp_path / identity
    folder.mkdir()
    (tmp_path / "current.txt").write_text(identity + "\n")
    return identity, folder


def config(run, owner, port):
    identity, folder = run
    return {
        "run_id": identity,
        "worker_run": new_worker_run(owner),
        "folder": str(folder),
        "state": str(folder / f"{owner}-state.json"),
        "port": port,
        "launch": "test",
        "slot_marker": str(folder / "slot-marker.json"),
    }


def authorize(connection, identity, worker_run, tool):
    """Issue a record as the executor would, then consume it as the lane does."""
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT run_id, worker_run, owner, backend_pid, backend_start::text AS backend_start,"
            " registry_version, restart_count FROM weekend.worker_registry"
            " WHERE run_id = %s AND worker_run = %s",
            (identity, worker_run),
        )
        row = cursor.fetchone()
    binding = Binding.from_rows(row, live_identity(connection, row["backend_pid"]))
    authorization_id = secrets.token_urlsafe(24)
    connection.execute(
        "INSERT INTO weekend.authorizations (authorization_id, run_id, action, owner,"
        " worker_run, backend_pid, backend_start, registry_version, restart_count, issued_at,"
        " expires_at) VALUES (%s, %s, %s, %s, %s, %s, %s::timestamptz, %s, %s,"
        " clock_timestamp(), clock_timestamp() + interval '30 seconds')",
        (
            authorization_id,
            binding.run_id,
            tool,
            binding.owner,
            binding.worker_run,
            binding.backend_pid,
            binding.backend_start,
            binding.registry_version,
            binding.restart_count,
        ),
    )
    return consume_authorization(
        connection, {"authorization_id": authorization_id}, binding, "superbowl-cli", action=tool
    )


def wait_for(predicate, timeout=30.0, interval=0.5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return predicate()


@pytest.fixture
def churn(run):
    connection = connect("session-service")
    worker = Churn(config(run, "session-service", 0), KEY, connection)
    thread = threading.Thread(target=worker.loop)
    thread.start()
    yield worker
    worker.done.set()
    thread.join(timeout=10)
    connection.close()


def test_the_export_pins_the_horizon_until_its_owner_releases_it(observer, run, churn):
    identity, _ = run
    assert wait_for(lambda: churn.ticks >= 8)
    baseline = observe.vacuum_pass(observer)
    assert baseline["n_dead_tup"] < evidence.MIN_DEAD_TUPLES
    holder_session = connect("halftime-revenue-export")
    export = Export(
        config(run, "reporting", 0),
        KEY,
        holder_session,
        lambda: connect("halftime-revenue-export-verify"),
    )
    export.register()
    export.hold()
    marker = observe.churn_marker(observer)
    before = wait_for(
        lambda: (s := observe.session_stats(observer))["n_dead_tup"] >= 1500 and s, timeout=60
    )
    held = observe.vacuum_pass(observer)
    assert held["vacuum_count"] > before["vacuum_count"]
    assert held["n_dead_tup"] >= evidence.CONSTRAINED_RETENTION * before["n_dead_tup"]
    pid = export.registration["backend_pid"]
    pinned = observe.census(observer, marker, pid)
    oldest = observe.oldest_holder(pinned)
    assert oldest["pid"] == pid and evidence.holder_kind(oldest) == "idle_backend"
    assert not evidence.newer_than_marker(pinned)
    with pytest.raises(Refused):
        export.release()
    assert observe.census(observer, marker, pid)["holder_pid_present"]
    authorize(observer, identity, export.worker_run, "release_horizon")
    at_release = observe.session_stats(observer)
    assert export.release()["status"] == "RELEASED"
    after = wait_for(
        lambda: (c := observe.census(observer, marker, pid)) and not c["holder_pid_present"] and c
    )
    assert evidence.newer_than_marker(after)
    reclaimed = wait_for(
        lambda: (
            observe.vacuum_pass(observer)["n_dead_tup"]
            <= (1 - evidence.MIN_RECLAIMED_FRACTION) * at_release["n_dead_tup"]
        ),
        timeout=30,
        interval=2,
    )
    assert reclaimed
    rows = observe.registry(observer, identity)
    assert [(r["owner"], r["lifecycle"], r["registry_version"]) for r in rows] == [
        ("reporting", "released", 2)
    ]


DEAD_PAGES = 20
DEAD_ITEMS_SQL = """
WITH pages AS (
  SELECT DISTINCT (ctid::text::point)[0] AS page FROM weekend.user_sessions
   WHERE run_id = %(run)s ORDER BY 1 LIMIT %(pages)s
)
DELETE FROM weekend.user_sessions
 WHERE run_id = %(run)s AND (ctid::text::point)[0] IN (SELECT page FROM pages)
"""


def test_a_vacuum_pass_removes_the_dead_items_a_plain_vacuum_leaves(observer, run):
    """A plain VACUUM skips index vacuuming when under 2% of the table's pages hold dead items,
    leaving their line pointers, and ANALYZE counts those as dead tuples. On Aurora a healthy
    start's VACUUM of a table an earlier run had bloated left 5,251 of them in 87 of 4,901 pages,
    so the healthy window failed with no horizon held. The lane's pass must remove them."""
    identity, _ = run
    observer.execute("ALTER TABLE weekend.user_sessions SET (autovacuum_enabled = off)")
    try:
        observer.execute(
            "INSERT INTO weekend.user_sessions"
            " (run_id, session_id, user_id, connected_at, last_seen_at, heartbeat)"
            " SELECT %s, gen_random_uuid(), 'user-' || n, now(), now(), 0"
            " FROM generate_series(1, 200000) n",
            (identity,),
        )
        observe.vacuum_pass(observer)
        # Another session deletes, as the churn does: ANALYZE subtracts its own session's
        # unflushed changes from its estimate, and a closed session has flushed them.
        with connect("session-service") as churn:
            deleted = churn.execute(DEAD_ITEMS_SQL, {"run": identity, "pages": DEAD_PAGES}).rowcount
        observer.execute("VACUUM weekend.user_sessions")
        assert observe.session_stats(observer)["n_dead_tup"] >= deleted
        assert observe.vacuum_pass(observer)["n_dead_tup"] < evidence.MIN_DEAD_TUPLES
    finally:
        observer.execute("DELETE FROM weekend.user_sessions WHERE run_id = %s", (identity,))
        observer.execute("ALTER TABLE weekend.user_sessions RESET (autovacuum_enabled)")


def test_an_active_backend_holding_a_snapshot_is_classified_as_active(observer, run):
    blocker = connect("psql")
    thread = threading.Thread(
        target=lambda: blocker.execute(
            "BEGIN ISOLATION LEVEL REPEATABLE READ; SELECT pg_sleep(3); COMMIT"
        )
    )
    thread.start()
    try:
        found = wait_for(
            lambda: next(
                (
                    r
                    for r in observe.census(observer)["backends"]
                    if r["application_name"] == "psql"
                ),
                None,
            ),
            timeout=5,
            interval=0.2,
        )
        assert found and evidence.holder_kind(found) == "active_backend"
    finally:
        thread.join(timeout=10)
        blocker.close()


@pytest.fixture
def slot(observer):
    migrate(observer, 1)
    existing = observe.slot(observer)
    if existing is not None:
        pytest.skip("an orders_cdc slot already exists on this server; not ours to drop")
    created = observer.execute(
        "SELECT lsn::text AS lsn FROM pg_create_logical_replication_slot(%s, 'wal2json')",
        (SLOT,),
    ).fetchone()
    yield created["lsn"]
    if observe.slot(observer) is not None:
        observer.execute("SELECT pg_drop_replication_slot(%s)", (SLOT,))
    observer.execute(f"ALTER TABLE {ORDERS} ALTER COLUMN schema_version DROP DEFAULT")


def write_marker(folder, identity, lsn):
    import json

    (folder / "slot-marker.json").write_text(
        json.dumps(
            {
                "run_id": identity,
                "slot": SLOT,
                "state": "CREATED",
                "initial_lsn": lsn,
                "marker_id": str(uuid.uuid4()),
            }
        )
    )


def insert_orders(connection, identity, count):
    """Orders as Sunday's checkout writes them: ``schema_version`` from the column default."""
    orders = [str(uuid.uuid4()) for _ in range(count)]
    for order in orders:
        connection.execute(
            "INSERT INTO weekend.checkout_orders (run_id, order_id, event_id,"
            " merchant_id) VALUES (%s, %s, %s, 'merchant-sunday')",
            (identity, order, str(uuid.uuid4())),
        )
    return orders


ORDERS = "weekend.checkout_orders"


def migrate(connection, version):
    connection.execute(f"ALTER TABLE {ORDERS} ALTER COLUMN schema_version SET DEFAULT {version}")


def drain(worker, expected, attempts=10):
    for _ in range(attempts):
        worker.step()
        if worker.queue.count() >= expected:
            return


def test_the_consumer_preserves_the_slot_through_a_schema_pause(observer, run, slot):
    identity, folder = run
    write_marker(folder, identity, slot)
    consumer_session = connect("orders-cdc-consumer")
    consumer = Consumer(config(run, "orders_cdc", 0), KEY, consumer_session)
    consumer.register()
    kitchen_session = connect("kitchen-ticket-service")
    kitchen = Kitchen(config(run, "kitchen", 0), KEY, kitchen_session)
    kitchen.register()
    insert_orders(observer, identity, 5)
    consumer.step()
    kitchen.step()
    assert consumer.queue.count() == 5 and kitchen.ledger.count() == 5
    insert_orders(observer, identity, 2)
    migrate(observer, 2)
    migrated = insert_orders(observer, identity, 3)
    drain(consumer, 7)
    assert consumer.queue.count() == 7
    preserved = observe.slot(observer)["confirmed_flush_lsn"]
    with pytest.raises(Exception, match="does not support order schema 2"):
        consumer.step()
    assert consumer.rejected == [{"order_id": migrated[0], "schema_version": 2}]
    assert observe.slot(observer)["confirmed_flush_lsn"] == preserved
    with pytest.raises(Refused):
        consumer.resume()
    authorize(observer, identity, consumer.worker_run, "resume_consumer")
    assert consumer.resume()["status"] == "RESUMED"
    drain(consumer, 10)
    kitchen.step()
    assert consumer.queue.count() == 10 and kitchen.ledger.count() == 10
    authorize(observer, identity, consumer.worker_run, "resume_consumer")
    with pytest.raises(Refused, match="already resumed"):
        consumer.resume()
    assert consumer.state["resumed_from"] == preserved
    journal = [__import__("json").loads(line) for line in consumer.journal.read_text().splitlines()]
    assert evidence._contiguous(journal)
    assert journal[-1]["before"] == preserved
    assert observe.slot(observer)["confirmed_flush_lsn"] == journal[-1]["target"]
    registered = {r["owner"]: r for r in observe.registry(observer, identity)}
    assert registered["orders_cdc"]["restart_count"] == 2
    assert registered["kitchen"]["backend_pid"] == kitchen.registration["backend_pid"]
    consumer.queue.close()
    kitchen.ledger.close()
    consumer_session.close()
    kitchen_session.close()


def test_a_recreated_slot_cannot_be_resumed_as_the_preserved_one(observer, run, slot):
    identity, folder = run
    write_marker(folder, identity, slot)
    session = connect("orders-cdc-consumer")
    consumer = Consumer(config(run, "orders_cdc", 0), KEY, session)
    consumer.register()
    insert_orders(observer, identity, 2)
    consumer.step()
    migrate(observer, 2)
    insert_orders(observer, identity, 2)
    observer.execute("SELECT pg_drop_replication_slot(%s)", (SLOT,))
    observer.execute("SELECT pg_create_logical_replication_slot(%s, 'wal2json')", (SLOT,))
    authorize(observer, identity, consumer.worker_run, "resume_consumer")
    with pytest.raises(Refused, match="preserved slot position"):
        consumer.resume()
    assert consumer.state["status"] == "RECONCILIATION_REQUIRED"
    with pytest.raises(Refused, match="no consumed resume_consumer"):
        consumer.resume()
    consumer.queue.close()
    session.close()


def test_a_stopped_kitchen_resumes_only_with_its_own_authorization(observer, run, slot):
    identity, folder = run
    write_marker(folder, identity, slot)
    session = connect("kitchen-ticket-service")
    kitchen = Kitchen(config(run, "kitchen", 0), KEY, session)
    kitchen.register()
    consumer_session = connect("orders-cdc-consumer")
    consumer = Consumer(config(run, "orders_cdc", 0), KEY, consumer_session)
    consumer.register()
    kitchen.fault()
    insert_orders(observer, identity, 3)
    consumer.step()
    assert kitchen.step() == 0 and kitchen.ledger.count() == 0
    authorize(observer, identity, consumer.worker_run, "resume_consumer")
    with pytest.raises(Refused):
        kitchen.resume()
    authorize(observer, identity, kitchen.worker_run, "resume_kitchen")
    assert kitchen.resume()["status"] == "RESUMED"
    assert kitchen.step() == 3
    authorize(observer, identity, kitchen.worker_run, "resume_kitchen")
    with pytest.raises(Refused, match="already resumed"):
        kitchen.resume()
    consumer.queue.close()
    kitchen.ledger.close()
    consumer_session.close()
    session.close()


def forge(connection, owner, *, pid=None, consumed=True):
    """Insert a record for the owner's worker directly, as no executor or lane would."""
    registration = owner.registration
    connection.execute(
        "INSERT INTO weekend.authorizations (authorization_id, run_id, action, owner,"
        " worker_run, backend_pid, backend_start, registry_version, restart_count, issued_at,"
        " expires_at, consumed_at, consumed_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s,"
        " clock_timestamp(), clock_timestamp() + interval '30 seconds',"
        " CASE WHEN %s THEN clock_timestamp() END, 'forged')",
        (
            secrets.token_urlsafe(24),
            owner.run_id,
            owner.tool,
            owner.owner,
            owner.worker_run,
            pid or registration["backend_pid"],
            registration["backend_start"],
            registration["registry_version"],
            registration["restart_count"],
            consumed,
        ),
    )


def test_an_owner_ignores_records_that_are_unconsumed_or_name_another_session(observer, run):
    session = connect("kitchen-ticket-service")
    kitchen = Kitchen(config(run, "kitchen", 0), KEY, session)
    kitchen.register()
    kitchen.fault()
    forge(observer, kitchen, consumed=False)
    with pytest.raises(Refused):
        kitchen.resume()
    forge(observer, kitchen, pid=observer.info.backend_pid)
    with pytest.raises(Refused):
        kitchen.resume()
    assert kitchen.state["status"] == "STOPPED"
    forge(observer, kitchen)
    assert kitchen.resume()["status"] == "RESUMED"
    kitchen.ledger.close()
    session.close()


def test_this_server_can_decode_with_wal2json(observer):
    assert observe.decoding_problem(observer) is None


def test_the_census_counts_a_session_that_holds_only_a_transaction_id(observer):
    """A READ COMMITTED session that wrote holds the horizon with its xid alone."""
    writer = connect("psql")
    snapshot = connect("halftime-revenue-export")
    try:
        writer.execute("BEGIN")
        writer.execute("SELECT pg_current_xact_id()")
        snapshot.execute("BEGIN ISOLATION LEVEL REPEATABLE READ")
        snapshot.execute("SELECT 1")
        census = observe.census(observer, None, snapshot.info.backend_pid)
        rows = {r["application_name"]: r for r in census["backends"]}
        assert "psql" in rows
        assert rows["psql"]["xmin_age"] >= rows["halftime-revenue-export"]["xmin_age"]
        assert evidence._oldest_is_holder(census)[0] is False
    finally:
        writer.execute("ROLLBACK")
        snapshot.execute("ROLLBACK")
        writer.close()
        snapshot.close()


def test_a_reused_pid_is_not_the_holder(observer):
    session = connect("halftime-revenue-export")
    try:
        row = observer.execute(
            "SELECT pid, backend_start FROM pg_stat_activity WHERE pid = %s",
            (session.info.backend_pid,),
        ).fetchone()
        started = row["backend_start"].isoformat()
        assert observe.census(observer, None, row["pid"], started)["holder_pid_present"]
        other = "2001-01-01T00:00:00+00:00"
        assert not observe.census(observer, None, row["pid"], other)["holder_pid_present"]
    finally:
        session.close()


def test_orders_carry_their_schema_version_and_the_database_clock(observer, run):
    identity, _ = run
    migrate(observer, 1)
    try:
        insert_orders(observer, identity, 1)
        migrate(observer, 2)
        moment = observe.database_now(observer)
        insert_orders(observer, identity, 1)
    finally:
        observer.execute(f"ALTER TABLE {ORDERS} ALTER COLUMN schema_version DROP DEFAULT")
    rows = observe.committed_orders(observer, identity)
    assert [row["schema_version"] for row in rows] == [1, 2]
    assert datetime.fromisoformat(moment).tzinfo is not None


def column_default(connection):
    return connection.execute(
        "SELECT column_default FROM information_schema.columns WHERE table_schema = "
        "'weekend' AND table_name = 'checkout_orders' AND column_name = 'schema_version'"
    ).fetchone()["column_default"]


def test_a_default_change_behind_another_sessions_lock_refuses_and_changes_nothing(
    observer, monkeypatch
):
    monkeypatch.setattr(runtime, "LOCK_TIMEOUT", "300ms")
    migrate(observer, 1)
    holder = psycopg.connect(application_name="superbowl-reader", row_factory=dict_row)
    try:
        holder.execute(f"SELECT count(*) FROM {ORDERS}")
        began = time.monotonic()
        with pytest.raises(ValueError, match="holds a lock"):
            runtime.set_order_default(observer, 2)
        assert time.monotonic() - began < 5
        assert column_default(observer) == "1"
        holder.rollback()
        requested = runtime.set_order_default(observer, 2)
        assert column_default(observer) == "2"
        assert datetime.fromisoformat(requested).tzinfo is not None
    finally:
        holder.close()
        observer.execute(f"ALTER TABLE {ORDERS} ALTER COLUMN schema_version DROP DEFAULT")
