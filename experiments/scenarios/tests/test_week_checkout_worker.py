"""WeekCheckoutWorker's optional participant-host properties, run for real.

Needs JDK 21 and ``DAT432_JDBC_ARCHIVE`` pointing at the pinned ``midweek-jdbc.zip``
(``scripts/prepare-midweek-runtime.py package``); the database test also needs
``AURORA_LIVE_PG_TESTS=1`` and a disposable PostgreSQL 18 named by the ``PG*`` variables.
"""

import importlib.util
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
ARCHIVE = os.environ.get("DAT432_JDBC_ARCHIVE")
JAVA_HOME = os.environ.get("JAVA_HOME", "")
JAVA = Path(JAVA_HOME) / "bin/java"
pytestmark = pytest.mark.skipif(
    not ARCHIVE or not JAVA.is_file(),
    reason="needs DAT432_JDBC_ARCHIVE and a JDK 21 in JAVA_HOME",
)
LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"
KEY = "k" * 40
PORT = 18107
CONTROLLER_LEASE = Path("/opt/dat432-v2-midweek/controller-lease/owner")
WEEK_RUN = "week-a-0a1b2c3d"


def lane_run(lab="friday"):
    return f"{lab}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{secrets.token_hex(4)}"


@pytest.fixture(scope="module")
def runtime(tmp_path_factory):
    spec = importlib.util.spec_from_file_location(
        "midweek_runtime_bundle", ROOT / "scripts/prepare-midweek-runtime.py"
    )
    bundle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bundle)
    destination = tmp_path_factory.mktemp("runtime")
    path = os.environ["PATH"]
    os.environ["PATH"] = f"{JAVA.parent}{os.pathsep}{path}"
    try:
        bundle.install(Path(ARCHIVE), destination)
    finally:
        os.environ["PATH"] = path
    yield destination
    shutil.rmtree(destination)


def properties(folder, **values):
    sys.path.insert(0, str(ROOT / "workshop/live"))
    import lane

    settings = {
        "run": values.pop("run", lane_run()),
        "service": "checkout-service-test",
        "events": str(folder / f"events-{secrets.token_hex(4)}.jsonl"),
        "workers": 2,
        "poolSize": 2,
        "durationSeconds": 15,
        **values,
    }
    path = folder / f"worker-{secrets.token_hex(4)}.properties"
    path.write_text(lane.properties(settings))
    return path, settings


def start(runtime, path, *, user="postgres"):
    process = subprocess.Popen(  # noqa: S603 - test-owned JDK and compiled workload
        [str(JAVA), "-cp", f"{runtime}{os.pathsep}{runtime}/*", "WeekCheckoutWorker", str(path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    # A password-authenticating server needs it; a trust server (local, CI) ignores it.
    password = os.environ.get("PGPASSWORD", "unused")
    process.stdin.write(f"user={user}\npassword={password}\ncontrolKey={KEY}\n".encode())
    process.stdin.close()
    return process


def refused(runtime, tmp_path, **values):
    owner = tmp_path / "owner"
    path, settings = properties(tmp_path, ownershipFile=str(owner), **values)
    owner.write_text(settings["run"])
    process = start(runtime, path)
    output = process.stdout.read().decode()
    assert process.wait(timeout=30) != 0
    return output


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"port": 18110}, "bounded week contract"),
        ({"port": 18100}, "bounded week contract"),
        ({"sslmode": "trust-me"}, "Connection settings"),
        ({"checkoutTimeoutMs": "0"}, "Connection settings"),
        ({"checkoutTimeoutMs": "25s"}, "Connection settings"),
        ({"merchantId": "42; DROP"}, "Connection settings"),
        ({"schemaFromDefault": "yes"}, "bounded week contract"),
    ],
)
def test_out_of_contract_settings_are_refused_before_any_connection(
    runtime, tmp_path, values, message
):
    assert message in refused(runtime, tmp_path, **values)


