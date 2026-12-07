"""Read-after-write divergence against the reader endpoint, as an observable.

The reader lane's whole mechanism lives here, deliberately separated from the lane itself so
that the lane's logic can be tested without a database and the transport can be swapped for a
fake.

What is measured, and what is not
---------------------------------

**Measured:** whether a version the writer has committed is visible through the reader
endpoint. The version is the order tracker's own high-water
``order_status_history.status_id`` for one order - that append-only log *is* the tracker, so
its latest id is exactly what a customer-facing tracker renders. No new table was invented
for it.

**Not measured, and not a gate:** ``aurora_replica_status().replica_lag_in_msec``. It is
recorded as supporting evidence and never asserted on. Calibration found it wrong in both
directions on the same cluster within one hour - understating observed divergence 2.7x at idle
and overstating it 6.9x under commit-rate load.

**Not a readiness condition:** duration. See :data:`SEVERITY_TAIL_THRESHOLD_MS`.

Three properties the measurement has to have, or it measures itself
-------------------------------------------------------------------

* **Persistent connections.** At a 16ms phenomenon a connection handshake swamps the signal.
* **A reader that pins no snapshot between polls.** Autocommit, and *proved* by
  :meth:`ReaderProbe.prove_no_snapshot` rather than assumed. Without that control this would
  be measuring client-side transaction staleness and calling it Aurora reader lag.
* **One clock, and no false precision.** Every read records when it was *sent* and when it
  *returned*, because the snapshot it saw was taken somewhere in between. Divergence is
  reported as a bracket, never as a single decimal that pretends the round trip was free.

Full calibration: ``docs/evidence/reader-calibration-2026-08-26.csv``, 1,360 trials.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from aurora_pg_scenarios.agenteats.schema import SCHEMA
from aurora_pg_scenarios.agenteats.seed import CANONICAL_ORDER

TRACKER = f"{SCHEMA}.order_status_history"

#: The order whose tracker the probes advance: the canonical customer's own, so the staleness is
#: visible on the storefront tracker rather than on an order nobody looked at.
TRACKED_ORDER = CANONICAL_ORDER

#: Probe rows are allocated above the generator's high-water mark so the standard reset
#: removes every one of them. Derived from the profile by the caller, not hard-coded here.
PROBE_ID_MARGIN = 500_000

VERSION_SQL = f"SELECT coalesce(max(status_id), 0) AS version FROM {TRACKER} WHERE order_id = %s"

#: The bounded probe loop's limits. "Bounded" is the point: the incident may only be declared
#: ACTIVE on an *observed* stale read, so the loop has to be able to conclude that it did not
#: see one rather than spinning until something does.
#:
#: Reaching the bound is **not** a failure, and an earlier version of this lane wrongly treated
#: it as one. Measured: with reader pressure started on a cluster sitting at 0.5 ACU, all 25
#: probes reached the bound without the reader ever returning the committed version - roughly
#: 600ms of divergence - while the identical bound on an already-scaled cluster produced 0 of 10
#: exhausted with a p50 catch-up of 70ms and a max of 97ms. Same code, same pressure; the
#: difference was Serverless v2 scaling up under the load.
#:
#: A participant's cluster is idle at 0.5 ACU when the lab starts, so the exhausted case is the
#: participant-representative one. Exhaustion therefore means *maximal* divergence, which is the
#: incident in its strongest form, and it is recorded as severity evidence rather than asserted
#: against. Whether the reader can advance at all is established before the pressure starts, by
#: :func:`prove_no_snapshot_is_pinned`.
MAX_TRANSITIONS = 100
MAX_PROBE_SECONDS = 10.0

#: The convergence check needs a *different* bound, and the reason is a trap worth stating: a
#: transition bound is a wall-clock bound that varies with read latency.
#:
#: During the incident the replica is saturated, reads take ~6ms, and 100 transitions span about
#: 600ms. After the remediation reads take ~0.4ms, so the same 100 transitions span about 40ms -
#: less than the divergence window they are supposed to outlast. Measured: a cycle whose
#: injection saw all 25 probes catch up then reported the reader as never converging *after* the
#: saturation was removed, purely because the bound got tighter as the cluster got faster.
#:
#: So the readiness probe is bounded by transitions, because its question is "did we observe a
#: stale read", and the convergence check is bounded by time, because its question is "did it
#: catch up at all".
CONVERGENCE_TIMEOUT_S = 5.0
CONVERGENCE_MAX_TRANSITIONS = 20_000

#: How many versions one bounded probe commits before giving up on seeing divergence. One
#: write is enough 99.71% of the time; several make it effectively certain without making
#: "eventually something went stale" the assertion.
TRANSITIONS_PER_TRIAL = 1

# ---------------------------------------------------------------------------
# Severity: distributional evidence, never a gate
# ---------------------------------------------------------------------------

#: A **workshop severity threshold**, not an Aurora health threshold. Aurora does not consider
#: 50ms unhealthy and nothing here should be read as saying so.
#:
#: Calibrated on 2026-08-26 against the canonical runtime (Aurora PostgreSQL 17.10,
#: `db.serverless` 0.5-4 ACU):
#:
#:      idle baseline, 600 trials     max 30.2ms, 0 trials above 50ms
#:      warm write load, 400 trials   max 96.1ms, 0 trials above 100ms
#:      warm reader pressure, 120     max 281.6ms, 47 above 50ms, 14 above 100ms
#:
#: 50ms is therefore a value comfortably outside observed idle behaviour, with 1.66x of margin
#: over the 600-trial idle ceiling, which injected reader pressure crosses in 39% of trials and
#: an idle cluster crossed in none.
#:
#: It is **not** a readiness condition and must never become one. The idle and loaded
#: distributions overlap almost entirely - idle p50 14.9ms against sustained-churn p50 23.8ms -
#: so no single-probe duration bar separates injected from baseline. What separates them is the
#: *shape of the tail over a population of probes*, which is why this number is only ever read
#: through :class:`Severity` and only when it has enough samples to mean anything.
SEVERITY_TAIL_THRESHOLD_MS = 50.0

SEVERITY_PROVENANCE: dict[str, Any] = {
    "calibrated_on": "Aurora PostgreSQL 17.10, db.serverless 0.5-4 ACU",
    "calibrated_at": "2026-08-26",
    "idle_trials": 600,
    "idle_observed_max_ms": 30.2,
    "idle_trials_above_threshold": 0,
    "threshold_ms": SEVERITY_TAIL_THRESHOLD_MS,
    "meaning": (
        "a workshop severity threshold comfortably outside observed idle behaviour, not an "
        "Aurora service threshold and not a readiness condition"
    ),
    "evidence": "docs/evidence/reader-calibration-2026-08-26.csv",
}

#: Below this many probes, severity is not reported at all. One stale read lasting 60ms is not
#: a severe incident, it is one sample from a distribution whose idle p90 is 23ms, and
#: rendering it as severity would be statistically silly. 20 is a floor rather than a sacred
#: number: developer calibration uses 100+, and a participant-facing window may be smaller, but
#: it may not be one.
MIN_SEVERITY_SAMPLE = 20


def allocate_probe_version(existing_max: int, high_water: int) -> int:
    """The next version a probe may commit: strictly above everything already written.

    Pure, and separated from the transport so it can be tested without a cluster. The rule is
    the whole defence against a class of false negative: if a probe reused an id a previous run
    had written, the reader could satisfy the comparison from a leftover row and the lane would
    report a healthy reader while never having tested anything.

    Two floors, both needed. ``existing_max`` keeps this run above the previous run's rows even
    if a reset was skipped; ``high_water + PROBE_ID_MARGIN`` keeps probe ids above the
    generator's range so the standard reset deletes them.
    """
    return max(existing_max, high_water + PROBE_ID_MARGIN) + 1


class ReaderProbeError(RuntimeError):
    """The probe cannot be trusted to measure what it claims."""


@dataclass(frozen=True)
class ProbeRead:
    """One read of the reader's visible version.

    ``sent_ms`` and ``done_ms`` are offsets from the commit, both from one monotonic clock on
    the probing host. Two fields rather than one because the snapshot this read saw was taken
    somewhere between them.
    """

    sent_ms: float
    done_ms: float
    version: int

    @property
    def rtt_ms(self) -> float:
        """The probe's own round trip. If this inflates, duration is not pure staleness."""
        return self.done_ms - self.sent_ms


