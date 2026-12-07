"""Shared week host helpers (C10): the writer, the checkout login and worker, and controls.

The live tests need ``AURORA_LIVE_PG_TESTS=1`` and a disposable PostgreSQL 18 named by the
libpq ``PG*`` variables. They use a checkout role of their own, never the lanes' role, and
decide every control through the local AgentCore Gateway stand-in, which runs the real
executor handler against that database.
"""

import importlib.util
import io
import json
import os
import re
import stat
import sys
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import lane  # noqa: E402
import policy_gateway  # noqa: E402
import week_host  # noqa: E402
import week_registry as registry  # noqa: E402
import week_schema  # noqa: E402
from workshop_backend import run_journal  # noqa: E402

LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"
live = pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and a PostgreSQL 18")
RUN = "friday-20260926T201500Z-1a2b3c4d"
PRINCIPAL = "arn:aws:sts::000000000000:assumed-role/eval-skills-e0000000-participant"
GATEWAY = "arn:aws:bedrock-agentcore:us-east-1:000000000000:gateway/agenteats-local"
UNSET = (
    "DAT432_DEV_PLAINTEXT_HOST",
    "PGHOST",
    "PGHOSTADDR",
    "PGSERVICE",
    "PGPORT",
    "PGDATABASE",
    "PGSSLMODE",
    "PGSSLROOTCERT",
    "MIDWEEK_PROXY_ENDPOINT",
)


def parse_properties(text):
    """Java ``.properties`` as ``lane.properties`` writes it: one escaped pair per line."""
    values = {}
    for line in text.splitlines():
        key, value = re.split(r"(?<!\\)=", line, maxsplit=1)
        values[key] = re.sub(r"\\(.)", lambda match: match.group(1), value)
    return values


class FakeRun:
    """A loaded lane run without /proc: it records launches instead of starting them."""

    lab = "friday"

    def __init__(self, folder, run_id=RUN, lifetime=1500):
        self.folder = folder
        self.state = {"run_id": run_id, "pids": {}}
        self.lifetime = lifetime
        self.launched = []
        self.persisted = 0

    def remaining_lifetime(self):
        return self.lifetime

    def persist(self):
        self.persisted += 1

    def launch_worker(self, name, command, *, identity, ready, private_input=None, env=None):
        self.launched.append(
            {
                "name": name,
                "command": command,
                "identity": identity,
                "ready": ready,
                "private_input": private_input,
                "env": env,
            }
        )


@pytest.fixture
def writer_environment(monkeypatch):
    for name in UNSET:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PGHOST", "writer.cluster-example.us-east-1.rds.amazonaws.com")
    monkeypatch.setenv("PGDATABASE", "workshop")
    monkeypatch.setenv("PGSSLROOTCERT", "/etc/pki/rds/global-bundle.pem")


@pytest.fixture
def no_connection(monkeypatch):
    import psycopg

    def refuse(*_args, **_kwargs):
        pytest.fail("connected before refusing")

    monkeypatch.setattr(psycopg, "connect", refuse)


# --- the refusal line ---------------------------------------------------------------------


#: Each refusal a control can meet, and the line it prints: only Cedar's DENIED reads "Refused
#: by policy". A Gateway call that failed was decided by no layer, so it is not a refusal.
REFUSAL_LINES = [
    (
        policy_gateway.PolicyRefused("DENIED", "no policy applies", by="policy"),
        "Refused by policy: DENIED: no policy applies",
    ),
    (
        policy_gateway.PolicyRefused("DENIED", "registered backend is not live", by="executor"),
        "Refused by the executor: DENIED: registered backend is not live",
    ),
    (
        registry.AuthorizationRejected("EXPIRED", "the authorization expired"),
        "Refused by the host: EXPIRED: the authorization expired",
    ),
    (
        registry.AuthorizationRejected("BINDING_CHANGED", "the backend changed"),
        "Refused by the host: BINDING_CHANGED: the backend changed",
    ),
    (
        policy_gateway.PolicyRefused("UNAVAILABLE", "Gateway returned HTTP 503"),
        "Gateway call failed: UNAVAILABLE: Gateway returned HTTP 503",
    ),
    (
        policy_gateway.PolicyRefused("MALFORMED", "no valid authorization_id"),
        "Gateway call failed: MALFORMED: no valid authorization_id",
    ),
]


@pytest.mark.parametrize(("refusal", "line"), REFUSAL_LINES)
def test_a_refusal_line_names_who_refused(refusal, line):
    assert week_host.refusal_line(refusal) == line


@pytest.mark.parametrize(("refusal", "line"), REFUSAL_LINES)
def test_the_run_journal_keeps_every_refusal_line(refusal, line):
    """The app reads a control's refusal from the run journal, which keeps it by its first
    words; a line the journal did not recognize would leave the card with no refusal."""
    kept = run_journal.LineTee(io.StringIO(), run_journal.REFUSAL_PREFIXES)
    kept.write(f"Owner checked.\n{week_host.refusal_line(refusal)}\n")
    assert kept.last == line


# --- the writer --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "host",
    [
        "",
        "eval-skills-e123-midweek.proxy-abc123.us-east-1.rds.amazonaws.com",
        "EVAL-SKILLS-E1-MIDWEEK.PROXY-ABC.US-EAST-1.RDS.AMAZONAWS.COM",
        "the-midweek-proxy.internal",
        "the-midweek-proxy.internal.",
        "The-Midweek-Proxy.internal",
    ],
)
def test_the_writer_is_never_a_proxy_or_unset(monkeypatch, writer_environment, no_connection, host):
    monkeypatch.setenv("PGHOST", host)
    monkeypatch.setenv("MIDWEEK_PROXY_ENDPOINT", "the-midweek-proxy.internal")
    with pytest.raises(week_host.LaneRefused):
        week_host.writer_connection("observer")
    with pytest.raises(week_host.LaneRefused):
        week_host.jdbc_url()


@pytest.mark.parametrize(("name", "value"), [("PGHOSTADDR", "10.0.0.9"), ("PGSERVICE", "other")])
def test_an_address_or_service_override_is_refused(
    monkeypatch, writer_environment, no_connection, name, value
):
    monkeypatch.setenv(name, value)
    with pytest.raises(week_host.LaneRefused, match=name):
        week_host.writer_connection("observer")
    with pytest.raises(week_host.LaneRefused, match=name):
        week_host.jdbc_url()


def test_the_writer_is_the_read_write_database_java_uses(monkeypatch, writer_environment):
    import psycopg
    from psycopg.rows import dict_row

    calls = []
    monkeypatch.setattr(psycopg, "connect", lambda **kwargs: calls.append(kwargs) or "conn")
    assert week_host.writer_connection("payout-job:weekly", autocommit=False) == "conn"
    monkeypatch.setenv("PGSSLMODE", "verify-full")
    monkeypatch.setenv("PGHOST", "Writer.Cluster-Example.us-east-1.rds.amazonaws.com.")
    week_host.writer_connection("observer")
    first, second = calls
    assert first["sslmode"] == "verify-full"
    assert first["sslrootcert"] == "/etc/pki/rds/global-bundle.pem"
    assert first["application_name"] == "payout-job:weekly" and first["autocommit"] is False
    assert first["row_factory"] is dict_row and first["connect_timeout"] == 10
    assert first["target_session_attrs"] == "read-write"
    assert (first["port"], first["dbname"]) == ("5432", "workshop")
    assert first["host"] == "writer.cluster-example.us-east-1.rds.amazonaws.com"
    assert second["sslmode"] == "verify-full"
    assert second["sslrootcert"] == "/etc/pki/rds/global-bundle.pem"
    assert second["autocommit"] is True
    assert second["host"] == first["host"]


