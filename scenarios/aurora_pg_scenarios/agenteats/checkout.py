"""A bounded live checkout workload, and the business symptom it produces.

Why this exists at all
----------------------

Midweek Variant A used to inject nothing: its incident *was* the seeded population, and readiness
asserted that the analytic statement scans sequentially and costs more than a floor. Both true, and
both insufficient - the first live agent runs showed why. Told that "the checkout path is breaching
its p99 objective", the agent looked, found no checkout traffic anywhere in ``pg_stat_statements``,
and correctly reported that the database-layer causes were excluded and the cause was unidentified.
Three of five runs declined to act, which is the *right* behaviour against an incident whose premise
nothing corroborates.

So the lane was failing its own teaching contract. A participant is meant to face a real business
symptom with a real expensive workload behind it, and discover that the causal evidence still does
not support a plan-control remediation. Without traffic there is no symptom, and the exercise
collapses into "there is nothing here", which is a correct answer to the wrong question.

What it does
------------

Bounded concurrent checkout transactions, each measured on the client's monotonic clock and recorded
in ``checkout_attempts`` - the table the schema already carries for exactly this. The workload is
real work against real rows: an indexed read of an order, an indexed write to its reservation, and
the attempt row. It is sized from the scale profile rather than from a number chosen here.

The latency it records is the checkout's own read-and-write, measured before the attempt row is
written. Including the insert would fold the measurement's cost into the measurement.

Concurrency and per-transaction latency are session semantics, and the RDS Data API adds an HTTP
round trip per statement that would swamp the signal this lane depends on. So the workload runs from
the in-VPC runner, the same constraint the reader lane and the compound event already carry.
"""

from __future__ import annotations

import os
import statistics
import threading
import time
from dataclasses import dataclass
from typing import Any

from aurora_pg_scenarios.agenteats import ownership
from aurora_pg_scenarios.agenteats.schema import SCHEMA

#: Connection details. Resolving the workshop secret is the caller's job.
CHECKOUT_ENV = (
    "AGENTEATS_WRITER_ENDPOINT",
    "AGENTEATS_DATABASE",
    "AGENTEATS_PGUSER",
    "AGENTEATS_PGPASSWORD",
)

#: One checkout: read the order, hold its reservation, and nothing else. Real work against indexed
#: rows, small enough that its latency is dominated by what else the writer is doing - which is the
#: whole point, because that is how an analytics workload becomes a checkout symptom.
CHECKOUT_READ_SQL = f"""
    SELECT o.order_id, o.order_total, o.state
      FROM {SCHEMA}.orders o
     WHERE o.order_id = %s
""".strip()

CHECKOUT_WRITE_SQL = f"""
    UPDATE {SCHEMA}.inventory_reservations
       SET state = 'held', qty = qty
     WHERE reservation_id = %s
""".strip()

RECORD_ATTEMPT_SQL = f"""
    INSERT INTO {SCHEMA}.checkout_attempts (order_id, succeeded, latency_ms)
    VALUES (%s, %s, %s)
""".strip()

#: How the workload's own latency is read back out of the database. Percentile over a window, so a
#: single slow attempt cannot make or break the business premise.
WINDOW_P99_SQL = f"""
    SELECT count(*) AS attempts,
           percentile_disc(0.99) WITHIN GROUP (ORDER BY latency_ms) AS p99_ms,
           percentile_disc(0.50) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
           max(latency_ms) AS max_ms
      FROM {SCHEMA}.checkout_attempts
     WHERE attempted_at >= now() - (%s || ' seconds')::interval
""".strip()

#: The healthy baseline is the *earliest* window of attempts, and the degraded reading the latest.
#: No extra state: `checkout_attempts` is truncated on reset, so the first rows in it are by
#: construction the traffic from before the reporting rollup started. That also means readiness can
#: measure the business symptom from the database, without needing the process that produced it -
#: which is what lets the workload be ambient application traffic on one host while the agent runs
#: on another.
BASELINE_WINDOW_SQL = f"""
    WITH bounds AS (SELECT min(attempted_at) AS first_at FROM {SCHEMA}.checkout_attempts)
    SELECT count(*) AS attempts,
           percentile_disc(0.99) WITHIN GROUP (ORDER BY latency_ms) AS p99_ms,
           percentile_disc(0.50) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
           max(latency_ms) AS max_ms
      FROM {SCHEMA}.checkout_attempts, bounds
     WHERE attempted_at < bounds.first_at + (%s || ' seconds')::interval
""".strip()

