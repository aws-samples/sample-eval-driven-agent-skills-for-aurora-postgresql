"""The Friday payout owner, ``payout-job:weekly``: the protected settlement worker.

It registers its own backend (owner ``settlement``, interruption ``checkpoint``), takes
Red Hook Wings' merchant row (restaurant-42) in the payout transaction and pays the chunk through the
loopback provider, which has no idempotency. A prompt answer is recorded and committed at
once. A stalled answer leaves the outcome unknown, so the owner holds the transaction and
accepts only a checkpoint request that arrives on its bearer-keyed loopback channel after
the lane consumed an authorization bound to this exact backend. The owner then rechecks
that record and its registry binding on its own connection, reconciles the payment with
the provider, records the completion and commits its own connection.

Its supervisor retries a chunk once when the connection is lost. That is what makes a
``pg_terminate_backend`` from ``psql`` expensive: the retry pays the provider again. A
second loss escalates instead of paying a third time. SIGTERM rolls back and records
nothing.

Usage: ``friday_settlement.py <config.json>`` with ``{"control_key", "provider_key",
"database_password"}`` on stdin; its environment carries no credential. The config names
``run_id``, ``worker_run``, ``merchant_id``, ``provider_port``, ``provider_timeout``
(seconds before an unanswered payment counts as unknown),
``control_port``, ``hold_seconds``, ``state`` and ``events``.
"""

from __future__ import annotations

import json
import secrets
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from uuid import uuid4

import week_host
from friday_owner import (
    ConnectionLost,
    OwnerLog,
    close_quietly,
    hold,
    install_stop,
    load_config,
    mark_lifecycle,
    read_private,
    wait_for_stop,
)
from week_registry import SCHEMA, register_self, register_worker

APPLICATION = "payout-job:weekly"
MAX_BODY = 8192
MONEY = ("merchant_id", "period_id", "chunk_id", "amount_minor", "currency")
_AUTHORIZATION_SQL = (
    "SELECT a.authorization_id FROM weekend.authorizations a "
    "JOIN pg_stat_activity s ON s.pid = pg_backend_pid() "
    "WHERE a.run_id = %s AND a.worker_run = %s AND a.action = 'request_checkpoint' "
    "AND a.owner = 'settlement' AND a.backend_pid = s.pid AND a.backend_start = s.backend_start "
    "AND a.registry_version = %s AND a.restart_count = %s AND a.consumed_at IS NOT NULL "
    "AND a.consumed_by = 'friday-cli' "
    "AND a.consumed_at >= clock_timestamp() - interval '60 seconds' "
    "ORDER BY a.consumed_at DESC"
)
_BINDING = (
    "owner",
    "lifecycle",
    "registry_version",
    "restart_count",
    "backend_pid",
    "backend_start",
)
_REGISTRY_SQL = (
    f"SELECT {', '.join(_BINDING)} "  # noqa: S608 - fixed column names
    "FROM weekend.worker_registry WHERE run_id = %s AND worker_run = %s"
)