def test_an_unknown_sslmode_is_refused(monkeypatch, writer_environment, no_connection):
    monkeypatch.setenv("PGSSLMODE", "sometimes")
    with pytest.raises(week_host.LaneRefused):
        week_host.writer_connection("observer")
    with pytest.raises(week_host.LaneRefused):
        week_host.java_tls_properties()


def test_the_jdbc_url_names_the_primary_writer_port_and_database(monkeypatch, writer_environment):
    host = "writer.cluster-example.us-east-1.rds.amazonaws.com"
    assert (
        week_host.jdbc_url() == f"jdbc:postgresql://{host}:5432/workshop?targetServerType=primary"
    )
    monkeypatch.setenv("PGPORT", "55418")
    assert (
        week_host.jdbc_url() == f"jdbc:postgresql://{host}:55418/workshop?targetServerType=primary"
    )


@pytest.mark.parametrize(
    ("name", "value"), [("PGPORT", "0"), ("PGPORT", "54x"), ("PGDATABASE", "")]
)
def test_an_unusable_port_or_database_is_refused_on_both_sides(
    monkeypatch, writer_environment, no_connection, name, value
):
    monkeypatch.setenv(name, value)
    with pytest.raises(week_host.LaneRefused):
        week_host.jdbc_url()
    with pytest.raises(week_host.LaneRefused):
        week_host.writer_connection("observer")


@pytest.mark.parametrize("mode", [None, "require", "verify-ca", "verify-full"])
def test_java_verifies_the_writer_fully_against_the_rds_root(monkeypatch, writer_environment, mode):
    if mode:
        monkeypatch.setenv("PGSSLMODE", mode)
    assert week_host.java_tls_properties() == {
        "sslmode": "verify-full",
        "sslrootcert": "/etc/pki/rds/global-bundle.pem",
    }


@pytest.mark.parametrize("mode", [None, "require", "verify-full"])
def test_tls_without_the_rds_root_is_refused_for_java(monkeypatch, writer_environment, mode):
    monkeypatch.delenv("PGSSLROOTCERT")
    if mode:
        monkeypatch.setenv("PGSSLMODE", mode)
    with pytest.raises(week_host.LaneRefused, match="RDS global CA bundle"):
        week_host.java_tls_properties()


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_a_local_postgresql_may_disable_tls(monkeypatch, writer_environment, host):
    monkeypatch.delenv("PGSSLROOTCERT")
    monkeypatch.setenv("PGSSLMODE", "disable")
    monkeypatch.setenv("PGHOST", host)
    assert week_host.java_tls_properties() == {"sslmode": "disable"}


def test_a_development_vm_host_is_plaintext_only_when_named_explicitly(
    monkeypatch, writer_environment, no_connection
):
    monkeypatch.delenv("PGSSLROOTCERT")
    monkeypatch.setenv("PGSSLMODE", "disable")
    monkeypatch.setenv("PGHOST", "host.lima.internal")
    with pytest.raises(week_host.LaneRefused, match="only for a local PostgreSQL"):
        week_host.java_tls_properties()
    monkeypatch.setenv("DAT432_DEV_PLAINTEXT_HOST", "writer.example.internal")
    with pytest.raises(week_host.LaneRefused, match="only for a local PostgreSQL"):
        week_host.java_tls_properties()
    monkeypatch.setenv("DAT432_DEV_PLAINTEXT_HOST", "Host.Lima.Internal.")
    assert week_host.java_tls_properties() == {"sslmode": "disable"}


@pytest.mark.parametrize("root", [None, "/etc/pki/rds/global-bundle.pem"])
@pytest.mark.parametrize("mode", ["disable", "allow", "prefer"])
def test_the_aurora_writer_never_accepts_a_mode_that_may_be_plaintext(
    monkeypatch, writer_environment, no_connection, root, mode
):
    if root is None:
        monkeypatch.delenv("PGSSLROOTCERT")
    monkeypatch.setenv("PGSSLMODE", mode)
    with pytest.raises(week_host.LaneRefused, match="only for a local PostgreSQL"):
        week_host.java_tls_properties()
    with pytest.raises(week_host.LaneRefused, match="only for a local PostgreSQL"):
        week_host.writer_connection("observer")


@pytest.mark.parametrize("mode", [None, "require", "verify-ca", "verify-full"])
def test_the_aurora_writer_is_always_verified_fully_against_the_root(
    monkeypatch, writer_environment, mode
):
    import psycopg

    calls = []
    monkeypatch.setattr(psycopg, "connect", lambda **kwargs: calls.append(kwargs))
    if mode:
        monkeypatch.setenv("PGSSLMODE", mode)
    week_host.writer_connection("observer")
    assert calls[0]["sslmode"] == "verify-full"
    assert calls[0]["sslrootcert"] == "/etc/pki/rds/global-bundle.pem"


@pytest.mark.parametrize("mode", [None, "require", "verify-ca", "verify-full"])
def test_the_aurora_writer_without_the_root_is_refused(
    monkeypatch, writer_environment, no_connection, mode
):
    monkeypatch.delenv("PGSSLROOTCERT")
    if mode:
        monkeypatch.setenv("PGSSLMODE", mode)
    with pytest.raises(week_host.LaneRefused, match="PGSSLROOTCERT"):
        week_host.writer_connection("observer")


