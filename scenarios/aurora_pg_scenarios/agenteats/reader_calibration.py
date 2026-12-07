#!/usr/bin/env python3
"""Calibrate Aurora read-after-write divergence through the reader endpoint.

The primary measurement is *business version divergence*, not replica lag:

    the writer appends order-tracker version N and commits
        -> t0 is the monotonic instant the commit returns
        -> a persistent reader connection is polled
        -> every read is recorded with its offset from t0
        -> the trial ends at the first read that returns N

`aurora_replica_status().replica_lag_in_msec` is recorded either side of every trial as
supporting evidence. It is never the thing being asserted. A customer looking at a stale
order tracker is looking at a version, not at a millisecond gauge.

Three properties this harness has to have, or it measures itself instead of Aurora.

* **Persistent connections.** Opened once, reused for every trial. At 20-70ms a connection
  handshake swamps the phenomenon.
* **A reader that pins no snapshot between polls.** Autocommit, so every poll is its own
  transaction - and *proved* rather than asserted, see `prove_reader_holds_no_snapshot`.
  Without that control this would be measuring client-side transaction staleness and
  calling it Aurora reader lag.
* **One clock, and no false precision.** t0 and every read come from the runner's monotonic
  timer, so a 25ms phenomenon is never derived by subtracting timestamps taken on two
  instances. Each read records when it was *sent* and when it *returned*, because the
  snapshot it saw was taken somewhere in between. Catch-up is therefore reported as a
  bracket - stale as late as X, current by Y - and not as a single decimal that pretends the
  round trip took no time.

A separate control establishes that the writer sees its own commit immediately. Without it,
"the reader is 25ms behind" is indistinguishable from "the commit had not landed anywhere
yet", and the whole lane would be built on the wrong cause.

The version identifier is the existing `order_status_history.status_id` high-water mark for
one order, not a new table: that append-only log *is* the order tracker, so its latest id is
exactly what a customer-facing tracker renders. Probe ids are allocated above the
generator's high-water mark, so the standard scenario reset removes every row this writes.

Runs on the in-VPC scenario runner rather than over the Data API, because the Data API is
writer-only and has no reader routing, and because the measurement needs two *persistent*
connections. `PsycopgRunner` opens a fresh connection per statement, which at a 20ms
phenomenon would measure the handshake.

Credentials arrive in the environment. Resolving them is the caller's job, not the harness's.

What it measured on 2026-08-26 is recorded trial by trial in
`docs/evidence/reader-calibration-2026-08-26.csv`. The short
version, because it decides how the lane is built: divergence is near-universal and its
duration is not usable as a gate.
"""

from __future__ import annotations

import json
import os
import random
import sys
import threading
import time

import psycopg2

from aurora_pg_scenarios.agenteats.seed import CANONICAL_ORDER

SCHEMA = "agenteats"
TRACKER = f"{SCHEMA}.order_status_history"
LOAD_TABLE = f"{SCHEMA}.checkout_attempts"

#: The order whose tracker the probes advance. The canonical customer's, shared with the lane and
#: the storefront so a calibration and an incident measure the same rows.
TRACKED_ORDER = CANONICAL_ORDER
#: `workshop` profile: total_orders * status_events_per_order = 280,000 * 5. Probe ids sit
#: above it so `scenario_state.restore_statements` deletes them.
STATUS_HIGH_WATER = 1_400_000
PROBE_BASE = STATUS_HIGH_WATER + 500_000

#: Long enough that a genuine catch-up is not cut off, short enough that a non-diverging
#: mode does not stall the matrix.
READ_TIMEOUT_S = 5.0
#: No sleep between polls. The round trip itself paces the loop at roughly 1ms inside the
#: VPC, which is the finest resolution available without lying about it.
POLL_SLEEP_S = 0.0
#: Guard against one pathological trial producing a 5,000-entry read log. Full reads are
#: retained for every trial that resolves, which is the case worth inspecting.
MAX_STORED_READS = 400

