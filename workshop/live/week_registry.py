"""Trusted worker registry and single-use authorization records for the live lanes.

The registry is written by the worker itself when it connects, from its own
``pg_backend_pid()`` and ``backend_start``. The executor Lambda reads it through the
RDS Data API; the participant runtime reads it again immediately before acting. Tool
arguments sent to the Gateway are derived from these rows and are never trusted back.
"""

from __future__ import annotations

import logging
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass

from executor_policies import TOOL_INTERRUPTION, TOOL_OWNERS

SCHEMA = "weekend"
#: The registry ``interruption`` each owner registers with (the C3 owner table).
OWNER_INTERRUPTION: dict[str, str] = {
    owner: TOOL_INTERRUPTION[tool] for tool, owner in TOOL_OWNERS.items()
}
_LOG = logging.getLogger(__name__)

REJECTION_KINDS = frozenset({"EXPIRED", "REPLAYED", "BINDING_CHANGED", "MISSING", "UNVERIFIABLE"})


def _rename_restart_count(table: str) -> str:
    """Return a statement that renames the old ``generation`` column of ``table``.

    A cluster provisioned before the rename keeps its rows; the column is renamed only
    when the old name exists and the new one does not, so the statement is idempotent.
    """
    return f"""DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = '{SCHEMA}' AND table_name = '{table}' AND column_name = 'generation'
  ) AND NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = '{SCHEMA}' AND table_name = '{table}' AND column_name = 'restart_count'
  ) THEN
    ALTER TABLE {SCHEMA}.{table} RENAME COLUMN generation TO restart_count;
  END IF;
END
$$"""  # noqa: S608 - SCHEMA and the table names are fixed in this module


