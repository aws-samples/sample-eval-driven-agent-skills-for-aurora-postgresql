"""Week-lane workers get a minimal environment and their database password on stdin.

A worker never inherits the lane's administrator password, its AWS credentials, its Gateway
or workshop settings. The unit tests pin the builder; the Linux tests read
``/proc/<pid>/environ`` of real Friday and Sunday workers launched the way the lanes launch
them (``AURORA_LIVE_PG_TESTS=1``, a PostgreSQL 18 with wal2json, and on Linux only).
"""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
import week_host  # noqa: E402

FORBIDDEN_PREFIXES = ("AWS_", "AGENTEATS_", "WORKSHOP_")
FORBIDDEN = ("PGPASSWORD", "PGSERVICE", "PGHOSTADDR")
LANE_ENVIRONMENT = {
    "PATH": "/usr/local/bin:/usr/bin",
    "HOME": "/home/participant",
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "TZ": "UTC",
    "PGHOST": "writer.cluster-example.us-east-1.rds.amazonaws.com",
    "PGPORT": "5432",
    "PGDATABASE": "workshop",
    "PGUSER": "eval_admin",
    "PGPASSWORD": "operator-secret",
    "PGSSLMODE": "verify-full",
    "PGSSLROOTCERT": "/etc/pki/rds/global-bundle.pem",
    "AWS_ACCESS_KEY_ID": "AKIDEXAMPLE",
    "AWS_SECRET_ACCESS_KEY": "secret",
    "AWS_SESSION_TOKEN": "token",
    "AWS_PROFILE": "participant",
    "AGENTEATS_GATEWAY_URL": "https://gateway.example/mcp",
    "WORKSHOP_LIVE_FRIDAY": "1",
    "WORKSHOP_SOURCE_REVISION": "a" * 40,
    "MIDWEEK_DB_SECRET_ARN": "arn:aws:secretsmanager:us-east-1:000000000000:secret:x",
    "PYTHONPATH": "/workshop/backend",
}


def leaked(environment):
    return sorted(
        name
        for name in environment
        if name in FORBIDDEN or name.startswith(FORBIDDEN_PREFIXES) or "SECRET" in name
    )


@pytest.fixture
def lane_environment(monkeypatch):
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in LANE_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)


def test_the_development_plaintext_host_reaches_database_workers_only(
    lane_environment, monkeypatch
):
    monkeypatch.setenv("DAT432_DEV_PLAINTEXT_HOST", "host.lima.internal")
    assert week_host.worker_environment(database=True)["DAT432_DEV_PLAINTEXT_HOST"] == (
        "host.lima.internal"
    )
    assert "DAT432_DEV_PLAINTEXT_HOST" not in week_host.worker_environment(database=False)


def test_a_database_worker_gets_the_connection_settings_and_no_credential(lane_environment):
    environment = week_host.worker_environment(database=True)
    assert leaked(environment) == []
    assert environment == {
        "PATH": "/usr/local/bin:/usr/bin",
        "HOME": "/home/participant",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "PGHOST": "writer.cluster-example.us-east-1.rds.amazonaws.com",
        "PGPORT": "5432",
        "PGDATABASE": "workshop",
        "PGUSER": "eval_admin",
        "PGSSLMODE": "verify-full",
        "PGSSLROOTCERT": "/etc/pki/rds/global-bundle.pem",
        "PGPASSFILE": "/dev/null",
    }


def test_a_worker_without_the_database_gets_no_connection_settings(lane_environment):
    environment = week_host.worker_environment(database=False)
    assert leaked(environment) == []
    assert not [name for name in environment if name.startswith("PG") and name != "PGPASSFILE"]
    assert environment["PGPASSFILE"] == "/dev/null"
    assert environment["PATH"] == "/usr/local/bin:/usr/bin"


def test_missing_optional_settings_stay_missing(monkeypatch):
    for name in list(os.environ):
        monkeypatch.delenv(name)
    environment = week_host.worker_environment(database=True)
    assert environment["PATH"] == "/usr/bin:/bin"
    assert "TZ" not in environment and "PGSSLROOTCERT" not in environment


