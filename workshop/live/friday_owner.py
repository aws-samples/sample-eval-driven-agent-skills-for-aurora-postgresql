"""Plumbing the Friday owner processes share: their state file, event log and stop signal,
and the wait that notices a terminated backend without running a query while it holds.

Every owner process is launched by ``live friday`` with one argument, its JSON config,
naming at least ``state`` and ``events`` paths in the run folder. The state file is the
owner's current status; the event log is its append-only history, which ``finish`` reads.
"""

from __future__ import annotations

import json
import os
import select
import signal
import threading
import time
from pathlib import Path
from typing import Any

import lane
import week_host
from week_registry import register_worker

#: The application name of the short connection an owner opens to record a lifecycle change.
REGISTRY_APPLICATION = "friday-registry"


class ConnectionLost(Exception):
    """The owner's database connection ended under it, for example by pg_terminate_backend."""


class OwnerLog:
    """An owner's state file and append-only event log in the run folder."""

    def __init__(self, config: dict, **identity: Any) -> None:
        self.state_path = Path(config["state"])
        self.events_path = Path(config["events"])
        self.values: dict[str, Any] = dict(identity)

    def state(self, **updates: Any) -> None:
        """Merge ``updates`` into the state and save it atomically."""
        self.values.update(updates, recorded_at=lane.now())
        lane.save(self.state_path, self.values)

    def event(self, kind: str, restart_count: int, **fields: Any) -> None:
        """Append one durable event: its type, the owner's restart count and when."""
        row = {"type": kind, "restart_count": restart_count, "at": lane.now(), **fields}
        with self.events_path.open("a") as handle:
            handle.write(json.dumps(row) + "\n")
            handle.flush()
            os.fsync(handle.fileno())


class StopRequest:
    """Whether SIGTERM or SIGINT has arrived.

    The signal handler only assigns ``requested``. Python runs a handler in the main thread
    at any bytecode boundary, including inside another handler run or inside a lock the
    main thread holds; a handler that takes a lock (``threading.Event.set`` does) can wait
    on itself forever. The lane's stop sends several SIGTERMs at once (to the group, then
    forwarded by ``timeout``), so a second handler run inside the first is expected.
    """

    def __init__(self) -> None:
        self.requested = False

    def is_set(self) -> bool:
        return self.requested

    def wait(self, timeout: float) -> bool:
        """Sleep up to ``timeout`` seconds or until a stop arrives; return whether it has."""
        deadline = time.monotonic() + timeout
        while not self.requested and time.monotonic() < deadline:
            time.sleep(0.05)
        return self.requested


def install_stop() -> StopRequest:
    """Return a stop request that SIGTERM and SIGINT set, so the owner stops at a safe point."""
    stop = StopRequest()

    def request_stop(_signal: int, _frame: object) -> None:
        stop.requested = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    return stop


def wait_for_stop(stop: StopRequest) -> None:
    """Block until SIGTERM or SIGINT, waking often enough for the handler to run.

    The kernel may deliver the signal to any thread, but Python runs its handler only in
    the main thread, once that thread is back in the interpreter.
    """
    while not stop.wait(0.25):
        continue


def require_connected(connection: Any) -> None:
    """Probe the connection only when the server has sent something, such as a FATAL.

    Raises:
        ConnectionLost: The server closed the connection.
    """
    import psycopg

    readable, _, _ = select.select([connection.fileno()], [], [], 0)
    if not readable:
        return
    try:
        connection.execute("SELECT 1")
    except psycopg.OperationalError as error:
        raise ConnectionLost(str(error)) from error


def hold(
    connection: Any,
    *,
    stop: StopRequest,
    request: threading.Event | None,
    deadline: float,
) -> str:
    """Keep the owner's transaction open until something happens, watching the connection.

    The transaction stays idle: no statement runs while nothing has arrived, so
    ``pg_stat_activity`` keeps showing the owner's own statement.

    Args:
        connection: The owner's connection, inside its open transaction.
        stop: Set by SIGTERM or SIGINT.
        request: Set by the owner's control channel; None when it has none.
        deadline: ``time.monotonic()`` value at which to give up.

    Returns:
        ``"request"``, ``"stop"`` or ``"deadline"``.

    Raises:
        ConnectionLost: The backend was terminated while holding.
    """
    while True:
        if stop.is_set():
            return "stop"
        if request is not None and request.is_set():
            request.clear()
            return "request"
        if time.monotonic() >= deadline:
            return "deadline"
        require_connected(connection)
        if request is None:
            stop.wait(0.25)
        else:
            request.wait(0.25)


def close_quietly(connection: Any) -> None:
    """Roll back whatever is still open and close; a broken connection is already gone."""
    try:
        connection.rollback()
    except Exception:  # noqa: S110 - a terminated backend cannot roll back; nothing is kept
        pass
    connection.close()


def mark_lifecycle(log: OwnerLog, fields: dict, *, lifecycle: str, version: int) -> bool:
    """Re-register the owner's last registration with ``lifecycle`` at ``version``.

    C3 re-registers on every lifecycle change, so ``inspect`` and the registry never show
    an ended backend as ``active``. The owner's own connection may be gone (terminated or
    rolled back), so this opens a short one. It is best effort: the executor checks the
    live backend itself, so a stale lifecycle can never authorize anything, and a failure
    is recorded as a ``lifecycle_not_recorded`` event instead of raised.

    Args:
        log: The owner's event log.
        fields: The fields of the owner's last ``register_self``.
        lifecycle: The new lifecycle, such as ``terminated``.
        version: The next ``registry_version``.

    Returns:
        Whether the registry row was written.
    """
    restart_count = int(fields.get("restart_count", 0))
    try:
        with week_host.writer_connection(REGISTRY_APPLICATION, autocommit=True) as connection:
            register_worker(
                connection, **{**fields, "lifecycle": lifecycle, "registry_version": version}
            )
    except Exception as error:  # best effort by design: recorded below, never raised
        log.event(
            "lifecycle_not_recorded", restart_count, lifecycle=lifecycle, error=type(error).__name__
        )
        return False
    log.event("lifecycle", restart_count, lifecycle=lifecycle, registry_version=version)
    return True


def read_private(stream: Any) -> dict:
    """Read the owner's private startup input (JSON on stdin) and adopt its database password.

    The lane hands every owner its secrets this way; its environment carries none. An empty
    input is an owner with no secrets.
    """
    text = stream.read()
    private = dict(json.loads(text)) if text.strip() else {}
    week_host.use_worker_password(private.get("database_password"))
    return private


def load_config(argv: list[str]) -> dict:
    """Read the owner's JSON config from its one argument."""
    if len(argv) != 1:
        raise SystemExit("usage: <owner>.py <config.json>")
    return dict(json.loads(Path(argv[0]).read_text()))
