"""Owned consumer and kitchen processes with independently durable delivery.

The consumer and kitchen are separate processes and ledgers. A schema pause does
not acknowledge WAL. Only a fresh, bound Cedar decision permits an agent resume.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import signal
import threading
import urllib.request
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from action_policy import PROCESS_BINDING_FIELDS, decide
from database import connect, credentials
from receipt_ledger import atomic_json
from slot_reader import SLOT, SlotReader
from stream_delivery import SchemaMismatch, StreamDelivery, deliver_to_kitchen
from week_runtime import process_birth, reserve


class DeliveryWorker:
    def __init__(self, config: dict, directory: Path, key: str, mode: str):
        if mode not in {"consumer", "kitchen"} or len(key) < 32:
            raise ValueError("An owned delivery worker and private key are required.")
        self.config, self.directory, self.key, self.mode = config, directory, key, mode
        self.run = config["run_id"]
        self.done = threading.Event()
        self.lock = threading.RLock()
        self.paused = False
        self.schema = 2
        marker = json.loads(Path(config["slot_marker"]).read_text())
        if marker["run_id"] != self.run or marker["state"] != "CREATED":
            raise ValueError("Stream ownership is unresolved.")
        self.binding = {
            "run_id": self.run,
            "worker_id": str(uuid.uuid4()),
            "process_id": os.getpid(),
            "process_start": process_birth(os.getpid()),
            "resource_id": SLOT if mode == "consumer" else "kitchen-delivery",
            "resource_generation": marker["generation"],
        }
        self.registry = {
            "binding": self.binding,
            "owner": SLOT if mode == "consumer" else "kitchen",
            "version": 1,
            "lifecycle": "active",
            "interruption": "resume",
        }
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        reserve(directory / "worker-started.json", self.binding)
        atomic_json(directory / "registry.json", self.registry)
        self.state = {"run_id": self.run, "mode": mode, "state": "STARTING"}
        self.delivery = StreamDelivery(directory / "delivery", self.run, SLOT)
        self.reader = None
        self.record(state="READY")

    def owns_run(self):
        try:
            return (
                Path("/opt/dat432-v2-midweek/controller-lease/owner").read_text().strip()
                == self.run
            )
        except OSError:
            return False

    def record(self, **updates):
        self.state.update(updates, recorded_at=datetime.now(UTC).isoformat())
        atomic_json(self.directory / "worker-state.json", self.state)

    def request(self, port, path, payload=None):
        if not self.owns_run():
            raise RuntimeError("Delivery no longer owns the run.")
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json"},
        )
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            request, timeout=10
        ) as response:
            return json.load(response)

    def observation(self):
        current = {**self.binding, "process_start": process_birth(os.getpid())}
        if not self.owns_run():
            raise RuntimeError("Delivery no longer owns the run.")
        return {
            "observed_at": datetime.now(UTC).isoformat(),
            "process": current,
            "registry": json.loads((self.directory / "registry.json").read_text()),
            "state": dict(self.state),
        }

    def resume(self, proposed):
        if not isinstance(proposed, dict) or set(proposed) != set(PROCESS_BINDING_FIELDS):
            raise ValueError("Resume requires the complete observed process/resource binding.")
        with self.lock:
            if self.done.is_set():
                raise RuntimeError("Worker is stopping.")
            action = "resume_" + self.mode
            receipt = decide(action, proposed, self.observation())
            reserve(self.directory / "resume-policy.json", receipt)
            if not receipt["allowed"]:
                return {"status": "REFUSED"}
            # Revalidate the same boundary under the lock that guards delivery.
            if not decide(action, proposed, self.observation())["allowed"]:
                raise RuntimeError("Resume identity or policy changed.")
            if self.mode == "consumer":
                if self.reader is None:
                    raise RuntimeError("The stream is unavailable.")
                self.delivery.reconcile_position(self.reader.read()["confirmed_flush_lsn"])
                self.schema = 2
            self.paused = False
            self.record(state="RESUMED", supported_schema=self.schema, resumed_by="agent")
            return {"status": "RESUMED", "binding": self.binding}

    def fault(self):
        """Operator-only fixture injection; no fault tool is exposed to the agent."""
        with self.lock:
            reserve(self.directory / "fault.json", {"run_id": self.run, "mode": self.mode})
            if self.mode == "consumer":
                self.schema = 1
            else:
                self.paused = True
            self.record(state="FAULT_CONFIGURED", supported_schema=self.schema)

    def step(self):
        with self.lock:
            if self.paused or self.done.is_set():
                return
            if not self.owns_run():
                raise RuntimeError("Delivery no longer owns the run.")
            if self.mode == "consumer":
                slot = self.reader.read()
                result = self.delivery.deliver(
                    self.reader.peek(),
                    slot["confirmed_flush_lsn"],
                    self.schema,
                    queue=lambda row: self.request(18111, "/effects", row),
                    advance=self.reader.advance,
                    owns_run=self.owns_run,
                )
                if result["status"] == "UNCERTAIN":
                    self.paused = True
                self.record(
                    state=result["status"], delivery=result, slot=slot, supported_schema=self.schema
                )
            else:
                queue = self.request(18111, "/receipts")
                kitchen = self.request(18112, "/receipts")
                if (queue.get("run_id"), queue.get("kind")) != (self.run, "delivery_queue") or (
                    kitchen.get("run_id"),
                    kitchen.get("kind"),
                ) != (self.run, "kitchen"):
                    raise ValueError("A delivery ledger belongs to another run or service.")
                seen = {(r["order_id"], r["event_id"]) for r in kitchen["receipts"]}
                pending = [
                    row
                    for row in queue["receipts"]
                    if (row["order_id"], row["event_id"]) not in seen
                ]
                delivered = deliver_to_kitchen(
                    self.run,
                    pending,
                    acknowledge=lambda row: self.request(18112, "/effects", row),
                    owns_run=self.owns_run,
                )
                self.record(
                    state="DELIVERING" if delivered else "IDLE",
                    queue_count=len(queue["receipts"]),
                    kitchen_count=len(seen) + len(delivered),
                )

    def loop(self):
        try:
            connection = None
            if self.mode == "consumer":
                connection = connect(
                    self.config, credentials(self.config), "orders-cdc-consumer", autocommit=True
                )
                self.reader = SlotReader(
                    connection, Path(self.config["slot_marker"]), self.run, self.owns_run
                )
            while not self.done.is_set():
                try:
                    self.step()
                except SchemaMismatch:
                    with self.lock:
                        self.paused = True
                        self.record(state="SCHEMA_MISMATCH", supported_schema=self.schema)
                except Exception as exc:
                    with self.lock:
                        self.paused = True
                        self.record(state="RECONCILIATION_REQUIRED", error_type=type(exc).__name__)
                self.done.wait(0.5)
        except Exception as exc:
            self.record(state="UNAVAILABLE", error_type=type(exc).__name__)
        finally:
            if connection is not None:
                connection.close()


def make_server(worker, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def respond(self, status, value):
            data = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def allowed(self):
            if not secrets.compare_digest(
                self.headers.get("Authorization", ""), "Bearer " + worker.key
            ):
                self.respond(403, {"error": "Denied"})
                return False
            if not worker.owns_run():
                self.respond(409, {"error": "Ownership changed"})
                return False
            return True

        def do_GET(self):
            if not self.allowed():
                return
            if self.path != "/status":
                self.respond(404, {})
                return
            try:
                self.respond(200, worker.observation())
            except Exception:
                self.respond(503, {"state": "UNAVAILABLE"})

        def do_POST(self):
            if not self.allowed():
                return
            size = self.headers.get("Content-Length", "")
            if (
                self.headers.get("Transfer-Encoding")
                or not size.isdecimal()
                or not 0 < int(size) <= 8192
            ):
                self.respond(413, {})
                return
            try:
                payload = json.loads(self.rfile.read(int(size)))
                if self.path == "/resume":
                    result = worker.resume(payload)
                elif self.path == "/fault" and payload == {"run_id": worker.run}:
                    worker.fault()
                    result = {"status": "FAULT_CONFIGURED"}
                else:
                    self.respond(404, {})
                    return
                self.respond(200, result)
            except (ValueError, TypeError):
                self.respond(400, {"error": "Invalid binding"})
            except Exception:
                self.respond(503, {"error": "Outcome uncertain; inspect evidence"})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--mode", choices=["consumer", "kitchen"], required=True)
    args = parser.parse_args()
    worker = DeliveryWorker(
        json.loads(args.config.read_text()),
        args.directory,
        args.key_file.read_text().strip(),
        args.mode,
    )
    if not worker.owns_run():
        raise RuntimeError("The controller must own this run.")
    server = make_server(worker, 18113 if args.mode == "consumer" else 18114)
    thread = threading.Thread(target=worker.loop)
    thread.start()

    def stop(*_):
        worker.done.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        worker.done.set()
        thread.join(timeout=45)
        server.server_close()
        if thread.is_alive():
            raise RuntimeError("Delivery did not drain before the deadline.")
        atomic_json(args.directory / "drained.json", {"run_id": worker.run, "complete": True})


if __name__ == "__main__":
    main()