@pytest.mark.parametrize(
    ("mode", "root", "expected"),
    [
        (None, None, "require"),
        ("prefer", None, "prefer"),
        ("allow", None, "allow"),
        ("verify-ca", "/tmp/local-root.pem", "verify-ca"),
    ],
)
def test_a_local_postgresql_takes_the_libpq_mode_as_given(
    monkeypatch, writer_environment, mode, root, expected
):
    import psycopg

    calls = []
    monkeypatch.setattr(psycopg, "connect", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setenv("PGHOST", "127.0.0.1")
    monkeypatch.delenv("PGSSLROOTCERT")
    if root:
        monkeypatch.setenv("PGSSLROOTCERT", root)
    if mode:
        monkeypatch.setenv("PGSSLMODE", mode)
    week_host.writer_connection("observer")
    assert calls[0]["sslmode"] == expected and calls[0].get("sslrootcert") == root


# --- the checkout worker -----------------------------------------------------------------


@pytest.fixture
def runtime_checked(monkeypatch):
    checked = []
    monkeypatch.setattr(lane, "verify_runtime", lambda *args: checked.append(args) or {})
    return checked


def launch(run, **overrides):
    values = dict(
        name="r42",
        service="checkout:restaurant-42",
        port=18101,
        merchant_id="restaurant-42",
        workers=16,
        pool_size=16,
        timeout_ms=25000,
        password="private-checkout-password",
    )
    values.update(overrides)
    week_host.launch_checkout_worker(run, **values)


def test_the_checkout_worker_gets_credentials_on_stdin_only(
    tmp_path, writer_environment, runtime_checked
):
    run = FakeRun(tmp_path)
    launch(run)
    path = tmp_path / "worker-r42.properties"
    text = path.read_text()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "private-checkout-password" not in text
    values = parse_properties(text)
    assert not {"user", "password", "controlKey"} & set(values)
    assert values == {
        "run": RUN,
        "service": "checkout:restaurant-42",
        "url": "jdbc:postgresql://writer.cluster-example.us-east-1.rds.amazonaws.com:5432/"
        "workshop?targetServerType=primary",
        "events": "events-r42.jsonl",
        "workers": "16",
        "poolSize": "16",
        "port": "18101",
        "durationSeconds": "1500",
        "merchantId": "restaurant-42",
        "merchantLock": "true",
        "checkoutTimeoutMs": "25000",
        "ownershipFile": str(tmp_path / "ownership.txt"),
        "sslmode": "verify-full",
        "sslrootcert": "/etc/pki/rds/global-bundle.pem",
    }
    assert (tmp_path / "ownership.txt").read_text().strip() == RUN
    (launched,) = run.launched
    private = parse_properties(launched["private_input"].decode())
    assert private["user"] == week_host.CHECKOUT_ROLES["friday"]
    assert private["password"] == "private-checkout-password"
    assert len(private["controlKey"]) >= 32
    assert launched["identity"] == str(path)
    assert launched["command"] == [
        week_host.JAVA,
        "-Xmx192m",
        "-cp",
        f"{lane.RUNTIME}{os.pathsep}{lane.RUNTIME / '*'}",
        "WeekCheckoutWorker",
        str(path),
    ]
    assert runtime_checked == [(lane.RUNTIME, [week_host.WEEK_WORKER_SOURCE])]
    assert run.state["checkout_events"] == {"r42": ["events-r42.jsonl"]}
    assert launched["env"] == week_host.worker_environment(database=False)
    assert not [name for name in launched["env"] if name.startswith("PG") and name != "PGPASSFILE"]


def test_a_superbowl_worker_logs_in_as_the_superbowl_login(
    tmp_path, writer_environment, runtime_checked
):
    run = FakeRun(tmp_path, run_id="superbowl-20260926T201500Z-1a2b3c4d")
    run.lab = "superbowl"
    launch(run)
    private = parse_properties(run.launched[0]["private_input"].decode())
    assert private["user"] == "checkout_sunday"


def test_a_worker_launched_at_start_runs_for_the_whole_4_hour_lifetime(
    tmp_path, writer_environment, runtime_checked
):
    run = FakeRun(tmp_path, lifetime=14400)
    launch(run)
    values = parse_properties((tmp_path / "worker-r42.properties").read_text())
    assert values["durationSeconds"] == "14400"


def test_a_relaunch_gets_a_new_events_file_and_a_new_control_key(
    tmp_path, writer_environment, runtime_checked
):
    run = FakeRun(tmp_path, lifetime=400)
    launch(run)
    launch(run)
    values = parse_properties((tmp_path / "worker-r42.properties").read_text())
    assert values["events"] == "events-r42-2.jsonl"
    assert values["durationSeconds"] == "400"
    (tmp_path / "events-r42-3.jsonl").write_text("")
    launch(run)
    assert run.state["checkout_events"] == {
        "r42": ["events-r42.jsonl", "events-r42-2.jsonl", "events-r42-4.jsonl"]
    }
    keys = [parse_properties(item["private_input"].decode())["controlKey"] for item in run.launched]
    assert len(set(keys)) == 3


def test_a_running_worker_is_refused_before_anything_is_written(
    tmp_path, writer_environment, runtime_checked
):
    run = FakeRun(tmp_path)
    run.state["pids"]["r42"] = {"pid": 4101}
    with pytest.raises(ValueError, match="already running"):
        launch(run)
    assert run.launched == [] and "checkout_events" not in run.state
    assert not (tmp_path / "worker-r42.properties").exists()


@pytest.mark.parametrize("name", ["../escape", "R42", "", "a" * 40, "r42/x"])
def test_a_worker_name_that_is_not_a_plain_name_is_refused(
    tmp_path, writer_environment, runtime_checked, name
):
    run = FakeRun(tmp_path)
    with pytest.raises(ValueError, match="name"):
        launch(run, name=name)
    assert run.launched == [] and list(tmp_path.iterdir()) == []


def test_a_proxy_writer_or_missing_root_launches_nothing(
    monkeypatch, tmp_path, writer_environment, runtime_checked
):
    run = FakeRun(tmp_path)
    monkeypatch.setenv("PGHOST", "eval-skills-e1-midweek.proxy-abc.us-east-1.rds.amazonaws.com")
    with pytest.raises(week_host.LaneRefused):
        launch(run)
    monkeypatch.setenv("PGHOST", "writer.cluster-example.us-east-1.rds.amazonaws.com")
    monkeypatch.delenv("PGSSLROOTCERT")
    with pytest.raises(week_host.LaneRefused):
        launch(run)
    assert run.launched == [] and not (tmp_path / "worker-r42.properties").exists()
    assert "checkout_events" not in run.state


class StatusServer:
    """Answers ``/status`` like the checkout worker, for a given run and key."""

    def __init__(self, status):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                authorized = self.headers.get("Authorization") == f"Bearer {outer.key}"
                body = json.dumps(status if authorized else {"error": "Denied"}).encode()
                self.send_response(200 if authorized else 403)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        self.key = None
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


@pytest.mark.parametrize(
    ("status", "ready"),
    [
        ({"run_id": RUN, "service": "checkout:restaurant-42"}, True),
        (
            {"run_id": "friday-20260926T201500Z-ffffffff", "service": "checkout:restaurant-42"},
            False,
        ),
        ({"run_id": RUN, "service": "checkout:canal"}, False),
    ],
)
def test_readiness_requires_this_runs_service_behind_its_key(
    tmp_path, writer_environment, runtime_checked, status, ready
):
    server = StatusServer(status)
    try:
        run = FakeRun(tmp_path)
        launch(run, port=server.port)
        (launched,) = run.launched
        server.key = parse_properties(launched["private_input"].decode())["controlKey"]
        if ready:
            assert launched["ready"]()["run_id"] == RUN
        else:
            with pytest.raises(ValueError):
                launched["ready"]()
        server.key = "another-key"
        with pytest.raises(OSError):
            launched["ready"]()
    finally:
        server.close()


# --- the Gateway client ------------------------------------------------------------------


def test_the_gateway_client_comes_from_the_host_environment(monkeypatch):
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", "https://gateway.example/mcp")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    client = week_host.gateway_client()
    assert (client.url, client.region) == ("https://gateway.example/mcp", "us-east-1")
    monkeypatch.delenv("AGENTEATS_GATEWAY_URL")
    with pytest.raises(week_host.LaneRefused):
        week_host.gateway_client()


# --- live: the checkout login ------------------------------------------------------------


@pytest.fixture
def database():
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(autocommit=True, row_factory=dict_row) as connection:
        week_schema.ensure_schema(connection)
        yield connection


def drop_role(connection, role):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
        if cursor.fetchone():
            cursor.execute(f'DROP OWNED BY "{role}"')
            cursor.execute(f'DROP ROLE "{role}"')


@pytest.fixture
def checkout_role(monkeypatch, database):
    role = f"dat432_b_test_checkout_{uuid4().hex[:8]}"
    monkeypatch.setitem(week_host.CHECKOUT_ROLES, "friday", role)
    yield role
    drop_role(database, role)


EXPECTED_PRIVILEGES = {
    ("schema", None, "USAGE"),
    ("merchants", "run_id", "SELECT"),
    ("merchants", "merchant_id", "SELECT"),
    ("merchants", "open_orders", "SELECT"),
    ("merchants", "open_orders", "UPDATE"),
    *(
        ("checkout_orders", column, "INSERT")
        for column in ("run_id", "order_id", "event_id", "merchant_id", "schema_version")
    ),
}
PRIVILEGES_SQL = """
SELECT c.relname AS object, NULL::name AS col, a.privilege_type AS privilege
FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a
WHERE c.relnamespace = 'weekend'::regnamespace AND a.grantee = %(oid)s
UNION ALL
SELECT c.relname, t.attname, a.privilege_type
FROM pg_attribute t JOIN pg_class c ON c.oid = t.attrelid CROSS JOIN LATERAL aclexplode(t.attacl) a
WHERE c.relnamespace = 'weekend'::regnamespace AND a.grantee = %(oid)s
UNION ALL
SELECT 'schema', NULL, a.privilege_type
FROM pg_namespace n CROSS JOIN LATERAL aclexplode(n.nspacl) a
WHERE n.nspname = 'weekend' AND a.grantee = %(oid)s
"""


def role_row(connection, role):
    """The role's attributes, settings in every database, privileges and SCRAM verifier."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT oid, rolcanlogin, rolinherit, rolconnlimit, rolvaliduntil::text AS until, "
            "rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls "
            "FROM pg_roles WHERE rolname = %s",
            (role,),
        )
        row = cursor.fetchone()
        cursor.execute(
            "SELECT count(*) AS n FROM pg_db_role_setting WHERE setrole = %s", (row["oid"],)
        )
        row["settings"] = cursor.fetchone()["n"]
        cursor.execute(PRIVILEGES_SQL, {"oid": row["oid"]})
        row["privileges"] = {(r["object"], r["col"], r["privilege"]) for r in cursor.fetchall()}
        cursor.execute("SELECT rolpassword FROM pg_authid WHERE rolname = %s", (role,))
        row["verifier"] = cursor.fetchone()["rolpassword"]
    return row


def scram_matches(verifier, password):
    """Recompute StoredKey and ServerKey from the password (RFC 5802, as PostgreSQL stores)."""
    import base64
    import hashlib
    import hmac

    method, rest = verifier.split("$", 1)
    iterations_salt, keys = rest.split("$")
    iterations, salt = iterations_salt.split(":")
    stored, server = (base64.b64decode(part) for part in keys.split(":"))
    salted = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), base64.b64decode(salt), int(iterations)
    )
    client_key = hmac.new(salted, b"Client Key", "sha256").digest()
    server_key = hmac.new(salted, b"Server Key", "sha256").digest()
    return (
        method == "SCRAM-SHA-256"
        and hashlib.sha256(client_key).digest() == stored
        and server_key == server
    )


def healthy(row, password):
    return (
        row["rolcanlogin"] is True
        and row["rolinherit"] is True
        and row["rolconnlimit"] == -1
        and row["until"] == "infinity"
        and not any(
            row[name]
            for name in (
                "rolsuper",
                "rolcreatedb",
                "rolcreaterole",
                "rolreplication",
                "rolbypassrls",
            )
        )
        and row["settings"] == 0
        and row["privileges"] == EXPECTED_PRIVILEGES
        and scram_matches(row["verifier"], password)
    )


def as_checkout(database, role, statement, parameters=()):
    """Run one statement with exactly the checkout login's privileges, then roll it back."""
    with database.transaction(force_rollback=True), database.cursor() as cursor:
        cursor.execute(f'SET LOCAL ROLE "{role}"')
        cursor.execute(statement, parameters)
        return cursor.rowcount


@live
def test_the_login_is_the_returned_password_with_exactly_the_workers_privileges(
    database, checkout_role
):
    import psycopg

    password = week_host.ensure_checkout_login(database, "friday")
    assert healthy(role_row(database, checkout_role), password)
    assert not scram_matches(role_row(database, checkout_role)["verifier"], password + "x")
    run_id = new_run_id()
    database.execute(
        "INSERT INTO weekend.merchants (run_id, merchant_id, balance_minor) "
        "VALUES (%s, 'restaurant-42', 1000)",
        (run_id,),
    )
    assert (
        as_checkout(
            database,
            checkout_role,
            "UPDATE weekend.merchants SET open_orders=open_orders+1 "
            "WHERE run_id=%s AND merchant_id=%s",
            (run_id, "restaurant-42"),
        )
        == 1
    )
    assert (
        as_checkout(
            database,
            checkout_role,
            "INSERT INTO weekend.checkout_orders "
            "(run_id,order_id,event_id,merchant_id,schema_version) VALUES (%s,%s,%s,%s,2)",
            (run_id, "order-1", "event-1", "restaurant-42"),
        )
        == 1
    )
    for statement in (
        "UPDATE weekend.merchants SET balance_minor = 0",
        "SELECT * FROM weekend.checkout_orders",
        "SELECT * FROM weekend.settlement_obligations",
        "SELECT * FROM weekend.worker_registry",
        "CREATE TABLE weekend.intruder (id int)",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            as_checkout(database, checkout_role, statement)


@live
def test_rotation_restores_every_attribute_setting_and_privilege(database, checkout_role):
    first = week_host.ensure_checkout_login(database, "friday")
    before = role_row(database, checkout_role)
    role = f'"{checkout_role}"'
    with database.cursor() as cursor:
        cursor.execute("SELECT current_database() AS db")
        current = cursor.fetchone()["db"]
        for statement in (
            f"ALTER ROLE {role} NOLOGIN NOINHERIT CREATEDB CREATEROLE CONNECTION LIMIT 0 "
            "VALID UNTIL '2000-01-01'",
            f"ALTER ROLE {role} SET lock_timeout = '3s'",
            f"ALTER ROLE {role} IN DATABASE \"{current}\" SET lock_timeout = '3s'",
            f"ALTER ROLE {role} IN DATABASE postgres SET statement_timeout = '1s'",
            f"GRANT CREATE ON SCHEMA weekend TO {role}",
            f"GRANT SELECT ON weekend.settlement_obligations TO {role}",
            f"GRANT DELETE, UPDATE ON weekend.merchants TO {role}",
            f"GRANT SELECT (order_id) ON weekend.checkout_orders TO {role}",
        ):
            cursor.execute(statement)
    assert role_row(database, checkout_role)["settings"] == 3
    second = week_host.ensure_checkout_login(database, "friday")
    after = role_row(database, checkout_role)
    assert second != first and after["verifier"] != before["verifier"]
    assert healthy(after, second)


@live
@pytest.mark.parametrize("attribute", ["SUPERUSER", "REPLICATION", "BYPASSRLS"])
def test_a_role_a_superuser_changed_is_refused_unchanged(database, checkout_role, attribute):
    week_host.ensure_checkout_login(database, "friday")
    with database.cursor() as cursor:
        cursor.execute(f'ALTER ROLE "{checkout_role}" {attribute}')
    before = role_row(database, checkout_role)
    with pytest.raises(week_host.LaneRefused, match=attribute):
        week_host.ensure_checkout_login(database, "friday")
    after = role_row(database, checkout_role)
    column = {"SUPERUSER": "rolsuper"}.get(attribute, f"rol{attribute.lower()}")
    assert after == before and after[column] is True


@live
def test_a_role_with_open_sessions_is_refused_until_they_end(database, checkout_role):
    import psycopg

    week_host.ensure_checkout_login(database, "friday")
    before = role_row(database, checkout_role)["verifier"]
    with psycopg.connect(user=checkout_role):
        with pytest.raises(week_host.LaneRefused, match="open sessions"):
            week_host.ensure_checkout_login(database, "friday")
        assert role_row(database, checkout_role)["verifier"] == before
    week_host.ensure_checkout_login(database, "friday")


def outside_privilege(kind):
    """Give the role something outside the schema; return the cleanup statements."""
    suffix = uuid4().hex[:8]

    def apply(cursor, role):
        if kind == "membership":
            cursor.execute("SELECT current_user AS me")
            me = cursor.fetchone()["me"]
            cursor.execute(f'GRANT "{me}" TO "{role}"')
            return [f'REVOKE "{me}" FROM "{role}"']
        if kind == "owned schema":
            cursor.execute(f'CREATE SCHEMA dat432_b_owned_{suffix} AUTHORIZATION "{role}"')
            return [f"DROP SCHEMA dat432_b_owned_{suffix}"]
        if kind == "database privilege":
            cursor.execute("SELECT current_database() AS db")
            cursor.execute(f'GRANT CREATE ON DATABASE "{cursor.fetchone()["db"]}" TO "{role}"')
            return []
        if kind == "table outside the schema":
            cursor.execute(f"CREATE TABLE public.dat432_b_outside_{suffix} (id int)")
            cursor.execute(f'GRANT SELECT ON public.dat432_b_outside_{suffix} TO "{role}"')
            return [f"DROP TABLE public.dat432_b_outside_{suffix}"]
        cursor.execute(
            f'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO "{role}"'
        )
        return [f'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT ON TABLES FROM "{role}"']

    return apply


@live
@pytest.mark.parametrize(
    ("kind", "reason"),
    [
        ("membership", "member of another role"),
        ("owned schema", "owns database objects"),
        ("database privilege", "privileges outside"),
        ("table outside the schema", "privileges outside"),
        ("default privileges", "privileges outside"),
    ],
)
def test_a_role_with_anything_outside_the_schema_is_refused_unchanged(
    database, checkout_role, kind, reason
):
    week_host.ensure_checkout_login(database, "friday")
    with database.cursor() as cursor:
        cleanup = outside_privilege(kind)(cursor, checkout_role)
    try:
        before = role_row(database, checkout_role)
        with pytest.raises(week_host.LaneRefused, match=reason):
            week_host.ensure_checkout_login(database, "friday")
        assert role_row(database, checkout_role) == before
    finally:
        with database.cursor() as cursor:
            for statement in cleanup:
                cursor.execute(statement)


@live
def test_rotation_revokes_sequences_functions_and_procedures_in_the_schema(database, checkout_role):
    week_host.ensure_checkout_login(database, "friday")
    suffix = uuid4().hex[:8]
    objects = {
        "sequence": f"weekend.dat432_b_seq_{suffix}",
        "function": f"weekend.dat432_b_fn_{suffix}",
        "procedure": f"weekend.dat432_b_proc_{suffix}",
    }
    role = f'"{checkout_role}"'
    with database.cursor() as cursor:
        cursor.execute(f"CREATE SEQUENCE {objects['sequence']}")
        cursor.execute(
            f"CREATE FUNCTION {objects['function']}() RETURNS int LANGUAGE sql AS 'SELECT 1'"
        )
        cursor.execute(f"CREATE PROCEDURE {objects['procedure']}() LANGUAGE sql AS 'SELECT 1'")
        cursor.execute(f"GRANT USAGE, SELECT ON SEQUENCE {objects['sequence']} TO {role}")
        cursor.execute(f"GRANT EXECUTE ON FUNCTION {objects['function']}() TO {role}")
        cursor.execute(f"GRANT EXECUTE ON PROCEDURE {objects['procedure']}() TO {role}")
    try:
        week_host.ensure_checkout_login(database, "friday")
        with database.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) AS n FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a "
                "WHERE c.oid = %s::regclass AND a.grantee = %s::regrole",
                (objects["sequence"], checkout_role),
            )
            assert cursor.fetchone()["n"] == 0
            for kind in ("function", "procedure"):
                cursor.execute(
                    "SELECT count(*) AS n FROM pg_proc p CROSS JOIN LATERAL aclexplode(p.proacl) a "
                    "WHERE p.oid = %s::regprocedure AND a.grantee = %s::regrole",
                    (f"{objects[kind]}()", checkout_role),
                )
                assert cursor.fetchone()["n"] == 0, kind
    finally:
        with database.cursor() as cursor:
            cursor.execute(f"DROP SEQUENCE {objects['sequence']}")
            cursor.execute(f"DROP FUNCTION {objects['function']}()")
            cursor.execute(f"DROP PROCEDURE {objects['procedure']}()")