#: The gap between trials is *jittered*, and that is a correctness requirement rather than a
#: nicety. A fixed gap phase-locks every commit against whatever internal cadence the reader
#: refreshes on, and the measured catch-up then describes the harness's timing instead of
#: Aurora's. The first 100-trial run used a fixed 50ms gap and produced p50 24.4ms with p90
#: 25.0ms and a min of 5.1ms - clustered hard against a ceiling rather than spread across
#: the interval, which is the signature of aliasing, not of a 24ms phenomenon. Sampling
#: uniformly over a window wider than the suspected cadence puts commit phase where it
#: belongs: uniform.
GAP_JITTER_MIN_S = 0.0
GAP_JITTER_MAX_S = 0.08
#: Fixed so a run is reproducible; the point is uniform phase, not unpredictability.
JITTER_SEED = 8871


REQUIRED_ENV = (
    "AGENTEATS_WRITER_ENDPOINT",
    "AGENTEATS_READER_ENDPOINT",
    "AGENTEATS_DATABASE",
    "AGENTEATS_PGUSER",
    "AGENTEATS_PGPASSWORD",
)


def load_env() -> dict[str, str]:
    """Connection details from the environment, failing loudly on anything missing.

    Resolving the workshop secret is the caller's job, the same division of labour
    `PsycopgRunner` uses. `tools/run-reader-calibration.sh` does it for the scenario runner.
    """
    missing = [name for name in REQUIRED_ENV if not os.environ.get(name)]
    if missing:
        raise SystemExit(
            "reader calibration needs these environment variables and they are unset: "
            + ", ".join(missing)
        )
    return {name: os.environ[name] for name in REQUIRED_ENV}


def connect(host: str, env: dict[str, str], *, autocommit: bool):
    conn = psycopg2.connect(
        host=host,
        dbname=env["AGENTEATS_DATABASE"],
        user=env["AGENTEATS_PGUSER"],
        password=env["AGENTEATS_PGPASSWORD"],
        connect_timeout=10,
        application_name="agenteats:calibration:reader-probe",
    )
    conn.autocommit = autocommit
    return conn