DDL: tuple[str, ...] = (
    f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.worker_registry (
  run_id text NOT NULL,
  worker_run text NOT NULL,
  owner text NOT NULL,
  interruption text NOT NULL,
  lifecycle text NOT NULL,
  registry_version integer NOT NULL,
  restart_count integer NOT NULL,
  backend_pid integer NOT NULL,
  backend_start timestamptz NOT NULL,
  registered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (run_id, worker_run)
)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.authorizations (
  authorization_id text PRIMARY KEY,
  run_id text NOT NULL,
  action text NOT NULL,
  owner text NOT NULL,
  worker_run text NOT NULL,
  backend_pid integer NOT NULL,
  backend_start timestamptz NOT NULL,
  registry_version integer NOT NULL,
  restart_count integer NOT NULL,
  issued_at timestamptz NOT NULL,
  expires_at timestamptz NOT NULL,
  consumed_at timestamptz,
  consumed_by text,
  CONSTRAINT authorizations_lifetime_capped
    CHECK (expires_at <= issued_at + interval '60 seconds')
)""",
    _rename_restart_count("worker_registry"),
    _rename_restart_count("authorizations"),
)

LIVE_IDENTITY_SQL = (
    "SELECT pid, backend_start::text AS backend_start, application_name, state, "
    "clock_timestamp()::text AS observed_at FROM pg_stat_activity WHERE pid = %s"
)


class AuthorizationRejected(ValueError):
    """An authorization that must not lead to a side effect."""

    def __init__(self, kind: str, reason: str) -> None:
        if kind not in REJECTION_KINDS:
            raise ValueError(f"Unknown rejection kind {kind!r}")
        super().__init__(f"{kind}: {reason}")
        self.kind = kind
        self.reason = reason


@dataclass(frozen=True)
class Binding:
    """The exact resource identity an authorization is bound to."""

    run_id: str
    worker_run: str
    owner: str
    backend_pid: int
    backend_start: str
    registry_version: int
    restart_count: int

    @classmethod
    def from_rows(cls, registry_row: dict, live_row: dict) -> Binding:
        """Bind a registry row to the backend that is live right now.

        Raises ``AuthorizationRejected("BINDING_CHANGED")`` when the live backend is not
        the registered one, so a reused pid can never be mistaken for the worker.
        """
        if live_row.get("pid") != registry_row["backend_pid"] or str(
            live_row.get("backend_start")
        ) != str(registry_row["backend_start"]):
            raise AuthorizationRejected(
                "BINDING_CHANGED",
                f"live backend {live_row.get('pid')} started {live_row.get('backend_start')}; "
                f"registry has {registry_row['backend_pid']} "
                f"started {registry_row['backend_start']}",
            )
        return cls(
            run_id=registry_row["run_id"],
            worker_run=registry_row["worker_run"],
            owner=registry_row["owner"],
            backend_pid=int(registry_row["backend_pid"]),
            backend_start=str(registry_row["backend_start"]),
            registry_version=int(registry_row["registry_version"]),
            restart_count=int(registry_row["restart_count"]),
        )

    def as_arguments(self, nonce: str) -> dict:
        """Tool-call arguments for the Gateway; claims the Lambda will re-derive."""
        return {
            "run_id": self.run_id,
            "worker_run": self.worker_run,
            "owner": self.owner,
            "backend_pid": self.backend_pid,
            "backend_start": self.backend_start,
            "registry_version": self.registry_version,
            "restart_count": self.restart_count,
            "nonce": nonce,
        }


def register_worker(connection, **fields) -> None:
    """Insert or replace the registry row for one worker run, never moving its version back.

    ``fields`` are exactly the ``worker_registry`` columns except ``registered_at``. The
    same ``registry_version`` replaces the row (idempotent re-registration); a lower one
    is refused, so a stale re-registration cannot revive an older binding.

    Raises:
        ValueError: A field is missing, or ``registry_version`` is lower than the row's.
    """
    columns = (
        "run_id",
        "worker_run",
        "owner",
        "interruption",
        "lifecycle",
        "registry_version",
        "restart_count",
        "backend_pid",
        "backend_start",
    )
    missing = [c for c in columns if c not in fields]
    if missing:
        raise ValueError(f"register_worker is missing {missing}")
    column_list = ", ".join(columns)
    placeholders = ", ".join(["%s"] * len(columns))
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns[2:])
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {SCHEMA}.worker_registry ({column_list}) "  # noqa: S608 - fixed names
            f"VALUES ({placeholders}) ON CONFLICT (run_id, worker_run) DO UPDATE SET {updates} "
            f"WHERE {SCHEMA}.worker_registry.registry_version <= EXCLUDED.registry_version",
            tuple(fields[c] for c in columns),
        )
        if cursor.rowcount != 1:
            raise ValueError(
                f"registry_version {fields['registry_version']} is lower than the registered "
                f"version for {fields['worker_run']}; re-register with a higher version"
            )


def new_worker_run(owner: str) -> str:
    """Return a fresh ``<owner>-<8 hex>`` worker run ID."""
    return f"{owner}-{secrets.token_hex(4)}"


def _require_owner_row(
    run_id: str,
    worker_run: str,
    owner: str,
    interruption: str,
    versions: tuple[int, int],
) -> None:
    """Refuse a self-registration that breaks the owner table before touching the database."""
    if owner not in OWNER_INTERRUPTION:
        raise ValueError(f"unknown owner {owner!r}; owners are {sorted(OWNER_INTERRUPTION)}")
    if interruption != OWNER_INTERRUPTION[owner]:
        raise ValueError(
            f"owner {owner} registers interruption {OWNER_INTERRUPTION[owner]!r}, "
            f"not {interruption!r}"
        )
    if not re.fullmatch(rf"{owner}-[0-9a-f]{{8}}", worker_run):
        raise ValueError(f"worker_run {worker_run!r} is not {owner}-<8 hex>")
    if not isinstance(run_id, str) or not run_id:
        raise ValueError("run_id must be a nonempty string")
    if any(type(value) is not int or value < 1 for value in versions):
        raise ValueError("registry_version and restart_count must be integers of at least 1")


def register_self(
    connection,
    *,
    run_id: str,
    worker_run: str,
    owner: str,
    interruption: str,
    registry_version: int,
    restart_count: int,
) -> dict:
    """Register the backend behind ``connection`` as the owner's worker, lifecycle active.

    The pid and ``backend_start`` are read from the connection's own
    ``pg_stat_activity`` row, and the row is committed before this returns, so the
    executor can see it before the owner begins work. Owners start at
    ``registry_version=1`` and ``restart_count=1`` and re-register with a higher
    ``registry_version`` on every owner or lifecycle change. ``restart_count`` counts
    registrations: it steps up when the owner registers again after losing its connection.

    Args:
        connection: The owner's own psycopg connection, with no open transaction.
        run_id: The lane run.
        worker_run: ``<owner>-<8 hex>``, unique per run (see ``new_worker_run``).
        owner: One of ``OWNER_INTERRUPTION``.
        interruption: The owner's interruption from the owner table.
        registry_version: At least 1.
        restart_count: At least 1.

    Returns:
        The registered fields, with ``backend_pid`` and ``backend_start``.

    Raises:
        ValueError: The fields break the owner table, or ``connection`` is inside an
            open transaction, where the row would stay invisible until it commits.
    """
    _require_owner_row(run_id, worker_run, owner, interruption, (registry_version, restart_count))
    if connection.info.transaction_status.name != "IDLE":
        raise ValueError(
            "register_self needs a connection with no open transaction; the executor must "
            "see the registry row before the owner starts work"
        )
    from psycopg.rows import tuple_row

    with connection.transaction():
        with connection.cursor(row_factory=tuple_row) as cursor:
            cursor.execute(
                "SELECT pid, backend_start FROM pg_stat_activity WHERE pid = pg_backend_pid()"
            )
            backend_pid, backend_start = cursor.fetchone()
        fields = {
            "run_id": run_id,
            "worker_run": worker_run,
            "owner": owner,
            "interruption": interruption,
            "lifecycle": "active",
            "registry_version": registry_version,
            "restart_count": restart_count,
            "backend_pid": backend_pid,
            "backend_start": backend_start,
        }
        register_worker(connection, **fields)
    return fields


def live_identity(connection, backend_pid: int) -> dict | None:
    """Read the live backend row for ``backend_pid`` from ``pg_stat_activity``."""
    with connection.cursor() as cursor:
        cursor.execute(LIVE_IDENTITY_SQL, (backend_pid,))
        row = cursor.fetchone()
    return dict(row) if row else None


_AUTHORIZATION_COLUMNS = (
    "authorization_id, run_id, action, owner, worker_run, backend_pid, "
    "backend_start::text AS backend_start, registry_version, restart_count, "
    "issued_at, expires_at, consumed_at, consumed_by"
)


def _lock_record(cursor, authorization_id: str) -> dict:
    """Lock and return the authorization row, or reject one that does not exist.

    Args:
        cursor: An open cursor on the transaction that will hold the row lock
            until it commits or rolls back.
        authorization_id: The record to lock.

    Returns:
        The locked row as a dict, with ``backend_start`` rendered as text.

    Raises:
        AuthorizationRejected: ``MISSING`` when no such row exists.
    """
    cursor.execute(
        f"SELECT {_AUTHORIZATION_COLUMNS} "  # noqa: S608 - SCHEMA is a fixed constant; values bound
        f"FROM {SCHEMA}.authorizations WHERE authorization_id = %s FOR UPDATE",
        (authorization_id,),
    )
    row = cursor.fetchone()
    if row is None:
        raise AuthorizationRejected("MISSING", f"no record {authorization_id}")
    return dict(row)


def _require_unconsumed_and_unexpired(cursor, row: dict, authorization_id: str) -> None:
    """Reject a record that was already consumed or whose expiry has passed.

    Args:
        cursor: An open cursor on the transaction holding the row lock, used to
            read the database clock for the expiry comparison.
        row: The locked authorization row.
        authorization_id: The record being checked, for the rejection message.

    Raises:
        AuthorizationRejected: ``REPLAYED`` if already consumed, ``EXPIRED`` if
            the database clock is at or past ``expires_at``.
    """
    if row["consumed_at"] is not None:
        raise AuthorizationRejected(
            "REPLAYED", f"{authorization_id} consumed at {row['consumed_at']}"
        )
    cursor.execute("SELECT clock_timestamp() AS now")
    now = cursor.fetchone()["now"]
    if now >= row["expires_at"]:
        raise AuthorizationRejected("EXPIRED", f"{authorization_id} expired at {row['expires_at']}")


def _require_bound_fields(row: dict, binding: Binding, action: str) -> None:
    """Compare the locked row's action and identity fields to the caller's binding.

    Args:
        row: The locked authorization row.
        binding: The resource identity the caller expects the record to be bound to.
        action: The tool name the caller intends to run.

    Raises:
        AuthorizationRejected: ``BINDING_CHANGED`` when the record's ``action``
            does not match, or when any bound identity field does not match.
    """
    if row["action"] != action:
        raise AuthorizationRejected(
            "BINDING_CHANGED",
            f"record authorizes {row['action']!r}; caller intends to run {action!r}",
        )
    bound = (
        row["run_id"],
        row["worker_run"],
        row["owner"],
        int(row["backend_pid"]),
        str(row["backend_start"]),
        int(row["registry_version"]),
        int(row["restart_count"]),
    )
    wanted = (
        binding.run_id,
        binding.worker_run,
        binding.owner,
        binding.backend_pid,
        binding.backend_start,
        binding.registry_version,
        binding.restart_count,
    )
    if bound != wanted:
        raise AuthorizationRejected("BINDING_CHANGED", "record does not match the binding")


def _registry_changes(current: dict, binding: Binding) -> list[str]:
    """Name every registry field that no longer permits consuming against ``binding``.

    Args:
        current: The registry row as it reads now.
        binding: The resource identity the authorization was bound to.

    Returns:
        One phrase per changed field, naming the field; empty when nothing changed.
    """
    changes = []
    if current["owner"] != binding.owner:
        changes.append(f"owner {current['owner']!r} is not {binding.owner!r}")
    if current["lifecycle"] != "active":
        changes.append(f"lifecycle {current['lifecycle']!r} is not 'active'")
    compared = (
        ("registry_version", int(current["registry_version"]), binding.registry_version),
        ("restart_count", int(current["restart_count"]), binding.restart_count),
        ("backend_pid", int(current["backend_pid"]), binding.backend_pid),
        ("backend_start", str(current["backend_start"]), binding.backend_start),
    )
    changes.extend(f"{name} {now!r} is not {then!r}" for name, now, then in compared if now != then)
    return changes


def _require_live_binding(cursor, binding: Binding) -> None:
    """Re-read the registry and ``pg_stat_activity`` and require they still match.

    Args:
        cursor: An open cursor on the transaction holding the row lock. The lock
            covers only the authorization row, not the rows read here.
        binding: The resource identity the authorization was bound to.

    Raises:
        AuthorizationRejected: ``BINDING_CHANGED`` when the registry row is gone, is
            no longer active, has a different owner, or has moved on in version,
            restart count or registered backend since the authorization was issued (the
            reason names each changed field), or when the registered backend is no
            longer the one live in ``pg_stat_activity``.
    """
    cursor.execute(
        f"SELECT owner, lifecycle, registry_version, "  # noqa: S608 - SCHEMA is fixed; bound
        f"restart_count, backend_pid, backend_start::text AS backend_start "
        f"FROM {SCHEMA}.worker_registry WHERE run_id = %s AND worker_run = %s",
        (binding.run_id, binding.worker_run),
    )
    current = cursor.fetchone()
    if current is None:
        raise AuthorizationRejected(
            "BINDING_CHANGED", "registry changed since authorization: the row is gone"
        )
    changes = _registry_changes(current, binding)
    if changes:
        raise AuthorizationRejected(
            "BINDING_CHANGED", f"registry changed since authorization: {'; '.join(changes)}"
        )
    # pg_stat_activity is a per-transaction snapshot: the first read in a transaction
    # is cached until it ends. Clear it so the census is read now, not whenever this
    # transaction (or the caller's, if one was already open) first looked.
    cursor.execute("SELECT pg_stat_clear_snapshot()")
    cursor.execute(LIVE_IDENTITY_SQL, (binding.backend_pid,))
    live = cursor.fetchone()
    if live is None or str(live["backend_start"]) != binding.backend_start:
        raise AuthorizationRejected("BINDING_CHANGED", "registered backend is no longer live")


def _mark_consumed(cursor, authorization_id: str, consumer: str) -> dict:
    """Mark the locked row consumed, or reject a concurrent replay.

    Args:
        cursor: An open cursor on the transaction holding the row lock.
        authorization_id: The record being consumed.
        consumer: Identifies who is consuming the record, stored on the row.

    Returns:
        The updated row as a dict, with ``backend_start`` rendered as text.

    Raises:
        AuthorizationRejected: ``REPLAYED`` when a concurrent transaction
            consumed the row between the lock being taken and this update -
            the row lock should make this unreachable, but the guard is cheap
            and turns a would-be crash on ``dict(None)`` into the same
            rejection every other replay produces.
    """
    cursor.execute(
        f"UPDATE {SCHEMA}.authorizations "  # noqa: S608 - SCHEMA is a fixed constant; values bound
        f"SET consumed_at = clock_timestamp(), consumed_by = %s "
        f"WHERE authorization_id = %s AND consumed_at IS NULL "
        f"RETURNING {_AUTHORIZATION_COLUMNS}",
        (consumer, authorization_id),
    )
    row = cursor.fetchone()
    if row is None:
        raise AuthorizationRejected("REPLAYED", f"{authorization_id} consumed concurrently")
    return dict(row)


def _record_cleanup_failure(
    step: Callable[[], object], label: str, error: BaseException | None
) -> None:
    """Run one cleanup step; record a failure instead of raising it.

    Args:
        step: The cleanup to run, such as ``connection.rollback``.
        label: Names the step in the record of a failure.
        error: The error already propagating, if any. A cleanup failure is attached
            to it as a note so it can never replace or mask that error.
    """
    try:
        step()
    except Exception as failure:  # broad on purpose: cleanup must never mask the outcome
        message = f"{label} failed: {type(failure).__name__}: {failure}"
        _LOG.warning(message)
        if error is not None:
            error.add_note(message)


def _consume_in_transaction(
    connection, authorization_id: str, binding: Binding, consumer: str, action: str
) -> dict:
    """Run every check and the consuming update in one transaction, then commit."""
    connection.autocommit = False
    with connection.cursor() as cursor:
        row = _lock_record(cursor, authorization_id)
        _require_unconsumed_and_unexpired(cursor, row, authorization_id)
        _require_bound_fields(row, binding, action)
        _require_live_binding(cursor, binding)
        consumed = _mark_consumed(cursor, authorization_id, consumer)
    connection.commit()
    return consumed


def consume_authorization(
    connection, authorization: dict, binding: Binding, consumer: str, *, action: str
) -> dict:
    """Consume one authorization record inside a single transaction, or reject it.

    The row is locked ``FOR UPDATE`` and checked for expiry, prior use, the
    requested ``action``, and the seven bound identity fields against ``binding``.
    The registry (owner, lifecycle, version, restart count and registered backend) and
    ``pg_stat_activity`` are then re-read inside the same transaction; the row lock
    covers only the authorization row, not those reads. On any rejection the
    transaction is rolled back and the row is left untouched.

    The ``backend_start`` comparison assumes the binding's text was rendered by a
    session with the same ``TimeZone`` setting as this connection - that is how
    ``Binding.from_rows`` and ``LIVE_IDENTITY_SQL`` produce it. Callers must still
    guard the action itself on pid and backend_start, because the backend can
    exit the instant after this transaction commits.

    Args:
        connection: An open psycopg connection. Its autocommit mode is saved and
            restored; the connection is left with the transaction resolved. A
            failure to roll back or to restore autocommit is logged (and noted on
            the rejection) but never raised in place of the outcome.
        authorization: The Gateway's authorization payload, with an
            ``authorization_id`` key.
        binding: The resource identity the caller expects the record to be bound to.
        consumer: Identifies who is consuming the record, stored on the row.
        action: The tool name the caller intends to run; must match the record's
            ``action`` column.

    Returns:
        The consumed row as a dict, with ``backend_start`` rendered as text.

    Raises:
        AuthorizationRejected: ``MISSING``, ``REPLAYED``, ``EXPIRED``, or
            ``BINDING_CHANGED``, matching whichever part of the invariant failed, or
            ``UNVERIFIABLE`` when anything else failed (a lost connection, a timeout,
            a failed commit), chained to the original exception.
    """
    authorization_id = str(authorization.get("authorization_id", ""))
    if not authorization_id:
        raise AuthorizationRejected("MISSING", "authorization has no id")
    previous_autocommit = connection.autocommit

    def restore_autocommit() -> None:
        connection.autocommit = previous_autocommit

    try:
        consumed = _consume_in_transaction(connection, authorization_id, binding, consumer, action)
    except AuthorizationRejected as rejected:
        _record_cleanup_failure(connection.rollback, "rollback", rejected)
        _record_cleanup_failure(restore_autocommit, "autocommit restore", rejected)
        raise
    except Exception as error:  # broad on purpose: any other failure must reject, not escape
        rejection = AuthorizationRejected("UNVERIFIABLE", f"{type(error).__name__}: {error}")
        _record_cleanup_failure(connection.rollback, "rollback", rejection)
        _record_cleanup_failure(restore_autocommit, "autocommit restore", rejection)
        raise rejection from error
    _record_cleanup_failure(restore_autocommit, "autocommit restore", None)
    return consumed