def request(path, method="GET"):
    request = urllib.request.Request(
        f"http://127.0.0.1:{PORT}{path}",
        method=method,
        data=b"" if method == "POST" else None,
        headers={"Authorization": f"Bearer {KEY}"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - loopback test
        return response.status, json.load(response)


def wait_for(condition, timeout=30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = condition()
        except (OSError, ValueError):
            result = None
        if result:
            return result
        time.sleep(0.2)
    raise AssertionError("condition not met in time")


def controller(runtime, tmp_path, **values):
    """Start in controller mode (no ownershipFile) and return the refusal output."""
    if CONTROLLER_LEASE.exists():
        pytest.skip("a controller lease exists on this host")
    path, _ = properties(tmp_path, **values)
    process = start(runtime, path)
    output = process.stdout.read().decode()
    assert process.wait(timeout=30) != 0
    return output


def test_without_an_ownership_file_the_controller_lease_decides(runtime, tmp_path):
    output = controller(runtime, tmp_path, run=WEEK_RUN)
    assert "The controller must own this exact week run" in output


@pytest.mark.parametrize(
    ("run", "duration", "message"),
    [
        # Passes the run pattern and the cap; only the absent controller lease refuses it.
        (WEEK_RUN, 1200, "The controller must own this exact week run"),
        (WEEK_RUN, 1201, "bounded week contract"),
        (lane_run(), 1200, "does not match the controller"),
    ],
    ids=["week-run-1200-reaches-the-lease", "1201-refused", "lane-run-refused"],
)
def test_controller_mode_keeps_the_week_run_and_the_1200_second_cap(
    runtime, tmp_path, run, duration, message
):
    assert message in controller(runtime, tmp_path, run=run, durationSeconds=duration)


@pytest.mark.parametrize(
    ("port", "message"),
    [(18101, "The controller must own this exact week run"), (18102, "bounded week contract")],
    ids=["18101-reaches-the-lease", "18102-refused"],
)
def test_controller_mode_keeps_port_18101_only(runtime, tmp_path, port, message):
    assert message in controller(runtime, tmp_path, run=WEEK_RUN, port=port)


@pytest.mark.parametrize(
    ("run", "duration", "message"),
    [
        (lane_run(), 14401, "bounded week contract"),
        (WEEK_RUN, 14400, "does not match the participant lane"),
        (lane_run("midweek"), 14400, "does not match the participant lane"),
    ],
    ids=["14401-refused", "week-run-refused", "midweek-run-refused"],
)
def test_participant_mode_refuses_other_runs_and_longer_lifetimes(
    runtime, tmp_path, run, duration, message
):
    assert message in refused(runtime, tmp_path, run=run, durationSeconds=duration)


def test_participant_mode_refuses_an_ownership_file_naming_another_run(runtime, tmp_path):
    owner = tmp_path / "owner"
    owner.write_text(lane_run())
    path, _ = properties(tmp_path, ownershipFile=str(owner))
    process = start(runtime, path)
    output = process.stdout.read().decode()
    assert process.wait(timeout=30) != 0
    assert "The ownership file must name this exact run" in output


@pytest.mark.parametrize("lab", ["friday", "superbowl"])
def test_participant_mode_accepts_a_lane_run_for_the_4_hour_lifetime(runtime, tmp_path, lab):
    run = lane_run(lab)
    owner = tmp_path / "owner"
    owner.write_text(run)
    path, _ = properties(
        tmp_path,
        run=run,
        ownershipFile=str(owner),
        port=PORT,
        url="jdbc:postgresql://127.0.0.1:1/unused",
        sslmode="disable",
        durationSeconds=14400,
        workers=1,
        poolSize=1,
    )
    process = start(runtime, path)
    try:
        status = wait_for(lambda: request("/status"))
        assert status[0] == 200 and status[1]["run_id"] == run
        assert request("/stop", method="POST")[0] == 202
        assert process.wait(timeout=60) == 0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=30)


@pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and a PostgreSQL 18")
def test_a_participant_worker_checks_out_at_its_merchant_and_times_out_on_the_lock(
    runtime, tmp_path
):
    import psycopg
    from psycopg.rows import dict_row

    sys.path.insert(0, str(ROOT / "workshop/live"))
    import week_schema

    run = lane_run()
    owner = tmp_path / "owner"
    owner.write_text(run)
    host, port, database = os.environ["PGHOST"], os.environ["PGPORT"], os.environ["PGDATABASE"]
    path, settings = properties(
        tmp_path,
        run=run,
        url=f"jdbc:postgresql://{host}:{port}/{database}",
        ownershipFile=str(owner),
        port=PORT,
        sslmode="disable",
        merchantId="restaurant-42",
        checkoutTimeoutMs=300,
    )
    with psycopg.connect(autocommit=True, row_factory=dict_row) as admin:
        week_schema.ensure_schema(admin)
        admin.execute(
            "INSERT INTO weekend.merchants (run_id, merchant_id, balance_minor) "
            "VALUES (%s, 'restaurant-42', 1000000)",
            (run,),
        )
        process = start(runtime, path, user=os.environ.get("PGUSER", "postgres"))
        try:
            wait_for(lambda: request("/status")[1]["committed"] >= 3)
            with psycopg.connect(autocommit=False) as blocker:
                blocker.execute(
                    "SELECT 1 FROM weekend.merchants WHERE run_id = %s FOR UPDATE", (run,)
                )
                time.sleep(1.5)
                blocker.rollback()
            wait_for(lambda: request("/status")[1]["committed"] >= 6)
            owner.write_text("week-someone-else")
            with pytest.raises(urllib.error.HTTPError) as moved:
                request("/status")
            assert moved.value.code == 409
            owner.write_text(run)
            assert request("/stop", method="POST")[0] == 202
            assert process.wait(timeout=60) == 0
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=30)
        rows = admin.execute(
            "SELECT DISTINCT merchant_id FROM weekend.checkout_orders WHERE run_id = %s",
            (run,),
        ).fetchall()
        merchant = admin.execute(
            "SELECT open_orders FROM weekend.merchants WHERE run_id = %s", (run,)
        ).fetchone()
        committed = admin.execute(
            "SELECT count(*) AS n FROM weekend.checkout_orders WHERE run_id = %s", (run,)
        ).fetchone()
    assert rows == [{"merchant_id": "restaurant-42"}]
    assert merchant["open_orders"] == committed["n"] >= 6
    events = [json.loads(line) for line in Path(settings["events"]).read_text().splitlines()]
    timed_out = [e for e in events if e.get("outcome") == "ERROR"]
    assert timed_out and {e["sqlstate"] for e in timed_out} == {"57014"}
    assert all(e["total_ms"] < 5000 for e in timed_out)


def orders_by_schema(admin, run):
    return admin.execute(
        "SELECT schema_version, count(*) AS n, min(committed_at) AS first, "
        "max(committed_at) AS last FROM weekend.checkout_orders WHERE run_id = %s "
        "GROUP BY schema_version ORDER BY schema_version",
        (run,),
    ).fetchall()


def run_worker(runtime, tmp_path, admin, run, *, during=None, **values):
    owner = tmp_path / f"owner-{run}"
    owner.write_text(run)
    host, port, database = os.environ["PGHOST"], os.environ["PGPORT"], os.environ["PGDATABASE"]
    path, _ = properties(
        tmp_path,
        run=run,
        url=f"jdbc:postgresql://{host}:{port}/{database}",
        ownershipFile=str(owner),
        port=PORT,
        sslmode="disable",
        merchantId="restaurant-sunday",
        **values,
    )
    admin.execute(
        "INSERT INTO weekend.merchants (run_id, merchant_id, balance_minor) "
        "VALUES (%s, 'restaurant-sunday', 0)",
        (run,),
    )
    process = start(runtime, path, user=os.environ.get("PGUSER", "postgres"))
    try:
        wait_for(lambda: request("/status")[1]["committed"] >= 3)
        if during:
            during()
            committed = request("/status")[1]["committed"]
            wait_for(lambda: request("/status")[1]["committed"] >= committed + 3)
        assert request("/stop", method="POST")[0] == 202
        assert process.wait(timeout=60) == 0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=30)


@pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and a PostgreSQL 18")
def test_a_worker_can_leave_the_schema_version_to_the_column_default(runtime, tmp_path):
    """Sunday's migration is a column default the checkout writes through (optional)."""
    import psycopg
    from psycopg.rows import dict_row

    sys.path.insert(0, str(ROOT / "workshop/live"))
    import week_schema

    table = "weekend.checkout_orders"
    with psycopg.connect(autocommit=True, row_factory=dict_row) as admin:
        week_schema.ensure_schema(admin)
        admin.execute(f"ALTER TABLE {table} ALTER COLUMN schema_version SET DEFAULT 1")
        try:
            migrated, explicit = lane_run("superbowl"), lane_run("superbowl")
            run_worker(
                runtime,
                tmp_path,
                admin,
                migrated,
                schemaFromDefault="true",
                during=lambda: admin.execute(
                    f"ALTER TABLE {table} ALTER COLUMN schema_version SET DEFAULT 2"
                ),
            )
            admin.execute(f"ALTER TABLE {table} ALTER COLUMN schema_version SET DEFAULT 1")
            run_worker(runtime, tmp_path, admin, explicit)
            by_schema = orders_by_schema(admin, migrated)
            explicit_rows = orders_by_schema(admin, explicit)
        finally:
            admin.execute(f"ALTER TABLE {table} ALTER COLUMN schema_version DROP DEFAULT")
    assert [row["schema_version"] for row in by_schema] == [1, 2]
    assert by_schema[0]["last"] < by_schema[1]["first"]
    assert [row["schema_version"] for row in explicit_rows] == [2]


@pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and a PostgreSQL 18")
def test_a_worker_stops_placing_orders_at_its_surge_file_and_keeps_serving_status(
    runtime, tmp_path
):
    import psycopg
    from psycopg.rows import dict_row

    sys.path.insert(0, str(ROOT / "workshop/live"))
    import week_schema

    run = lane_run("superbowl")
    owner = tmp_path / "owner"
    owner.write_text(run)
    surge = tmp_path / "surge-until.txt"
    host, port, database = os.environ["PGHOST"], os.environ["PGPORT"], os.environ["PGDATABASE"]
    path, settings = properties(
        tmp_path,
        run=run,
        url=f"jdbc:postgresql://{host}:{port}/{database}",
        ownershipFile=str(owner),
        port=PORT,
        sslmode="disable",
        merchantId="restaurant-surge",
        surgeFile=str(surge),
    )
    with psycopg.connect(autocommit=True, row_factory=dict_row) as admin:
        week_schema.ensure_schema(admin)
        admin.execute(
            "INSERT INTO weekend.merchants (run_id, merchant_id, balance_minor) "
            "VALUES (%s, 'restaurant-surge', 1000000)",
            (run,),
        )
        process = start(runtime, path, user=os.environ.get("PGUSER", "postgres"))
        try:
            wait_for(lambda: request("/status")[1]["committed"] >= 3)
            surge.write_text(f"{int(time.time()) + 1}\n")
            time.sleep(4)
            ended = request("/status")[1]["committed"]
            time.sleep(3)
            status = request("/status")
            assert status[0] == 200 and status[1]["committed"] == ended
            assert request("/stop", method="POST")[0] == 202
            assert process.wait(timeout=60) == 0
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=30)
    events = [json.loads(line) for line in Path(settings["events"]).read_text().splitlines()]
    assert [row["type"] for row in events].count("surge_ended") == 1
