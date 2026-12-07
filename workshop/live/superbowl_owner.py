"""What every Sunday owner process shares: identity, registration, control and state.

Each owner (the ``orders_cdc`` consumer, the kitchen-ticket service and the halftime
export) holds one database session as its registered identity (C3). It registers that
session itself, accepts control requests only on loopback with the run's bearer key, and
acts on a request only after it has found, on its own connection, the consumed
authorization record that names its exact binding. A request without one does nothing.
The state file in the run folder is how the lane reads the owner's status.
"""

from __future__ import annotations

import faulthandler
import json
import os
import secrets
import signal
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import week_host
from week_registry import SCHEMA, register_self, register_worker

MIN_KEY_LENGTH = 32
MAX_BODY = 4096
#: How recently the lane must have consumed the authorization the owner acts on.
AUTHORIZATION_WINDOW_SECONDS = 60

#: The consumed record for this owner's exact, current binding, and the registry row that
#: still says so. ``%(own)s`` restricts the pid to the checking session itself.
AUTHORIZED_SQL = f"""
SELECT a.authorization_id
  FROM {SCHEMA}.authorizations a
  JOIN {SCHEMA}.worker_registry r ON r.run_id = a.run_id AND r.worker_run = a.worker_run
 WHERE a.run_id = %(run_id)s AND a.worker_run = %(worker_run)s
   AND a.action = %(action)s AND a.owner = %(owner)s
   AND a.backend_pid = %(backend_pid)s AND a.backend_start = %(backend_start)s
   AND a.registry_version = %(registry_version)s AND a.restart_count = %(restart_count)s
   AND a.consumed_at IS NOT NULL
   AND a.consumed_at > clock_timestamp() - make_interval(secs => %(window)s)
   AND r.lifecycle = 'active' AND r.owner = a.owner
   AND r.registry_version = a.registry_version AND r.restart_count = a.restart_count
   AND r.backend_pid = a.backend_pid AND r.backend_start = a.backend_start
   AND (NOT %(own)s OR a.backend_pid = pg_backend_pid())
 ORDER BY a.consumed_at DESC
"""  # noqa: S608 - SCHEMA is a fixed constant; every value is bound


def now() -> str:
    """Return the current UTC time in ISO 8601."""
    return datetime.now(UTC).isoformat()


def save(path: Path, data: dict) -> None:
    """Replace ``path`` with ``data`` as JSON, atomically."""
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    temporary.write_text(json.dumps(data, indent=2, default=str) + "\n")
    os.replace(temporary, path)


def read_private(stream: Any) -> tuple[str, str | None]:
    """Read the lane's whole private startup input: the control key and database password.

    ``launch_owner`` writes both with ``lane.properties`` and closes stdin; the payload is
    parsed as the Java checkout worker's is (``week_host.read_private_properties``), so a
    password keeps every space, tab and line break.

    Returns:
        The key, and the password or None when the lane has none (a local trust login).

    Raises:
        ValueError: A name is missing, or the key is shorter than ``MIN_KEY_LENGTH``.
    """
    private = week_host.read_private_properties(stream.read(), ("controlKey", "password"))
    key = private["controlKey"]
    if len(key) < MIN_KEY_LENGTH:
        raise ValueError("A private control key of at least 32 characters is required.")
    return key, private["password"] or None


