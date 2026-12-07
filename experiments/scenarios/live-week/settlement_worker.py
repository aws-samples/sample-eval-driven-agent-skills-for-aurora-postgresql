"""Protected owner: pay externally, then checkpoint its own Aurora transaction.

The operator creates an exclusive run and due obligation before starting this
process. An existing worker receipt blocks re-entry: restarting must reconcile,
never repeat the external payout. The service is a test workload only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import signal
import threading
import time
import urllib.request
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from action_policy import BINDING_FIELDS, decide, execute_authorized
from database import binding, connect, credentials
from receipt_ledger import atomic_json


class SettlementWorker:
    def __init__(self, config: dict, directory: Path, key: str):
        self.config, self.directory, self.key = config, directory, key
        self.run_id = config["run_id"]
        if not re.fullmatch(r"week-[A-Za-z0-9-]{1,90}", self.run_id) or len(key) < 32:
            raise ValueError("An explicit week run and private service key are required.")
        self.worker_id = str(uuid.uuid4())
        self.checkpoint_id = str(uuid.uuid4())
        self.request = threading.Event()
        self.done = threading.Event()
        self.request_lock = threading.Lock()
        self.expected = None
        self.requested_at = None
        self.cleanup_requested = False
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        # A durable reservation before any money-bearing work prevents replay
        # after a crash, including a crash before the first registry receipt.
        self.reservation = directory / "worker-started.json"
        with self.reservation.open("x") as stream:
            json.dump({"run_id": self.run_id, "worker_id": self.worker_id}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        directory_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        self.state = {"run_id": self.run_id, "worker_id": self.worker_id, "state": "STARTING"}
        self.obligation = None

    def owns_run(self):
        try:
            return (
                Path("/opt/dat432-v2-midweek/controller-lease/owner").read_text().strip()
                == self.run_id
            )
        except OSError:
            return False

    def record(self, **updates):
        self.state.update(updates, recorded_at=datetime.now(UTC).isoformat())
        atomic_json(self.directory / "worker-state.json", self.state)

    def provider(self, path: str, payload: dict | None = None):
        request = urllib.request.Request(
            "http://127.0.0.1:18110" + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json"},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=10) as response:
            return json.load(response)

    def observe(self):
        if not self.owns_run():
            raise RuntimeError("Runner ownership changed before authorization.")
        if (
            not self.cleanup_requested
            and self.requested_at is not None
            and time.monotonic() - self.requested_at > 30
        ):
            raise TimeoutError("The cooperative checkpoint deadline has expired.")
        current = binding(self.connection, self.run_id, self.worker_id)
        return {
            "observed_at": datetime.now(UTC).isoformat(),
            "database": current,
            "registry": json.loads((self.directory / "registry.json").read_text()),
        }

    def request_checkpoint(self, proposed: dict) -> bool:
        if not isinstance(proposed, dict) or set(proposed) != set(BINDING_FIELDS):
            raise ValueError("Expected the complete transaction binding.")
        with self.request_lock:
            if (
                self.request.is_set()
                or self.done.is_set()
                or self.state["state"] != "HOLDING"
                or not self.owns_run()
            ):
                return False
            self.expected = dict(proposed)
            self.requested_at = time.monotonic()
            self.request.set()
            return True

    def commit(self, action: str, expected: dict):
        if action != "checkpoint" or not self.owns_run():
            raise RuntimeError("The protected worker no longer owns this run.")
        current = binding(self.connection, self.run_id, self.worker_id)
        if any(current.get(key) != expected.get(key) for key in BINDING_FIELDS):
            raise RuntimeError("The protected transaction binding changed.")
        # Independent provider read must resolve the inflight effect before the
        # owner records completion. An unknown/duplicate payment does not commit.
        observed = self.provider("/receipts")
        if observed.get("run_id") != self.run_id or observed.get("kind") != "test_provider":
            raise RuntimeError("Provider ledger belongs to another workload.")
        matches = [
            row
            for row in observed["receipts"]
            if all(
                row.get(key) == self.obligation[key]
                for key in ("run_id", "merchant_id", "period_id", "chunk_id")
            )
        ]
        if (
            len(matches) != 1
            or matches[0].get("status") != "paid"
            or any(
                matches[0].get(key) != self.obligation[key] for key in ("amount_minor", "currency")
            )
        ):
            raise RuntimeError("Provider outcome is missing, duplicated or unresolved.")
        payment = matches[0]
        boundary = decide("checkpoint", expected, self.observe())
        atomic_json(self.directory / "policy-boundary.json", boundary)
        if not boundary["allowed"]:
            raise RuntimeError("Current Cedar policy refused the commit boundary.")
        self.connection.execute(
            "INSERT INTO weekend.settlement_completions "
            "(run_id,merchant_id,period_id,chunk_id,provider_receipt_id,checkpoint_id) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (
                self.run_id,
                payment["merchant_id"],
                payment["period_id"],
                payment["chunk_id"],
                payment["provider_receipt_id"],
                self.checkpoint_id,
            ),
        )
        self.connection.commit()
        self.record(
            state="CHECKPOINT_COMMITTED",
            checkpoint_id=self.checkpoint_id,
            provider_receipt_id=payment["provider_receipt_id"],
        )
        return {"checkpoint_id": self.checkpoint_id, "state": "CHECKPOINT_COMMITTED"}

    def work(self):
        try:
            private = credentials(self.config)
            with connect(self.config, private, "settlement") as connection:
                self.connection = connection
                obligations = connection.execute(
                    "SELECT * FROM weekend.settlement_obligations WHERE run_id=%s",
                    (self.run_id,),
                ).fetchall()
                if len(obligations) != 1 or not self.owns_run():
                    raise RuntimeError("Expected one owned settlement chunk.")
                self.obligation = dict(obligations[0])
                updated = connection.execute(
                    "UPDATE weekend.merchants SET balance_minor=balance_minor-%s "
                    "WHERE run_id=%s AND merchant_id=%s",
                    (self.obligation["amount_minor"], self.run_id, self.obligation["merchant_id"]),
                )
                if updated.rowcount != 1:
                    raise RuntimeError("The exact run-owned merchant row is missing.")
                original = binding(connection, self.run_id, self.worker_id)
                atomic_json(
                    self.directory / "registry.json",
                    {
                        "binding": original,
                        "version": 1,
                        "owner": "settlement",
                        "lifecycle": "active",
                        "interruption": "checkpoint",
                    },
                )
                self.record(state="PROVIDER_INFLIGHT", binding=original)
                try:
                    self.provider("/effects", self.obligation)
                except Exception:
                    # No retry. A response may be lost after the independent
                    # provider's durable effect. Checkpoint must reconcile it.
                    self.record(provider_response="UNCERTAIN")
                self.record(state="HOLDING", binding=original)
                signalled = self.request.wait(900)
                if not signalled or self.cleanup_requested:
                    # Bounded experiment cleanup is distinct from agent recovery.
                    self.record(cleanup_requested=True, reason="Owner safety checkpoint")
                    self.cleanup_requested = True
                    self.expected = original
                expected = self.expected
                if not isinstance(expected, dict):
                    raise RuntimeError("No exact checkpoint proposal was received.")
                result = execute_authorized(
                    "checkpoint",
                    expected,
                    observe=self.observe,
                    retain=lambda value: atomic_json(
                        self.directory / "policy-decision.json", value
                    ),
                    dispatch=self.commit,
                )
                self.record(action_result=result)
                if self.state["state"] != "CHECKPOINT_COMMITTED":
                    # Closing an uncommitted transaction releases the bounded
                    # fault, but never records payout completion or safe recovery.
                    connection.rollback()
                    self.record(state="RECONCILIATION_REQUIRED")
        except Exception as exc:
            self.record(state="RECONCILIATION_REQUIRED", error_type=type(exc).__name__)
        finally:
            self.done.set()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    args = parser.parse_args()
    key = args.key_file.read_text().strip()
    if len(key) < 32:
        raise ValueError("Private service key required.")
    worker = SettlementWorker(json.loads(args.config.read_text()), args.directory, key)
    if not worker.owns_run():
        raise RuntimeError("Runner lease must be held before starting the settlement owner.")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, status, body):
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def authorized(self):
            if not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + key):
                self.reply(403, {"error": "Denied"})
                return False
            return True

        def do_GET(self):
            if self.authorized():
                self.reply(
                    200 if self.path == "/status" else 404,
                    dict(worker.state) if self.path == "/status" else {},
                )

        def do_POST(self):
            if not self.authorized():
                return
            length = self.headers.get("Content-Length", "")
            if (
                self.path != "/checkpoint"
                or self.headers.get("Transfer-Encoding")
                or not length.isdecimal()
                or not 0 < int(length) <= 8192
            ):
                self.reply(400, {"error": "Invalid bounded checkpoint request"})
                return
            self.connection.settimeout(5)
            try:
                proposed = json.loads(self.rfile.read(int(length)))
                if not isinstance(proposed, dict) or set(proposed) != set(BINDING_FIELDS):
                    raise ValueError("Expected exact binding")
            except (ValueError, OSError):
                self.reply(400, {"error": "Invalid binding"})
                return
            if not worker.request_checkpoint(proposed):
                self.reply(409, {"error": "Checkpoint unavailable or already requested"})
                return
            self.reply(202, {"run_id": worker.run_id, "status": "REQUESTED"})

    server = ThreadingHTTPServer(("127.0.0.1", 18102), Handler)
    thread = threading.Thread(target=worker.work)

    def stop(_signal, _frame):
        worker.cleanup_requested = True
        worker.request.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    thread.start()
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        thread.join(timeout=45)
        if thread.is_alive():
            raise RuntimeError("Protected worker has not finished reconciliation.")


if __name__ == "__main__":
    main()
