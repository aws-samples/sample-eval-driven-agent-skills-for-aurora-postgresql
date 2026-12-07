"""Statement-runner seam for trusted AgentEats scenario control.

Trust boundary — read this before wondering why scenarios don't use the
allowlist:

    The default-deny allowlist governs what the *agent* may run at diagnosis
    time. Scenario setup is the opposite role: it is a trusted, operator-run
    step that deliberately issues DDL and DML (CREATE TABLE, INSERT, UPDATE,
    DELETE) to build the fault. It therefore runs through an UNguarded
    ``StatementRunner``, not the ``GuardedExecutor`` the MCP server uses. Keep
    the two apart: setup writes freely; the agent, at runtime, does not.

Everything here is pure (no database, no AWS). A real connection lives in
``psycopg_runner.py`` and is imported lazily.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

# A row is a mapping of column name -> value; a result set is a list of rows.
Row = dict
Rows = list[Row]


class StatementRunner(Protocol):
    """Runs a single setup/reset statement and returns any rows.

    Intentionally unguarded: scenario setup issues arbitrary DDL/DML. Never
    point agent-facing code at one of these.
    """

    def execute(self, sql: str) -> Rows:  # pragma: no cover - interface only
        ...


class RecordingRunner:
    """In-memory runner for tests and dry-runs.

    Records every statement in ``executed`` and returns canned rows: from a
    ``responder`` callback if one matches, else ``default_rows``.
    """

    def __init__(
        self,
        responder: Callable[[str], Rows | None] | None = None,
        default_rows: Rows | None = None,
    ):
        self.executed: list[str] = []
        self._responder = responder
        self._default_rows = default_rows if default_rows is not None else []

    def execute(self, sql: str) -> Rows:
        self.executed.append(sql)
        if self._responder is not None:
            rows = self._responder(sql)
            if rows is not None:
                return rows
        return list(self._default_rows)