#: Minimum attempts before a window's percentile is worth quoting. A p99 over nine samples is the
#: maximum, wearing a percentile's name.
MIN_WINDOW_ATTEMPTS = 40


@dataclass
class LatencyWindow:
    """What the checkout path did over one measured window."""

    label: str
    seconds: float
    attempts: int
    p50_ms: float | None
    p99_ms: float | None
    max_ms: float | None

    @property
    def usable(self) -> bool:
        """Enough samples that the percentile means something."""
        return self.attempts >= MIN_WINDOW_ATTEMPTS and self.p99_ms is not None

    def facts(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "seconds": round(self.seconds, 1),
            "attempts": self.attempts,
            "p50_ms": self.p50_ms,
            "p99_ms": self.p99_ms,
            "max_ms": self.max_ms,
            "usable": self.usable,
        }


def read_window(runner: Any, label: str, seconds: float) -> LatencyWindow:
    """Read the checkout latency distribution over the last ``seconds``."""
    rows = runner.execute(WINDOW_P99_SQL.replace("%s", str(int(seconds))))
    return _window(label, seconds, rows)


def read_baseline(runner: Any, seconds: float) -> LatencyWindow:
    """The healthy baseline: the first ``seconds`` of traffic since the last reset.

    Earliest rather than "before a timestamp somebody recorded", so nothing has to be remembered
    between processes and there is no marker to go stale.
    """
    rows = runner.execute(BASELINE_WINDOW_SQL.replace("%s", str(int(seconds))))
    return _window("healthy-baseline", seconds, rows)


def _window(label: str, seconds: float, rows: Any) -> LatencyWindow:
    row = dict(rows[0]) if rows else {}
    return LatencyWindow(
        label=label,
        seconds=seconds,
        attempts=int(row.get("attempts") or 0),
        p50_ms=_float(row.get("p50_ms")),
        p99_ms=_float(row.get("p99_ms")),
        max_ms=_float(row.get("max_ms")),
    )


def _float(value: Any) -> float | None:
    return None if value is None else float(value)


def _close_quietly(conn: Any, errors: list[str]) -> None:
    """Close a connection during teardown, recording rather than swallowing a failure.

    Teardown must not raise - one worker's bad connection cannot be allowed to abandon the others -
    but a failure to close is still a fact worth having in the record.
    """
    if conn is None:
        return
    try:
        conn.close()
    except Exception as exc:
        if len(errors) < 20:
            errors.append(f"close: {exc}")