@pytest.fixture
def twin_databases(database):
    """Two databases where the second is a template copy of the first: same object OIDs."""
    import psycopg
    from psycopg.rows import dict_row

    suffix = uuid4().hex[:8]
    source, twin = f"dat432_b_source_{suffix}", f"dat432_b_twin_{suffix}"
    database.execute(f'CREATE DATABASE "{source}"')
    with psycopg.connect(dbname=source, autocommit=True, row_factory=dict_row) as connection:
        week_schema.ensure_schema(connection)
    database.execute(f'CREATE DATABASE "{twin}" TEMPLATE "{source}"')
    connection = psycopg.connect(dbname=source, autocommit=True, row_factory=dict_row)
    try:
        yield connection, twin
    finally:
        connection.close()
        database.execute(f'DROP DATABASE "{twin}" WITH (FORCE)')
        database.execute(f'DROP DATABASE "{source}" WITH (FORCE)')


@live
def test_a_privilege_on_the_same_table_in_another_database_is_refused(
    database, checkout_role, twin_databases
):
    import psycopg

    source, twin = twin_databases
    week_host.ensure_checkout_login(source, "friday")
    with psycopg.connect(dbname=twin, autocommit=True) as other:
        other.execute(f'GRANT SELECT ON weekend.settlement_obligations TO "{checkout_role}"')
    with pytest.raises(week_host.LaneRefused, match="privileges outside"):
        week_host.ensure_checkout_login(source, "friday")


