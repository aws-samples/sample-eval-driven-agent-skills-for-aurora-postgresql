"""The named queries in a real psql, on the lanes' own schemas (needs ``AURORA_LIVE_PG_TESTS=1``).

A disposable PostgreSQL 18 named by the libpq ``PG*`` variables, and ``psql`` 15 or later on
``PATH``. The test creates ``midweek`` and ``weekend`` with the lanes' own setup code and tags
its rows with a run of its own; it removes them afterwards.
"""

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import midweek_runtime  # noqa: E402
import psql_session  # noqa: E402
import week_schema  # noqa: E402
from test_psql_toolkit import BANNER_WARNING, FOLDERS, queries  # noqa: E402

LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"
live = pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and a PostgreSQL 18")
RUN = "friday-20260930T021550Z-0393b4bc"
LOCKED_MERCHANT = "restaurant-42"


@pytest.fixture(scope="module")
def database():
    """A connection with the lanes' schemas created and one run's rows in them."""
    import psycopg

    if shutil.which("psql") is None:
        pytest.fail("psql 15 or later must be on PATH for the live psql tests")
    with psycopg.connect(autocommit=True) as connection:
        for statement in midweek_runtime.SCHEMA_STATEMENTS:
            connection.execute(statement)
        week_schema.ensure_schema(connection)
        clear_run(connection)
        connection.execute(
            "INSERT INTO weekend.merchants (run_id, merchant_id, balance_minor) VALUES (%s, %s, 0)",
            (RUN, LOCKED_MERCHANT),
        )
        connection.execute(
            "INSERT INTO weekend.checkout_orders (run_id, order_id, event_id, merchant_id, "
            "schema_version) VALUES (%s, 'order-1', 'event-1', %s, 2)",
            (RUN, LOCKED_MERCHANT),
        )
        connection.execute(
            "INSERT INTO midweek.checkout_orders (order_id, run_id, service, version, "
            "redundant_set) VALUES ('psql-toolkit-order', %s, 'checkout-service', 1, true)",
            (RUN,),
        )
        yield connection
        clear_run(connection)


def clear_run(connection):
    connection.execute("DELETE FROM weekend.checkout_orders WHERE run_id = %s", (RUN,))
    connection.execute("DELETE FROM weekend.merchants WHERE run_id = %s", (RUN,))
    connection.execute("DELETE FROM midweek.checkout_orders WHERE run_id = %s", (RUN,))


def psql(lab, script, *, run_id=RUN, timeout=60):
    """Run ``script`` in the lab's session, started exactly as the CLI starts it."""
    folder = ROOT / "labs" / FOLDERS[lab]
    environment = psql_session.session_environment(folder, os.environ)
    arguments = psql_session.psql_arguments(shutil.which("psql"), folder, run_id, inspect=False)
    return subprocess.run(  # noqa: S603 - the psql on PATH and the session's own arguments
        arguments,
        input=script,
        capture_output=True,
        text=True,
        env=environment,
        timeout=timeout,
    )


@live
@pytest.mark.parametrize("lab", FOLDERS)
def test_every_named_query_runs_without_error(database, lab):
    names = list(queries(lab))
    script = "\\set ON_ERROR_STOP on\n" + "".join(f":{name}\n" for name in names)
    result = psql(lab, script)
    assert result.returncode == 0, result.stderr
    assert "ERROR" not in result.stderr
    assert result.stdout.count("row") >= len(names)


@live
@pytest.mark.parametrize("lab", FOLDERS)
def test_the_banner_names_the_lab_the_run_and_the_queries(database, lab):
    result = psql(lab, "")
    assert result.returncode == 0, result.stderr
    assert f"Run: {RUN}" in result.stdout
    assert BANNER_WARNING in result.stdout
    assert "Statements stop after 15 seconds, lock waits after 1 second." in result.stdout
    assert "\\watch 5 after one to repeat it every 5 seconds" in result.stdout
    for name in queries(lab):
        assert re.search(rf"^ :{name}\s+\| \S", result.stdout, re.MULTILINE), name


@live
@pytest.mark.parametrize("lab", FOLDERS)
def test_the_banner_says_when_there_is_no_run(database, lab):
    result = psql(lab, "", run_id="")
    assert result.returncode == 0, result.stderr
    assert "No live run: run_id is empty" in result.stdout
    assert "Run: " not in result.stdout


@live
def test_help_lists_the_shortcuts_again(database):
    result = psql("midweek", ":help\n")
    assert result.stdout.count(":backends") == 2
    assert result.stdout.count("(13 rows)") == 2


