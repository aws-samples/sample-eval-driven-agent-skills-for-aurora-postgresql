"""Friday's containment reaches running checkout workers only through a client timeout.

``contain`` sets ``lock_timeout`` on the checkout login, which only new sessions read. A
blocked checkout's session is replaced because the Java worker's 20-second socket timeout
fires before the checkout's 25-second ``statement_timeout``: the client abandons the
connection, Hikari opens a new one and that session carries the setting. If the socket
timeout ever reached the statement timeout, the statement timeout would fire first, the
connection would survive and ``contain`` would stop reaching the running workers. These
tests pin that coupling statically and, with a JDK 21 and PostgreSQL 18, for real.
"""

import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import friday_runtime as runtime  # noqa: E402
import week_host  # noqa: E402
import week_schema  # noqa: E402

WORKER = ROOT / "experiments/scenarios/live-week/WeekCheckoutWorker.java"
LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"


def socket_timeout_seconds() -> int:
    (value,) = re.findall(r'addDataSourceProperty\("socketTimeout", "(\d+)"\)', WORKER.read_text())
    return int(value)


def seconds(setting: str) -> float:
    match = re.fullmatch(r"(\d+)s", setting)
    assert match, setting
    return float(match.group(1))


def test_the_socket_timeout_fires_before_the_checkout_statement_timeout():
    assert socket_timeout_seconds() < runtime.CHECKOUT_TIMEOUT_MS / 1000


def test_contained_checkouts_fail_on_the_lock_before_the_socket_timeout():
    assert seconds(runtime.CONTAINMENT_LOCK_TIMEOUT) < socket_timeout_seconds()


@pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and a PostgreSQL 18")
def test_contain_reaches_a_running_checkout_worker_blocked_on_the_row(
    tmp_path, monkeypatch, runtime_classes
):
    import psycopg
    from psycopg.rows import dict_row
    from test_friday_live_runtime import bare_run
    from test_week_checkout_worker import KEY, lane_run, properties, request, wait_for

    role = f"dat432_b_test_contain_{secrets.token_hex(4)}"
    monkeypatch.setitem(week_host.CHECKOUT_ROLES, "friday", role)
    run_id = lane_run()
    owner = tmp_path / "owner"
    owner.write_text(run_id)
    host, port, database = os.environ["PGHOST"], os.environ["PGPORT"], os.environ["PGDATABASE"]
    path, settings = properties(
        tmp_path,
        run=run_id,
        url=f"jdbc:postgresql://{host}:{port}/{database}",
        ownershipFile=str(owner),
        port=18107,
        sslmode="disable",
        merchantId=runtime.RESTAURANT,
        checkoutTimeoutMs=runtime.CHECKOUT_TIMEOUT_MS,
        durationSeconds=120,
    )
    admin = psycopg.connect(autocommit=True, row_factory=dict_row)
    week_schema.ensure_schema(admin)
    admin.execute(
        "INSERT INTO weekend.merchants (run_id, merchant_id, balance_minor) VALUES (%s, %s, 0)",
        (run_id, runtime.RESTAURANT),
    )
    password = week_host.ensure_checkout_login(admin, "friday")
    run = bare_run(tmp_path, incident_established=True, incident={"blocker": {}})
    run._connection = admin
    process = start_worker(runtime_classes, path, tmp_path / "worker.log", (role, password, KEY))
    blocker = psycopg.connect(autocommit=False)
    try:
        wait_for(lambda: request("/status")[1]["committed"] >= 3)
        blocker.execute("SELECT 1 FROM weekend.merchants WHERE run_id = %s FOR UPDATE", (run_id,))
        contained_at = time.monotonic()
        assert run.contain() == 0
        lock_failure = wait_for(
            lambda: next(
                (event for event in events(settings) if event.get("sqlstate") == "55P03"), None
            ),
            timeout=socket_timeout_seconds() + 20,
        )
        assert time.monotonic() - contained_at < socket_timeout_seconds() + 20
        assert lock_failure["total_ms"] < 5000
        assert "57014" not in {event.get("sqlstate") for event in events(settings)}
    finally:
        blocker.rollback()
        blocker.close()
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=30)
        run.lift_containment()
        admin.execute(f'DROP OWNED BY "{role}"')
        admin.execute(f'DROP ROLE "{role}"')
        admin.close()


def events(settings: dict) -> list[dict]:
    path = Path(settings["events"])
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def java() -> Path:
    return Path(os.environ.get("JAVA_HOME", "")) / "bin/java"


def start_worker(classes: Path, path: Path, log: Path, secrets_: tuple[str, str, str]):
    """Start WeekCheckoutWorker as the lane does: the login and control key on stdin."""
    user, password, key = secrets_
    with log.open("wb") as output:
        process = subprocess.Popen(  # noqa: S603 - test-owned JDK and compiled workload
            [
                str(java()),
                "-cp",
                f"{classes}{os.pathsep}{classes}/*",
                "WeekCheckoutWorker",
                str(path),
            ],
            stdin=subprocess.PIPE,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
    process.stdin.write(f"user={user}\npassword={password}\ncontrolKey={key}\n".encode())
    process.stdin.close()
    return process


@pytest.fixture(scope="module")
def runtime_classes(tmp_path_factory):
    """The Java workload compiled from this checkout's sources, as the lane's host does."""
    archive = os.environ.get("DAT432_JDBC_ARCHIVE")
    if not archive or not java().is_file():
        pytest.skip("needs DAT432_JDBC_ARCHIVE and a JDK 21 in JAVA_HOME")
    spec = importlib.util.spec_from_file_location(
        "midweek_runtime_bundle", ROOT / "scripts/prepare-midweek-runtime.py"
    )
    bundle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bundle)
    destination = tmp_path_factory.mktemp("runtime")
    path = os.environ["PATH"]
    os.environ["PATH"] = f"{java().parent}{os.pathsep}{path}"
    try:
        bundle.install(Path(archive), destination)
    finally:
        os.environ["PATH"] = path
    return destination