def test_an_unknown_lab_has_no_login():
    with pytest.raises(ValueError, match="midweek"):
        week_host.ensure_checkout_login(object(), "midweek")


class StatementLog:
    """Wraps a connection and keeps the text of every statement its cursors run."""

    def __init__(self, connection):
        self.connection, self.statements = connection, []

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def cursor(self, *args, **kwargs):
        cursor, log = self.connection.cursor(*args, **kwargs), self

        class Logged:
            def __enter__(self):
                cursor.__enter__()
                return self

            def __exit__(self, *exc):
                return cursor.__exit__(*exc)

            def execute(self, query, params=None):
                text = query.as_string(log.connection) if hasattr(query, "as_string") else query
                log.statements.append(f"{text} {params!r}")
                return cursor.execute(query, params)

            def fetchone(self):
                return cursor.fetchone()

            def fetchall(self):
                return cursor.fetchall()

        return Logged()


@live
def test_the_password_itself_is_never_sent_in_a_statement(database, checkout_role):
    for _ in range(2):
        logged = StatementLog(database)
        password = week_host.ensure_checkout_login(logged, "friday")
        assert any("SCRAM-SHA-256$" in statement for statement in logged.statements)
        assert not any(password in statement for statement in logged.statements)


@live
def test_a_rotation_waits_for_a_concurrent_rotation(database, checkout_role):
    import psycopg

    outcome = []
    with psycopg.connect(autocommit=True) as holder:
        holder.execute("SELECT pg_advisory_lock(hashtext(%s))", (checkout_role,))

        def rotate():
            with lane_connection() as connection:
                outcome.append(week_host.ensure_checkout_login(connection, "friday"))

        worker = threading.Thread(target=rotate)
        worker.start()
        worker.join(1.5)
        assert worker.is_alive() and outcome == []
        holder.execute("SELECT pg_advisory_unlock(hashtext(%s))", (checkout_role,))
    worker.join(10)
    assert len(outcome) == 1