class CheckoutWorkload:
    """Bounded concurrent checkout transactions, measured client-side.

    Sized from the scale profile: ``worker_concurrency`` threads at ``workload_rate`` transactions
    per second in total. Concurrency is not a function of order count, and the profile says so.
    """

    def __init__(
        self,
        env: dict[str, str] | None = None,
        *,
        workers: int = 8,
        rate: int = 60,
        active_orders: int = 40_000,
        inventory_rows: int = 12_000,
        scenario: str = "midweek",
        cart_check_sql: str | None = None,
        role: str = ownership.ROLE_WORKLOAD,
    ):
        source = env if env is not None else dict(os.environ)
        missing = [name for name in CHECKOUT_ENV if not source.get(name)]
        if missing:
            raise RuntimeError(
                "the checkout workload needs these environment variables and they are unset: "
                + ", ".join(missing)
            )
        self._env = {name: source[name] for name in CHECKOUT_ENV}
        self.workers = max(1, workers)
        self.rate = max(1, rate)
        self.active_orders = max(1, active_orders)
        self.inventory_rows = max(1, inventory_rows)
        self.scenario = scenario
        self.role = role
        # An extra statement inside the measured transaction: the promotion release's stock check.
        self.cart_check_sql = cart_check_sql

        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self.attempts = 0
        self.failures = 0
        self.errors: list[str] = []
        self.latencies: list[float] = []

    def _connect(self):
        import psycopg

        conn = psycopg.connect(
            host=self._env["AGENTEATS_WRITER_ENDPOINT"],
            dbname=self._env["AGENTEATS_DATABASE"],
            user=self._env["AGENTEATS_PGUSER"],
            password=self._env["AGENTEATS_PGPASSWORD"],
            connect_timeout=10,
            # Named so `reset` can end this workload by ownership and a participant can
            # tell it apart from the promotion release in pg_stat_activity.
            application_name=ownership.tag(self.scenario, self.role),
        )
        conn.autocommit = False
        return conn

    def _checkout(self, conn, order_id: int, reservation_id: int) -> float:
        """One checkout, returning its measured latency in milliseconds.

        Timed around the read and the write only. The attempt row is written afterwards, because
        including its cost would fold the measurement into the measurement.
        """
        at = time.monotonic()
        with conn.cursor() as cur:
            cur.execute(CHECKOUT_READ_SQL, (order_id,))
            cur.fetchall()
            if self.cart_check_sql is not None:
                # The promotion's stock check, when this worker belongs to the
                # release that added it.
                cur.execute(self.cart_check_sql)
                cur.fetchall()
            cur.execute(CHECKOUT_WRITE_SQL, (reservation_id,))
        conn.commit()
        return (time.monotonic() - at) * 1000.0

    def _worker(self, index: int) -> None:
        conn = None
        # Per-worker pacing, so the aggregate approaches `rate` without a shared scheduler.
        interval = self.workers / float(self.rate)
        cursor = index
        try:
            conn = self._connect()
            while not self._stop.is_set():
                started = time.monotonic()
                order_id = (cursor % self.active_orders) + 1
                reservation_id = (cursor % self.inventory_rows) + 1
                cursor += self.workers
                try:
                    latency = self._checkout(conn, order_id, reservation_id)
                    succeeded = True
                except Exception as exc:
                    conn.rollback()
                    latency = (time.monotonic() - started) * 1000.0
                    succeeded = False
                    with self._lock:
                        if len(self.errors) < 20:
                            self.errors.append(f"checkout: {exc}")
                with conn.cursor() as cur:
                    cur.execute(RECORD_ATTEMPT_SQL, (order_id, succeeded, int(latency)))
                conn.commit()
                with self._lock:
                    self.attempts += 1
                    self.latencies.append(latency)
                    if not succeeded:
                        self.failures += 1
                self._stop.wait(max(0.0, interval - (time.monotonic() - started)))
        except Exception as exc:
            with self._lock:
                self.errors.append(f"worker {index}: {exc}")
        finally:
            _close_quietly(conn, self.errors)

    def start(self) -> None:
        for index in range(self.workers):
            thread = threading.Thread(target=self._worker, args=(index,), daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=30)
        self._threads = []

    @property
    def running(self) -> bool:
        return any(thread.is_alive() for thread in self._threads)

    def client_p99_ms(self) -> float | None:
        """The workload's own view of its p99, independent of what the database recorded.

        A cross-check: if these two disagree materially, one of them is wrong and the business
        premise should not be asserted on either.
        """
        with self._lock:
            samples = sorted(self.latencies)
        if len(samples) < MIN_WINDOW_ATTEMPTS:
            return None
        return samples[min(len(samples) - 1, int(0.99 * len(samples)))]

    def facts(self) -> dict[str, Any]:
        with self._lock:
            samples = list(self.latencies)
        return {
            "workers": self.workers,
            "target_rate_per_second": self.rate,
            "cart_check": self.cart_check_sql is not None,
            "attempts": self.attempts,
            "failures": self.failures,
            "client_p50_ms": round(statistics.median(samples), 1) if samples else None,
            "client_p99_ms": self.client_p99_ms(),
            "errors": list(self.errors),
        }