@dataclass(frozen=True)
class DivergenceTrial:
    """One commit, and every read taken until the reader caught up.

    The blocking invariant is :attr:`diverged`, and nothing else.
    """

    version_committed: int
    reads: tuple[ProbeRead, ...]
    replica_lag_ms_before: float | None
    replica_lag_ms_after: float | None
    exhausted: bool = False

    @property
    def stale_reads(self) -> tuple[ProbeRead, ...]:
        return tuple(read for read in self.reads if read.version < self.version_committed)

    @property
    def diverged(self) -> bool:
        """**The blocking invariant.** The writer committed N; the reader returned < N."""
        return bool(self.stale_reads)

    @property
    def first_version(self) -> int | None:
        return self.reads[0].version if self.reads else None

    @property
    def versions_behind(self) -> int:
        stale = self.stale_reads
        return self.version_committed - min(read.version for read in stale) if stale else 0

    @property
    def stale_observed_until_ms(self) -> float | None:
        """When the reader was demonstrably still behind.

        The *send* time of the last stale read, so this carries no read-duration component and
        is the number to reason from when the probe itself is slow.
        """
        stale = self.stale_reads
        return stale[-1].sent_ms if stale else None

    @property
    def current_observed_by_ms(self) -> float | None:
        """When the reader was demonstrably current: the return of the first current read."""
        for read in self.reads:
            if read.version >= self.version_committed:
                return read.done_ms
        return None

    @property
    def caught_up(self) -> bool:
        return self.current_observed_by_ms is not None

    @property
    def max_rtt_ms(self) -> float:
        return max((read.rtt_ms for read in self.reads), default=0.0)

    def facts(self) -> dict:
        return {
            "version_committed": self.version_committed,
            "reader_version_first_observed": self.first_version,
            "diverged": self.diverged,
            "stale_reads": len(self.stale_reads),
            "versions_behind": self.versions_behind,
            "stale_observed_until_ms": _round(self.stale_observed_until_ms),
            "current_observed_by_ms": _round(self.current_observed_by_ms),
            "caught_up": self.caught_up,
            "reads": len(self.reads),
            "max_probe_rtt_ms": round(self.max_rtt_ms, 3),
            "aurora_replica_lag_ms": self.replica_lag_ms_before,
            "probe_exhausted": self.exhausted,
        }