def test_the_worker_password_is_used_only_when_the_worker_was_given_one(monkeypatch):
    import psycopg

    calls = []
    monkeypatch.setattr(psycopg, "connect", lambda **kwargs: calls.append(kwargs))
    for name, value in (("PGHOST", "127.0.0.1"), ("PGDATABASE", "workshop")):
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PGSSLMODE", "disable")
    monkeypatch.setattr(week_host, "_WORKER_PASSWORD", None)
    week_host.writer_connection("observer")
    week_host.use_worker_password("owner-secret")
    week_host.writer_connection("owner")
    week_host.use_worker_password(None)
    assert "password" not in calls[0] and calls[1]["password"] == "owner-secret"


@pytest.mark.parametrize("value", [None, "", "operator-secret"])
def test_the_lane_hands_its_own_password_over(value):
    class Info:
        password = value

    class Connection:
        info = Info()

    assert week_host.database_password(Connection()) == (value or None)


# --- Linux: the environment real workers run with -----------------------------------------

LINUX = Path("/proc/self/environ").exists() and Path("/usr/bin/timeout").exists()
LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"
on_linux = pytest.mark.skipif(
    not (LINUX and LIVE), reason="needs Linux (/proc, timeout), AURORA_LIVE_PG_TESTS=1 and PG 18"
)
SENTINELS = {
    "PGPASSWORD": "lane-admin-sentinel",
    "AWS_ACCESS_KEY_ID": "AKIDSENTINEL",
    "AWS_SECRET_ACCESS_KEY": "aws-secret-sentinel",
    "AGENTEATS_GATEWAY_URL": "http://127.0.0.1:9/mcp",
    "WORKSHOP_SOURCE_REVISION": "b" * 40,
}


def process_environment(pid):
    """Every variable of ``pid`` and of its descendants, as the kernel holds them."""
    names, values = set(), []
    pending = [pid]
    while pending:
        current = pending.pop()
        raw = Path(f"/proc/{current}/environ").read_bytes()
        for item in filter(None, raw.split(b"\0")):
            name, _, value = item.decode(errors="replace").partition("=")
            names.add(name)
            values.append(value)
        for task in Path(f"/proc/{current}/task").iterdir():
            children = (task / "children").read_text().split()
            pending.extend(int(child) for child in children)
    return names, values


def assert_clean(pid):
    names, values = process_environment(pid)
    assert leaked(names) == [], leaked(names)
    for secret in SENTINELS.values():
        assert secret not in values
    return names


@pytest.fixture
def lane_secrets(monkeypatch):
    for name, value in SENTINELS.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def friday(tmp_path, monkeypatch, lane_secrets):
    """A Friday run on this host whose owners launch through the real ``launch_worker``."""
    import friday_runtime
    import psycopg
    import week_schema
    from psycopg.rows import dict_row
    from test_friday_owners import BALANCE, OBLIGATION, new_run_id

    monkeypatch.setenv("PGSSLMODE", "disable")
    run = object.__new__(friday_runtime.FridayRun)
    run.workspace = tmp_path
    run.base = tmp_path / "02-friday-frenzy/live"
    run_id = new_run_id()
    run.folder = run.base / run_id
    run.folder.mkdir(parents=True)
    run.state = {
        "run_id": run_id,
        "pids": {},
        "owners": {},
        "started_at": friday_runtime.lane.now(),
    }
    run.persist = lambda: None
    run._connection = psycopg.connect(autocommit=True, row_factory=dict_row, password="x")
    week_schema.ensure_schema(run._connection)
    run._connection.execute(
        "INSERT INTO weekend.merchants (run_id, merchant_id, balance_minor) "
        "VALUES (%s, 'restaurant-42', %s)",
        (run_id, BALANCE),
    )
    run._connection.execute(
        "INSERT INTO weekend.settlement_obligations VALUES (%s, %s, %s, %s, %s, %s)",
        (run_id, *OBLIGATION.values()),
    )
    yield run
    for name in list(run.state["pids"]):
        run.stop_worker(name)
    run._connection.close()


