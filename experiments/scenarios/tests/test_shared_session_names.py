"""One ``application_name`` serves several labs, so a login must tell their sessions apart.

``checkout-service`` is Midweek's checkout service and Sunday's checkout worker. Friday and
Sunday can run at the same time, and Midweek could too. These tests open sessions with the
same ``application_name`` under different logins on a real PostgreSQL and show that Midweek's
queries count only its own login's sessions.

The live tests need ``AURORA_LIVE_PG_TESTS=1`` and a disposable PostgreSQL 18 named by the
libpq ``PG*`` variables, with trust authentication; they create and drop three roles.
"""

import http.server
import json
import os
import re
import sys
import threading
from contextlib import ExitStack
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import midweek_evidence  # noqa: E402
import midweek_runtime  # noqa: E402
import week_host  # noqa: E402

LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"
live = pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and a PostgreSQL 18")

MIDWEEK_LOGIN = "plain_names_midweek"
OTHER_LOGINS = (week_host.CHECKOUT_ROLES["friday"], week_host.CHECKOUT_ROLES["superbowl"])
LABS_INSPECT = ROOT / "labs/01-midweek-munch"


def test_the_week_checkout_logins_are_not_midweeks():
    assert OTHER_LOGINS == ("checkout_friday", "checkout_sunday")
    assert midweek_evidence.SERVICE_NAMES == {"a": "menu-app-service", "b": "checkout-service"}
    assert midweek_evidence.SESSION_NAMES == (
        "menu-app-service",
        "checkout-service",
        "checkout-probe",
    )


@pytest.mark.parametrize("name", ["inspect.sql", "inspect-backends.sql"])
def test_the_participant_sql_matches_explicit_names_and_the_logged_in_user(name):
    text = (LABS_INSPECT / name).read_text()
    assert "LIKE" not in text
    assert "application_name IN ('menu-app-service', 'checkout-service', 'checkout-probe')" in text
    assert "AND usename = current_user" in text


def sessions_statement(name: str) -> str:
    """The first statement of a lab SQL file that reads ``pg_stat_activity`` by name."""
    text = (LABS_INSPECT / name).read_text()
    statements = [part for part in text.split(";") if "usename = current_user" in part]
    assert len(statements) == 1
    lines = [line for line in statements[0].splitlines() if not line.lstrip().startswith("--")]
    return re.sub(r"^\s*BEGIN READ ONLY\s*", "", "\n".join(lines).strip())


def connect(role: str, application_name: str):
    import psycopg

    return psycopg.connect(
        host=os.environ.get("PGHOST", "127.0.0.1"),
        port=int(os.environ.get("PGPORT", "5432")),
        dbname=os.environ.get("PGDATABASE", "workshop"),
        user=role,
        application_name=application_name,
        autocommit=True,
    )


@pytest.fixture
def logins():
    import psycopg

    with psycopg.connect(autocommit=True) as admin:
        for role in (MIDWEEK_LOGIN, *OTHER_LOGINS):
            admin.execute(f'DROP ROLE IF EXISTS "{role}"')
            admin.execute(f'CREATE ROLE "{role}" LOGIN')
        yield
        for role in (MIDWEEK_LOGIN, *OTHER_LOGINS):
            admin.execute(f'DROP ROLE IF EXISTS "{role}"')


@pytest.fixture
def sessions(logins):
    """Midweek's two services and probe, Sunday's and Friday's workers, all by shared names."""
    with ExitStack() as stack:
        for name in midweek_evidence.SESSION_NAMES:
            stack.enter_context(connect(MIDWEEK_LOGIN, name))
        for role in OTHER_LOGINS:
            stack.enter_context(connect(role, "checkout-service"))
            stack.enter_context(connect(role, "checkout-probe"))
        yield


def counted(rows) -> dict[str, int]:
    """Sessions per ``application_name`` from rows whose last column is the count."""
    totals: dict[str, int] = {}
    for row in rows:
        totals[row[0]] = totals.get(row[0], 0) + row[-1]
    return totals