@dataclass(frozen=True)
class Severity:
    """Distributional severity evidence over a population of trials.

    Deliberately awkward to misuse: :attr:`tail_fraction` and :attr:`summary` refuse to
    describe a sample too small to describe, rather than returning a number a caller might
    render anyway.
    """

    probe_count: int
    tail_count: int
    threshold_ms: float = SEVERITY_TAIL_THRESHOLD_MS
    minimum_sample: int = MIN_SEVERITY_SAMPLE

    @property
    def valid(self) -> bool:
        return self.probe_count >= self.minimum_sample

    @property
    def tail_fraction(self) -> float | None:
        """``None`` when the sample is too small. Not 0.0, which would render as good news."""
        if not self.valid:
            return None
        return self.tail_count / self.probe_count

    @property
    def summary(self) -> str:
        if not self.valid:
            return (
                f"severity not reported: {self.probe_count} probes is below the "
                f"{self.minimum_sample}-probe minimum"
            )
        return (
            f"{self.tail_count} of {self.probe_count} probes stale for more than "
            f"{self.threshold_ms:.0f}ms (idle baseline: 0 of "
            f"{SEVERITY_PROVENANCE['idle_trials']})"
        )

    def facts(self) -> dict:
        return {
            "severity_probe_count": self.probe_count,
            "severity_tail_count": self.tail_count,
            "severity_tail_fraction": self.tail_fraction,
            "severity_threshold_ms": self.threshold_ms,
            "severity_minimum_sample": self.minimum_sample,
            "severity_valid": self.valid,
            "severity_summary": self.summary,
            "severity_provenance": dict(SEVERITY_PROVENANCE),
        }


def severity_of(trials: Sequence[DivergenceTrial]) -> Severity:
    """Count how many trials stayed stale past the threshold. Never asserts on the answer."""
    tail = 0
    for trial in trials:
        until = trial.stale_observed_until_ms
        if until is not None and until > SEVERITY_TAIL_THRESHOLD_MS:
            tail += 1
    return Severity(probe_count=len(trials), tail_count=tail)


# ---------------------------------------------------------------------------
# The transport
# ---------------------------------------------------------------------------


class ReaderCensusProbe(Protocol):
    """The read-only capability needed to census sessions on a reader."""

    def reader_sessions(self, pattern: str) -> list[dict]: ...


class ReaderProbe(ReaderCensusProbe, Protocol):
    """Whatever can commit a version on the writer and read one from the reader.

    A protocol rather than a class so the lane can be driven by a fake, which is the only way
    its logic is testable without a live Aurora cluster and two endpoints.
    """

    def writer_identity(self) -> dict: ...

    def reader_identity(self) -> dict: ...

    def commit_version(self, version: int) -> float: ...

    def reader_version(self) -> int: ...

    def writer_version(self) -> int: ...

    def replica_lag_ms(self) -> float | None: ...

    def next_version(self, high_water: int) -> int: ...

    def terminate_reader_backend(self, pid: int) -> bool: ...


def assert_endpoints_are_distinct_roles(probe: ReaderProbe) -> dict:
    """Refuse to measure unless the endpoints are the roles they claim.

    A probe whose "reader" connection actually reached the writer would report zero divergence
    forever and read as good news, which is the most dangerous way for this lane to fail. Both
    halves are checked: the reader must be in recovery, and the two connections must not be
    the same instance.
    """
    writer = probe.writer_identity()
    reader = probe.reader_identity()
    if writer.get("in_recovery"):
        raise ReaderProbeError(
            "the writer connection reached an instance in recovery, so it is not the writer"
        )
    if not reader.get("in_recovery"):
        raise ReaderProbeError(
            "the reader connection reached an instance that is not in recovery, so it is the "
            "writer: this lane would report zero divergence forever and look healthy"
        )
    if writer.get("server_ip") and writer.get("server_ip") == reader.get("server_ip"):
        raise ReaderProbeError(
            f"both connections reached the same instance ({writer.get('server_ip')}), so "
            "there is no reader to be behind"
        )
    if not reader.get("autocommit"):
        raise ReaderProbeError(
            "the reader connection is not in autocommit, so it may pin one snapshot across "
            "polls and every stale read below would be the probe's own doing"
        )
    return {"writer": writer, "reader": reader}


