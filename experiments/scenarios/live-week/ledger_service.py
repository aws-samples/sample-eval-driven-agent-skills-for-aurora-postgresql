"""Loopback-only test-provider/kitchen service with durable independent receipts."""

from __future__ import annotations

import argparse
import json
import secrets
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from receipt_ledger import ReceiptLedger, atomic_json

MAX_BODY = 8192


def make_server(ledger: ReceiptLedger, token: str, port: int, owns_run) -> ThreadingHTTPServer:
    if len(token) < 32:
        raise ValueError("A private service key is required.")

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *_args):
            pass  # Neither service keys nor request bodies belong in access logs.

        def respond(self, code, value):
            body = json.dumps(value).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            if not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token):
                self.respond(403, {"error": "Denied"})
                return False
            if not owns_run():
                self.respond(409, {"error": "This controller no longer owns the run"})
                return False
            return True

        def do_GET(self):
            if not self.authorized():
                return
            if self.path != "/receipts":
                self.respond(404, {"error": "Not found"})
                return
            try:
                self.respond(200, ledger.read())
            except (OSError, ValueError, RuntimeError):
                self.respond(503, {"error": "Durable receipt read is unavailable"})

        def do_POST(self):
            if not self.authorized():
                return
            if self.path != "/effects":
                self.respond(404, {"error": "Not found"})
                return
            if self.headers.get("Transfer-Encoding"):
                self.respond(400, {"error": "A bounded Content-Length is required"})
                return
            length = self.headers.get("Content-Length", "")
            if not length.isdecimal() or not 0 < int(length) <= MAX_BODY:
                self.respond(413, {"error": "Request is too large or unbounded"})
                return
            try:
                payload = json.loads(self.rfile.read(int(length)))
                if not isinstance(payload, dict):
                    raise ValueError("Object required")
                result = ledger.record(payload)
            except (ValueError, TypeError):
                self.respond(400, {"error": "Invalid run-bound effect"})
                return
            except (OSError, RuntimeError):
                # A failure after replacement but before the durability barrier
                # can be ambiguous. The caller must read the ledger, not retry.
                self.respond(503, {"error": "Effect outcome is uncertain; reconcile receipts"})
                return
            self.respond(200, result)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = False
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument(
        "--kind", required=True, choices=["test_provider", "kitchen", "delivery_queue"]
    )
    parser.add_argument("--ledger", required=True, type=Path)
    parser.add_argument("--key-file", required=True, type=Path)
    parser.add_argument("--ready", required=True, type=Path)
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()
    if not 18110 <= args.port <= 18119:
        raise ValueError("Use the dedicated week-service port range.")
    lease = Path("/opt/dat432-v2-midweek/controller-lease/owner")

    def owns_run():
        try:
            return lease.read_text().strip() == args.run_id
        except OSError:
            return False

    if not owns_run():
        raise RuntimeError("The controller must own the runner before starting a service.")
    ledger = ReceiptLedger(args.ledger, args.run_id, args.kind)
    server = make_server(ledger, args.key_file.read_text().strip(), args.port, owns_run)

    def stop(_signal, _frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        atomic_json(args.ready, {"run_id": args.run_id, "kind": args.kind, "port": args.port})
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        ledger.close()


if __name__ == "__main__":
    main()
