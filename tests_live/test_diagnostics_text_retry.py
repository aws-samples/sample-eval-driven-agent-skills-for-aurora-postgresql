"""The diagnostics Lambda's text retry against a real PostgreSQL 18 server.

The Data API cannot return an interval, so the Lambda runs a single SELECT once more with each
row read as JSON text. These statements are the shapes the agent sent on the 22 October test
event; both name a column ``q``, which a bare ``to_jsonb(q)`` reads as that column, not the row.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("AURORA_LIVE_PG_TESTS") != "1",
    reason="the dedicated PostgreSQL 18 CI job is the only caller that opens a socket",
)

from aurora_pg_guardrails.executor import GuardedExecutor  # noqa: E402
from aurora_pg_guardrails.psycopg_executor import PsycopgExecutor  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DIAGNOSTICS = ROOT / "agents/agentcore-diagnostics"
for path in (DIAGNOSTICS, ROOT / "agents/agenteats-dba-agent/src/environment"):
    sys.path.insert(0, str(path))
SPEC = importlib.util.spec_from_file_location("diagnostics_handler", DIAGNOSTICS / "handler.py")
handler = importlib.util.module_from_spec(SPEC)
# dataclasses resolves annotations through sys.modules, so register before executing.
sys.modules[SPEC.name] = handler
SPEC.loader.exec_module(handler)


@pytest.mark.parametrize(
    ("sql", "columns"),
    [
        (
            "select pid, usename, application_name, client_addr::text, backend_start::text, "
            "xact_start::text, state, backend_xmin::text, now()-xact_start as xact_age, "
            "left(query,200) as q from pg_stat_activity "
            "where backend_type='client backend' order by xact_start nulls last limit 40",
            {
                "pid",
                "usename",
                "application_name",
                "client_addr",
                "backend_start",
                "xact_start",
                "state",
                "backend_xmin",
                "xact_age",
                "q",
            },
        ),
        (
            "SELECT pid, backend_xmin::text AS bxmin, age(backend_xmin)::text AS xmin_age, "
            "now()::text AS now, now()-xact_start AS xact_dur, left(query,160) AS q "
            "FROM pg_stat_activity WHERE pid = pg_backend_pid()",
            {"pid", "bxmin", "xmin_age", "now", "xact_dur", "q"},
        ),
        (
            "WITH a AS (SELECT now() - backend_start AS age FROM pg_stat_activity) "
            "SELECT age FROM a LIMIT 3;  -- why",
            {"age"},
        ),
    ],
)
def test_a_retried_select_returns_every_row_by_column(sql: str, columns: set[str]) -> None:
    wrapped = handler.text_wrapped(sql)
    assert wrapped is not None

    rows = handler._rows_from_text(GuardedExecutor(PsycopgExecutor()).run(wrapped))

    assert rows, "the retry read no row back as a column-named object"
    assert all(set(row) == columns for row in rows)