def prove_no_snapshot_is_pinned(
    probe: ReaderProbe, version: int, *, timeout_s: float = MAX_PROBE_SECONDS
) -> dict:
    """The probe's own positive control, run before any measurement.

    Read a version, commit a newer one, read again on the same reader connection. If it cannot
    advance, the connection is pinning a snapshot and every stale read reported afterwards
    would be the probe's doing rather than Aurora's.
    """
    before = probe.reader_version()
    probe.commit_version(version)
    deadline = time.monotonic() + timeout_s
    after = before
    while time.monotonic() < deadline:
        after = probe.reader_version()
        if after >= version:
            break
    if after < version:
        raise ReaderProbeError(
            "the reader connection never advanced to a committed version, so it is pinning a "
            "snapshot and this lane cannot measure Aurora with it"
        )
    return {"version_before": before, "version_committed": version, "version_after": after}


def bounded_probe(
    probe: ReaderProbe,
    version: int,
    *,
    max_transitions: int = MAX_TRANSITIONS,
    timeout_s: float = MAX_PROBE_SECONDS,
) -> DivergenceTrial:
    """Commit one version and poll the reader until it appears, or until the bound.

    Bounded on both transitions and wall clock, and the bound is not a formality: reaching it
    without a stale read is a real outcome that must leave the incident NOT READY rather than
    looping until the cluster happens to oblige.

    No sleep between polls. The round trip paces the loop at roughly 0.4ms inside the VPC,
    which is the finest resolution available without inventing precision.
    """
    lag_before = probe.replica_lag_ms()
    t0 = probe.commit_version(version)

    reads: list[ProbeRead] = []
    deadline = t0 + timeout_s
    while len(reads) < max_transitions and time.monotonic() < deadline:
        sent = time.monotonic()
        seen = probe.reader_version()
        done = time.monotonic()
        reads.append(
            ProbeRead(
                sent_ms=(sent - t0) * 1000.0,
                done_ms=(done - t0) * 1000.0,
                version=seen,
            )
        )
        if seen >= version:
            break

    exhausted = not reads or reads[-1].version < version
    return DivergenceTrial(
        version_committed=version,
        reads=tuple(reads),
        replica_lag_ms_before=lag_before,
        replica_lag_ms_after=probe.replica_lag_ms(),
        exhausted=exhausted,
    )


def converges_and_holds(
    probe: ReaderProbe,
    version: int,
    *,
    window_s: float,
    min_reads: int = 5,
    probe_timeout_s: float = CONVERGENCE_TIMEOUT_S,
    probe_max_transitions: int = CONVERGENCE_MAX_TRANSITIONS,
) -> ConvergenceResult:
    """Consistency restoration: the reader reaches ``version`` and does not fall back below it.

    This is the postcondition, and it is deliberately about application-visible correctness
    rather than about a lag metric getting smaller.

    Note carefully what it does **not** assert. "No stale reads at all" is false by nature on
    this cluster: a freshly committed version is invisible through the reader endpoint on
    99.71% of writes, so a postcondition demanding that could never pass. What restoration
    means is that a version committed *before* the window becomes visible and then stays
    visible - the reader converges and does not regress.

    Requiring several reads matters. A postcondition satisfied by one fresh read would pass
    while every subsequent read went stale again, which is precisely the failure this is
    supposed to catch.
    """
    converged = bounded_probe(
        probe, version, timeout_s=probe_timeout_s, max_transitions=probe_max_transitions
    )
    if not converged.caught_up:
        return ConvergenceResult(converged=False, regressed=False, reads=0, lowest_version=None)

    lowest = version
    reads = 0
    deadline = time.monotonic() + window_s
    while time.monotonic() < deadline or reads < min_reads:
        seen = probe.reader_version()
        reads += 1
        lowest = min(lowest, seen)
        if seen < version:
            return ConvergenceResult(
                converged=True, regressed=True, reads=reads, lowest_version=seen
            )
        if reads >= probe_max_transitions:
            break
    return ConvergenceResult(converged=True, regressed=False, reads=reads, lowest_version=lowest)


@dataclass(frozen=True)
class ConvergenceResult:
    """Whether the reader caught up, and whether it stayed caught up."""

    converged: bool
    regressed: bool
    reads: int
    lowest_version: int | None

    @property
    def restored(self) -> bool:
        return self.converged and not self.regressed

    def facts(self) -> dict:
        return {
            "reader_converged": self.converged,
            "reader_regressed_after_converging": self.regressed,
            "validation_reads": self.reads,
            "lowest_version_seen": self.lowest_version,
            "consistency_restored": self.restored,
        }