@live
def test_the_shared_names_really_do_collide_without_the_login(sessions):
    import psycopg

    with psycopg.connect(autocommit=True) as admin:
        everyone = admin.execute(
            "SELECT application_name, count(*) FROM pg_stat_activity "
            "WHERE application_name = ANY(%s) GROUP BY 1",
            (list(midweek_evidence.SESSION_NAMES),),
        ).fetchall()
    assert counted(everyone)["checkout-service"] == 3
    assert counted(everyone)["checkout-probe"] == 3


@live
def test_inspect_counts_only_the_runs_own_login_under_shared_names(sessions):
    import psycopg

    with psycopg.connect(autocommit=True) as admin:
        mine = admin.execute(
            midweek_runtime.SESSIONS_SQL, (list(midweek_evidence.SESSION_NAMES), MIDWEEK_LOGIN)
        ).fetchall()
        nobody = admin.execute(
            midweek_runtime.SESSIONS_SQL, (list(midweek_evidence.SESSION_NAMES), "no_such_login")
        ).fetchall()
    assert counted(mine) == dict.fromkeys(midweek_evidence.SESSION_NAMES, 1)
    assert nobody == []


def application_names(connection, statement: str) -> list[str]:
    cursor = connection.execute(statement)
    column = [d.name for d in cursor.description].index("application_name")
    return [row[column] for row in cursor.fetchall()]


@live
@pytest.mark.parametrize("name", ["inspect.sql", "inspect-backends.sql"])
def test_the_participant_sql_counts_only_the_logged_in_users_sessions(sessions, name):
    statement = sessions_statement(name)
    with connect(MIDWEEK_LOGIN, "psql") as participant:
        names = application_names(participant, statement)
    assert sorted(names) == sorted(midweek_evidence.SESSION_NAMES)
    with connect(OTHER_LOGINS[1], "psql") as other:
        assert sorted(application_names(other, statement)) == ["checkout-probe", "checkout-service"]


class StatusServer:
    """A loopback HTTP server that answers ``/status`` with a fixed record."""

    def __init__(self, record: dict) -> None:
        body = json.dumps(record).encode()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                return

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def test_a_week_worker_with_the_shared_name_is_not_accepted_for_a_midweek_run(monkeypatch):
    other = StatusServer(
        {"run_id": "superbowl-20261014T120000Z-1a2b3c4d", "service": "checkout-service"}
    )
    try:
        monkeypatch.setitem(midweek_runtime.PORTS, "b", other.port)
        run = object.__new__(midweek_runtime.LiveRun)
        run.state = {"run_id": "midweek-20261014T120000Z-5e6f7a8b"}
        with pytest.raises(ValueError, match="belongs to another run"):
            run.worker("b")
    finally:
        other.close()


def test_a_midweek_service_with_the_shared_name_is_not_accepted_for_a_week_run():
    midweek = StatusServer(
        {"run_id": "midweek-20261014T120000Z-5e6f7a8b", "service": "checkout-service"}
    )
    try:
        with pytest.raises(ValueError, match="belongs to another run"):
            week_host.worker_status(
                midweek.port, "k" * 32, "superbowl-20261014T120000Z-1a2b3c4d", "checkout-service"
            )
        assert (
            week_host.worker_status(
                midweek.port, "k" * 32, "midweek-20261014T120000Z-5e6f7a8b", "checkout-service"
            )["service"]
            == "checkout-service"
        )
    finally:
        midweek.close()


@pytest.mark.parametrize(
    ("path", "predicate"),
    [
        ("experiments/scenarios/live-midweek/observe_midweek.py", "usename = current_user"),
        ("experiments/scenarios/live-week/week_runtime.py", "usename = current_user"),
    ],
)
def test_the_controller_observers_pair_the_shared_name_with_their_own_login(path, predicate):
    text = (ROOT / path).read_text()
    assert predicate in text
    assert "LIKE 'dat432" not in text