@on_linux
def test_a_friday_owner_and_the_provider_run_without_any_credential(friday):
    friday.launch_provider()
    friday.launch_owner("eta")
    for name in ("provider", "eta"):
        names = assert_clean(friday.state["pids"][name]["pid"])
        assert "PGPASSFILE" in names
    eta_names = assert_clean(friday.state["pids"]["eta"]["pid"])
    assert {"PGHOST", "PGDATABASE"} <= eta_names
    provider_names = assert_clean(friday.state["pids"]["provider"]["pid"])
    assert not {"PGHOST", "PGUSER", "PGDATABASE"} & provider_names


@on_linux
def test_a_friday_checkout_worker_runs_without_the_lanes_credentials(friday, monkeypatch):
    import lane

    if not (lane.RUNTIME / "runtime-manifest.json").exists():
        pytest.skip("needs the compiled week runtime (scripts/prepare-midweek-runtime.py)")
    login = f"dat432_b_env_checkout_{os.getpid()}"
    monkeypatch.setitem(week_host.CHECKOUT_ROLES, "friday", login)
    password = week_host.ensure_checkout_login(friday._connection, "friday")
    try:
        week_host.launch_checkout_worker(
            friday,
            name="r42",
            service="checkout:restaurant-42",
            port=18109,
            merchant_id="restaurant-42",
            workers=1,
            pool_size=1,
            timeout_ms=25000,
            password=password,
        )
        names = assert_clean(friday.state["pids"]["r42"]["pid"])
        assert not {"PGHOST", "PGUSER", "PGDATABASE"} & names
    finally:
        for name in list(friday.state["pids"]):
            friday.stop_worker(name)
        friday._connection.execute(f'DROP OWNED BY "{login}"')
        friday._connection.execute(f'DROP ROLE "{login}"')


@pytest.fixture
def sunday(tmp_path, monkeypatch, lane_secrets):
    """A Sunday run on this host whose owners launch through the real ``launch_worker``."""
    import psycopg
    import superbowl_runtime
    import week_schema
    from psycopg.rows import dict_row

    monkeypatch.setenv("PGSSLMODE", "disable")
    run = object.__new__(superbowl_runtime.SundayRun)
    run.workspace = tmp_path
    run.base = tmp_path / "03-super-bowl-sunday/live"
    run_id = f"superbowl-20260927T000000Z-{os.getpid() % 0xFFFFFFFF:08x}"
    run.folder = run.base / run_id
    run.folder.mkdir(parents=True)
    (run.folder / "control.key").write_text("k" * 40 + "\n")
    run.state = {
        "run_id": run_id,
        "pids": {},
        "owners": {},
        "started_at": week_host.lane.now(),
    }
    run.persist = lambda: None
    run._observer = psycopg.connect(autocommit=True, row_factory=dict_row, password="x")
    week_schema.ensure_schema(run._observer)
    yield run
    for name in list(run.state["pids"]):
        run.stop_worker(name)
    run._observer.close()


@on_linux
def test_a_sunday_owner_runs_without_any_credential(sunday):
    sunday.launch_owner("churn")
    names = assert_clean(sunday.state["pids"]["churn"]["pid"])
    assert {"PGHOST", "PGDATABASE", "PGPASSFILE"} <= names


@on_linux
def test_a_sunday_checkout_worker_runs_without_the_lanes_credentials(sunday, monkeypatch):
    import lane
    import superbowl_runtime

    if not (lane.RUNTIME / "runtime-manifest.json").exists():
        pytest.skip("needs the compiled week runtime (scripts/prepare-midweek-runtime.py)")
    login = f"dat432_b_env_sunday_{os.getpid()}"
    monkeypatch.setitem(week_host.CHECKOUT_ROLES, "superbowl", login)
    password = week_host.ensure_checkout_login(sunday._observer, "superbowl")
    try:
        week_host.launch_checkout_worker(
            sunday, **superbowl_runtime.CHECKOUT, password=password, schema_from_default=True
        )
        names = assert_clean(sunday.state["pids"]["checkout"]["pid"])
        assert not {"PGHOST", "PGUSER", "PGDATABASE"} & names
    finally:
        for name in list(sunday.state["pids"]):
            sunday.stop_worker(name)
        sunday._observer.execute(f'DROP OWNED BY "{login}"')
        sunday._observer.execute(f'DROP ROLE "{login}"')