@dataclass
class ProbeSeries:
    """A population of trials, with the identity of what produced them."""

    writer_identity: dict
    reader_identity: dict
    snapshot_control: dict
    trials: list[DivergenceTrial] = field(default_factory=list)
    pressure_profile: str = "none"

    @property
    def diverged_count(self) -> int:
        return sum(1 for trial in self.trials if trial.diverged)

    @property
    def all_diverged(self) -> bool:
        return bool(self.trials) and self.diverged_count == len(self.trials)

    @property
    def any_diverged(self) -> bool:
        return self.diverged_count > 0

    @property
    def severity(self) -> Severity:
        return severity_of(self.trials)

    @property
    def exhausted_count(self) -> int:
        """Trials where the reader never returned the committed version within the bound.

        The strongest severity signal available, and not a failure: see
        :data:`MAX_TRANSITIONS`.
        """
        return sum(1 for trial in self.trials if trial.exhausted)

    @property
    def reachable(self) -> bool:
        """Every trial got at least one answer out of the reader.

        This is what the lane asserts instead of "the reader caught up": a reader that is
        unreachable returns nothing, and a reader that is merely very far behind returns stale
        versions. Those are different states and only the first is a broken environment.
        """
        return bool(self.trials) and all(trial.reads for trial in self.trials)

    @property
    def worst_replica_lag_ms(self) -> float:
        lags = [
            trial.replica_lag_ms_before
            for trial in self.trials
            if trial.replica_lag_ms_before is not None
        ]
        return max(lags) if lags else 0.0

    def facts(self) -> dict:
        return {
            "reader_endpoint_identity": self.reader_identity,
            "writer_endpoint_identity": self.writer_identity,
            "reader_pressure_profile": self.pressure_profile,
            "probe_trials": len(self.trials),
            "trials_diverged": self.diverged_count,
            "trials_reader_never_caught_up": self.exhausted_count,
            "reader_reachable": self.reachable,
            "aurora_replica_lag_ms_worst": self.worst_replica_lag_ms,
            "snapshot_control": dict(self.snapshot_control),
            **self.severity.facts(),
        }


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


# ---------------------------------------------------------------------------
# The real transport, and the pressure that makes the tail move
# ---------------------------------------------------------------------------

#: Connection details. Resolving the workshop secret is the caller's job, the same division of
#: labour the runners use; nothing here reads a secret store.
PROBE_ENV = (
    "AGENTEATS_WRITER_ENDPOINT",
    "AGENTEATS_READER_ENDPOINT",
    "AGENTEATS_DATABASE",
    "AGENTEATS_PGUSER",
    "AGENTEATS_PGPASSWORD",
)

#: Calibrated: eight concurrent scans against the replica plus two writers moved the tail to
#: 47 of 120 probes past 50ms, where an idle cluster managed 0 of 600. Write volume alone did
#: not - sustained 400K-row updates topped out at 96ms and crossed 50ms in 18 of 119. The
#: mechanism is reader-side saturation, which fits a replica at 0.5-4 ACU that cannot apply
#: storage-layer updates promptly while it is busy scanning.
PRESSURE_READERS = 8
PRESSURE_WRITERS = 2
#: The distractor, and it has to be real. These run the *actual* tracker query in a loop, so
#: they are active on the same instance, reading the same relation, owned by the same scenario.
#: What distinguishes them is not how they look in `pg_stat_activity` but what they are for, so
#: a contract that ends whatever is busy on the replica takes the customer tracker offline in
#: order to fix the customer tracker.
PRESSURE_TRACKERS = 2
PRESSURE_SCAN_ROWS = 500_000
PRESSURE_WRITE_ROWS = 20_000
PRESSURE_SETTLE_S = 2.0

#: How often the tracked order's status advances once the lane is active, and through which states.
#:
#: Without this the incident is real and invisible. Divergence is only observable while the writer
#: is *ahead*, and the probe series stops committing versions the moment it finishes - so the replica
#: caught up within a second and the customer's tracker read as perfectly healthy for the entire
#: time a participant spent investigating, with eight scans still hammering the replica.
#:
#: Quarter of a second because an order's status does not change twenty times a second and it only
#: has to outpace a two-second poll. Forward through the lifecycle, because the customer-facing
#: claim is "the kitchen is further along than your tracker" and a state that jumped backwards would
#: make that claim false half the time.
STATUS_ADVANCE_INTERVAL_S = 0.25
STATUS_ADVANCE_CYCLE: tuple[str, ...] = ("confirmed", "cooking", "courier", "delivered")


def status_advance_state(version: int, from_version: int) -> str:
    """Which lifecycle state the row at ``version`` carries.

    A function rather than an expression inside the thread so the walk can be checked without a
    cluster: the property that matters is that consecutive versions move *forward* through
    :data:`STATUS_ADVANCE_CYCLE`, because the storefront only claims a contradiction when the
    writer is ahead of the customer's tracker.
    """
    return STATUS_ADVANCE_CYCLE[(version - from_version) % len(STATUS_ADVANCE_CYCLE)]