def identity(conn) -> dict:
    """What this connection actually reached, rather than what its endpoint promised."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT pg_is_in_recovery(), inet_server_addr()::text, "
            "current_setting('transaction_isolation'), "
            "current_setting('transaction_read_only'), version()"
        )
        recovery, addr, isolation, read_only, version = cur.fetchone()
    return {
        "in_recovery": bool(recovery),
        "server_ip": addr,
        "isolation": isolation,
        "read_only": read_only,
        "autocommit": bool(conn.autocommit),
        "version": version.split(" on ")[0],
    }


def reader_version(reader) -> int:
    with reader.cursor() as cur:
        cur.execute(
            f"SELECT coalesce(max(status_id), 0) FROM {TRACKER} WHERE order_id = %s",
            (TRACKED_ORDER,),
        )
        return int(cur.fetchone()[0])


def commit_version(writer, status_id: int) -> float:
    """Append a tracker version, returning the monotonic instant the commit returned.

    The writer runs autocommit, so the statement and its commit are one round trip and this
    instant is as close to the durable commit as a client can observe.
    """
    with writer.cursor() as cur:
        cur.execute(
            f"INSERT INTO {TRACKER} (status_id, order_id, state, noted_at, note) "
            "VALUES (%s, %s, 'courier', now(), 'calibration-probe')",
            (status_id, TRACKED_ORDER),
        )
    return time.monotonic()


def replica_lag(writer) -> float | None:
    with writer.cursor() as cur:
        cur.execute(
            "SELECT max(replica_lag_in_msec) FROM aurora_replica_status() "
            "WHERE session_id <> 'MASTER_SESSION_ID'"
        )
        value = cur.fetchone()[0]
    return None if value is None else float(value)


def relation_stats(writer) -> dict:
    """Physical size and dead-tuple estimate for the churn target.

    Recorded either side of a run so the bloat a heavy-write mode leaves behind is a
    measured number rather than an assumption.
    """
    with writer.cursor() as cur:
        cur.execute(
            "SELECT pg_total_relation_size(%s), n_live_tup, n_dead_tup "
            "FROM pg_stat_user_tables WHERE relid = %s::regclass",
            (TRACKER, TRACKER),
        )
        row = cur.fetchone()
    return {"total_bytes": int(row[0]), "n_live_tup": row[1], "n_dead_tup": row[2]}


def reset_probe_rows(writer) -> int:
    """Drop every row a previous run appended, and report how many.

    The boundary is the same one `scenario_state.restore_statements` uses: everything the
    generator produced sits at or below the high-water mark, so anything above it was
    appended by a run. Running this at startup makes a calibration run self-cleaning
    instead of dependent on id bookkeeping surviving between invocations - the previous
    version failed on a duplicate key, which was the right failure but the wrong workflow.
    """
    with writer.cursor() as cur:
        cur.execute(f"DELETE FROM {TRACKER} WHERE status_id > %s", (STATUS_HIGH_WATER,))
        return int(cur.rowcount)


def prove_writer_sees_own_commit(writer, base: int, rounds: int = 10) -> dict:
    """Establish that a committed version is immediately visible on the writer.

    This is the control that makes the reader measurement mean anything. If the writer also
    needed 25ms to see its own commit, the divergence below would be a property of the
    commit path rather than of the reader, and remediating "reader staleness" would be
    treating the wrong cause.
    """
    observations = []
    for index in range(rounds):
        status_id = base + index
        t0 = commit_version(writer, status_id)
        with writer.cursor() as cur:
            cur.execute(
                f"SELECT coalesce(max(status_id), 0) FROM {TRACKER} WHERE order_id = %s",
                (TRACKED_ORDER,),
            )
            seen = int(cur.fetchone()[0])
        observations.append(
            {
                "committed": status_id,
                "seen": seen,
                "current": seen >= status_id,
                "read_returned_ms": round((time.monotonic() - t0) * 1000.0, 3),
            }
        )
    return {
        "rounds": rounds,
        "always_current": all(o["current"] for o in observations),
        "max_read_returned_ms": max(o["read_returned_ms"] for o in observations),
        "observations": observations,
    }


def prove_reader_holds_no_snapshot(writer, reader, status_id: int) -> dict:
    """The harness's own positive control, run before any measurement.

    Read a version, commit a newer one on the writer, then read again on the *same* reader
    connection. If the second read cannot advance, the connection is pinning a snapshot and
    every "stale read" reported below would be this harness's doing rather than Aurora's.
    """
    before = reader_version(reader)
    commit_version(writer, status_id)
    deadline = time.monotonic() + READ_TIMEOUT_S
    after = before
    while time.monotonic() < deadline:
        after = reader_version(reader)
        if after >= status_id:
            break
    return {
        "version_before": before,
        "version_committed": status_id,
        "version_after": after,
        "advanced": after >= status_id,
        "reader_autocommit": bool(reader.autocommit),
    }


def trial(writer, reader, status_id: int, mode: str, index: int) -> dict:
    """One write/read probe, recording every read rather than only the outcome."""
    version_before = reader_version(reader)
    lag_before = replica_lag(writer)
    t0 = commit_version(writer, status_id)

    reads: list[dict] = []
    total_reads = 0
    stale_reads = 0
    lowest_seen = status_id
    first_stale_sent_ms: float | None = None
    last_stale_sent_ms: float | None = None
    current_by_ms: float | None = None
    deadline = t0 + READ_TIMEOUT_S
    while time.monotonic() < deadline:
        sent = time.monotonic()
        seen = reader_version(reader)
        done = time.monotonic()
        sent_ms = (sent - t0) * 1000.0
        done_ms = (done - t0) * 1000.0
        total_reads += 1
        if len(reads) < MAX_STORED_READS:
            reads.append(
                {
                    "sent_ms": round(sent_ms, 3),
                    "done_ms": round(done_ms, 3),
                    "version": seen,
                }
            )
        if seen < status_id:
            stale_reads += 1
            lowest_seen = min(lowest_seen, seen)
            if first_stale_sent_ms is None:
                first_stale_sent_ms = sent_ms
            last_stale_sent_ms = sent_ms
        else:
            current_by_ms = done_ms
            break
        if POLL_SLEEP_S:
            time.sleep(POLL_SLEEP_S)

    return {
        "mode": mode,
        "trial": index,
        "writer_version_before": version_before,
        "writer_version_committed": status_id,
        "reader_first_version": reads[0]["version"] if reads else None,
        "reader_first_read_sent_ms": reads[0]["sent_ms"] if reads else None,
        "reader_first_read_done_ms": reads[0]["done_ms"] if reads else None,
        "diverged": stale_reads > 0,
        "stale_reads": stale_reads,
        "versions_behind": status_id - lowest_seen,
        "first_stale_read_ms": (
            None if first_stale_sent_ms is None else round(first_stale_sent_ms, 3)
        ),
        # The honest bracket. The reader was demonstrably behind when the last stale read
        # was sent, and demonstrably current when the first current read returned; the
        # transition happened somewhere between the two.
        "stale_observed_until_ms": (
            None if last_stale_sent_ms is None else round(last_stale_sent_ms, 3)
        ),
        "current_observed_by_ms": (None if current_by_ms is None else round(current_by_ms, 3)),
        "caught_up": current_by_ms is not None,
        "reads_total": total_reads,
        "reads_stored": len(reads),
        "replica_lag_ms_before": lag_before,
        "replica_lag_ms_after": replica_lag(writer),
        "reads": reads,
    }


class Workload:
    """Background load, established before the trials and stopped after them.

    Write load lands in `checkout_attempts`, which is run-generated and TRUNCATEd by the
    standard reset. Generating it by bloating `order_status_history` instead would leave
    millions of dead tuples in the relation the vacuum-horizon lane is calibrated against.
    """

    def __init__(self, env: dict[str, str], mode: str):
        self.env, self.mode = env, mode
        self.stop = threading.Event()
        self.threads: list[threading.Thread] = []
        self.errors: list[str] = []
        self.notes: list[str] = []

    def _insert_loop(self, rows: int) -> None:
        """Steady commit-rate pressure. Volume per commit is the knob."""
        conn = connect(self.env["AGENTEATS_WRITER_ENDPOINT"], self.env, autocommit=True)
        passes = 0
        try:
            while not self.stop.is_set():
                with conn.cursor() as cur:
                    cur.execute(
                        f"INSERT INTO {LOAD_TABLE} (order_id, succeeded, latency_ms) "
                        "SELECT (g %% 40000) + 1, true, 10 "
                        "FROM generate_series(1, %s) g",
                        (rows,),
                    )
                passes += 1
        except Exception as exc:
            self.errors.append(f"insert_loop: {exc}")
        finally:
            self.notes.append(f"insert_loop({rows}) passes={passes}")
            conn.close()

    def _sustained_update(self, rows: int) -> None:
        """Continuous dirty-page pressure for as long as the probes run.

        The target is `checkout_attempts`, not `order_status_history`. Both would produce
        the same redo volume, but only one of them is a relation the vacuum-horizon and
        Midweek lanes are calibrated against, and leaving a million dead tuples of bloat in
        it would silently move their measurements. This table is run-generated and TRUNCATEd
        by the standard reset, so the bloat costs nothing.

        A single burst is not the same experiment: it finishes long before the probe series
        does, so half the trials end up measuring an idle cluster and the distribution comes
        out bimodal. An injection a participant has to diagnose sustains its pressure.
        """
        conn = connect(self.env["AGENTEATS_WRITER_ENDPOINT"], self.env, autocommit=True)
        passes = 0
        try:
            with conn.cursor() as cur:
                cur.execute(f"TRUNCATE {LOAD_TABLE}")
                cur.execute(
                    f"INSERT INTO {LOAD_TABLE} (order_id, succeeded, latency_ms) "
                    "SELECT (g %% 40000) + 1, true, 10 FROM generate_series(1, %s) g",
                    (rows,),
                )
            while not self.stop.is_set():
                with conn.cursor() as cur:
                    cur.execute(f"UPDATE {LOAD_TABLE} SET latency_ms = latency_ms + 1")
                passes += 1
        except Exception as exc:
            self.errors.append(f"sustained_update: {exc}")
        finally:
            self.notes.append(f"sustained_update({rows}) passes={passes}")
            try:
                with conn.cursor() as cur:
                    cur.execute(f"TRUNCATE {LOAD_TABLE}")
            except Exception as exc:
                self.errors.append(f"sustained_update cleanup: {exc}")
            conn.close()

    def _sustained_tracker_update(self, window: int) -> None:
        """Sustained status-transition churn on the tracker itself.

        This is the business-true injection and, measurably, the one that moves the number:
        a surge of order status transitions is what "the order tracker fell behind" actually
        is. It also produces an order of magnitude more divergence than the same row count
        against `checkout_attempts`, and the reason is index maintenance rather than volume.
        `order_status_history` carries a primary key on `status_id` and an index on
        `order_id`; the seeded heap is densely packed, so there is no free space for a HOT
        update and each of the 400,000 updated rows moves page and rewrites *both* index
        entries. `checkout_attempts` has one index and produced max 94ms against this
        table's 1,185ms.

        The cost is physical bloat that VACUUM will not return to the operating system, in a
        relation the vacuum-horizon lane is calibrated against. That is measured and reported
        rather than hidden - see the relation-size readings either side of the run.
        """
        conn = connect(self.env["AGENTEATS_WRITER_ENDPOINT"], self.env, autocommit=True)
        passes = 0
        try:
            while not self.stop.is_set():
                low = (passes % 3) * window + 1
                with conn.cursor() as cur:
                    cur.execute(
                        f"UPDATE {TRACKER} SET note = %s WHERE status_id BETWEEN %s AND %s",
                        (f"gameday-surge-{passes}", low, low + window - 1),
                    )
                passes += 1
        except Exception as exc:
            self.errors.append(f"sustained_tracker_update: {exc}")
        finally:
            self.notes.append(f"sustained_tracker_update({window}) passes={passes}")
            conn.close()

    def _bulk_update_once(self, rows: int) -> None:
        """One large dirty-page burst. Not looped: it bloats a calibrated relation."""
        conn = connect(self.env["AGENTEATS_WRITER_ENDPOINT"], self.env, autocommit=True)
        try:
            started = time.monotonic()
            with conn.cursor() as cur:
                cur.execute(
                    f"UPDATE {TRACKER} SET note = 'calibration-bulk' WHERE status_id <= %s",
                    (rows,),
                )
                affected = cur.rowcount
            self.notes.append(
                f"bulk_update rows={affected} seconds={time.monotonic() - started:.2f}"
            )
        except Exception as exc:
            self.errors.append(f"bulk_update: {exc}")
        finally:
            conn.close()

    def _reader_pressure(self) -> None:
        """Saturate the reader with expensive scans.

        Read this mode's timings with care. Eight concurrent scans at 0.5-4 ACU slow the
        *probe's own reads* to p50 1.65ms and p99 45ms, against 0.38ms elsewhere, so its
        catch-up figures mix reader slowness into reader staleness. That is why every trial
        records the round trip of each read: without it the mode looks like the worst
        divergence in the matrix rather than the least trustworthy measurement in it.
        """
        conn = connect(self.env["AGENTEATS_READER_ENDPOINT"], self.env, autocommit=True)
        passes = 0
        try:
            while not self.stop.is_set():
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT count(*), sum(status_id) FROM {TRACKER} WHERE status_id <= 500000"
                    )
                    cur.fetchall()
                passes += 1
        except Exception as exc:
            self.errors.append(f"reader_pressure: {exc}")
        finally:
            self.notes.append(f"reader_pressure passes={passes}")
            conn.close()

    def start(self) -> None:
        plan: list[tuple] = []
        if self.mode == "write_burst":
            plan = [(self._insert_loop, 5_000)]
        elif self.mode == "bulk_update_400k":
            plan = [(self._bulk_update_once, 400_000)]
        elif self.mode == "sustained_tracker_update":
            plan = [(self._sustained_tracker_update, 400_000)]
        elif self.mode == "sustained_update":
            plan = [(self._sustained_update, 400_000)]
        elif self.mode == "concurrent_bursts":
            plan = [(self._insert_loop, 20_000)] * 4
        elif self.mode == "reader_pressure":
            plan = [(self._reader_pressure, None)] * 8 + [(self._insert_loop, 20_000)] * 2
        for target, arg in plan:
            args = () if arg is None else (arg,)
            thread = threading.Thread(target=target, args=args, daemon=True)
            thread.start()
            self.threads.append(thread)
        if self.threads:
            time.sleep(2.0)  # let the load establish before probing

    def finish(self) -> None:
        self.stop.set()
        for thread in self.threads:
            thread.join(timeout=60)


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "idle"
    trials = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    offset = int(sys.argv[3]) if len(sys.argv) > 3 else 0

    env = load_env()
    writer = connect(env["AGENTEATS_WRITER_ENDPOINT"], env, autocommit=True)
    reader = connect(env["AGENTEATS_READER_ENDPOINT"], env, autocommit=True)

    writer_identity = identity(writer)
    reader_identity = identity(reader)
    out: dict[str, object] = {
        "mode": mode,
        "trials_requested": trials,
        "writer_endpoint": env["AGENTEATS_WRITER_ENDPOINT"],
        "reader_endpoint": env["AGENTEATS_READER_ENDPOINT"],
        "writer_identity": writer_identity,
        "reader_identity": reader_identity,
    }

    # Refuse to measure anything if the endpoints are not the roles they claim. A writer
    # polled as a reader would report zero divergence forever and look like good news.
    if writer_identity["in_recovery"] or not reader_identity["in_recovery"]:
        out["error"] = "endpoint roles are not writer/reader as claimed"
        print(json.dumps(out))
        return 1
    if writer_identity["server_ip"] == reader_identity["server_ip"]:
        out["error"] = "both connections reached the same instance"
        print(json.dumps(out))
        return 1

    out["probe_rows_cleared"] = reset_probe_rows(writer)
    out["relation_before"] = relation_stats(writer)

    base = PROBE_BASE + offset
    visibility = prove_writer_sees_own_commit(writer, base)
    out["writer_visibility_control"] = visibility
    if not visibility["always_current"]:
        out["error"] = (
            "the writer did not immediately see its own commit, so divergence measured "
            "below would be a property of the commit path and not of the reader"
        )
        print(json.dumps(out))
        return 1

    base += 100
    snapshot = prove_reader_holds_no_snapshot(writer, reader, base)
    out["snapshot_control"] = snapshot
    if not snapshot["advanced"]:
        out["error"] = (
            "the reader connection never advanced, so it is pinning a snapshot and every "
            "stale read below would be the harness's own doing"
        )
        print(json.dumps(out))
        return 1

    # Jitter decides sampling phase, not secrecy; a seeded PRNG is the point.
    jitter = random.Random(JITTER_SEED)  # noqa: S311
    out["gap_jitter_s"] = [GAP_JITTER_MIN_S, GAP_JITTER_MAX_S]

    workload = Workload(env, mode)
    workload.start()
    records = []
    try:
        for index in range(trials):
            records.append(trial(writer, reader, base + 1 + index, mode, index))
            time.sleep(jitter.uniform(GAP_JITTER_MIN_S, GAP_JITTER_MAX_S))
    finally:
        workload.finish()

    out["relation_after"] = relation_stats(writer)
    out["workload_notes"] = workload.notes
    out["workload_errors"] = workload.errors
    out["trials"] = records
    print(json.dumps(out))
    writer.close()
    reader.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