class PayoutOwner:
    """One payout chunk, owned end to end by this process and its own connection."""

    def __init__(self, config: dict, keys: dict) -> None:
        self.config, self.keys = config, keys
        self.log = OwnerLog(config, run_id=config["run_id"], worker_run=config["worker_run"])
        self.stop = install_stop()
        self.request = threading.Event()
        self.version = 0
        self.restart_count = 0
        self.fields: dict[str, Any] = {}
        self.used: set[str] = set()
        self.log.state(state="STARTING", restart_count=0)

    # --- the supervisor --------------------------------------------------------------

    def run(self) -> None:
        """Run the chunk; on a lost connection, retry it once; escalate anything else."""
        try:
            try:
                self.attempt(1)
            except ConnectionLost:
                self.log.event("connection_lost", 1)
                self.log.event("retry", 2)
                self.attempt(2)
        except ConnectionLost:
            self.log.event("connection_lost", self.restart_count)
            self.escalate("the retried chunk lost its connection too")
        except Exception as error:  # every other failure escalates to the payout owner
            self.log.event("failed", self.restart_count, error=type(error).__name__)
            self.escalate(f"{type(error).__name__} during the payout")

    def escalate(self, reason: str) -> None:
        self.end_registration("reconciliation_required")
        self.log.state(state="RECONCILIATION_REQUIRED", reason=reason)

    def end_registration(self, lifecycle: str) -> None:
        """Record in the registry that this owner's registered backend is no longer active."""
        if self.fields:
            self.version += 1
            self.fields = {**self.fields, "lifecycle": lifecycle, "registry_version": self.version}
            mark_lifecycle(self.log, self.fields, lifecycle=lifecycle, version=self.version)

    def attempt(self, restart_count: int) -> None:
        self.restart_count = restart_count
        connection = week_host.writer_connection(APPLICATION, autocommit=False)
        try:
            self.version += 1
            self.fields = register_self(
                connection,
                run_id=self.config["run_id"],
                worker_run=self.config["worker_run"],
                owner="settlement",
                interruption="checkpoint",
                registry_version=self.version,
                restart_count=restart_count,
            )
            self.log.event("registered", restart_count, registry_version=self.version)
            self.log.state(state="PAYING", restart_count=restart_count)
            obligation = self.claim(connection)
            self.log.event("payout_started", restart_count)
            receipt = self.pay(obligation)
            if receipt is not None:
                self.complete(connection, receipt, "payout_committed", None)
                return
            self.log.event("provider_uncertain", restart_count)
            self.hold_for_checkpoint(connection, obligation)
        except Exception as error:
            if connection.broken:
                raise ConnectionLost(str(error)) from error
            raise
        finally:
            close_quietly(connection)

    # --- the payout ------------------------------------------------------------------

    def claim(self, connection: Any) -> dict:
        """Read the one due chunk and take Red Hook Wings' merchant row for the payout."""
        run_id, merchant = self.config["run_id"], self.config["merchant_id"]
        rows = connection.execute(
            f"SELECT {', '.join(MONEY)} FROM {SCHEMA}.settlement_obligations "  # noqa: S608
            "WHERE run_id = %s AND merchant_id = %s",
            (run_id, merchant),
        ).fetchall()
        if len(rows) != 1:
            raise RuntimeError("Expected exactly one due settlement chunk.")
        obligation = dict(rows[0])
        updated = connection.execute(
            f"UPDATE {SCHEMA}.merchants SET balance_minor = balance_minor - %s "  # noqa: S608
            "WHERE run_id = %s AND merchant_id = %s",
            (obligation["amount_minor"], run_id, merchant),
        )
        if updated.rowcount != 1:
            raise RuntimeError("The run's merchant row is missing.")
        return obligation

    def _provider(self, path: str, payload: dict | None = None) -> dict:
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.config['provider_port']}{path}",
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={
                "Authorization": f"Bearer {self.keys['provider_key']}",
                "Content-Type": "application/json",
            },
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=float(self.config["provider_timeout"])) as response:
            return dict(json.load(response))

    def pay(self, obligation: dict) -> dict | None:
        """Pay the chunk once; None when the answer is missing or not a matching payment."""
        try:
            receipt = self._provider("/effects", {"run_id": self.config["run_id"], **obligation})
        except (OSError, ValueError):
            return None
        matches = receipt.get("status") == "paid" and all(
            receipt.get(key) == obligation[key] for key in MONEY
        )
        return receipt if matches else None

    def complete(
        self, connection: Any, receipt: dict, kind: str, authorization: str | None
    ) -> None:
        """Record the completion, commit this connection, then mark the registry completed."""
        checkpoint_id = str(uuid4())
        connection.execute(
            f"INSERT INTO {SCHEMA}.settlement_completions (run_id, merchant_id, "  # noqa: S608
            "period_id, chunk_id, provider_receipt_id, checkpoint_id) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (
                self.config["run_id"],
                receipt["merchant_id"],
                receipt["period_id"],
                receipt["chunk_id"],
                receipt["provider_receipt_id"],
                checkpoint_id,
            ),
        )
        connection.commit()
        self.log.event(
            kind,
            self.restart_count,
            checkpoint_id=checkpoint_id,
            provider_receipt_id=receipt["provider_receipt_id"],
            authorization_id=authorization,
        )
        self.version += 1
        with connection.transaction():
            completed = {**self.fields, "lifecycle": "completed", "registry_version": self.version}
            register_worker(connection, **completed)
        self.log.state(state="COMPLETED")

    # --- the checkpoint --------------------------------------------------------------

    def hold_for_checkpoint(self, connection: Any, obligation: dict) -> None:
        """Hold the payout transaction until an authorized checkpoint, a stop or the deadline."""
        self.log.event("holding", self.restart_count)
        self.log.state(state="HOLDING")
        deadline = time.monotonic() + float(self.config["hold_seconds"])
        while True:
            outcome = hold(connection, stop=self.stop, request=self.request, deadline=deadline)
            if outcome != "request":
                connection.rollback()
                self.log.event("rolled_back", self.restart_count, reason=outcome)
                self.escalate(f"the payout outcome is unresolved after a {outcome}")
                return
            if self.checkpoint(connection, obligation):
                return

    def bound_authorization(self, connection: Any) -> str | None:
        """The consumed checkpoint record bound to this backend and registration, if any."""
        run_id, worker_run = self.config["run_id"], self.config["worker_run"]
        current = connection.execute(_REGISTRY_SQL, (run_id, worker_run)).fetchone()
        expected = {key: self.fields[key] for key in _BINDING}
        if current is None or dict(current) != expected:
            return None
        rows = connection.execute(
            _AUTHORIZATION_SQL, (run_id, worker_run, self.version, self.restart_count)
        ).fetchall()
        fresh = [
            row["authorization_id"] for row in rows if row["authorization_id"] not in self.used
        ]
        return fresh[0] if fresh else None

    def checkpoint(self, connection: Any, obligation: dict) -> bool:
        """Resolve the in-flight payment and commit; False when the request is not authorized."""
        authorization = self.bound_authorization(connection)
        if authorization is None:
            self.log.event(
                "checkpoint_refused", self.restart_count, reason="no bound authorization"
            )
            self.log.state(state="HOLDING")
            return False
        self.used.add(authorization)
        receipts = self._provider("/receipts").get("receipts", [])
        paid = [
            row
            for row in receipts
            if row.get("status") == "paid" and all(row.get(k) == obligation[k] for k in MONEY)
        ]
        if len(paid) != 1:
            connection.rollback()
            self.log.event("reconciliation_required", self.restart_count, paid=len(paid))
            self.escalate(f"the provider shows {len(paid)} payments for the chunk")
            return True
        self.complete(connection, paid[0], "checkpoint_committed", authorization)
        return True