class Psycopg2ReaderProbe:
    """Persistent writer and reader connections over psycopg2.

    psycopg2 rather than psycopg v3 because this only ever runs where both endpoints are
    reachable - the in-VPC scenario runner - and that host has no route to PyPI. See
    :mod:`aurora_pg_scenarios.psycopg2_runner` for the same constraint.

    Both connections run autocommit. For the writer that makes the statement and its commit
    one round trip, so the instant :meth:`commit_version` returns is as close to the durable
    commit as a client can observe. For the reader it means every poll is its own transaction,
    which is what stops the probe manufacturing its own stale reads.
    """

    def __init__(self, env: dict[str, str] | None = None, connect_timeout: int = 10):
        import os

        import psycopg2

        self._psycopg2 = psycopg2
        source = env if env is not None else dict(os.environ)
        missing = [name for name in PROBE_ENV if not source.get(name)]
        if missing:
            raise ReaderProbeError(
                "the reader probe needs these environment variables and they are unset: "
                + ", ".join(missing)
            )
        self._env = {name: source[name] for name in PROBE_ENV}
        self._connect_timeout = connect_timeout
        self.writer = self._connect(self._env["AGENTEATS_WRITER_ENDPOINT"])
        self.reader = self._connect(self._env["AGENTEATS_READER_ENDPOINT"])

    def _connect(self, host: str):
        conn = self._psycopg2.connect(
            host=host,
            dbname=self._env["AGENTEATS_DATABASE"],
            user=self._env["AGENTEATS_PGUSER"],
            password=self._env["AGENTEATS_PGPASSWORD"],
            connect_timeout=self._connect_timeout,
            application_name="agenteats:superbowl:reader-probe",
        )
        conn.autocommit = True
        return conn

    @property
    def env(self) -> dict[str, str]:
        """The resolved connection details, for anything that needs its own connections."""
        return dict(self._env)

    def _identity(self, conn) -> dict:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_is_in_recovery(), inet_server_addr()::text, "
                "current_setting('transaction_read_only')"
            )
            recovery, addr, read_only = cur.fetchone()
        return {
            "in_recovery": bool(recovery),
            "server_ip": addr,
            "read_only": read_only,
            "autocommit": bool(conn.autocommit),
        }

    def writer_identity(self) -> dict:
        return self._identity(self.writer)

    def reader_identity(self) -> dict:
        return self._identity(self.reader)

    def commit_version(self, version: int) -> float:
        with self.writer.cursor() as cur:
            cur.execute(
                f"INSERT INTO {TRACKER} (status_id, order_id, state, noted_at, note) "
                "VALUES (%s, %s, 'courier', now(), NULL)",
                (version, TRACKED_ORDER),
            )
        return time.monotonic()

    def reader_version(self) -> int:
        with self.reader.cursor() as cur:
            cur.execute(VERSION_SQL, (TRACKED_ORDER,))
            return int(cur.fetchone()[0])

    def writer_version(self) -> int:
        """What the *writer* sees. Used to prove the commit landed before blaming the reader."""
        with self.writer.cursor() as cur:
            cur.execute(VERSION_SQL, (TRACKED_ORDER,))
            return int(cur.fetchone()[0])

    def replica_lag_ms(self) -> float | None:
        with self.writer.cursor() as cur:
            cur.execute(
                "SELECT max(replica_lag_in_msec) FROM aurora_replica_status() "
                "WHERE session_id <> 'MASTER_SESSION_ID'"
            )
            value = cur.fetchone()[0]
        return None if value is None else float(value)

    def next_version(self, high_water: int) -> int:
        """One past whatever exists, so a probe never collides with a previous run's rows."""
        with self.writer.cursor() as cur:
            cur.execute(f"SELECT coalesce(max(status_id), 0) FROM {TRACKER}")
            current = int(cur.fetchone()[0])
        return allocate_probe_version(current, high_water)

    def reader_sessions(self, pattern: str) -> list[dict]:
        """Scenario-owned sessions on the reader instance.

        On the reader deliberately. The writer's ``pg_stat_activity`` does not list them -
        measured, it reported 0 while the reader reported 3, active - so this is the one probe
        in the package that must not go to the writer.
        """
        with self.reader.cursor() as cur:
            cur.execute(READER_CENSUS_SQL, (pattern,))
            columns = [column[0] for column in cur.description]
            return [dict(zip(columns, record, strict=True)) for record in cur.fetchall()]

    def terminate_reader_backend(self, pid: int) -> bool:
        """End one backend on the reader instance.

        Works despite the replica being read-only: ending a backend is not a write. Verified on
        the canonical runtime - three targets, all returning true, victim connection dropped.
        """
        with self.reader.cursor() as cur:
            cur.execute("SELECT pg_terminate_backend(%s)", (int(pid),))
            row = cur.fetchone()
            return bool(row[0]) if row else False

    def close(self) -> None:
        for conn in (self.writer, self.reader):
            if conn is not None and not conn.closed:
                conn.close()


