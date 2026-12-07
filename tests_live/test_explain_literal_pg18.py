"""``explain_query_plan``'s filter value against a real PostgreSQL 18 server, in both string modes.

The tool writes the agent's value into the EXPLAIN text as a literal, because the SQL guard reads
the whole statement as text. That literal must read as the value whatever the server's
``standard_conforming_strings`` is. With the setting off, a backslash in an ordinary string literal
escapes the next character, so a value written with only its quotes doubled can end the literal
early and turn the rest of the value into SQL. Each test runs twice, the second time with the
setting off.

A working value must end in ``--`` to drop the template's closing quote, and the guard refuses
``--`` in this template, so two tests call the executor without it: they prove the literal holds
on its own, not that the guard catches the shape.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("AURORA_LIVE_PG_TESTS") != "1",
    reason="the dedicated PostgreSQL 18 CI job is the only caller that opens a socket",
)

import psycopg  # noqa: E402
from aurora_pg_guardrails import tools  # noqa: E402
from aurora_pg_guardrails.executor import GuardedExecutor  # noqa: E402
from aurora_pg_guardrails.psycopg_executor import PsycopgExecutor  # noqa: E402
from psycopg import sql  # noqa: E402

ROWS = 50
STORED = "it's C:\\orders\\ and \\' too"


@pytest.fixture(params=["on", "off"], ids=["standard-strings", "backslash-escapes"])
def database(request, monkeypatch) -> Iterator[str]:
    """A fresh database holding ``shipments``: ``ROWS`` pending rows and one ``STORED`` row."""
    name = f"explain_literal_{secrets.token_hex(4)}"
    with psycopg.connect(dbname="postgres", autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        admin.execute(
            sql.SQL("ALTER DATABASE {} SET standard_conforming_strings = {}").format(
                sql.Identifier(name), sql.Literal(request.param)
            )
        )
    monkeypatch.setenv("PGDATABASE", name)
    with psycopg.connect(autocommit=True) as conn:
        setting = conn.execute("SHOW standard_conforming_strings").fetchone()
        assert setting == (request.param,)
        conn.execute("CREATE TABLE shipments (status text NOT NULL)")
        conn.execute("INSERT INTO shipments SELECT 'pending' FROM generate_series(1, %s)", (ROWS,))
        conn.execute("INSERT INTO shipments (status) VALUES (%s)", (STORED,))
    try:
        yield name
    finally:
        with psycopg.connect(dbname="postgres", autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def _top_node(result: dict) -> dict:
    (row,) = result["plan"]
    return row["QUERY PLAN"][0]["Plan"]


def test_a_value_with_quotes_and_backslashes_matches_exactly_its_row(database):
    result = tools.explain_query_plan(
        GuardedExecutor(PsycopgExecutor()), "shipments", "status", STORED
    )
    plan = _top_node(result)
    assert plan["Node Type"] == "Limit"
    assert plan["Actual Rows"] == 1


def test_a_value_cannot_widen_the_filter_or_drop_the_limit(database):
    result = tools.explain_query_plan(PsycopgExecutor(), "shipments", "status", "x\\' OR true --")
    plan = _top_node(result)
    assert plan["Node Type"] == "Limit"
    assert plan["Actual Rows"] == 0


def test_a_value_cannot_add_a_statement(database):
    smuggled = "x\\'; CREATE TABLE smuggled_by_explain (id int); SELECT 1 --"
    tools.explain_query_plan(PsycopgExecutor(), "shipments", "status", smuggled, analyze=False)
    with psycopg.connect() as conn:
        created = conn.execute("SELECT to_regclass('smuggled_by_explain')").fetchone()
    assert created == (None,)