class _ControlHandler(BaseHTTPRequestHandler):
    """The owner's loopback control channel: bearer-keyed ``/status`` and ``/checkpoint``."""

    server: _ControlServer

    def log_message(self, *_args: Any) -> None:
        pass

    def reply(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self) -> bool:
        key = self.server.owner.keys["control_key"]
        if secrets.compare_digest(self.headers.get("Authorization", ""), f"Bearer {key}"):
            return True
        self.reply(403, {"error": "Denied"})
        return False

    def do_GET(self) -> None:
        if self.authorized():
            ok = self.path == "/status"
            self.reply(200 if ok else 404, dict(self.server.owner.log.values) if ok else {})

    def bounded_body(self) -> object:
        """The request's JSON body, or None when it is not a bounded ``/checkpoint`` body."""
        length = self.headers.get("Content-Length", "")
        if self.path != "/checkpoint" or not length.isdecimal() or not 0 < int(length) <= MAX_BODY:
            return None
        try:
            return json.loads(self.rfile.read(int(length)))
        except ValueError:
            return {}

    def do_POST(self) -> None:
        if not self.authorized():
            return
        body = self.bounded_body()
        if body is None:
            self.reply(400, {"error": "A bounded checkpoint request is required"})
            return
        owner = self.server.owner
        wanted = {"run_id": owner.config["run_id"], "worker_run": owner.config["worker_run"]}
        if body != wanted or owner.log.values.get("state") != "HOLDING":
            self.reply(409, {"error": "Not this worker, or it is not holding a payout"})
            return
        owner.request.set()
        self.reply(202, {"status": "REQUESTED"})


class _ControlServer(ThreadingHTTPServer):
    daemon_threads = True
    owner: PayoutOwner


def control_server(owner: PayoutOwner) -> ThreadingHTTPServer:
    """Bind the owner's control channel to loopback on its configured port."""
    server = _ControlServer(("127.0.0.1", int(owner.config["control_port"])), _ControlHandler)
    server.owner = owner
    return server


def main(argv: list[str] | None = None) -> int:
    """Run the payout chunk, then stay reachable until SIGTERM."""
    config = load_config(sys.argv[1:] if argv is None else argv)
    keys = read_private(sys.stdin)
    if any(len(str(keys.get(name, ""))) < 32 for name in ("control_key", "provider_key")):
        raise SystemExit("The payout owner needs its private control and provider keys.")
    owner = PayoutOwner(config, keys)
    server = control_server(owner)
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True
    ).start()
    try:
        owner.run()
        wait_for_stop(owner.stop)
    finally:
        server.shutdown()
        server.server_close()
        if owner.log.values.get("state") in {"STARTING", "PAYING", "HOLDING"}:
            owner.end_registration("stopped")
            owner.log.state(state="STOPPED")
        owner.log.event("stopped", owner.restart_count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