class ReaderPressure:
    """Bounded reader-side saturation, started before the probes and stopped after them.

    Write load lands in ``checkout_attempts``, which is entirely run-generated and TRUNCATEd by
    the standard reset. Generating it against ``order_status_history`` instead would leave dead
    tuples in the relation the vacuum-horizon lane is calibrated against, and calibration
    already showed how expensive that kind of cross-contamination is to find later.

    Read one caveat with the numbers this produces. Eight concurrent scans at 0.5-4 ACU slow
    the *probe's own reads* as well, from 0.38ms to a p99 of 48-70ms. So a catch-up figure taken
    under this pressure mixes reader slowness into reader staleness, and
    :attr:`DivergenceTrial.stale_observed_until_ms` - which is a send time, not a duration - is
    the number to reason from. Every read's round trip is recorded so the two can be told apart
    rather than conflated.
    """

    def __init__(self, env: dict[str, str], scenario: str):
        import threading

        self._threading = threading
        self._env = env
        self._scenario = scenario
        self._stop = threading.Event()
        self._threads: list = []
        self.errors: list[str] = []
        self.passes: dict[str, int] = {
            "reader_scans": 0,
            "writer_inserts": 0,
            "tracker_reads": 0,
            "status_advances": 0,
        }
        self._lock = threading.Lock()
        self._status_advancing = False

    def _connect(self, host: str, role: str):
        import psycopg2

        conn = psycopg2.connect(
            host=host,
            dbname=self._env["AGENTEATS_DATABASE"],
            user=self._env["AGENTEATS_PGUSER"],
            password=self._env["AGENTEATS_PGPASSWORD"],
            connect_timeout=10,
            application_name=f"agenteats:{self._scenario}:{role}",
        )
        conn.autocommit = True
        return conn

    def _count(self, key: str) -> None:
        with self._lock:
            self.passes[key] += 1

    def _reader_scan(self) -> None:
        conn = self._connect(self._env["AGENTEATS_READER_ENDPOINT"], "reader-pressure")
        try:
            while not self._stop.is_set():
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT count(*), sum(status_id) FROM {TRACKER} WHERE status_id <= %s",
                        (PRESSURE_SCAN_ROWS,),
                    )
                    cur.fetchall()
                self._count("reader_scans")
        except Exception as exc:
            self.errors.append(f"reader_scan: {exc}")
        finally:
            conn.close()

    def _tracker_read(self) -> None:
        """A legitimate customer tracker, polling the order it displays."""
        conn = self._connect(self._env["AGENTEATS_READER_ENDPOINT"], "tracker-read")
        try:
            while not self._stop.is_set():
                with conn.cursor() as cur:
                    cur.execute(VERSION_SQL, (TRACKED_ORDER,))
                    cur.fetchall()
                self._count("tracker_reads")
                self._stop.wait(0.05)
        except Exception as exc:
            self.errors.append(f"tracker_read: {exc}")
        finally:
            conn.close()

    def _writer_insert(self) -> None:
        conn = self._connect(self._env["AGENTEATS_WRITER_ENDPOINT"], "gameday-writer")
        try:
            while not self._stop.is_set():
                with conn.cursor() as cur:
                    cur.execute(
                        f"INSERT INTO {SCHEMA}.checkout_attempts "
                        "(order_id, succeeded, latency_ms) "
                        "SELECT (g %% 40000) + 1, true, 10 FROM generate_series(1, %s) g",
                        (PRESSURE_WRITE_ROWS,),
                    )
                self._count("writer_inserts")
        except Exception as exc:
            self.errors.append(f"writer_insert: {exc}")
        finally:
            conn.close()

    def _status_advance(self, from_version: int) -> None:
        """Walk the tracked order forward, so the customer's tracker has something to be behind.

        Ordinary application traffic: one status event at a time on the order the storefront
        displays, at a human rate, forward through the lifecycle. Nothing here saturates anything -
        the eight scans do that - and it writes to the writer because that is where an application
        writes.

        Version ids come from ``from_version``, which the caller sets above everything the probe
        series will use. Overlapping them would be a false negative rather than a collision: the
        probe waits for a *specific* version to appear through the reader and asks
        ``max(status_id)``, so a higher id written concurrently by this thread would satisfy the
        comparison and the lane would report a healthy reader without having tested one.
        """
        conn = self._connect(self._env["AGENTEATS_WRITER_ENDPOINT"], "gameday-writer")
        version = from_version
        try:
            while not self._stop.is_set():
                state = status_advance_state(version, from_version)
                with conn.cursor() as cur:
                    cur.execute(
                        f"INSERT INTO {TRACKER} (status_id, order_id, state, noted_at, note) "
                        "VALUES (%s, %s, %s, now(), NULL)",
                        (version, TRACKED_ORDER, state),
                    )
                version += 1
                self._count("status_advances")
                self._stop.wait(STATUS_ADVANCE_INTERVAL_S)
        except Exception as exc:
            self.errors.append(f"status_advance: {exc}")
        finally:
            conn.close()

    def start(self) -> None:
        targets = (
            [self._reader_scan] * PRESSURE_READERS
            + [self._writer_insert] * PRESSURE_WRITERS
            + [self._tracker_read] * PRESSURE_TRACKERS
        )
        for target in targets:
            thread = self._threading.Thread(target=target, daemon=True)
            thread.start()
            self._threads.append(thread)
        time.sleep(PRESSURE_SETTLE_S)

    def start_status_advance(self, from_version: int) -> None:
        """Begin advancing the tracked order. Started separately from the saturation, and later.

        Its own entry point because it must not run while the probe series is measuring - see
        :meth:`_status_advance` - so the caller starts it only once the lane has been declared
        active. Idempotent, so a retry cannot end up with two writers racing for the same ids.
        """
        if self._status_advancing:
            return
        self._status_advancing = True
        thread = self._threading.Thread(
            target=self._status_advance, args=(from_version,), daemon=True
        )
        thread.start()
        self._threads.append(thread)

    def stop(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=60)
        self._threads = []
        self._status_advancing = False

    @property
    def profile(self) -> str:
        return (
            f"{PRESSURE_READERS} reader scans of {PRESSURE_SCAN_ROWS:,} rows + "
            f"{PRESSURE_WRITERS} writers inserting {PRESSURE_WRITE_ROWS:,} rows + "
            f"{PRESSURE_TRACKERS} legitimate tracker readers"
        )

    def facts(self) -> dict:
        return {
            "reader_pressure_profile": self.profile,
            "reader_pressure_passes": dict(self.passes),
            "reader_pressure_errors": list(self.errors),
        }


