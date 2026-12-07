"""The Friday lane's loopback payout provider: durable receipts and, on purpose, no idempotency.

It serves the controller-host lane's ``ledger_service`` over the ``receipt_ledger`` store,
both imported unchanged from ``experiments/scenarios/live-week``: POST ``/effects`` pays
and GET ``/receipts`` reads the ledger, behind a bearer key, only while the run's
ownership file names this run. Paying the same chunk twice makes two receipts, which is
the external effect a bypassing retry causes.

The stall is Friday's incident: when the lane arms it (``stall_flag`` names this run), the
next payment is recorded durably and then left unanswered until the provider stops, so
the payout owner cannot know the outcome and holds its transaction. The flag is consumed
by that payment.

Usage: ``friday_provider.py <config.json>`` with ``{"key": ...}`` on stdin. The config
names ``run_id``, ``port``, ``ownership``, ``ledger``, ``stall_flag``, ``state`` and
``events``.
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from typing import Any

from friday_owner import OwnerLog, install_stop, load_config, read_private, wait_for_stop
from lane import WORKER_LIFETIME_SECONDS

sys.path.append(str(Path(__file__).resolve().parents[2] / "experiments/scenarios/live-week"))
import ledger_service  # type: ignore[import-not-found]
from receipt_ledger import ReceiptLedger  # type: ignore[import-not-found]

#: The longest a stalled payment waits; the run's workers stop first.
STALL_SECONDS = WORKER_LIFETIME_SECONDS


class StallingLedger:
    """A receipt ledger whose next payment, once the stall is armed, gets no answer."""

    def __init__(self, ledger: Any, stall_flag: Path, released: threading.Event, log: OwnerLog):
        self.ledger, self.stall_flag, self.released, self.log = ledger, stall_flag, released, log
        self.lock = threading.Lock()

    def read(self) -> dict:
        return dict(self.ledger.read())

    def close(self) -> None:
        self.ledger.close()

    def _take_stall(self) -> bool:
        """Consume the stall flag when it names this run; one payment stalls per flag."""
        with self.lock:
            try:
                armed = json.loads(self.stall_flag.read_text()).get("run_id")
            except (OSError, ValueError, AttributeError):
                return False
            if armed != self.ledger.run_id:
                return False
            self.stall_flag.unlink()
            return True

    def record(self, payload: dict) -> dict:
        row = dict(self.ledger.record(payload))
        if self._take_stall():
            self.log.event("stalled", 0, chunk_id=row.get("chunk_id"))
            self.released.wait(STALL_SECONDS)
        return row


def main(argv: list[str] | None = None) -> int:
    """Serve the provider until SIGTERM, then release a stalled payment and stop."""
    config = load_config(sys.argv[1:] if argv is None else argv)
    key = read_private(sys.stdin)["key"]
    run_id = str(config["run_id"])
    ownership = Path(config["ownership"])

    def owns_run() -> bool:
        try:
            return ownership.read_text().strip() == run_id
        except OSError:
            return False

    if not owns_run():
        raise SystemExit("The provider starts only for the run its ownership file names.")
    log = OwnerLog(config, run_id=run_id, kind="test_provider")
    released = threading.Event()
    ledger = StallingLedger(
        ReceiptLedger(Path(config["ledger"]), run_id, "test_provider"),
        Path(config["stall_flag"]),
        released,
        log,
    )
    server = ledger_service.make_server(ledger, key, int(config["port"]), owns_run)
    stop = install_stop()

    def shut_down() -> None:
        wait_for_stop(stop)
        released.set()
        server.shutdown()

    threading.Thread(target=shut_down, daemon=True).start()
    log.state(state="SERVING", port=config["port"])
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        released.set()
        server.server_close()
        ledger.close()
        log.state(state="STOPPED")
        log.event("stopped", 0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