@live
def test_watch_repeats_a_shortcut(database):
    result = psql("midweek", ":orders\n\\watch i=1 c=2\n")
    assert result.returncode == 0, result.stderr
    runs = result.stdout.count("checkout-service")
    assert runs == 3, "the shortcut once, then \\watch repeats it twice"


@live
def test_the_session_has_the_settings_the_cli_promises(database):
    result = psql(
        "friday",
        "\\pset tuples_only on\n\\pset format unaligned\n"
        "SELECT current_setting('application_name'), current_setting('statement_timeout'), "
        "current_setting('lock_timeout'), current_setting('default_transaction_read_only'), "
        "current_setting('idle_in_transaction_session_timeout'), "
        "current_setting('idle_session_timeout');\n",
    )
    assert "incident-lab-psql|15s|1s|on|1min|20min" in result.stdout, result.stdout + result.stderr


@live
def test_the_session_refuses_a_write(database):
    result = psql("midweek", "CREATE TABLE incident_lab_psql_probe (i int);\n")
    assert "cannot execute CREATE TABLE in a read-only transaction" in result.stderr
    assert not database.execute("SELECT to_regclass('incident_lab_psql_probe')").fetchone()[0]


@live
def test_the_session_refuses_to_change_the_run_data(database):
    result = psql("midweek", "DELETE FROM midweek.checkout_orders;\n")
    assert "read-only transaction" in result.stderr
    count = database.execute(
        "SELECT count(*) FROM midweek.checkout_orders WHERE run_id = %s", (RUN,)
    ).fetchone()[0]
    assert count == 1


@live
def test_a_statement_stops_after_fifteen_seconds(database):
    started = time.monotonic()
    result = psql("midweek", "SELECT pg_sleep(60);\n")
    assert "canceling statement due to statement timeout" in result.stderr
    assert 14 < time.monotonic() - started < 30


@live
def test_the_queries_read_this_runs_rows_and_nobody_elses(database):
    mine = psql("midweek", ":orders\n")
    other = psql("midweek", ":orders\n", run_id="midweek-20260101T000000Z-00000000")
    assert "checkout-service" in mine.stdout and "(1 row)" in mine.stdout
    assert "(0 rows)" in other.stdout
    friday = psql("friday", ":checkouts\n")
    assert LOCKED_MERCHANT in friday.stdout


@live
def test_statements_reports_whether_pg_stat_statements_is_there(database):
    installed = database.execute(
        "SELECT count(*) FROM pg_extension WHERE extname = 'pg_stat_statements'"
    ).fetchone()[0]
    result = psql("midweek", ":statements\n")
    assert "ERROR" not in result.stderr, result.stderr
    if installed:
        assert "total_ms" in result.stdout
    else:
        assert "pg_stat_statements is not installed in this database" in result.stdout


class Blocker:
    """A writer that holds a merchant row open, and a checkout that waits on it."""

    def __init__(self):
        import psycopg

        self.holder = psycopg.connect(autocommit=False, application_name="payout-job:weekly")
        self.waiter = psycopg.connect(autocommit=False, application_name="checkout-probe")

    def update(self, connection, amount):
        connection.execute(
            "UPDATE weekend.merchants SET balance_minor = %s WHERE run_id = %s "
            "AND merchant_id = %s",
            (amount, RUN, LOCKED_MERCHANT),
        )

    def __enter__(self):
        self.update(self.holder, 1)
        self.thread = threading.Thread(target=self.wait)
        self.thread.start()
        for _ in range(100):
            time.sleep(0.1)
            waiting = self.holder.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE application_name = 'checkout-probe' "
                "AND wait_event_type = 'Lock'"
            ).fetchone()[0]
            if waiting:
                return self
        pytest.fail("the second writer never started waiting on the row")

    def wait(self):
        self.update(self.waiter, 2)
        self.waiter.commit()

    def __exit__(self, *exception):
        self.holder.rollback()
        self.thread.join(timeout=30)
        self.waiter.rollback()
        self.holder.close()
        self.waiter.close()


