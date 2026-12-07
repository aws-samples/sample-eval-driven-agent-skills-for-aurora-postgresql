"""Sunday's owners log in with the password the lane hands them, on a server that checks it.

Every other live test runs against trust authentication, so none proves that an owner
authenticates with the password it received on stdin. This one needs a password-checking
server and skips without one:

- ``AURORA_LIVE_PG_TESTS=1``, and the libpq ``PGHOST``, ``PGPORT`` and ``PGDATABASE`` naming a
  disposable PostgreSQL 18 database (``PGSSLMODE=disable`` is accepted only for a local
  server; see ``week_host._local``);
- ``DAT432_SCRAM_ROLE`` and ``DAT432_SCRAM_PASSWORD``: a login that owns that database (it
  creates ``weekend``) and whose ``pg_hba.conf`` line for it requires
  ``scram-sha-256``. A password with spaces, ``=``, ``:``, ``\\`` and ``#`` also exercises
  the handoff's escaping;
- a Linux host, because the lane launches owners through ``/usr/bin/timeout`` and reads
  ``/proc``.

The test first proves the server refuses the role without its password. It then launches
the kitchen owner through ``SundayRun.launch_owner`` itself: the lane's observer logs in with
the password from ``PGPASSWORD`` or from a password file, the lane writes that password and
the run's control key to the owner's stdin as Java properties, and the owner starts with a
minimal environment and ``PGPASSFILE=/dev/null``. The owner must register its own session,
logged in as that role.
"""

import os
import secrets
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))

ROLE = os.environ.get("DAT432_SCRAM_ROLE", "")
PASSWORD = os.environ.get("DAT432_SCRAM_PASSWORD", "")
pytestmark = [
    pytest.mark.skipif(
        os.environ.get("AURORA_LIVE_PG_TESTS") != "1" or not ROLE or not PASSWORD,
        reason="needs AURORA_LIVE_PG_TESTS=1, DAT432_SCRAM_ROLE and DAT432_SCRAM_PASSWORD",
    ),
    pytest.mark.skipif(
        not Path("/proc/self").exists() or not Path("/usr/bin/timeout").exists(),
        reason="the lane launches owners on Linux only",
    ),
]


def _passfile_line(password: str) -> str:
    """One ``.pgpass`` line for any host, port and database; ``:`` and ``\\`` escaped."""
    escape = password.replace("\\", "\\\\").replace(":", "\\:")
    return f"*:*:*:{ROLE.replace(':', chr(92) + ':')}:{escape}\n"


@pytest.fixture(params=["PGPASSWORD", "PGPASSFILE"])
def operator(request, monkeypatch, tmp_path):
    """The lane's operator environment, with the password where libpq reads it from."""
    monkeypatch.setenv("PGUSER", ROLE)
    monkeypatch.delenv("PGPASSWORD", raising=False)
    if request.param == "PGPASSWORD":
        monkeypatch.setenv("PGPASSWORD", PASSWORD)
        monkeypatch.setenv("PGPASSFILE", "/dev/null")
    else:
        passfile = tmp_path / "pgpass"
        passfile.write_text(_passfile_line(PASSWORD))
        passfile.chmod(0o600)
        monkeypatch.setenv("PGPASSFILE", str(passfile))
    return request.param


def test_the_server_refuses_the_role_without_its_password(monkeypatch):
    import psycopg
    import week_host

    monkeypatch.setenv("PGUSER", ROLE)
    monkeypatch.delenv("PGPASSWORD", raising=False)
    monkeypatch.setenv("PGPASSFILE", "/dev/null")
    with pytest.raises(psycopg.OperationalError, match="password"):
        week_host.writer_connection("dat432-scram-probe").close()
    monkeypatch.setenv("PGPASSWORD", PASSWORD + "-wrong")
    with pytest.raises(psycopg.OperationalError, match="password"):
        week_host.writer_connection("dat432-scram-probe").close()


def _sunday_run(workspace: Path):
    import superbowl_runtime as runtime

    run = object.__new__(runtime.SundayRun)
    run.workspace, run.base = workspace, workspace / "03-super-bowl-sunday/live"
    run_id = f"superbowl-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{secrets.token_hex(4)}"
    run.folder = run.base / run_id
    run.folder.mkdir(parents=True, mode=0o700)
    (run.base / "current.txt").write_text(run_id + "\n")
    key = run.folder / "control.key"
    key.touch(mode=0o600)
    key.write_text(secrets.token_urlsafe(32) + "\n")
    run.account, run.region, run.source = "000000000000", "us-east-1", "a" * 40
    run.state = {"run_id": run_id, "started_at": datetime.now(UTC).isoformat(), "pids": {}}
    run._observer = None
    return run


def test_an_owner_logs_in_with_the_password_the_lane_hands_it(operator, tmp_path):
    import week_schema

    run = _sunday_run(tmp_path)
    observer = run.observer
    try:
        assert observer.info.password == PASSWORD, f"libpq read the password from {operator}"
        week_schema.ensure_schema(observer)
        state = run.launch_owner("kitchen")
        try:
            assert state["status"] in {"IDLE", "DELIVERING"}
            sessions = observer.execute(
                "SELECT r.owner, r.lifecycle, a.usename, a.application_name "
                "FROM weekend.worker_registry r JOIN pg_stat_activity a "
                "ON a.pid = r.backend_pid AND a.backend_start = r.backend_start "
                "WHERE r.run_id = %s",
                (run.state["run_id"],),
            ).fetchall()
            assert [tuple(row.values()) for row in sessions] == [
                ("kitchen", "active", ROLE, "kitchen-ticket-service")
            ], "the owner registered its own live session, logged in as the role"
            environ = Path(f"/proc/{run.state['pids']['kitchen']['pid']}/environ").read_bytes()
            assert b"PGPASSWORD=" not in environ and b"PGPASSFILE=/dev/null" in environ
        finally:
            run.stop_worker("kitchen")
        assert run.state["pids"] == {}
    finally:
        observer.close()