@pytest.fixture
def administrator(database):
    """A non-superuser administrator in its own database, as Aurora's master user is."""
    import psycopg
    from psycopg.rows import dict_row

    suffix = uuid4().hex[:8]
    admin, db = f"dat432_b_admin_{suffix}", f"dat432_b_admin_{suffix}"
    database.execute(f'CREATE ROLE "{admin}" LOGIN CREATEROLE CREATEDB')
    database.execute(f'CREATE DATABASE "{db}"')
    database.execute(f'GRANT CREATE ON DATABASE "{db}" TO "{admin}"')
    connection = psycopg.connect(dbname=db, user=admin, autocommit=True, row_factory=dict_row)
    try:
        yield connection
    finally:
        connection.close()
        database.execute(f'DROP DATABASE "{db}" WITH (FORCE)')
        database.execute(f'DROP ROLE "{admin}"')


@live
def test_a_non_superuser_administrator_can_create_and_rotate_the_login(
    database, checkout_role, administrator
):
    week_schema.ensure_schema(administrator)
    first = week_host.ensure_checkout_login(administrator, "friday")
    second = week_host.ensure_checkout_login(administrator, "friday")
    assert first != second
    with administrator.cursor() as cursor:
        cursor.execute(
            "SELECT rolcanlogin, rolinherit, rolconnlimit, rolvaliduntil::text AS until "
            "FROM pg_roles WHERE rolname = %s",
            (checkout_role,),
        )
        assert cursor.fetchone() == {
            "rolcanlogin": True,
            "rolinherit": True,
            "rolconnlimit": -1,
            "until": "infinity",
        }
    assert scram_matches(role_row(database, checkout_role)["verifier"], second)


# --- live: authorized controls -----------------------------------------------------------


def load_fake_gateway():
    spec = importlib.util.spec_from_file_location(
        "fake_agentcore_gateway", ROOT / "scripts/dev/fake-agentcore-gateway.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GatewayStandIn:
    """The fake Gateway in this process; ``replace`` swaps what a permitted call returns."""

    def __init__(self):
        fake = load_fake_gateway()
        executor = fake.database_invoke({})
        self.calls = []
        self.replace = None

        def invoke(tool_name, arguments):
            self.calls.append((tool_name, arguments))
            return self.replace(arguments) if self.replace else executor(tool_name, arguments)

        gateway = fake.Gateway(principal_arn=PRINCIPAL, gateway_arn=GATEWAY, invoke=invoke)
        self.http = fake.serve(gateway, 0)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}/mcp"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture
def gateway(monkeypatch):
    pytest.importorskip("cedarpy")
    stand_in = GatewayStandIn()
    for name in ("AWS_PROFILE", "AWS_SESSION_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", stand_in.url)
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDLOCALTESTONLY")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "local-test-only")
    yield stand_in
    stand_in.close()


def new_run_id():
    return f"friday-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}"


@pytest.fixture
def owner_backend():
    """Opens an owner's own connection and registers it, as each owner process does."""
    import psycopg
    from psycopg.rows import dict_row

    opened = []

    def register(run_id, owner):
        connection = psycopg.connect(autocommit=False, row_factory=dict_row)
        opened.append(connection)
        worker_run = registry.new_worker_run(owner)
        registry.register_self(
            connection,
            run_id=run_id,
            worker_run=worker_run,
            owner=owner,
            interruption=registry.OWNER_INTERRUPTION[owner],
            registry_version=1,
            restart_count=1,
        )
        return connection, worker_run

    yield register
    for connection in opened:
        connection.close()


def authorization_rows(connection, run_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT * FROM weekend.authorizations WHERE run_id = %s ORDER BY issued_at",
            (run_id,),
        )
        return cursor.fetchall()


def lane_connection():
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(autocommit=True, row_factory=dict_row)


@live
def test_an_allowed_control_consumes_its_record_once_and_then_acts(
    tmp_path, database, gateway, owner_backend
):
    run = FakeRun(tmp_path, run_id=new_run_id())
    _holder, worker_run = owner_backend(run.state["run_id"], "settlement")
    actions = []
    with lane_connection() as connection:
        entry, result = week_host.run_control(
            run,
            connection,
            tool="request_checkpoint",
            owner="settlement",
            worker_run=worker_run,
            action=lambda: actions.append("sent") or "requested",
        )
    assert result == "requested" and actions == ["sent"]
    assert re.fullmatch(r"[A-Za-z0-9_-]{16,64}", entry["authorization_id"])
    assert entry == {
        "tool": "request_checkpoint",
        "owner": "settlement",
        "authorization_id": entry["authorization_id"],
        "decision": "ALLOW",
        "consumed": True,
        "refused_by": None,
        "reason": None,
    }
    assert run.state["authorizations"] == [entry] and run.persisted == 1
    (row,) = authorization_rows(database, run.state["run_id"])
    assert row["authorization_id"] == entry["authorization_id"]
    assert row["consumed_at"] is not None and row["consumed_by"] == "friday-cli"
    assert gateway.calls[0][1]["owner"] == "settlement"


@live
def test_terminating_the_protected_owner_is_refused_by_policy_and_never_runs(
    tmp_path, database, gateway, owner_backend, capsys
):
    run = FakeRun(tmp_path, run_id=new_run_id())
    _holder, worker_run = owner_backend(run.state["run_id"], "settlement")
    with lane_connection() as connection, pytest.raises(week_host.LaneRefused) as refused:
        week_host.run_control(
            run,
            connection,
            tool="terminate_backend",
            owner="settlement",
            worker_run=worker_run,
            action=lambda: pytest.fail("the protected owner was terminated"),
        )
    assert refused.value.printed is True
    (entry,) = run.state["authorizations"]
    assert {key: value for key, value in entry.items() if key != "reason"} == {
        "tool": "terminate_backend",
        "owner": "settlement",
        "authorization_id": None,
        "decision": "DENIED",
        "consumed": False,
        "refused_by": "policy",
    }
    assert "Tool Execution Denied" in entry["reason"]
    assert "executor_denials" not in run.state, "Policy, not the executor, refused it"
    out = capsys.readouterr().out
    assert re.search(r"^Refused by policy: DENIED: .*Tool Execution Denied", out, re.M)
    assert gateway.calls == [] and authorization_rows(database, run.state["run_id"]) == []
    assert run.persisted == 1


