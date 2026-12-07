"""The data-plane seam.

Every SQL string a tool runs funnels through a ``SqlExecutor``. This module
defines the seam and two things that sit on it:

* ``GuardedExecutor`` — wraps any executor and enforces the default-deny
  allowlist as a hard chokepoint. This is the whole safety thesis in one
  place: no statement reaches the database unless :func:`is_allowed` says so.
* ``RecordingExecutor`` — an in-memory fake that records the SQL it was asked
  to run and replays canned rows. Used by the tests and for dry-runs; it lets
  the entire tool layer be exercised with no database and no AWS.

A real connection lives in ``PsycopgExecutor``, which is imported lazily and
reads standard libpq environment variables (``PGHOST`` / ``PGDATABASE`` / …)
— there are deliberately **no** connection strings, ARNs, or secrets in this
repository. See ``.env.example`` for the variables it expects.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

from aurora_pg_guardrails.allowlist import block_reason, read_only_block_reason

# A row is a mapping of column name -> value. Tools consume this shape; how an
# executor produces it (DB-API cursor, RDS Data API records, a fixture) is its
# own business.
Row = dict
Rows = list[Row]


class SqlBlockedError(PermissionError):
    """Raised when the allowlist rejects a statement at the chokepoint."""

    def __init__(self, sql: str, reason: str):
        self.sql = sql
        self.reason = reason
        super().__init__(f"Blocked by SQL allowlist: {reason}")


class SqlExecutor(Protocol):
    """Anything that can run a single already-validated statement.

    Implementations MUST run exactly one statement and return its rows (an
    empty list for statements that return none). They should treat ``sql`` as
    trusted *shape* — the :class:`GuardedExecutor` in front of them is
    responsible for having checked it against the allowlist.
    """

    def run(self, sql: str) -> Rows:  # pragma: no cover - interface only
        ...


class GuardedExecutor:
    """Enforce the allowlist in front of another executor.

    This is the chokepoint. Construct it around whatever really talks to the
    database; every ``run`` first passes ``sql`` through :func:`block_reason`
    and raises :class:`SqlBlockedError` if the statement does not match the
    enforced statement-shape and callable-function policy.
    Because it is the last line of defense, callers cannot bypass it even if an
    upstream code path forgot to check.
    """

    #: Advertised so wrappers and :func:`scenario_bridge._is_guarded` can establish the
    #: property structurally rather than by walking private attributes.
    enforces_allowlist = True

    def __init__(self, inner: SqlExecutor):
        self._inner = inner

    def run(self, sql: str) -> Rows:
        reason = block_reason(sql)
        if reason is not None:
            raise SqlBlockedError(sql, reason)
        return self._inner.run(sql)


class ReadOnlyExecutor:
    """Refuse every state-changing statement, whatever the allowlist permits.

    The advisory specialist's executor. It wraps a :class:`GuardedExecutor` rather
    than replacing it, so a statement still has to satisfy the allowlist *and* be
    a read: this can only ever narrow what runs.

    Why it exists as its own class rather than a flag: "this agent cannot write"
    is a property somebody will need to verify by reading one short thing, and a
    boolean threaded through a constructor is not that. It was previously true
    only because the agent's tool inventory happened not to expose a write,
    which would have stopped being true the first time anyone added a raw-SQL
    tool.

    It is load-bearing rather than belt-and-braces. Measured against the two
    guards: ``ANALYZE``, ``CREATE INDEX`` and the identity-bound
    ``pg_terminate_backend`` template are refused by *this* layer alone,
    because the allowlist deliberately permits them so the Executor can run
    them after approval. Take this wrapper away and those three become
    reachable.

    The inner executor must itself enforce the allowlist. Wrapping a raw
    connection here would produce something that refuses writes and permits every
    read shape the allowlist exists to bound, which reads like a tightening and
    is a widening.
    """

    #: This wrapper narrows a guarded path; it never replaces the allowlist.
    enforces_allowlist = True
    #: Marker for structural tests, so "is this executor incapable of mutation" is a
    #: question answerable without parsing the class name.
    refuses_mutation = True

    def __init__(self, inner: SqlExecutor):
        if not getattr(inner, "enforces_allowlist", False):
            raise TypeError(
                "ReadOnlyExecutor must wrap an executor that enforces the allowlist. "
                "Wrapping a raw connection would refuse writes while permitting every read "
                "shape the allowlist bounds, which looks like a tightening and is a widening."
            )
        self._inner = inner

    def run(self, sql: str) -> Rows:
        reason = read_only_block_reason(sql)
        if reason is not None:
            raise SqlBlockedError(sql, reason)
        return self._inner.run(sql)


class RecordingExecutor:
    """In-memory executor for tests and dry-runs.

    Records every statement it is asked to run in ``executed``. Returns rows
    from a per-statement responder if one matches, else ``default_rows``. The
    responder is called with the SQL and returns rows (or ``None`` to fall
    through to the default).
    """

    def __init__(
        self,
        responder: Callable[[str], Rows | None] | None = None,
        default_rows: Rows | None = None,
    ):
        self.executed: list[str] = []
        self._responder = responder
        self._default_rows = default_rows if default_rows is not None else []

    def run(self, sql: str) -> Rows:
        self.executed.append(sql)
        if self._responder is not None:
            rows = self._responder(sql)
            if rows is not None:
                return rows
        return list(self._default_rows)


def queued_executor(responses: Sequence[Rows]) -> RecordingExecutor:
    """A RecordingExecutor that returns each queued result set in order.

    Convenience for tools that issue several statements in sequence (e.g.
    ``get_vacuum_status`` runs three queries): pass the expected result sets in
    call order.
    """
    remaining = list(responses)

    def responder(_sql: str) -> Rows | None:
        if remaining:
            return remaining.pop(0)
        return []

    return RecordingExecutor(responder=responder)


def guarded(inner: SqlExecutor) -> GuardedExecutor:
    """Wrap ``inner`` in the allowlist chokepoint (readability helper)."""
    return GuardedExecutor(inner)
