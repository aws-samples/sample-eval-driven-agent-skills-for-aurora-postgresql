"""The readiness check's ``standard_conforming_strings`` reading against a real PostgreSQL 18.

``scripts/event_readiness.py`` runs ``GUARD_STRINGS_SQL`` as the participant, who is not a
superuser, and fails the box unless the session reads the setting as on and no role or database
sets it. These tests run the same statements as a fresh login role without superuser, so they
also prove such a role can read ``pg_db_role_setting``.
"""

from __future__ import annotations

import importlib.util
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("AURORA_LIVE_PG_TESTS") != "1",
    reason="the dedicated PostgreSQL 18 CI job is the only caller that opens a socket",
)

import psycopg  # noqa: E402
from psycopg import sql  # noqa: E402

SPEC = importlib.util.spec_from_file_location(
    "event_readiness", Path(__file__).resolve().parents[1] / "scripts/event_readiness.py"
)
assert SPEC is not None and SPEC.loader is not None
readiness = importlib.util.module_from_spec(SPEC)
sys.modules["event_readiness"] = readiness
SPEC.loader.exec_module(readiness)


@dataclass(frozen=True)
class Probe:
    role: str
    password: str
    other_role: str
    database: str


@pytest.fixture
def probe() -> Iterator[Probe]:
    """A login role without superuser, a second role, and a database the first may use."""
    suffix = secrets.token_hex(4)
    made = Probe(
        f"readiness_probe_{suffix}",
        secrets.token_urlsafe(18),
        f"readiness_other_{suffix}",
        f"readiness_db_{suffix}",
    )
    with psycopg.connect(dbname="postgres", autocommit=True) as admin:
        admin.execute(
            sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER PASSWORD {}").format(
                sql.Identifier(made.role), sql.Literal(made.password)
            )
        )
        admin.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(made.other_role)))
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(made.database)))
    try:
        yield made
    finally:
        with psycopg.connect(dbname="postgres", autocommit=True) as admin:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(made.database)
                )
            )
            for role in (made.role, made.other_role):
                admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))


def as_admin(statement: sql.Composable) -> None:
    with psycopg.connect(dbname="postgres", autocommit=True) as admin:
        admin.execute(statement)


def read_as_participant(probe: Probe) -> subprocess.CompletedProcess:
    """``GUARD_STRINGS_SQL`` in one session as the probe role, printed as ``psql -At`` would."""
    with psycopg.connect(
        dbname=probe.database, user=probe.role, password=probe.password, autocommit=True
    ) as conn:
        values = [
            str(conn.execute(statement).fetchone()[0]) for statement in readiness.GUARD_STRINGS_SQL
        ]
    return subprocess.CompletedProcess(["psql"], 0, "\n".join(values) + "\n", "")


def test_a_server_with_the_default_reads_as_the_guard_does(probe):
    result = read_as_participant(probe)
    assert result.stdout == "on\nnone\n"
    assert readiness.guard_strings_lines(result)[0].status == "ok"


def test_a_setting_on_another_role_is_seen_by_a_role_without_superuser(probe):
    as_admin(
        sql.SQL("ALTER ROLE {} SET standard_conforming_strings = off").format(
            sql.Identifier(probe.other_role)
        )
    )
    result = read_as_participant(probe)
    assert result.stdout.splitlines()[0] == "on"
    line = readiness.guard_strings_lines(result)[0]
    assert line.status == "FAIL"
    assert f"standard_conforming_strings=off for role {probe.other_role}" in line.detail


def test_a_database_setting_that_turns_it_off_names_both_causes(probe):
    as_admin(
        sql.SQL("ALTER DATABASE {} SET standard_conforming_strings = off").format(
            sql.Identifier(probe.database)
        )
    )
    line = readiness.guard_strings_lines(read_as_participant(probe))[0]
    assert line.status == "FAIL"
    assert "this session reads it as off" in line.detail
    assert f"in database {probe.database}" in line.detail