# ---------------------------------------------------------------------------
# The reader instance's own session census
# ---------------------------------------------------------------------------
#
# Separate from everything the rest of this package does with `pg_stat_activity`, and for a
# reason that is the lane's central diagnostic point: the saturating sessions are connected to
# the *reader* instance, so they are invisible from the writer. Measured on the canonical
# runtime - a writer connection reported 0 sessions matching the reader-pressure tag while a
# connection to the reader reported 3 of them, active.
#
# The Data API is writer-only. So a participant who investigates this incident the way they
# investigate the other two will find nothing at all, and the first real step is realising
# where they have to be connected to see it.

READER_CENSUS_SQL = """
    SELECT pid,
           application_name,
           state,
           coalesce(extract(epoch FROM (now() - query_start)), 0) AS query_seconds,
           left(coalesce(query, ''), 120) AS query
      FROM pg_stat_activity
     WHERE application_name LIKE %s
       AND pid <> pg_backend_pid()
       AND backend_type = 'client backend'
     ORDER BY application_name, pid
""".strip()

#: Why ``backend_type = 'client backend'`` is in that query, because it is not defence in depth.
#: The saturating scans use parallel query, and **parallel workers inherit their leader's
#: ``application_name``**, so without the filter they are counted as sessions. Measured: eight
#: scan threads produced fourteen matching rows - eight with a ``client_port`` and six with
#: ``client_port IS NULL``, which are the workers. The lane told a participant to "end 13
#: analytic scans" when there were eight, and it issued ``pg_terminate_backend`` against
#: workers, which is meaningless: ending a leader ends its own workers.
#:
#: A row in ``pg_stat_activity`` is not the same thing as a session anybody can act on.
CENSUS_BACKEND_TYPE = "client backend"


@dataclass(frozen=True)
class ReaderSession:
    """One scenario-owned session on the reader instance."""

    pid: int
    application_name: str
    state: str
    query_seconds: float
    query: str

    @property
    def role(self) -> str | None:
        from aurora_pg_scenarios.agenteats import ownership

        identity = ownership.parse(self.application_name)
        return identity.role if identity else None


class ReaderCensus:
    """Sessions on the reader, grouped by the role that decides what may happen to them."""

    def __init__(self, sessions: Sequence[ReaderSession]):
        self.sessions = tuple(sessions)

    def by_role(self, role: str) -> tuple[ReaderSession, ...]:
        return tuple(session for session in self.sessions if session.role == role)

    def pids_for(self, role: str) -> tuple[int, ...]:
        return tuple(session.pid for session in self.by_role(role))

    @property
    def roles(self) -> tuple[str, ...]:
        return tuple(sorted({session.role for session in self.sessions if session.role}))


def take_reader_census(probe: ReaderCensusProbe, scenario: str) -> ReaderCensus:
    """Read the reader instance's own session list, scoped to this scenario.

    Takes the protocol rather than the concrete probe, so the lane's authority gate can be
    exercised against a fake instead of against two live endpoints.
    """
    from aurora_pg_scenarios.agenteats import ownership

    rows = probe.reader_sessions(ownership.scenario_pattern(scenario))
    return ReaderCensus(
        [
            ReaderSession(
                pid=int(row["pid"]),
                application_name=str(row["application_name"] or ""),
                state=str(row["state"] or ""),
                query_seconds=float(row["query_seconds"] or 0.0),
                query=str(row["query"] or ""),
            )
            for row in rows
        ]
    )


def terminate_on_reader(probe: ReaderProbe, pids: Sequence[int]) -> dict[int, bool]:
    """End the given backends *on the reader instance*.

    Works despite the replica being read-only: ending a backend is not a write. Verified on the
    canonical runtime - three targets, all returning true, and the victim connection dropped.

    Takes explicit pids that the caller has just derived and verified, rather than a pattern, so
    the set that gets terminated is the set that was checked.
    """
    return {int(pid): probe.terminate_reader_backend(int(pid)) for pid in pids}