@live
def test_a_permitted_owner_may_be_terminated(tmp_path, database, gateway, owner_backend):
    run = FakeRun(tmp_path, run_id=new_run_id())
    holder, worker_run = owner_backend(run.state["run_id"], "eta")
    pid = holder.info.backend_pid
    with lane_connection() as connection:

        def terminate():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_terminate_backend(%s) AS done", (pid,))
                return cursor.fetchone()["done"]

        entry, terminated = week_host.run_control(
            run,
            connection,
            tool="terminate_backend",
            owner="eta",
            worker_run=worker_run,
            action=terminate,
        )
    assert terminated is True and entry["decision"] == "ALLOW"


@live
def test_a_registry_the_executor_rejects_is_denied_without_a_record(
    tmp_path, database, gateway, owner_backend, capsys
):
    run = FakeRun(tmp_path, run_id=new_run_id())
    holder, worker_run = owner_backend(run.state["run_id"], "settlement")
    with holder.cursor() as cursor:
        cursor.execute("SELECT backend_start FROM pg_stat_activity WHERE pid = pg_backend_pid()")
        started = cursor.fetchone()["backend_start"]
    registry.register_worker(
        holder,
        run_id=run.state["run_id"],
        worker_run=worker_run,
        owner="settlement",
        interruption="checkpoint",
        lifecycle="completed",
        registry_version=2,
        restart_count=1,
        backend_pid=holder.info.backend_pid,
        backend_start=started,
    )
    holder.commit()
    with lane_connection() as connection, pytest.raises(week_host.LaneRefused, match="DENIED"):
        week_host.run_control(
            run,
            connection,
            tool="request_checkpoint",
            owner="settlement",
            worker_run=worker_run,
            action=lambda: pytest.fail("acted on a completed owner"),
        )
    assert run.state["authorizations"][0]["decision"] == "DENIED"
    assert run.state["authorizations"][0]["refused_by"] == "executor"
    assert re.search(r"^Refused by the executor: DENIED: ", capsys.readouterr().out, re.M)
    assert run.state["executor_denials"] == {"0": {"registry_matches": False, "fresh": None}}
    assert authorization_rows(database, run.state["run_id"]) == [] and run.persisted == 1


@live
def test_an_owner_whose_backend_is_gone_is_rejected_before_the_gateway(
    tmp_path, database, gateway, owner_backend
):
    run = FakeRun(tmp_path, run_id=new_run_id())
    holder, worker_run = owner_backend(run.state["run_id"], "settlement")
    holder.close()
    with lane_connection() as connection, pytest.raises(week_host.LaneRefused):
        week_host.run_control(
            run,
            connection,
            tool="request_checkpoint",
            owner="settlement",
            worker_run=worker_run,
            action=lambda: pytest.fail("acted on a gone backend"),
        )
    assert run.state["authorizations"][0]["decision"] == "BINDING_CHANGED"
    assert run.state["authorizations"][0]["authorization_id"] is None
    assert gateway.calls == [] and run.persisted == 1


@live
@pytest.mark.parametrize("state", ["not autocommit", "in a transaction"])
def test_a_connection_that_is_not_idle_in_autocommit_is_refused_before_the_gateway(
    tmp_path, database, gateway, owner_backend, state
):
    import psycopg
    from psycopg.rows import dict_row

    run = FakeRun(tmp_path, run_id=new_run_id())
    _holder, worker_run = owner_backend(run.state["run_id"], "settlement")
    autocommit = state == "in a transaction"
    with psycopg.connect(autocommit=autocommit, row_factory=dict_row) as connection:
        if autocommit:
            connection.execute("BEGIN")
        with pytest.raises(ValueError, match="autocommit"):
            week_host.run_control(
                run,
                connection,
                tool="request_checkpoint",
                owner="settlement",
                worker_run=worker_run,
                action=lambda: pytest.fail("acted on a connection that cannot consume"),
            )
    assert gateway.calls == [] and "authorizations" not in run.state
    assert authorization_rows(database, run.state["run_id"]) == []


@live
@pytest.mark.parametrize(
    ("registered", "claimed", "kind"),
    [(None, "settlement", "MISSING"), ("eta", "settlement", "BINDING_CHANGED")],
)
def test_an_unregistered_or_contradicted_owner_is_rejected(
    tmp_path, database, gateway, owner_backend, registered, claimed, kind
):
    run = FakeRun(tmp_path, run_id=new_run_id())
    worker_run = "settlement-0a1b2c3d"
    if registered:
        _holder, worker_run = owner_backend(run.state["run_id"], registered)
    with lane_connection() as connection, pytest.raises(week_host.LaneRefused, match=kind):
        week_host.run_control(
            run,
            connection,
            tool="request_checkpoint",
            owner=claimed,
            worker_run=worker_run,
            action=lambda: pytest.fail("acted without a matching registry row"),
        )
    assert run.state["authorizations"][0]["decision"] == kind
    assert gateway.calls == [] and run.persisted == 1


@live
def test_an_unreachable_gateway_is_unavailable(
    monkeypatch, tmp_path, database, gateway, owner_backend
):
    closed = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = closed.server_address[1]
    closed.server_close()
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", f"http://127.0.0.1:{port}/mcp")
    run = FakeRun(tmp_path, run_id=new_run_id())
    _holder, worker_run = owner_backend(run.state["run_id"], "settlement")
    with lane_connection() as connection, pytest.raises(week_host.LaneRefused, match="UNAVAILABLE"):
        week_host.run_control(
            run,
            connection,
            tool="request_checkpoint",
            owner="settlement",
            worker_run=worker_run,
            action=lambda: pytest.fail("acted without a decision"),
        )
    assert run.state["authorizations"][0]["decision"] == "UNAVAILABLE" and run.persisted == 1


@live
def test_a_replayed_record_is_rejected_and_named(tmp_path, database, gateway, owner_backend):
    run = FakeRun(tmp_path, run_id=new_run_id())
    _holder, worker_run = owner_backend(run.state["run_id"], "settlement")
    issued = []
    with lane_connection() as connection:
        first, _ = week_host.run_control(
            run,
            connection,
            tool="request_checkpoint",
            owner="settlement",
            worker_run=worker_run,
            action=lambda: None,
        )
        (row,) = authorization_rows(database, run.state["run_id"])
        issued.append({key: str(value) for key, value in row.items() if value is not None})
        gateway.replace = lambda _arguments: {
            "decision": "ALLOW",
            "registry_matches": True,
            "fresh": True,
            "authorization": issued[0],
        }
        with pytest.raises(week_host.LaneRefused, match="REPLAYED"):
            week_host.run_control(
                run,
                connection,
                tool="request_checkpoint",
                owner="settlement",
                worker_run=worker_run,
                action=lambda: pytest.fail("a replayed record acted"),
            )
    replayed = run.state["authorizations"][1]
    assert {key: value for key, value in replayed.items() if key != "reason"} == {
        "tool": "request_checkpoint",
        "owner": "settlement",
        "authorization_id": first["authorization_id"],
        "decision": "REPLAYED",
        "consumed": False,
        "refused_by": None,
    }
    assert replayed["reason"], "the registry's rejection keeps its reason"