@live
def test_the_lock_queries_show_the_blocker_and_who_waits_on_it(database):
    with Blocker() as blocker:
        holder = blocker.holder.info.backend_pid
        blockers = psql("friday", ":blockers\n")
        locks = psql("friday", ":lockgraph\n")
        rowlocks = psql("friday", ":rowlocks\n")
        oldest = psql("friday", ":longest\n")
        waits = psql("friday", ":waits\n")
    assert "checkout-probe" in blockers.stdout and "payout-job:weekly" in blockers.stdout
    assert "idle in transaction" in blockers.stdout
    assert "payout-job:weekly" in locks.stdout and "checkout-probe" in locks.stdout
    # The holder's row lock is in the row itself: the table shows relation locks, and the first
    # waiter's own wait is on the holder's transaction ID, which :waits and the lock graph show.
    assert "RowExclusiveLock" in rowlocks.stdout and "relation" in rowlocks.stdout
    assert "transactionid" not in rowlocks.stdout
    blocked_by = re.search(r"checkout-probe.*?\{(\d+)\}", locks.stdout)
    assert blocked_by and int(blocked_by.group(1)) == holder
    assert "payout-job:weekly" in oldest.stdout
    assert "checkout-probe" in waits.stdout and "transactionid" in waits.stdout


@live
def test_horizon_lists_the_idle_transaction_that_holds_it(database):
    with Blocker():
        result = psql("superbowl", ":horizon\n")
        holders = psql("superbowl", ":holders\n")
        sessions = psql("superbowl", ":sessions\n")
    assert "payout-job:weekly" in result.stdout and "idle in transaction" in result.stdout
    assert "client backend" in result.stdout
    assert holders.returncode == 0 and "ERROR" not in holders.stderr
    assert "payout-job:weekly" in sessions.stdout
    assert "incident-lab-psql" not in sessions.stdout


@live
def test_pins_and_headroom_read_the_hosts_proxy_and_region(database, monkeypatch):
    monkeypatch.setenv("MIDWEEK_PROXY_NAME", "dat432-proxy")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    result = psql("midweek", ":pins\n:headroom\n")
    assert "ProxyName,Value=dat432-proxy" in result.stdout
    assert "--region us-east-1" in result.stdout
    assert "describe-db-proxy-target-groups for dat432-proxy" in result.stdout


@live
def test_pins_says_so_when_the_host_does_not_name_the_proxy(database, monkeypatch):
    monkeypatch.delenv("MIDWEEK_PROXY_NAME", raising=False)
    monkeypatch.delenv("AWS_REGION", raising=False)
    result = psql("midweek", ":pins\n:headroom\n")
    assert "Not available: MIDWEEK_PROXY_NAME or AWS_REGION is not set" in result.stdout
    assert "MIDWEEK_PROXY_NAME is not set in this shell" in result.stdout


@live
def test_the_read_only_setting_does_not_stop_ending_another_session(database):
    import psycopg

    victim = psycopg.connect(autocommit=True, application_name="psql-toolkit-victim")
    victim_pid = victim.info.backend_pid
    result = psql("midweek", f"SELECT pg_terminate_backend({victim_pid});\n")
    assert result.returncode == 0 and "ERROR" not in result.stderr, result.stderr
    with pytest.raises(psycopg.OperationalError):
        victim.execute("SELECT 1")


@live
def test_start_renames_an_older_clusters_generation_column_and_keeps_its_rows():
    import psycopg

    def columns(connection):
        rows = connection.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'midweek' AND table_name = 'checkout_orders'"
        ).fetchall()
        return {row[0] for row in rows}

    with psycopg.connect() as connection:  # one transaction, rolled back on exit
        connection.execute("CREATE SCHEMA IF NOT EXISTS midweek")
        connection.execute("DROP TABLE IF EXISTS midweek.checkout_orders")
        connection.execute(
            "CREATE TABLE midweek.checkout_orders (order_id text PRIMARY KEY, run_id text NOT NULL, "
            "service text NOT NULL, generation integer NOT NULL, redundant_set boolean NOT NULL, "
            "committed_at timestamptz NOT NULL DEFAULT clock_timestamp())"
        )
        connection.execute(
            "INSERT INTO midweek.checkout_orders (order_id, run_id, service, generation, "
            "redundant_set) VALUES ('older-order', 'older-run', 'checkout-service', 2, false)"
        )
        for _ in range(2):  # a second start finds nothing left to rename
            for statement in midweek_runtime.SCHEMA_STATEMENTS:
                connection.execute(statement)
        assert "generation" not in columns(connection)
        assert "version" in columns(connection)
        row = connection.execute(
            "SELECT version FROM midweek.checkout_orders WHERE order_id = 'older-order'"
        ).fetchone()
        assert row == (2,)
        connection.rollback()


@live
def test_set_turns_the_read_only_default_off(database):
    script = (
        "SET default_transaction_read_only = off;\n"
        "CREATE TEMP TABLE incident_lab_psql_probe (i int);\n"
    )
    result = psql("midweek", script)
    assert "ERROR" not in result.stderr, result.stderr