def _iso(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


class Refused(Exception):
    """A control request the owner will not act on; answered with HTTP 409."""


class Owner:
    """One owner's identity session, registration, authorization check and state file."""

    owner: str = ""
    interruption: str = ""
    tool: str = ""

    def __init__(self, config: dict, key: str, connection: Any) -> None:
        """Bind the owner to its run, worker run, control key and identity session.

        Args:
            config: ``run_id``, ``worker_run``, ``folder``, ``state``, ``port``, ``launch``.
            key: The run's control key; control requests must carry it.
            connection: The owner's identity session (psycopg, autocommit).
        """
        if len(key) < MIN_KEY_LENGTH:
            raise ValueError("A private control key of at least 32 characters is required.")
        self.config, self.key, self.connection = config, key, connection
        self.run_id, self.worker_run = config["run_id"], config["worker_run"]
        self.folder = Path(config["folder"])
        self.lock = threading.RLock()
        self.done = threading.Event()
        self.used: set[str] = set()
        self.registration: dict = {}
        self.state: dict = {
            "run_id": self.run_id,
            "worker_run": self.worker_run,
            "owner": self.owner,
            "launch": config.get("launch"),
            "process_id": os.getpid(),
        }

    def owns_run(self) -> bool:
        """This run is still the lane's current run; a newer run's start ends our authority."""
        try:
            current = (self.folder.parent / "current.txt").read_text().strip()
        except OSError:
            return False
        return current == self.run_id

    def record(self, **updates: Any) -> None:
        """Merge ``updates`` into the state and publish it for the lane."""
        self.state.update(updates, recorded_at=now())
        save(Path(self.config["state"]), self.state)

    def register(self) -> dict:
        """Register the identity session as this owner's worker at version 1 and restart count 1."""
        self.registration = register_self(
            self.connection,
            run_id=self.run_id,
            worker_run=self.worker_run,
            owner=self.owner,
            interruption=self.interruption,
            registry_version=1,
            restart_count=1,
        )
        self._publish_registration()
        return self.registration

    def reregister(self, *, lifecycle: str = "active", restart_step: int = 1) -> None:
        """Re-register after a change, with a higher version, on the same session.

        Raises:
            ValueError: The registry already holds a higher version.
        """
        fields = {
            **self.registration,
            "lifecycle": lifecycle,
            "registry_version": self.registration["registry_version"] + 1,
            "restart_count": self.registration["restart_count"] + restart_step,
        }
        with self.connection.transaction():
            register_worker(self.connection, **fields)
        self.registration = fields
        self._publish_registration()

    def _publish_registration(self) -> None:
        registration = self.registration
        self.record(
            registry_version=registration["registry_version"],
            restart_count=registration["restart_count"],
            lifecycle=registration["lifecycle"],
            backend_pid=registration["backend_pid"],
            backend_start=_iso(registration["backend_start"]),
        )

    def authorized(self, connection: Any = None) -> str:
        """Find the consumed authorization for this owner's exact binding, once.

        Args:
            connection: Where to look; the identity session itself by default, which also
                proves the record names this session's pid.

        Returns:
            The authorization ID, now marked used by this owner.

        Raises:
            Refused: No unused, recently consumed record matches the current binding.
        """
        own = connection is None
        registration = self.registration
        parameters = {
            "run_id": self.run_id,
            "worker_run": self.worker_run,
            "action": self.tool,
            "owner": self.owner,
            "backend_pid": registration["backend_pid"],
            "backend_start": registration["backend_start"],
            "registry_version": registration["registry_version"],
            "restart_count": registration["restart_count"],
            "window": AUTHORIZATION_WINDOW_SECONDS,
            "own": own,
        }
        with (connection or self.connection).cursor() as cursor:
            cursor.execute(AUTHORIZED_SQL, parameters)
            rows = [row[0] if isinstance(row, tuple) else row["authorization_id"] for row in cursor]
        fresh = [identity for identity in rows if identity not in self.used]
        if not fresh:
            raise Refused(f"no consumed {self.tool} authorization names this {self.owner} binding")
        self.used.add(fresh[0])
        return fresh[0]


Handler = Callable[[], dict]


class _Control(BaseHTTPRequestHandler):
    """Loopback control for one owner; ``control_server`` binds ``owner`` and ``actions``."""

    owner: Owner
    actions: dict[str, Handler]

    def log_message(self, *_args: object) -> None:
        pass  # neither keys nor bodies belong in logs

    def _respond(self, status: int, value: dict) -> None:
        body = json.dumps({"run_id": self.owner.run_id, **value}, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _allowed(self) -> bool:
        supplied = self.headers.get("Authorization", "")
        if not secrets.compare_digest(supplied, "Bearer " + self.owner.key):
            self._respond(403, {"error": "Denied"})
            return False
        if not self.owner.owns_run():
            self._respond(409, {"error": "This run is no longer the lane's current run"})
            return False
        return True

    def do_GET(self) -> None:
        if not self._allowed():
            return
        if self.path != "/status":
            self._respond(404, {"error": "Not found"})
            return
        self._respond(200, dict(self.owner.state))

    def do_POST(self) -> None:
        if not self._allowed():
            return
        action = self.actions.get(self.path.lstrip("/"))
        length = self.headers.get("Content-Length", "0")
        if action is None:
            self._respond(404, {"error": "Not found"})
            return
        if not length.isdecimal() or int(length) > MAX_BODY:
            self._respond(413, {"error": "Request too large"})
            return
        self.rfile.read(int(length))
        try:
            self._respond(200, action())
        except Refused as refused:
            self._respond(409, {"error": str(refused)})
        except Exception as error:  # broad: an uncertain outcome must be inspected
            self.owner.record(last_error=type(error).__name__)
            self._respond(503, {"error": f"Outcome uncertain: {type(error).__name__}"})


def control_server(owner: Owner, actions: dict[str, Handler]) -> ThreadingHTTPServer:
    """Serve ``GET /status`` and ``POST /<action>`` on loopback for the run's key only.

    Args:
        owner: The owner whose key, ownership and state the server checks and returns.
        actions: POST path (without the slash) to the handler that performs it.

    Returns:
        The server, not yet serving.
    """
    handler = type("Control", (_Control,), {"owner": owner, "actions": actions})
    return ThreadingHTTPServer(("127.0.0.1", int(owner.config["port"])), handler)


def run_until_stopped(
    owner: Owner, server: ThreadingHTTPServer | None, loop: Callable[[], None] | None
) -> int:
    """Serve and loop until SIGTERM, SIGINT or the owner itself sets ``done``, then drain.

    The signal handler only records the request: taking a lock inside a handler (an
    ``Event.set``) can deadlock against the thread it interrupted. The server and the loop
    run in their own threads; the main thread polls and does the shutdown.

    Returns:
        0 once the loop and the server have stopped.
    """
    requested: list[int] = []

    def stop(signum: int, _frame: object) -> None:
        requested.append(signum)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    threads = []
    if loop is not None:
        threads.append(threading.Thread(target=loop, name=f"{owner.owner}-loop"))
    if server is not None:
        threads.append(threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}))
    for thread in threads:
        thread.start()
    while not requested and not owner.done.is_set():
        time.sleep(0.2)
    owner.done.set()
    if server is not None:
        server.shutdown()
        server.server_close()
    for thread in threads:
        thread.join(timeout=30)
    owner.record(stopped_at=now(), drained=not any(thread.is_alive() for thread in threads))
    return 0


def entry(module_file: str) -> tuple[dict, str]:
    """Read an owner process's configuration file (argv[1]) and its private input (stdin).

    The private input holds the control key and the lane's database password, which the
    owner adopts for its connections (``week_host.use_worker_password``); its environment
    carries none.

    ``SIGUSR1`` dumps every thread's stack to the worker's log, for inspecting a stuck owner.
    """
    if len(sys.argv) != 2:
        raise SystemExit(f"usage: {Path(module_file).name} <config.json> < private-input")
    faulthandler.register(signal.SIGUSR1, all_threads=True)
    key, password = read_private(sys.stdin)
    week_host.use_worker_password(password)
    return json.loads(Path(sys.argv[1]).read_text()), key