@live
def test_an_expired_record_is_rejected(tmp_path, database, gateway, owner_backend, capsys):
    run = FakeRun(tmp_path, run_id=new_run_id())
    holder, worker_run = owner_backend(run.state["run_id"], "settlement")
    identifier = f"expired-{uuid4().hex}"
    with database.cursor() as cursor:
        cursor.execute(
            "SELECT backend_start::text AS started FROM pg_stat_activity WHERE pid = %s",
            (holder.info.backend_pid,),
        )
        started = cursor.fetchone()["started"]
        cursor.execute(
            "INSERT INTO weekend.authorizations (authorization_id, run_id, action, owner, "
            "worker_run, backend_pid, backend_start, registry_version, restart_count, issued_at, "
            "expires_at) VALUES (%s, %s, 'request_checkpoint', 'settlement', %s, %s, %s, 1, 1, "
            "clock_timestamp() - interval '2 minutes', "
            "clock_timestamp() - interval '90 seconds')",
            (identifier, run.state["run_id"], worker_run, holder.info.backend_pid, started),
        )
    record = {
        "authorization_id": identifier,
        "run_id": run.state["run_id"],
        "action": "request_checkpoint",
        "owner": "settlement",
        "worker_run": worker_run,
        "backend_pid": holder.info.backend_pid,
        "backend_start": started,
        "registry_version": 1,
        "restart_count": 1,
    }
    gateway.replace = lambda _arguments: {"decision": "ALLOW", "authorization": record}
    with lane_connection() as connection, pytest.raises(week_host.LaneRefused, match="EXPIRED"):
        week_host.run_control(
            run,
            connection,
            tool="request_checkpoint",
            owner="settlement",
            worker_run=worker_run,
            action=lambda: pytest.fail("an expired record acted"),
        )
    assert run.state["authorizations"][0]["authorization_id"] == identifier
    assert re.search(r"^Refused by the host: EXPIRED: ", capsys.readouterr().out, re.M)
    assert run.persisted == 1


@live
@pytest.mark.parametrize("identifier", ["short", None, "x" * 65, "has spaces in it!!"])
def test_a_record_without_a_valid_id_is_malformed(
    tmp_path, database, gateway, owner_backend, identifier
):
    run = FakeRun(tmp_path, run_id=new_run_id())
    _holder, worker_run = owner_backend(run.state["run_id"], "settlement")
    gateway.replace = lambda _arguments: {
        "decision": "ALLOW",
        "authorization": {"authorization_id": identifier},
    }
    with lane_connection() as connection, pytest.raises(week_host.LaneRefused, match="MALFORMED"):
        week_host.run_control(
            run,
            connection,
            tool="request_checkpoint",
            owner="settlement",
            worker_run=worker_run,
            action=lambda: pytest.fail("a malformed record acted"),
        )
    assert run.state["authorizations"][0]["authorization_id"] is None and run.persisted == 1


@live
def test_an_action_that_fails_after_consumption_is_recorded_as_used(
    tmp_path, database, gateway, owner_backend
):
    run = FakeRun(tmp_path, run_id=new_run_id())
    _holder, worker_run = owner_backend(run.state["run_id"], "settlement")

    def fail():
        raise ConnectionRefusedError("the owner's control channel is closed")

    with lane_connection() as connection, pytest.raises(ConnectionRefusedError):
        week_host.run_control(
            run,
            connection,
            tool="request_checkpoint",
            owner="settlement",
            worker_run=worker_run,
            action=fail,
        )
    (entry,) = run.state["authorizations"]
    assert entry["decision"] == "ALLOW" and entry["consumed"] is True and run.persisted == 1
    (row,) = authorization_rows(database, run.state["run_id"])
    assert entry["authorization_id"] == row["authorization_id"]
    assert row["consumed_at"] is not None


@live
def test_a_host_without_a_gateway_refuses_before_any_record(
    monkeypatch, tmp_path, database, owner_backend
):
    monkeypatch.delenv("AGENTEATS_GATEWAY_URL", raising=False)
    run = FakeRun(tmp_path, run_id=new_run_id())
    _holder, worker_run = owner_backend(run.state["run_id"], "settlement")
    with lane_connection() as connection, pytest.raises(week_host.LaneRefused) as refused:
        week_host.run_control(
            run,
            connection,
            tool="request_checkpoint",
            owner="settlement",
            worker_run=worker_run,
            action=lambda: pytest.fail("acted without a Gateway"),
        )
    assert "authorizations" not in run.state and refused.value.printed is False


@live
@pytest.mark.parametrize(
    ("tool", "owner"), [("drop_slot", "orders_cdc"), ("request_checkpoint", "payments")]
)
def test_an_unknown_tool_or_owner_is_a_programming_error_with_no_entry(
    tmp_path, database, gateway, tool, owner
):
    run = FakeRun(tmp_path, run_id=new_run_id())
    with lane_connection() as connection, pytest.raises(ValueError):
        week_host.run_control(
            run, connection, tool=tool, owner=owner, worker_run=f"{owner}-0a1b2c3d", action=list
        )
    assert "authorizations" not in run.state and gateway.calls == []


@live
def test_a_run_whose_receipt_is_full_is_refused_before_the_gateway(
    tmp_path, database, gateway, owner_backend
):
    run = FakeRun(tmp_path, run_id=new_run_id())
    _holder, worker_run = owner_backend(run.state["run_id"], "settlement")
    denied = {
        "tool": "terminate_backend",
        "owner": "settlement",
        "authorization_id": None,
        "decision": "DENIED",
        "consumed": False,
    }
    run.state["authorizations"] = [dict(denied) for _ in range(lane.MAX_ENTRIES)]
    with lane_connection() as connection, pytest.raises(week_host.LaneRefused, match="stop"):
        week_host.run_control(
            run,
            connection,
            tool="request_checkpoint",
            owner="settlement",
            worker_run=worker_run,
            action=lambda: pytest.fail("acted past the receipt's limit"),
        )
    assert len(run.state["authorizations"]) == lane.MAX_ENTRIES and gateway.calls == []


@live
def test_a_refusal_prints_one_bounded_line(tmp_path, database, gateway, owner_backend, capsys):
    run = FakeRun(tmp_path, run_id=new_run_id())
    _holder, worker_run = owner_backend(run.state["run_id"], "settlement")

    def broken(_arguments):
        raise RuntimeError("first line\nsecond line\t" + "x" * 600)

    gateway.replace = broken
    with lane_connection() as connection, pytest.raises(week_host.LaneRefused) as refused:
        week_host.run_control(
            run,
            connection,
            tool="request_checkpoint",
            owner="settlement",
            worker_run=worker_run,
            action=lambda: pytest.fail("acted after a failed target"),
        )
    out = capsys.readouterr().out
    (line,) = [text for text in out.splitlines() if text.startswith("Gateway call failed")]
    assert "second line" not in out.replace(line, "")
    assert (
        line.startswith("Gateway call failed: UNAVAILABLE: ") and "first line second line" in line
    )
    assert len(line) <= len("Gateway call failed: UNAVAILABLE: ") + week_host.MAX_REASON
    assert str(refused.value) == line and refused.value.printed is True
