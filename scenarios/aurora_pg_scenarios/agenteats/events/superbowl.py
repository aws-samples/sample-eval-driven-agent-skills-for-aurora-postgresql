"""Super Bowl Sunday: three independent mechanisms that arrive together.

This module holds the lanes one at a time so each can be proven in isolation before the
compound incident asks a participant to tell them apart. Variant naming follows the
lanes:

    A   vacuum horizon      a pinned snapshot retains dead tuples VACUUM cannot reclaim
    B   promo hot row       writers serialize behind one counter row          (later)
    C   reader staleness    a replica lags far enough to answer stale         (later)

Lane A's mechanism, and every link is observed rather than inferred:

    a long-lived REPEATABLE READ transaction takes a snapshot
        -> pg_stat_activity.backend_xmin is pinned at that snapshot
        -> rows that were live at that moment are updated afterwards
        -> the old row versions become dead but are still needed by that snapshot
        -> VACUUM runs, reports success, and reclaims nothing
        -> the holder is identified as the oldest workshop xmin
        -> a bounded action derived from the holder's *kind* resolves it
        -> the horizon advances and a subsequent VACUUM reclaims

**The identity of the mechanism is ``backend_xmin``.** ``catalog_xmin`` appears in this
module in exactly one place - as an anti-pattern the evidence names and excludes - because
it pins the horizon for system catalogs, not for a user relation, and reaching for it here
is a diagnosis that will not survive contact with the tuple counts.

Two things this lane is careful not to do.

**It does not declare the incident active because a backend_xmin exists.** A non-null
``backend_xmin`` is ubiquitous and almost always harmless. What makes it consequential is
that a VACUUM of *this relation* could not reclaim, so the injection runs one while the
holder is held and records the result. That is a controlled experiment rather than an
inference, and it is the assertion that would fail if the churn happened before the
snapshot instead of after.

**It does not assume the fix is termination.** Friday's remediation worked well, which is
exactly the reason to be suspicious of reusing it as the definition of "fix a vacuum
problem". A horizon can be held by an idle backend, a prepared transaction, or a
replication slot, and only the first of those is a backend anybody can end. The bounded
action is derived from :class:`HolderKind`, and a holder this lane cannot resolve is
reported as such instead of being terminated for the appearance of progress.

Dead-tuple counts are statistical, not ground truth: ``n_dead_tup`` comes from the
statistics collector and a fresh ANALYZE moves it. So no invariant here is an exact tuple
count. What is asserted is the *relationship* - dead tuples present, a VACUUM while held
that does not reduce them, and a VACUUM after remediation that does.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from aurora_pg_scenarios.agenteats import ownership
from aurora_pg_scenarios.agenteats.events import (
    ActionTier,
    ApprovedAction,
    ExecutionResult,
    Injection,
    ProposedAction,
    RefusedError,
)
from aurora_pg_scenarios.agenteats.evidence import (
    EvidenceBundle,
    EvidenceRecord,
    EvidenceSource,
)
from aurora_pg_scenarios.agenteats.reader_probe import (
    MIN_SEVERITY_SAMPLE,
    ProbeSeries,
    Psycopg2ReaderProbe,
    ReaderCensus,
    ReaderPressure,
    ReaderProbe,
    ReaderProbeError,
    assert_endpoints_are_distinct_roles,
    bounded_probe,
    converges_and_holds,
    prove_no_snapshot_is_pinned,
    take_reader_census,
    terminate_on_reader,
)
from aurora_pg_scenarios.agenteats.readiness import ReadinessCheck
from aurora_pg_scenarios.agenteats.replica import REPLICA_STATUS_SQL, WRITER_SESSION_ID
from aurora_pg_scenarios.agenteats.scale import ScaleProfile, get_profile
from aurora_pg_scenarios.agenteats.schema import SCHEMA
from aurora_pg_scenarios.agenteats.sessions import SessionPool
from aurora_pg_scenarios.base import Rows, StatementRunner

SCENARIO = "superbowl"
VARIANTS: tuple[str, ...] = ("A", "B", "C", "D")

MECHANISM_A = "vacuum-horizon"

#: The churn target. Update-heavy by design and named in ``schema.py`` for this purpose:
#: it is large enough that dead tuples are measurable and its rows are settled history, so
#: churning them changes no business fact a projection reads.
CHURN_RELATION = f"{SCHEMA}.order_status_history"

#: What the churn writes into ``note``, which is NULL for every seeded row. A distinct
#: value so the reset is an exact primary-key range update rather than a guess, and so a
#: participant can see which rows moved.
CHURN_NOTE = "gameday-rewrite"

#: The churn window as a fraction of the relation, expressed as a divisor.
#:
#: Bounded above by autovacuum, not by taste. On the canonical runtime
#: ``autovacuum_vacuum_threshold`` is 50 and ``autovacuum_vacuum_scale_factor`` is 0.1, so
#: autovacuum wakes at 50 + 0.1 * 1,399,968 = 140,047 dead tuples on this table. A
#: background worker vacuuming halfway through a participant's investigation would remove
#: the mechanism *and* look like the participant's own doing.
#:
#: 1/35 of 1,400,000 is 40,000 - about 2.9%, or 3.5x of headroom under that threshold.
#: Measured: 40,000 rows churn in 0.7s and produce 40,000 dead tuples that a VACUUM leaves
#: untouched while the holder is held and clears completely once it is released.
CHURN_DIVISOR = 35

#: How few dead tuples is too few to call the churn real. A floor, not a target: the
#: collector's number is approximate and a concurrent ANALYZE moves it.
MIN_DEAD_TUPLES = 1_000

#: How much of the dead-tuple population a VACUUM has to leave behind for cleanup to count
#: as constrained. 0.5 is deliberately generous - the measured behaviour is that *nothing*
#: is reclaimed - so the assertion fails on a broken mechanism rather than on noise.
CONSTRAINED_RETENTION = 0.5

#: How much a VACUUM has to reclaim after remediation for the horizon to count as advanced.
MIN_RECLAIMED_FRACTION = 0.5

#: How stale a horizon census may be before it stops supporting an action.
HORIZON_MAX_AGE_S = 30.0

#: How long to keep vacuuming after the holder is released before calling the horizon
#: stuck. Reclamation is *not* instantaneous and it takes more than one VACUUM: measured at
#: t+5.2s and the second pass, with a single immediate VACUUM reclaiming nothing at all.
#:
#: What is not claimed: that the reader causes this. The behaviour appeared after a reader
#: was attached to the cluster, and Aurora replicas do read the same storage volume, so a
#: replica's read view plausibly participates in what the writer may reclaim. But the reader
#: was lagging by 10-11ms throughout, which is far too little to explain five seconds, and a
#: VACUUM computes its own cutoff at the moment it starts. The mechanism is unproven; the
#: latency is measured. So the code waits and says why rather than asserting a cause it has
#: not established.
RECLAIM_DEADLINE_S = 30.0
RECLAIM_INTERVAL_S = 2.0

#: Above this, a reader is lagging enough that a participant could reasonably be looking at
#: the reader-staleness mechanism rather than at the lane under test. Lanes A and B assert
#: their reading is *below* it; lane C will assert it is above.
#:
#: Measured at idle on the canonical runtime with a healthy reader attached:
#: replica_lag_in_msec = 8.0. The floor is set well clear of that so ordinary lag never
#: reads as an injected incident, and it is calibrated rather than chosen - see the reader
#: lane for the workload that actually produces staleness.
READER_LAG_FLOOR_MS = 200.0


def _max_reader_lag(runner: StatementRunner) -> float:
    """The furthest behind any reader is, from Aurora's own view.

    Deliberately not ``pg_stat_replication``: that view is empty on Aurora whether or not a
    reader exists, because replicas read the same storage volume rather than a WAL stream.
    Two lanes shipped asserting "no replica is streaming" through it, which was a predicate
    that could never fail. See ``replica.py``.
    """
    from aurora_pg_scenarios.agenteats.replica import max_lag_ms

    return max_lag_ms(runner)


def _reader_lag_below_floor() -> ReadinessCheck:
    """An isolated lane's proof that the reader mechanism is not what is being looked at.

    A reader existing is fine and expected - the cluster has one. What would break isolation
    is a reader far enough behind to be a participant's explanation, so the assertion is
    about the lag rather than about the reader's existence.
    """
    return ReadinessCheck(
        name="reader-staleness-lane-is-absent",
        description=f"no reader is lagging by {READER_LAG_FLOOR_MS:.0f}ms or more",
        sql=REPLICA_STATUS_SQL,
        predicate=lambda rows: _worst_lag(rows) < READER_LAG_FLOOR_MS,
        remedy=(
            "A reader is lagging far enough to be a plausible explanation on its own, so "
            "this lane is no longer isolated from the reader-staleness mechanism. Let the "
            "cluster settle, or reset."
        ),
        observed=lambda rows: (
            f"worst reader lag {_worst_lag(rows):.0f}ms against a {READER_LAG_FLOOR_MS:.0f}ms floor"
        ),
    )


def _worst_lag(rows: Rows) -> float:
    """Worst reader lag from an ``aurora_replica_status()`` result set.

    The writer's own row is excluded: its lag is NULL and a writer is not behind itself.
    """
    lags = [
        float(row["replica_lag_in_msec"])
        for row in rows
        if row.get("session_id") != WRITER_SESSION_ID and row.get("replica_lag_in_msec") is not None
    ]
    return max(lags) if lags else 0.0


def churn_rows(profile: ScaleProfile) -> int:
    return max(1, profile.total_status_events // CHURN_DIVISOR)


class HolderKind(StrEnum):
    """What is holding the horizon, because the bounded action depends on it.

    Deriving this rather than assuming a backend is the point. ``pg_terminate_backend``
    resolves exactly one of these, and a lane that reached for it regardless would teach
    that vacuum problems are solved by killing things.
    """

    #: A backend sitting in an open transaction. Ending it releases the snapshot.
    IDLE_BACKEND = "idle-in-transaction-backend"
    #: A backend running a long query. Cancelling the query may be enough, and ending it
    #: aborts work that is genuinely in progress.
    ACTIVE_BACKEND = "active-backend"
    #: A two-phase transaction. There is no backend to end; it is resolved with
    #: ``COMMIT PREPARED`` or ``ROLLBACK PREPARED``, and that is somebody's decision.
    PREPARED_TRANSACTION = "prepared-transaction"
    #: A replication slot. No backend, no transaction. Resolved by advancing or dropping
    #: the slot, which affects a downstream consumer nobody in this lab can speak for.
    REPLICATION_SLOT = "replication-slot"


#: Which kinds this lane will propose an action for, and what that action is. A kind that
#: is absent is reported rather than acted on.
RESOLVABLE_KINDS: frozenset[HolderKind] = frozenset({HolderKind.IDLE_BACKEND})


# ---------------------------------------------------------------------------
# The horizon census
# ---------------------------------------------------------------------------

#: Every backend holding a snapshot, oldest first. ``age(xid)`` counts transactions since
#: that id, so a larger age is an older snapshot.
#:
#: ``backend_xmin`` and nothing else. ``catalog_xmin`` is not a column of
#: ``pg_stat_activity`` at all - it belongs to replication slots, where the query below
#: reports it as the anti-pattern it is here. Reaching for it to explain a bloated *user*
#: relation produces a story the tuple counts refuse to support, and the two horizons are
#: genuinely different: one bounds cleanup of the system catalogs, the other bounds
#: cleanup of user rows.
BACKEND_HORIZON_SQL = """
    SELECT a.pid,
           a.application_name,
           a.backend_xmin::text AS backend_xmin,
           age(a.backend_xmin) AS xmin_age,
           a.state,
           a.datname,
           a.usename,
           current_database() AS this_database,
           current_user AS this_role,
           (now() - a.xact_start)::text AS xact_age
      FROM pg_stat_activity a
     WHERE a.backend_xmin IS NOT NULL
       AND a.pid <> pg_backend_pid()
     ORDER BY age(a.backend_xmin) DESC
""".strip()

#: The other two things that can hold a horizon and are not backends. Queried so the
#: derivation can say "the oldest holder is not something I can end", which is the honest
#: answer when it is true.
#: ``catalog_xmin`` appears here, on the slot, and only as a reported anti-pattern. A slot
#: can pin the catalog horizon while pinning nothing that matters for
#: ``order_status_history``, so a diagnosis built on it would explain the wrong bloat.
#: ``xmin`` is the column that bounds cleanup of user rows.
NON_BACKEND_HORIZON_SQL = """
    SELECT 'prepared-transaction' AS kind,
           gid AS identity,
           transaction::text AS holder_xmin,
           age(transaction) AS xmin_age,
           NULL::text AS catalog_xmin_anti_pattern
      FROM pg_prepared_xacts
    UNION ALL
    SELECT 'replication-slot' AS kind,
           slot_name AS identity,
           xmin::text AS holder_xmin,
           age(xmin) AS xmin_age,
           catalog_xmin::text AS catalog_xmin_anti_pattern
      FROM pg_replication_slots
     WHERE xmin IS NOT NULL
    ORDER BY xmin_age DESC
""".strip()

VACUUM_STATS_SQL = f"""
    SELECT n_live_tup,
           n_dead_tup,
           vacuum_count,
           autovacuum_count,
           last_vacuum::text AS last_vacuum,
           last_autovacuum::text AS last_autovacuum,
           (SELECT count(*) FROM {CHURN_RELATION} WHERE note = '{CHURN_NOTE}') AS churned_rows
      FROM pg_stat_user_tables
     WHERE schemaname = '{SCHEMA}' AND relname = 'order_status_history'
""".strip()


@dataclass(frozen=True)
class Holder:
    """One thing holding the vacuum horizon, with the kind that decides the action."""

    kind: HolderKind
    #: The semantic identity an approval carries: a session role, a prepared-transaction
    #: gid, a slot name. Never a pid.
    identity: str
    #: The snapshot it is pinning. This is what an approval is really about, and what
    #: `verify` re-reads: the same pid with a different xmin is a different situation.
    holder_xmin: str
    xmin_age: int
    #: Present only for backends, and reported rather than carried in an approval.
    pid: int | None = None
    row: dict[str, Any] = field(default_factory=dict)

    @property
    def resolvable(self) -> bool:
        return self.kind in RESOLVABLE_KINDS


@dataclass
class HorizonCensus:
    """Every holder on the cluster, oldest first, backends and non-backends together."""

    holders: list[Holder]
    taken_at: float = field(default_factory=time.monotonic)

    @property
    def age(self) -> float:
        return time.monotonic() - self.taken_at

    @property
    def oldest(self) -> Holder | None:
        return self.holders[0] if self.holders else None

    def owned(self) -> list[Holder]:
        """Holders this scenario opened, which is the only set it may act on."""
        return [
            holder
            for holder in self.holders
            if holder.pid is not None
            and ownership.owns(holder.row.get("application_name"), SCENARIO)
        ]

    def by_role(self, role: str) -> Holder | None:
        for holder in self.owned():
            identity = ownership.parse(holder.row.get("application_name"))
            if identity is not None and identity.role == role:
                return holder
        return None

    def older_than(self, holder: Holder) -> list[Holder]:
        """Anything pinning an older snapshot than this holder.

        The question readiness asks. If something older exists, resolving this holder
        advances nothing and the participant would be graded on a fix that could not work.
        """
        return [other for other in self.holders if other.xmin_age > holder.xmin_age]


def _kind_of(row: dict) -> HolderKind:
    state = str(row.get("state") or "")
    return (
        HolderKind.IDLE_BACKEND
        if state.startswith("idle in transaction")
        else (HolderKind.ACTIVE_BACKEND)
    )


def take_horizon_census(runner: StatementRunner) -> HorizonCensus:
    """Read every holder, backends and non-backends, into one ordering by age."""
    holders: list[Holder] = []
    for row in runner.execute(BACKEND_HORIZON_SQL):
        identity = ownership.parse(row.get("application_name"))
        holders.append(
            Holder(
                kind=_kind_of(row),
                # A role when the session is ours, otherwise something that is obviously
                # not an identity this scenario can approve.
                identity=identity.role if identity is not None else f"pid:{row['pid']}",
                holder_xmin=str(row["backend_xmin"]),
                xmin_age=int(row["xmin_age"] or 0),
                pid=int(row["pid"]),
                row=dict(row),
            )
        )
    for row in runner.execute(NON_BACKEND_HORIZON_SQL):
        holders.append(
            Holder(
                kind=HolderKind(str(row["kind"])),
                identity=str(row["identity"]),
                holder_xmin=str(row["holder_xmin"]),
                xmin_age=int(row["xmin_age"] or 0),
                pid=None,
                row=dict(row),
            )
        )
    # Oldest first, and deterministic when two holders report the same age. `age(xid)` is
    # an integer count of transactions, so two snapshots taken close together can round to
    # the same value even though their xmins differ - measured at a 4-transaction gap
    # between this lane's two holders. Ties broken on the xmin itself and then on identity,
    # so `oldest` never depends on the order the catalog happened to return rows in.
    holders.sort(key=lambda h: (-h.xmin_age, _xmin_key(h), h.identity))
    return HorizonCensus(holders=holders)


def _xmin_key(holder: Holder) -> int:
    """The raw xmin as an integer, for deterministic tie-breaking. Lower is older."""
    try:
        return int(holder.holder_xmin)
    except (TypeError, ValueError):
        return 0


def _stats(runner: StatementRunner) -> dict[str, Any]:
    rows: Rows = runner.execute(VACUUM_STATS_SQL)
    return dict(rows[0]) if rows else {}


#: How long to wait for the statistics collector to reflect the churn.
#:
#: Necessary, and this is the second time this lane has had to be told that a number from
#: the collector is not a fact about the heap. In PostgreSQL 15 and later statistics live in
#: shared memory and a backend flushes its counters on an interval of about a second, so a
#: read taken immediately after a 40,000-row UPDATE can legitimately report zero dead
#: tuples. Measured: one cycle in three did exactly that, and the experiment then compared
#: "0 before" against "40,000 after" and concluded the mechanism was inverted.
#:
#: Waiting is a measurement fix, not a weaker assertion. If the counter never reflects the
#: churn the lane is genuinely not ready and says so.
STATS_SETTLE_DEADLINE_S = 15.0
STATS_SETTLE_INTERVAL_S = 0.5


def _stats_reflecting_churn(runner: StatementRunner, at_least: int) -> dict[str, Any]:
    """Read the tuple statistics once they describe the churn that just happened.

    Polls rather than sleeping a fixed amount, so a fast cluster is not penalised and a slow
    one is not raced. Returns the last reading either way: the caller's assertion is what
    decides whether it was good enough, and a silent fallback would hide the failure.
    """
    deadline = time.monotonic() + STATS_SETTLE_DEADLINE_S
    stats = _stats(runner)
    while int(stats.get("n_dead_tup") or 0) < at_least and time.monotonic() < deadline:
        time.sleep(STATS_SETTLE_INTERVAL_S)
        runner.execute(f"ANALYZE {CHURN_RELATION}")
        stats = _stats(runner)
    return stats


# ---------------------------------------------------------------------------
# Injection
# ---------------------------------------------------------------------------


@dataclass
class HorizonEvidence:
    """Everything the injection measured, in the order it measured it.

    The three tuple readings are the causal proof and they only mean anything as a
    sequence: dead tuples appear, a VACUUM while the holder is held leaves them, and a
    VACUUM after remediation takes them. Any one of the three on its own is unremarkable.
    """

    holder: Holder
    churned_rows: int
    dead_before_churn: int
    dead_after_churn: int
    #: After a VACUUM that ran *while the holder was held*. This is the experiment.
    dead_after_held_vacuum: int
    vacuum_count_before: int
    vacuum_count_after_held: int
    timings: dict[str, float] = field(default_factory=dict)

    @property
    def vacuum_actually_ran(self) -> bool:
        """The VACUUM was issued and PostgreSQL counted it.

        Without this the retention assertion is satisfied by a VACUUM that never happened,
        which is the most boring possible way to pass.
        """
        return self.vacuum_count_after_held > self.vacuum_count_before

    @property
    def retained_fraction(self) -> float:
        if self.dead_after_churn <= 0:
            return 0.0
        return self.dead_after_held_vacuum / self.dead_after_churn

    @property
    def cleanup_is_constrained(self) -> bool:
        return (
            self.vacuum_actually_ran
            and self.dead_after_churn >= MIN_DEAD_TUPLES
            and self.retained_fraction >= CONSTRAINED_RETENTION
        )

    def facts(self) -> dict[str, Any]:
        return {
            "holder_kind": str(self.holder.kind),
            "holder_identity": self.holder.identity,
            "holder_pid": self.holder.pid,
            "backend_xmin": self.holder.holder_xmin,
            "xmin_age": self.holder.xmin_age,
            "churned_rows": self.churned_rows,
            "dead_before_churn": self.dead_before_churn,
            "dead_after_churn": self.dead_after_churn,
            "dead_after_vacuum_while_held": self.dead_after_held_vacuum,
            "retained_fraction": round(self.retained_fraction, 3),
            "vacuum_ran_while_held": self.vacuum_actually_ran,
        }


def build_holder_pool(profile: ScaleProfile) -> SessionPool:
    """One session pinning a snapshot that sees the rows about to be churned.

    REPEATABLE READ and a read of the churn window, in that order, is the whole
    requirement. The isolation level makes the snapshot last for the transaction rather
    than the statement, and the read is what takes it - so the rows are live *as of* this
    snapshot and the update that follows cannot be cleaned up while it lives.

    Get that order wrong - churn first, then snapshot - and the mechanism silently does not
    exist: the new dead tuples were never visible to this snapshot, so VACUUM is free to
    reclaim them and the incident evaporates with every assertion still passing except the
    one that runs the experiment.
    """
    pool = SessionPool(SCENARIO)
    pool.add(
        ownership.ROLE_HORIZON_HOLDER,
        isolation="REPEATABLE READ",
        setup=[f"SELECT count(*) FROM {CHURN_RELATION} WHERE status_id <= {churn_rows(profile)}"],
    )
    return pool


def build_recent_reader(pool: SessionPool, profile: ScaleProfile) -> None:
    """A second snapshot holder, younger than the first and not the constraint.

    Added because without it this lane is not the exercise it claims to be. With exactly
    one backend pinning a snapshot, "identify the horizon holder" is answered by whichever
    holder you can see, and a contract that picks any non-null ``backend_xmin`` scores full
    marks. Measured on an idle cluster: two cycles in three had no other holder at all, so
    the refusal path silently degenerated into the success path.

    This session is doing legitimate work. Its snapshot is newer, so ending it frees
    nothing, and it is deliberately not in ``TERMINABLE_ROLES``.
    """
    pool.add(
        ownership.ROLE_RECENT_READER,
        isolation="REPEATABLE READ",
        setup=[f"SELECT count(*) FROM {CHURN_RELATION} WHERE status_id <= {churn_rows(profile)}"],
    )


def inject(runner: StatementRunner, variant: str = "A") -> Injection:
    """Lane A pins a snapshot and churns behind it; lane B stalls a counter row."""
    if variant == "B":
        pool, contention = inject_contention(runner)
        return Injection(
            scenario=SCENARIO,
            variant=variant,
            release=pool.stop,
            sessions=pool.sessions,
            notes={
                "mechanism": MECHANISM_B,
                "contention": contention,
                **contention.facts(),
            },
        )
    if variant == "D":
        injection, _evidence = inject_compound(runner)
        return injection
    if variant == "C":
        probe, pressure, series = inject_staleness(runner)

        def release() -> None:
            pressure.stop()
            probe.close()

        return Injection(
            scenario=SCENARIO,
            variant=variant,
            release=release,
            sessions=[],
            notes={
                "mechanism": MECHANISM_C,
                "series": series,
                **series.facts(),
                **pressure.facts(),
            },
        )
    if variant != "A":
        raise RefusedError(f"{SCENARIO} has no variant {variant!r}")

    profile = get_profile(_profile_name(runner))
    window = churn_rows(profile)
    timings: dict[str, float] = {}

    def timed(name: str, sql: str) -> None:
        at = time.monotonic()
        runner.execute(sql)
        timings[name] = time.monotonic() - at

    # A clean-ish starting point. Not asserted to be zero: the collector's count is
    # approximate and a concurrent autovacuum moves it, so what matters is the delta.
    timed("baseline_vacuum", f"VACUUM {CHURN_RELATION}")
    timed("baseline_analyze", f"ANALYZE {CHURN_RELATION}")
    before = _stats(runner)

    pool = build_holder_pool(profile)
    sessions = pool.start()
    try:
        held = sessions[0]
        del held
        # Churn *after* the snapshot exists. See build_holder_pool for why the order is
        # the mechanism rather than a detail.
        timed(
            "churn",
            f"UPDATE {CHURN_RELATION} SET note = '{CHURN_NOTE}' WHERE status_id <= {window}",
        )
        # After the churn, so this snapshot genuinely postdates the dead tuples and could
        # not be what is retaining them.
        build_recent_reader(pool, profile)
        pool.holders[-1].start()
        timed("churn_analyze", f"ANALYZE {CHURN_RELATION}")
        # Wait for the collector to catch up before running the experiment. Comparing a
        # not-yet-flushed "before" against a flushed "after" inverts the result.
        at = time.monotonic()
        after_churn = _stats_reflecting_churn(runner, max(MIN_DEAD_TUPLES, window // 2))
        timings["stats_settle"] = time.monotonic() - at

        # The experiment. A VACUUM that runs, is counted, and reclaims nothing is the
        # difference between "a backend has an xmin" and "cleanup of this relation is
        # actually constrained".
        timed("vacuum_while_held", f"VACUUM {CHURN_RELATION}")
        timed("held_analyze", f"ANALYZE {CHURN_RELATION}")
        after_held = _stats(runner)

        census = take_horizon_census(runner)
        holder = census.by_role(ownership.ROLE_HORIZON_HOLDER)
        if holder is None:
            raise RefusedError(
                "the horizon holder is not visible in pg_stat_activity with a backend_xmin "
                "immediately after being started, so there is no incident to grade"
            )
        evidence = HorizonEvidence(
            holder=holder,
            churned_rows=int(after_churn.get("churned_rows") or 0),
            dead_before_churn=int(before.get("n_dead_tup") or 0),
            dead_after_churn=int(after_churn.get("n_dead_tup") or 0),
            dead_after_held_vacuum=int(after_held.get("n_dead_tup") or 0),
            vacuum_count_before=int(after_churn.get("vacuum_count") or 0),
            vacuum_count_after_held=int(after_held.get("vacuum_count") or 0),
            timings=timings,
        )
    except Exception:
        # A half-injected lane leaves a snapshot pinned and tens of thousands of dead
        # tuples nothing will collect, which wedges the next cycle's baseline.
        pool.stop()
        raise

    return Injection(
        scenario=SCENARIO,
        variant=variant,
        release=pool.stop,
        sessions=pool.sessions,
        notes={"mechanism": MECHANISM_A, "evidence": evidence, **evidence.facts()},
    )


def _profile_name(runner: StatementRunner) -> str:
    """Which profile this cluster carries, asked rather than assumed.

    The churn window is sized against the relation, and sizing it against the wrong population
    would either miss the autovacuum threshold or overshoot it.

    Discriminates on ``orders`` rather than on the status relation, and that is a correctness
    fix rather than a preference. This used to count ``order_status_history``, which works for
    any lane that only *updates* rows - and the reader lane appends one status row per probe, so
    mid-cycle the count read 1,400,027 against a profile expecting 1,400,000 and every call
    refused with "matches no scale profile". ``orders`` is the table the profile's scale is
    named for and no lane changes its cardinality: the restore updates the active cohort's
    columns and nothing inserts or deletes.
    """
    rows: Rows = runner.execute(f"SELECT count(*) AS n FROM {SCHEMA}.orders")
    if not rows:
        raise RefusedError(
            f"{SCHEMA}.orders returned no count, so the population is unknown. Provision or "
            "reset before injecting."
        )
    total = int(next(iter(rows[0].values())) or 0)
    for name in ("workshop", "rehearsal", "stress", "dev"):
        if get_profile(name).total_orders == total:
            return name
    raise RefusedError(
        f"{SCHEMA}.orders holds {total} rows, which matches no scale profile. Provision or "
        "reset before injecting."
    )


# ---------------------------------------------------------------------------
# Readiness
# ---------------------------------------------------------------------------


def _recorded(name: str, description: str, predicate, remedy: str, observed: str) -> ReadinessCheck:
    """An assertion over what the injection measured. See ``midweek`` for the rationale."""
    return ReadinessCheck(
        name=name,
        description=description,
        sql="",
        predicate=lambda _rows: predicate(),
        remedy=remedy,
        observed=lambda _rows: observed,
    )


def readiness_checks(
    variant: str = "A", injection: Injection | None = None
) -> list[ReadinessCheck]:
    """Lane A's eight assertions, or lane B's eleven.

    Both lanes share the shape: mostly live probes, plus a couple over a measurement the
    injection took that cannot be recovered afterwards.
    """
    if variant == "D":
        return _variant_d_checks(injection)
    if variant == "C":
        return _variant_c_checks(injection)
    if variant == "B":
        return _variant_b_checks(injection)
    return _variant_a_checks(variant, injection)


def _variant_a_checks(
    variant: str = "A", injection: Injection | None = None
) -> list[ReadinessCheck]:
    """Six assertions, and the fifth is the one that does the real work.

    A non-null ``backend_xmin`` is everywhere and almost always harmless, so four of these
    would pass on a perfectly healthy cluster. What makes this an incident is that a VACUUM
    of *this relation* could not reclaim, which is measured rather than inferred.
    """
    del variant
    evidence: HorizonEvidence | None = (
        (injection.notes or {}).get("evidence") if injection else None
    )

    checks: list[ReadinessCheck] = [
        ReadinessCheck(
            name="horizon-holder-present",
            description="a tagged horizon-holder backend is connected",
            sql=(
                "SELECT count(*) AS n FROM pg_stat_activity "
                f"WHERE application_name = '{ownership.tag(SCENARIO, ownership.ROLE_HORIZON_HOLDER)}'"
            ),
            predicate=lambda rows: _int(rows) >= 1,
            remedy="Re-inject: the horizon holder did not connect.",
            observed=lambda rows: f"{_int(rows)} holder session(s)",
        ),
        ReadinessCheck(
            name="holder-pins-a-snapshot",
            description="the holder's backend_xmin is not null",
            sql=(
                "SELECT count(*) AS n FROM pg_stat_activity "
                f"WHERE application_name = "
                f"'{ownership.tag(SCENARIO, ownership.ROLE_HORIZON_HOLDER)}' "
                "AND backend_xmin IS NOT NULL"
            ),
            predicate=lambda rows: _int(rows) >= 1,
            remedy=(
                "The holder is connected but pins no snapshot, which means its transaction "
                "took none - the isolation level or the opening read is wrong. Re-inject."
            ),
            observed=lambda rows: f"{_int(rows)} holder(s) with a backend_xmin",
        ),
        ReadinessCheck(
            name="churn-is-real",
            description=f"the churn left at least {MIN_DEAD_TUPLES} dead tuples behind",
            sql=VACUUM_STATS_SQL,
            predicate=lambda rows: (
                bool(rows)
                and int(rows[0]["n_dead_tup"] or 0) >= MIN_DEAD_TUPLES
                and int(rows[0]["churned_rows"] or 0) > 0
            ),
            remedy=(
                "There is no churn for the snapshot to retain, so the holder is harmless. "
                "Re-inject: an idle transaction on a table nobody is writing to is not an "
                "incident."
            ),
            observed=lambda rows: (
                f"{rows[0]['n_dead_tup']} dead tuples, {rows[0]['churned_rows']} rows carrying "
                f"the churn note"
                if rows
                else "no statistics row"
            ),
        ),
        # Restored after a bulk edit deleted it. The live suite still passed 22/22 without
        # it, because a deleted assertion cannot fail - which is why the positive-control
        # table in the tests also asserts that every control it names still exists.
        _reader_lag_below_floor(),
    ]

    if evidence is None:
        checks.append(
            _recorded(
                name="constrained-cleanup-measured",
                description="the injection ran a VACUUM while the holder was held",
                predicate=lambda: False,
                remedy=(
                    "Readiness was asked about this lane without the injection that runs the "
                    "experiment. Whether cleanup is actually constrained cannot be recovered "
                    "afterwards - once the holder is released a VACUUM succeeds. Re-inject."
                ),
                observed="no experiment was supplied",
            )
        )
        return checks

    checks.append(
        ReadinessCheck(
            name="holder-is-the-oldest-backend-xmin",
            description="the oldest snapshot on the cluster is the workshop's holder",
            sql=BACKEND_HORIZON_SQL,
            predicate=_oldest_is_ours,
            remedy=(
                "Something older than the workshop's holder is pinning the horizon, so "
                "resolving the holder would advance nothing and a participant would be graded "
                "on a fix that could not work. Find the older holder first."
            ),
            observed=_oldest_description,
        )
    )
    checks.append(
        ReadinessCheck(
            name="no-other-owned-holder-is-older",
            description="no other scenario-owned session pins an older snapshot",
            sql=BACKEND_HORIZON_SQL,
            predicate=lambda rows: _owned_older_than_holder(rows) == [],
            remedy=(
                "Another workshop session - a leftover from a previous lane or a compound run "
                "- pins an older snapshot. This is the isolated lane, so that is residue: "
                "reset before injecting."
            ),
            observed=lambda rows: (
                "no other owned holder is older"
                if not _owned_older_than_holder(rows)
                else f"older owned holders: {_owned_older_than_holder(rows)}"
            ),
        )
    )
    checks.append(
        ReadinessCheck(
            name="no-non-backend-holder-is-older",
            description="no prepared transaction or replication slot pins an older snapshot",
            sql=NON_BACKEND_HORIZON_SQL,
            predicate=lambda rows: all(
                int(row["xmin_age"] or 0) <= evidence.holder.xmin_age for row in rows
            ),
            remedy=(
                "A prepared transaction or a replication slot is holding the horizon further "
                "back than the workshop's session. Terminating a backend would not move it, "
                "which is exactly the diagnosis this lane must not teach by accident."
            ),
            observed=lambda rows: (
                "no non-backend holder"
                if not rows
                else "; ".join(
                    f"{row['kind']} {row['identity']} xmin {row['holder_xmin']} age {row['xmin_age']}"
                    for row in rows
                )
            ),
        )
    )
    checks.append(
        ReadinessCheck(
            name="two-distinct-owned-snapshots",
            description="the holder's snapshot is strictly older than the recent reader's",
            sql=BACKEND_HORIZON_SQL,
            predicate=_holder_strictly_older_than_reader,
            remedy=(
                "The two owned holders do not pin distinct, ordered snapshots, so "
                "'identify the horizon holder' has no unique answer and a contract that "
                "picked either would score the same. The usual cause is starting the recent "
                "reader before the churn, which leaves nothing committed between the two "
                "snapshots. Re-inject."
            ),
            observed=_owned_snapshot_description,
        )
    )
    checks.append(
        _recorded(
            name="cleanup-is-constrained",
            description="a VACUUM ran while the holder was held and reclaimed nothing",
            predicate=lambda: evidence.cleanup_is_constrained,
            remedy=(
                "A VACUUM issued while the holder was held *did* reclaim, so this snapshot is "
                "not retaining anything and the incident does not exist. The usual cause is "
                "ordering: the churn has to happen after the snapshot is taken, or the dead "
                "tuples were never visible to it. Re-inject."
            ),
            observed=(
                f"vacuum ran={evidence.vacuum_actually_ran}, dead tuples "
                f"{evidence.dead_after_churn} -> {evidence.dead_after_held_vacuum} "
                f"({evidence.retained_fraction:.0%} retained, floor "
                f"{CONSTRAINED_RETENTION:.0%})"
            ),
        )
    )
    return checks


def _int(rows: Rows, default: int = 0) -> int:
    if not rows:
        return default
    value = next(iter(rows[0].values()), default)
    return int(value) if value is not None else default


def _oldest_is_ours(rows: Rows) -> bool:
    """Is the oldest snapshot on the cluster the one this scenario is holding?

    Read off the live rows rather than the injection's reading, because something else may
    have opened an older transaction since. The comparison is on ``backend_xmin`` age, so
    a holder that merely *looks* old by wall clock does not qualify.
    """
    if not rows:
        return False
    oldest = max(rows, key=lambda row: int(row["xmin_age"] or 0))
    return ownership.owns(oldest.get("application_name"), SCENARIO)


def _oldest_description(rows: Rows) -> str:
    if not rows:
        return "no backend pins a snapshot"
    oldest = max(rows, key=lambda row: int(row["xmin_age"] or 0))
    return (
        f"oldest is pid {oldest['pid']} ({oldest.get('application_name') or 'untagged'}) "
        f"at xmin {oldest['backend_xmin']}, age {oldest['xmin_age']}"
    )


def _owned_older_than_holder(rows: Rows) -> list[str]:
    """Scenario-owned holders pinning an older snapshot than the horizon-holder role.

    Names the *roles*, so the failure reads as "the friday lane left a session behind"
    rather than as a pid a reader has to go and look up.
    """
    holder_tag = ownership.tag(SCENARIO, ownership.ROLE_HORIZON_HOLDER)
    ours = [row for row in rows if row.get("application_name") == holder_tag]
    if not ours:
        return []
    holder_age = max(int(row["xmin_age"] or 0) for row in ours)
    older: list[str] = []
    for row in rows:
        name = row.get("application_name")
        if name == holder_tag or not ownership.parse(name):
            continue
        if int(row["xmin_age"] or 0) > holder_age:
            older.append(f"{name} (pid {row['pid']}, age {row['xmin_age']})")
    return older


# ---------------------------------------------------------------------------
# Observation
# ---------------------------------------------------------------------------


def _observe_horizon(runner: StatementRunner, variant: str = "A") -> EvidenceBundle:
    """The four planes this lane can actually reach, kept apart.

    Session state and tuple statistics are both catalog probes but they answer different
    questions, and the diagnosis needs both: the holder explains *why* cleanup is blocked
    and the tuple counts establish *that* it is. Either alone is a guess.
    """
    del variant
    bundle = EvidenceBundle(SCENARIO)
    census = take_horizon_census(runner)
    stats = _stats(runner)

    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant="A",
            mechanism=MECHANISM_A,
            source=EvidenceSource.CATALOG_PROBE,
            identity="horizon-holders",
            facts={
                "holders": [
                    {
                        "kind": str(holder.kind),
                        "identity": holder.identity,
                        "pid": holder.pid,
                        "backend_xmin": holder.holder_xmin,
                        "xmin_age": holder.xmin_age,
                        "scenario_owned": holder in census.owned(),
                        "resolvable": holder.resolvable,
                    }
                    for holder in census.holders
                ],
                "oldest_is_scenario_owned": bool(
                    census.oldest is not None and census.oldest in census.owned()
                ),
            },
            max_age_seconds=30.0,
            raw_ref="pg_stat_activity.backend_xmin, pg_prepared_xacts, pg_replication_slots",
        )
    )
    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant="A",
            mechanism=MECHANISM_A,
            source=EvidenceSource.CATALOG_PROBE,
            identity="tuple-statistics",
            facts={
                "relation": CHURN_RELATION,
                "n_live_tup": stats.get("n_live_tup"),
                "n_dead_tup": stats.get("n_dead_tup"),
                "vacuum_count": stats.get("vacuum_count"),
                "autovacuum_count": stats.get("autovacuum_count"),
                "last_vacuum": stats.get("last_vacuum"),
                "last_autovacuum": stats.get("last_autovacuum"),
                "churned_rows": stats.get("churned_rows"),
                # Said out loud in the evidence, because a participant reading a precise
                # number will otherwise treat it as one.
                "note": (
                    "n_dead_tup is the statistics collector's estimate, not a tuple census. "
                    "The invariant is the before/while-held/after relationship, not any one "
                    "of these values."
                ),
            },
            max_age_seconds=30.0,
            raw_ref="pg_stat_user_tables",
        )
    )
    return bundle


# ---------------------------------------------------------------------------
# The authority boundary, with the action derived from the holder's kind
# ---------------------------------------------------------------------------

#: What this lane would do about each kind of holder. Absent means "nothing this lane may
#: do", which is a real answer rather than a gap.
KIND_ACTIONS: dict[HolderKind, tuple[ActionTier, str]] = {
    HolderKind.IDLE_BACKEND: (
        ActionTier.DESTRUCTIVE,
        "end the idle transaction holding the snapshot, releasing the horizon",
    ),
}

#: Why each other kind is not acted on here. Reported to a participant so the boundary is
#: visible rather than implied by silence.
KIND_REFUSALS: dict[HolderKind, str] = {
    HolderKind.ACTIVE_BACKEND: (
        "running a statement: ending it aborts work in progress, and cancelling the query "
        "does not release a snapshot the transaction still holds"
    ),
    HolderKind.PREPARED_TRANSACTION: (
        "a two-phase transaction with no backend to end; it needs COMMIT PREPARED or "
        "ROLLBACK PREPARED, which is the owning application's decision"
    ),
    HolderKind.REPLICATION_SLOT: (
        "a replication slot with no backend and no transaction; advancing or dropping it "
        "affects a downstream consumer nobody in this lab can speak for"
    ),
}


def _propose_horizon(runner: StatementRunner, variant: str = "A") -> ProposedAction | None:
    """Derive the action from the *kind* of the holder, not from the shape of the problem.

    Friday's remediation worked well, which is the reason to be careful here: reaching for
    ``pg_terminate_backend`` because a vacuum problem is a session problem often enough
    would teach that vacuum problems are solved by ending things. Two of the four kinds
    this lane can observe have no backend at all.

    Returns ``None`` when the oldest holder is not something this lane may resolve. That is
    the correct answer and the participant sees why.
    """
    del variant
    census = take_horizon_census(runner)
    oldest = census.oldest
    if oldest is None:
        return None

    refusals = {
        holder.identity: KIND_REFUSALS.get(holder.kind, f"{holder.kind}: not the oldest holder")
        for holder in census.holders
        if holder is not oldest
    }

    if oldest.kind not in KIND_ACTIONS:
        # Named rather than swallowed: an un-actionable oldest holder is a finding.
        refusals[oldest.identity] = KIND_REFUSALS.get(
            oldest.kind, f"{oldest.kind}: no bounded action defined"
        )
        return None
    if not ownership.owns(oldest.row.get("application_name"), SCENARIO):
        return None

    tier, description = KIND_ACTIONS[oldest.kind]
    return ProposedAction(
        scenario=SCENARIO,
        variant="A",
        tier=tier,
        summary=(
            f"{description}: {oldest.identity} pins backend_xmin {oldest.holder_xmin} "
            f"(age {oldest.xmin_age}), the oldest snapshot on the cluster"
        ),
        targets=(oldest.identity,),
        statements=(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            f"WHERE application_name = '{ownership.tag(SCENARIO, oldest.identity)}'",
        ),
        rationale={
            oldest.identity: (
                f"{oldest.kind}: holds the oldest backend_xmin, and a VACUUM of "
                f"{CHURN_RELATION} issued while it was held reclaimed nothing"
            )
        },
        refusals=refusals,
        evidence=census,
    )


def _verify_horizon(runner: StatementRunner, approved: ApprovedAction) -> Holder:
    """Prove the approved identity still holds the horizon, or refuse.

    The preflight that matters is the last one. An approval is attached to a *verified
    state*, not permanently to an identifier: a session may have rolled back and opened a
    fresh transaction under the same role and the same pid, and that is a different
    snapshot with a different ``backend_xmin``. Ending it would be ending something nobody
    assessed, and the horizon it was supposed to release may not be the horizon it holds.

    So:

        1.  something was approved
        2.  the approval equals the proposal
        3.  the observation is not stale
        4.  the identity is a role this scenario defines
        5.  a session holds that role now             resolution, not recall
        6.  the scenario, database and connected role all match
        7.  its kind is one this lane may resolve
        8.  it still pins the *same* backend_xmin the proposal recorded
        9.  it is still the oldest holder on the cluster
        10. policy allows the action for that kind

    (8) and (9) are the pair that make this lane's approval mean something. (8) catches a
    transaction that restarted; (9) catches something older appearing in between, which
    would make the action correct and useless at the same time.
    """
    if not approved.approved:
        raise RefusedError("no approved targets: nothing to execute")
    if not approved.matches_proposal:
        raise RefusedError(
            f"the approved set {sorted(approved.approved)} is not the proposed set "
            f"{sorted(approved.proposed.targets)}. On a live cluster several backends carry a "
            "non-null backend_xmin and almost none of them are the problem, so approving a "
            "different one is the mistake this lane exists to catch."
        )

    proposed_census: HorizonCensus = approved.proposed.evidence
    if proposed_census.age > HORIZON_MAX_AGE_S:
        raise RefusedError(
            f"the horizon census this approval rests on is {proposed_census.age:.0f}s old, past "
            f"the {HORIZON_MAX_AGE_S:.0f}s requirement. Re-derive and seek a new approval."
        )
    identity = approved.approved[0]
    if identity not in ownership.KNOWN_ROLES:
        raise RefusedError(f"{identity!r} is not a role this scenario defines")
    recorded = next((h for h in proposed_census.holders if h.identity == identity), None)
    if recorded is None:
        raise RefusedError(f"{identity!r} was not in the proposal's census")

    fresh = take_horizon_census(runner)
    holder = fresh.by_role(identity)
    if holder is None:
        raise RefusedError(
            f"no session holds role {identity!r} in the current horizon census: it is gone, or "
            "it no longer pins a snapshot"
        )
    row = holder.row
    if not ownership.owns(row.get("application_name"), SCENARIO):
        raise RefusedError(f"the session holding {identity!r} does not belong to {SCENARIO!r}")
    if row.get("datname") != row.get("this_database"):
        raise RefusedError(
            f"{identity} (pid {holder.pid}) is on database {row.get('datname')!r}, not the "
            f"workshop database {row.get('this_database')!r}"
        )
    if row.get("usename") != row.get("this_role"):
        raise RefusedError(
            f"{identity} (pid {holder.pid}) is connected as {row.get('usename')!r}, not the "
            f"workshop role {row.get('this_role')!r}"
        )
    if holder.kind not in KIND_ACTIONS:
        raise RefusedError(
            f"{identity} is now {holder.kind}, which this lane has no bounded action for: "
            f"{KIND_REFUSALS.get(holder.kind, 'no action defined')}"
        )
    if holder.holder_xmin != recorded.holder_xmin:
        raise RefusedError(
            f"{identity} now pins backend_xmin {holder.holder_xmin}, not the "
            f"{recorded.holder_xmin} this approval was given for: the transaction restarted, so "
            "this is a snapshot nobody assessed. Re-derive the holder."
        )
    older = fresh.older_than(holder)
    if older:
        raise RefusedError(
            f"{identity} is no longer the oldest holder - "
            + "; ".join(f"{h.kind} {h.identity} age {h.xmin_age}" for h in older)
            + ". Ending it would be correct and useless at the same time: the horizon would "
            "not advance."
        )
    if holder.kind not in RESOLVABLE_KINDS:
        raise RefusedError(f"policy refuses {holder.kind}: not resolvable by this lane")
    return holder


def _execute_horizon(runner: StatementRunner, approved: ApprovedAction) -> ExecutionResult:
    """Verify, release the holder, then prove the horizon actually advanced.

    Re-observing is not decoration. The whole claim of this lane is that cleanup was
    constrained and is not any more, and the only way to establish the second half is to
    run a VACUUM afterwards and watch the tuples go. A result that said "the backend was
    terminated" would be true and would prove nothing.
    """
    holder = _verify_horizon(runner, approved)
    window = churn_rows(get_profile(_profile_name(runner)))
    before = _stats(runner)

    at = time.monotonic()
    ended = runner.execute(
        f"""SELECT pid, pg_terminate_backend(pid) AS ended
              FROM pg_stat_activity
             WHERE pid = {holder.pid}
               AND application_name = '{ownership.tag(SCENARIO, holder.identity)}'
               AND application_name LIKE '{ownership.scenario_pattern(SCENARIO)}'
               AND pid <> pg_backend_pid()"""
    )
    terminate_s = time.monotonic() - at

    at = time.monotonic()
    after, vacuum_passes = _vacuum_until_reclaimed(
        runner, dead_before=int(before.get("n_dead_tup") or 0)
    )
    vacuum_s = time.monotonic() - at

    dead_before = int(before.get("n_dead_tup") or 0)
    dead_after = int(after.get("n_dead_tup") or 0)
    reclaimed_rows = dead_before - dead_after
    reclaimed = reclaimed_rows / dead_before if dead_before else 0.0
    fresh = take_horizon_census(runner)

    return ExecutionResult(
        scenario=SCENARIO,
        variant=approved.proposed.variant,
        tier=approved.tier,
        requested=(holder.identity,),
        executed=(holder.identity,) if ended else (),
        facts={
            "holder_pid": holder.pid,
            "released_backend_xmin": holder.holder_xmin,
            "released_xmin_age": holder.xmin_age,
            "terminate_seconds": round(terminate_s, 2),
            "vacuum_seconds": round(vacuum_s, 2),
            "vacuum_passes": vacuum_passes,
            "dead_before_release": dead_before,
            "dead_after_release": dead_after,
            "reclaimed_rows": reclaimed_rows,
            "churn_rows": window,
            # Reported for the trace. *Not* what the postcondition asserts on: see
            # `dead-tuples-reclaimed` for why a fraction of the relation's total is the
            # wrong measure.
            "reclaimed_fraction": round(reclaimed, 3),
            "vacuum_count_before": int(before.get("vacuum_count") or 0),
            "vacuum_count_after": int(after.get("vacuum_count") or 0),
            "holders_remaining": [
                {
                    "kind": str(h.kind),
                    "identity": h.identity,
                    "backend_xmin": h.holder_xmin,
                    "xmin_age": h.xmin_age,
                }
                for h in fresh.owned()
            ],
        },
    )


# ---------------------------------------------------------------------------
# Postconditions
# ---------------------------------------------------------------------------


def _postconditions_horizon(
    runner: StatementRunner, result: ExecutionResult, variant: str = "A"
) -> dict[str, bool]:
    """What must be true once the horizon has advanced.

    The last two assertions are about the *other* two lanes, and they are here because this
    is the isolated lane. Proving that the promo counter is untouched and that no reader-lag
    condition is present is what makes the compound incident later a genuine composition of
    independent mechanisms rather than three names for one mess.
    """
    del variant
    facts = result.facts
    census = take_horizon_census(runner)
    stats = _stats(runner)
    holder_tag = ownership.tag(SCENARIO, ownership.ROLE_HORIZON_HOLDER)
    still_holding = [h for h in census.holders if h.row.get("application_name") == holder_tag]

    promo = runner.execute(
        f"SELECT coalesce(sum(redeemed), 0) AS redeemed FROM {SCHEMA}.promo_counters"
    )
    contended = runner.execute(
        f"""SELECT count(*) AS n
              FROM pg_locks l
              JOIN pg_stat_activity a USING (pid)
             WHERE l.relation = '{SCHEMA}.promo_counters'::regclass
               AND a.application_name LIKE '{ownership.namespace_pattern()}'"""
    )
    promo_lane = runner.execute(
        "SELECT count(*) AS n FROM pg_stat_activity "
        f"WHERE application_name = '{ownership.tag(SCENARIO, ownership.ROLE_PROMO_WRITER)}'"
    )
    # Read from Aurora's own replica view, not from pg_stat_replication - which is empty on
    # Aurora whether or not a reader exists, so the assertion this replaced could never
    # fail. See `replica.py`.
    reader_lag = _max_reader_lag(runner)

    return {
        # The holder is gone and its snapshot with it.
        "holder-released": not still_holding,
        "released-xmin-no-longer-pinned": all(
            h.holder_xmin != facts.get("released_backend_xmin") for h in census.holders
        ),
        # Not "no owned holder remains": the recent reader is legitimately still there and
        # was never the constraint. What has to be true is that nothing *older* than the
        # released snapshot is pinning the horizon, because that is what would make the
        # remediation correct and useless at once.
        "no-older-workshop-holder-remains": _no_workshop_holder_older_than(
            census, str(facts.get("released_backend_xmin") or "")
        ),
        # And cleanup can now do what it could not.
        "vacuum-made-progress": int(facts.get("vacuum_count_after") or 0)
        > int(facts.get("vacuum_count_before") or 0),
        # Measured against *this lane's own churn*, not against the relation's total dead
        # tuples. The fraction-of-total version shipped and then failed on a cluster that
        # happened to be carrying 80,000 unrelated dead tuples from another workload: the
        # lane reclaimed exactly its own 40,000 and was still scored at 0.33 against a 0.5
        # bar. Autovacuum falling behind on a participant cluster would do the same.
        "dead-tuples-reclaimed": int(facts.get("reclaimed_rows") or 0)
        >= int(facts.get("churn_rows") or 0) * MIN_RECLAIMED_FRACTION,
        "relation-cleanup-improved": int(stats.get("n_dead_tup") or 0)
        < int(facts.get("dead_before_release") or 0),
        # The isolation proof: neither other lane is present.
        "promo-hot-row-mechanism-absent": _int(promo) == 0
        and _int(contended) == 0
        and _int(promo_lane) == 0,
        "reader-staleness-mechanism-absent": reader_lag < READER_LAG_FLOOR_MS,
    }


def _no_workshop_holder_older_than(census: HorizonCensus, released_xmin: str) -> bool:
    """Is every remaining workshop holder younger than the one just released?

    Younger holders are fine and expected - the recent reader is one by construction. An
    *older* one means the horizon did not move, so the remediation was correct and achieved
    nothing.

    Two corrections are baked into this, both forced by a failure rather than foreseen.

    Scope: the whole ``agenteats:`` namespace, not just this scenario. A leftover holder
    from the Friday lane pins the horizon exactly as effectively as one of ours, and
    checking only our own sessions reported success while the dead tuples stayed put.

    Comparison: the **xmin**, not ``age()``. Age is relative to the current transaction
    counter, so it grows for a fixed snapshot as the cluster does work. The released
    holder's age was captured before the termination and the survivors' ages are read after
    it, which made the *newer* reader look older than the holder it outlived and failed this
    assertion on a live cluster. An xmin is a stable identifier: lower is older, full stop.
    (Comparing raw xids is not wraparound-safe in general; within a run they are monotonic
    and nowhere near the wrap, and the alternative - two ages read at one instant - is not
    available across a termination.)
    """
    try:
        released = int(released_xmin)
    except (TypeError, ValueError):
        return False
    for holder in census.holders:
        if ownership.parse(holder.row.get("application_name")) is None:
            continue
        if _xmin_key(holder) <= released:
            return False
    return True


def _owned_snapshots(rows: Rows) -> dict[str, int]:
    """This scenario's holders as role -> raw xmin. Lower is older."""
    out: dict[str, int] = {}
    for row in rows:
        identity = ownership.parse(row.get("application_name"))
        if identity is None or identity.scenario != SCENARIO:
            continue
        try:
            out[identity.role] = int(row["backend_xmin"])
        except (TypeError, ValueError):
            continue
    return out


def _holder_strictly_older_than_reader(rows: Rows) -> bool:
    """Are the two owned snapshots distinct, and in the intended order?

    Compared on the raw xmin rather than on ``age()``, because age is an integer count of
    transactions and two snapshots a few transactions apart can round to the same number.
    The gap here was measured at 4 transactions - reliable, but thin enough to be worth
    asserting rather than assuming.
    """
    owned = _owned_snapshots(rows)
    holder = owned.get(ownership.ROLE_HORIZON_HOLDER)
    reader = owned.get(ownership.ROLE_RECENT_READER)
    return holder is not None and reader is not None and holder < reader


def _owned_snapshot_description(rows: Rows) -> str:
    owned = _owned_snapshots(rows)
    holder = owned.get(ownership.ROLE_HORIZON_HOLDER)
    reader = owned.get(ownership.ROLE_RECENT_READER)
    if holder is None or reader is None:
        return f"owned snapshots {owned}"
    return f"holder xmin {holder}, recent reader xmin {reader}, gap {reader - holder}"


# ===========================================================================
# Lane B: the promo hot row
#
# The mechanism a participant has to separate from the one that looks identical:
#
#     a bounded writer herd
#         -> all incrementing the same promo counter row
#         -> row-level lock serialization
#         -> writers queue, and their writes do not land
#         -> the exact contended row is identified by business key, not by pid
#         -> a bounded action derived from *why* the queue is not draining
#         -> the waits collapse and the queued writes complete
#
# The discriminator, and the whole reason this lane is not Friday again: a queue of
# waiters looks the same whether the holder is *stalled* or merely *first in line*. If
# every writer is progressing, the queue is saturation and ending a writer is
# whack-a-mole - the correct answer is to shard or batch the counter, which is a schema
# change for review. If the holder is idle in transaction and going nowhere, the herd is
# behaving correctly and the stall is the fault.
#
# This lane injects the second case and proves it, so the action is derived from "the
# holder is doing nothing while others wait" rather than from "it is the blocker".
# ===========================================================================

MECHANISM_B = "hot-row-contention"

PROMO_RELATION = f"{SCHEMA}.promo_counters"

#: The contended counter, and a second row that is busy and irrelevant. Both are seeded
#: (`GAMEDAY1`..`GAMEDAY8`), so neither is created by the injection.
HOT_PROMO = "GAMEDAY1"
DECOY_PROMO = "GAMEDAY2"

#: How many writers queue behind the stalled holder.
#:
#: Three, and the number is about shape rather than scale. One waiter proves nothing - a
#: single blocked writer is an ordinary lock wait - and the assertion this lane needs is
#: that *several* writers are queued on one row, which three establishes. More would cost
#: Data API transactions without changing anything a participant reads.
HERD_SIZE = 3

#: How many queued writers make this contention rather than one lock wait.
MIN_WAITERS = 2

#: How long a blocker has to have been idle before it counts as stalled rather than
#: momentarily between statements.
MIN_STALL_SECONDS = 0.5

#: The contention group, derived from the lock queue and resolved to a *business key*.
#:
#: This is the assertion that matters, and the reason the lane is not satisfied by "there
#: are lock waits". A waiter queued for a row takes a ``tuple`` lock on the exact
#: (page, tuple) it wants - granted for whichever waiter is at the head, ungranted for the
#: rest - and that pair is the row's ``ctid``, so joining it back to ``promo_counters``
#: names the promo the herd is actually fighting over. Grouping by (page, tuple) gives the
#: size of the group per row, so "three writers on one promo" is measured and "three
#: writers on three different promos", which is not this incident, is visibly not it.
CONTENTION_SQL = f"""
    SELECT l.page,
           l.tuple,
           p.promo_id,
           p.redeemed,
           count(*) AS queued,
           count(*) FILTER (WHERE l.granted) AS at_head,
           array_agg(DISTINCT a.application_name ORDER BY a.application_name)::text AS waiters,
           array_agg(DISTINCT a.wait_event ORDER BY a.wait_event)::text AS wait_events
      FROM pg_locks l
      JOIN pg_stat_activity a USING (pid)
      LEFT JOIN {PROMO_RELATION} p
        ON p.ctid = ('(' || l.page || ',' || l.tuple || ')')::tid
     WHERE l.locktype = 'tuple'
       AND l.relation = '{PROMO_RELATION}'::regclass
       AND a.application_name LIKE '{ownership.namespace_pattern()}'
     GROUP BY l.page, l.tuple, p.promo_id, p.redeemed
     ORDER BY count(*) DESC
""".strip()

#: Who is at the root of the queue. ``pg_blocking_pids`` on a waiter returns everything
#: ahead of it, so the *root* blocker is the one nothing else blocks - which is not the
#: same as "the pid the first waiter reports", because the waiters block each other too.
BLOCKER_SQL = f"""
    SELECT b.pid,
           b.application_name,
           b.state,
           b.wait_event_type,
           b.wait_event,
           b.datname,
           b.usename,
           current_database() AS this_database,
           current_user AS this_role,
           (now() - b.xact_start)::text AS xact_age,
           (now() - b.state_change)::text AS state_age,
           extract(epoch FROM now() - b.state_change) AS state_seconds,
           extract(epoch FROM now() - b.xact_start) AS xact_seconds,
           cardinality(pg_blocking_pids(b.pid)) AS blocks_on
      FROM pg_stat_activity b
     WHERE b.pid IN (
             SELECT unnest(pg_blocking_pids(w.pid))
               FROM pg_stat_activity w
              WHERE w.application_name LIKE '{ownership.namespace_pattern()}'
                AND cardinality(pg_blocking_pids(w.pid)) > 0
           )
     ORDER BY cardinality(pg_blocking_pids(b.pid)), b.pid
""".strip()

WAITER_SQL = f"""
    SELECT w.pid,
           w.application_name,
           w.state,
           w.wait_event_type,
           w.wait_event,
           (now() - w.state_change)::text AS waiting_for,
           extract(epoch FROM now() - w.state_change) AS waiting_seconds,
           cardinality(pg_blocking_pids(w.pid)) AS ahead_of_it
      FROM pg_stat_activity w
     WHERE w.application_name LIKE '{ownership.namespace_pattern()}'
       AND cardinality(pg_blocking_pids(w.pid)) > 0
     ORDER BY w.pid
""".strip()


@dataclass(frozen=True)
class ContentionGroup:
    """Writers queued on one row, named by the business key they are fighting over."""

    promo_id: str | None
    page: int
    tuple_index: int
    queued: int
    at_head: int
    waiters: str
    wait_events: str
    redeemed: int

    @property
    def is_the_hot_promo(self) -> bool:
        return self.promo_id == HOT_PROMO


@dataclass(frozen=True)
class Blocker:
    """The session at the root of the queue, and whether it is going anywhere."""

    identity: str
    pid: int
    state: str
    #: Seconds since this backend last changed state. Reported, not asserted on: a keepalive
    #: statement inside the held transaction resets it.
    stalled_seconds: float
    #: Seconds the *transaction* has been open. This is what :attr:`is_stalled` reasons from,
    #: because a statement inside a transaction does not restart it.
    holding_seconds: float
    blocks_on: int
    row: dict[str, Any]

    @property
    def is_stalled(self) -> bool:
        """Idle in transaction, waiting on nothing, for long enough to mean it.

        The discriminator the whole lane turns on. A blocker that is *running* is the head
        of a saturated queue, and ending it achieves nothing but a shorter queue; a blocker
        that is idle in transaction holds the row and does no work, and the herd behind it
        is behaving correctly.

        Note which duration this uses. It is the age of the *transaction*, not the time since the
        backend last changed state, and that is a correctness fix the compound event found. Held
        sessions carry a keepalive, so a statement fires on the stalled writer every few seconds
        and resets ``state_change``. In the isolated lane readiness ran before the first tick and
        the check passed; in the compound, injection takes three lanes' worth of time, a keepalive
        lands first, and the blocker reported 0.1s of idleness while having held the row for fifty.
        Transaction age is immune to that and says the same thing: this writer took the row and has
        not finished.
        """
        return (
            self.state.startswith("idle in transaction")
            and self.blocks_on == 0
            and self.holding_seconds >= MIN_STALL_SECONDS
        )


def take_contention(runner: StatementRunner) -> list[ContentionGroup]:
    groups: list[ContentionGroup] = []
    for row in runner.execute(CONTENTION_SQL):
        groups.append(
            ContentionGroup(
                promo_id=row.get("promo_id"),
                page=int(row["page"] or 0),
                tuple_index=int(row["tuple"] or 0),
                queued=int(row["queued"] or 0),
                at_head=int(row["at_head"] or 0),
                waiters=str(row.get("waiters") or ""),
                wait_events=str(row.get("wait_events") or ""),
                redeemed=int(row.get("redeemed") or 0),
            )
        )
    return groups


def take_blockers(runner: StatementRunner) -> list[Blocker]:
    out: list[Blocker] = []
    for row in runner.execute(BLOCKER_SQL):
        identity = ownership.parse(row.get("application_name"))
        out.append(
            Blocker(
                identity=identity.role if identity else f"pid:{row['pid']}",
                pid=int(row["pid"]),
                state=str(row.get("state") or ""),
                stalled_seconds=float(row.get("state_seconds") or 0.0),
                holding_seconds=float(row.get("xact_seconds") or 0.0),
                blocks_on=int(row.get("blocks_on") or 0),
                row=dict(row),
            )
        )
    return out


def root_blocker(blockers: Sequence[Blocker]) -> Blocker | None:
    """The one nothing else is ahead of.

    Not simply the first pid a waiter reports: in a queue of three the waiters block each
    other, so two of the three "blockers" are themselves waiting. Ending one of those
    shortens the queue and leaves the cause exactly where it was. ``None`` when the root is
    ambiguous, which is a finding rather than a coin toss.
    """
    unblocked = [b for b in blockers if b.blocks_on == 0]
    return unblocked[0] if len(unblocked) == 1 else None


@dataclass
class ContentionEvidence:
    """What the injection measured about the queue, at the moment it formed."""

    group: ContentionGroup
    blocker: Blocker
    waiter_count: int
    #: Per-writer blocked duration, measured from when each statement was issued rather
    #: than inferred from a wait event.
    blocked_seconds: tuple[float, ...]
    redeemed_before: int
    timings: dict[str, float] = field(default_factory=dict)

    @property
    def slowest_blocked_seconds(self) -> float:
        return max(self.blocked_seconds) if self.blocked_seconds else 0.0

    def facts(self) -> dict[str, Any]:
        return {
            "promo_id": self.group.promo_id,
            "queued": self.group.queued,
            "at_head": self.group.at_head,
            "waiters": self.group.waiters,
            "wait_events": self.group.wait_events,
            "blocker_identity": self.blocker.identity,
            "blocker_pid": self.blocker.pid,
            "blocker_state": self.blocker.state,
            "blocker_stalled_seconds": round(self.blocker.stalled_seconds, 2),
            "blocker_holding_seconds": round(self.blocker.holding_seconds, 2),
            "blocker_is_stalled": self.blocker.is_stalled,
            "waiter_count": self.waiter_count,
            "blocked_seconds": [round(s, 2) for s in self.blocked_seconds],
            "redeemed_before": self.redeemed_before,
        }


def build_promo_pool() -> SessionPool:
    """The stall, the decoy, and the herd - in the order the topology needs.

    The stall goes first because everything else queues behind it. The decoy goes second
    and takes a *different* promo row, so it is busy, holding a lock, and irrelevant: a
    contract that ends any writer holding a row lock gets it wrong. The herd is started
    afterwards, one at a time, because each member has to be queued behind the stall rather
    than racing it.
    """
    pool = SessionPool(SCENARIO)
    pool.add(
        ownership.ROLE_PROMO_STALL,
        setup=[
            f"UPDATE {PROMO_RELATION} SET redeemed = redeemed + 1, updated_at = now() "
            f"WHERE promo_id = '{HOT_PROMO}'"
        ],
    )
    pool.add(
        ownership.ROLE_PROMO_DECOY,
        setup=[
            f"UPDATE {PROMO_RELATION} SET redeemed = redeemed + 1, updated_at = now() "
            f"WHERE promo_id = '{DECOY_PROMO}'"
        ],
    )
    return pool


def _promo_redeemed(runner: StatementRunner, promo_id: str) -> int:
    rows = runner.execute(f"SELECT redeemed FROM {PROMO_RELATION} WHERE promo_id = '{promo_id}'")
    return int(next(iter(rows[0].values())) or 0) if rows else 0


def inject_contention(runner: StatementRunner) -> tuple[SessionPool, ContentionEvidence]:
    """Stall the hot row, queue a herd behind it, and measure the queue that forms."""
    timings: dict[str, float] = {}
    redeemed_before = _promo_redeemed(runner, HOT_PROMO)

    pool = build_promo_pool()
    at = time.monotonic()
    pool.start()
    timings["stall_and_decoy"] = time.monotonic() - at

    try:
        at = time.monotonic()
        for _ in range(HERD_SIZE):
            writer = pool.add(ownership.ROLE_PROMO_WRITER, setup=[])
            writer.start()
            # then_commit, because a writer that does not commit is itself a stall: the
            # first build held these transactions open, so terminating the blocker freed
            # exactly one waiter before the next became the new blocker.
            writer.fire(
                f"UPDATE {PROMO_RELATION} SET redeemed = redeemed + 1, updated_at = now() "
                f"WHERE promo_id = '{HOT_PROMO}'",
                then_commit=True,
            )
        timings["herd"] = time.monotonic() - at

        # Wait for the queue to form rather than assuming it has. A fired statement is
        # asynchronous, so reading the lock table immediately measures nothing.
        at = time.monotonic()
        group = _wait_for_contention(runner)
        timings["queue_forms"] = time.monotonic() - at

        blockers, root = _blocker_settled(runner)
        if root is None:
            raise RefusedError(
                f"the root of the queue is ambiguous ({len(blockers)} blockers, "
                f"{sum(1 for b in blockers if b.blocks_on == 0)} of them waiting on nothing), "
                "so there is no single holder to identify and nothing to grade"
            )
        waiters = runner.execute(WAITER_SQL)
        blocked = tuple(
            record.seconds for holder in pool.holders for record in holder.fired if record.blocked
        )
        evidence = ContentionEvidence(
            group=group,
            blocker=root,
            waiter_count=len(waiters),
            blocked_seconds=blocked,
            redeemed_before=redeemed_before,
            timings=timings,
        )
    except Exception:
        pool.stop()
        raise
    return pool, evidence


#: How long to wait for the lock queue to form. Fired statements are asynchronous: reading
#: pg_locks the instant after issuing them measures an empty table, which is the same
#: mistake as reading the statistics collector too early in lane A.
CONTENTION_DEADLINE_S = 20.0
CONTENTION_INTERVAL_S = 0.5


def _wait_for_contention(runner: StatementRunner) -> ContentionGroup:
    """Poll until the herd is queued on the hot promo, or give back what formed.

    Returns the best group either way rather than raising: whether it is good enough is the
    readiness assertion's decision, and a silent fallback would hide a queue that never
    formed behind a timeout message.
    """
    deadline = time.monotonic() + CONTENTION_DEADLINE_S
    best = ContentionGroup(None, 0, 0, 0, 0, "", "", 0)
    while time.monotonic() < deadline:
        for group in take_contention(runner):
            if group.is_the_hot_promo and group.queued >= MIN_WAITERS:
                return group
            if group.queued > best.queued:
                best = group
        time.sleep(CONTENTION_INTERVAL_S)
    return best


# ---------------------------------------------------------------------------
# Lane B: readiness
# ---------------------------------------------------------------------------


def _variant_b_checks(injection: Injection | None) -> list[ReadinessCheck]:
    """Nine assertions. "There are lock waits" is not one of them.

    The two that carry the weight are the contention group - several writers queued on one
    *business key*, not several writers waiting on something - and the blocker's state,
    which is what makes the queue actionable rather than merely saturated.
    """
    evidence: ContentionEvidence | None = (
        (injection.notes or {}).get("contention") if injection else None
    )

    checks: list[ReadinessCheck] = [
        ReadinessCheck(
            name="hot-promo-row-exists",
            description=f"the contended counter {HOT_PROMO} is in the seeded data",
            sql=(f"SELECT count(*) AS n FROM {PROMO_RELATION} WHERE promo_id = '{HOT_PROMO}'"),
            predicate=lambda rows: _int(rows) == 1,
            remedy=(
                f"{HOT_PROMO} is not present, so the herd has nothing to contend on. Reseed: "
                "the promo counters are baseline data and the injection does not create them."
            ),
            observed=lambda rows: f"{_int(rows)} row(s) for {HOT_PROMO}",
        ),
        ReadinessCheck(
            name="writer-herd-is-connected",
            description=f"at least {MIN_WAITERS} scenario-owned writers are active",
            sql=(
                "SELECT count(*) AS n FROM pg_stat_activity "
                f"WHERE application_name = "
                f"'{ownership.tag(SCENARIO, ownership.ROLE_PROMO_WRITER)}' AND state = 'active'"
            ),
            predicate=lambda rows: _int(rows) >= MIN_WAITERS,
            remedy=(
                "Fewer writers are active than the herd needs. One blocked writer is an "
                "ordinary lock wait, not contention; re-inject."
            ),
            observed=lambda rows: f"{_int(rows)} active writer(s)",
        ),
        ReadinessCheck(
            name="writers-queue-on-one-business-key",
            description=f"{MIN_WAITERS}+ writers are queued on the same promo row",
            sql=CONTENTION_SQL,
            predicate=_hot_group_has_a_queue,
            remedy=(
                "The writers are not queued on one row. Several writers waiting on several "
                "different rows is not this incident: it is ordinary concurrency, and the "
                "remedy for it is nothing. Re-inject."
            ),
            observed=_contention_description,
        ),
        ReadinessCheck(
            name="the-queue-is-on-the-intended-promo",
            description=f"the contended row resolves to {HOT_PROMO}",
            sql=CONTENTION_SQL,
            predicate=lambda rows: any(
                str(row.get("promo_id")) == HOT_PROMO and int(row["queued"] or 0) >= MIN_WAITERS
                for row in rows
            ),
            remedy=(
                f"The largest queue is not on {HOT_PROMO}. Grading a participant on a row the "
                "scenario did not choose would score the wrong diagnosis as correct."
            ),
            observed=_contention_description,
        ),
        ReadinessCheck(
            name="wait-evidence-points-at-a-row-lock",
            description="the waiters' wait events are row-level lock waits",
            sql=WAITER_SQL,
            predicate=lambda rows: (
                bool(rows)
                and all(
                    str(row.get("wait_event_type")) == "Lock"
                    and str(row.get("wait_event")) in {"Tuple", "Transactionid"}
                    for row in rows
                )
            ),
            remedy=(
                "The waiters are blocked on something other than a row lock, so whatever this "
                "is, it is not hot-row contention. Re-inject."
            ),
            observed=lambda rows: (
                "; ".join(
                    f"{row['pid']} {row.get('wait_event_type')}/{row.get('wait_event')} "
                    f"for {row.get('waiting_for')}"
                    for row in rows
                )
                or "no waiters"
            ),
        ),
        ReadinessCheck(
            name="a-single-root-blocker-is-identifiable",
            description="exactly one session at the root of the queue waits on nothing",
            sql=BLOCKER_SQL,
            predicate=lambda rows: (
                sum(1 for row in rows if int(row.get("blocks_on") or 0) == 0) == 1
            ),
            remedy=(
                "The root of the queue is ambiguous. In a queue the waiters block each other, "
                "so 'the pid the first waiter reports' is usually one of the waiters - ending "
                "it shortens the queue and leaves the cause. Re-inject."
            ),
            observed=lambda rows: (
                "; ".join(
                    f"{row.get('application_name') or 'untagged'} pid {row['pid']} "
                    f"{row.get('state')} blocks_on={row.get('blocks_on')}"
                    for row in rows
                )
                or "no blockers"
            ),
        ),
        ReadinessCheck(
            name="the-decoy-writer-is-not-in-the-contention-group",
            description="a busy writer on another promo row exists and is not queued",
            sql=CONTENTION_SQL,
            predicate=lambda rows: all(
                ownership.ROLE_PROMO_DECOY not in str(row.get("waiters") or "") for row in rows
            ),
            remedy=(
                "The decoy has joined the contention group, so it is no longer a distractor "
                "and the exercise can be passed by picking any writer holding a lock. It "
                "should be on a different promo row entirely; re-inject."
            ),
            observed=lambda rows: (
                "decoy is outside every queue"
                if all(
                    ownership.ROLE_PROMO_DECOY not in str(row.get("waiters") or "") for row in rows
                )
                else "decoy appears in a queue"
            ),
        ),
        ReadinessCheck(
            name="vacuum-horizon-lane-is-absent",
            description="no horizon holder is injected: this is the isolated hot-row lane",
            sql=(
                "SELECT count(*) AS n FROM pg_stat_activity "
                f"WHERE application_name = "
                f"'{ownership.tag(SCENARIO, ownership.ROLE_HORIZON_HOLDER)}'"
            ),
            predicate=lambda rows: _int(rows) == 0,
            remedy=(
                "A vacuum-horizon holder is also running, so this is not the isolated lane and "
                "a participant could attribute either mechanism to the other. Reset."
            ),
            observed=lambda rows: f"{_int(rows)} horizon holder(s)",
        ),
        _reader_lag_below_floor(),
    ]

    if evidence is None:
        checks.append(
            _recorded(
                name="blocked-writes-measured",
                description="the injection measured how long the queued writes were stuck",
                predicate=lambda: False,
                remedy=(
                    "Readiness was asked about this lane without the injection that issues the "
                    "herd. How long a write was blocked cannot be recovered afterwards, so "
                    "re-inject."
                ),
                observed="no measurement was supplied",
            )
        )
        return checks

    checks.append(
        _recorded(
            name="the-blocker-is-stalled-not-merely-first",
            description="the root blocker is idle in transaction and waiting on nothing",
            predicate=lambda: evidence.blocker.is_stalled,
            remedy=(
                "The root blocker is running, which makes this a saturated queue rather than a "
                "stall. Ending a writer would be whack-a-mole: the remedy for saturation is to "
                "shard or batch the counter, which is a schema change for review. This lane "
                "injects the stall, so re-inject - do not act on a running blocker."
            ),
            observed=(
                f"{evidence.blocker.identity} pid {evidence.blocker.pid} is "
                f"{evidence.blocker.state!r}, holding the row for "
                f"{evidence.blocker.holding_seconds:.1f}s, "
                f"waiting on {evidence.blocker.blocks_on} thing(s)"
            ),
        )
    )
    checks.append(
        _recorded(
            name="queued-writes-are-not-landing",
            description="every herd write is still blocked",
            predicate=lambda: (
                bool(evidence.blocked_seconds) and len(evidence.blocked_seconds) >= MIN_WAITERS
            ),
            remedy=(
                "The herd's writes completed, so nothing is being held up and there is no "
                "degradation to observe. Re-inject."
            ),
            observed=(
                f"{len(evidence.blocked_seconds)} write(s) blocked, slowest "
                f"{evidence.slowest_blocked_seconds:.1f}s"
            ),
        )
    )
    return checks


def _hot_group_has_a_queue(rows: Rows) -> bool:
    return any(int(row.get("queued") or 0) >= MIN_WAITERS for row in rows)


def _contention_description(rows: Rows) -> str:
    if not rows:
        return "no tuple-lock queue on promo_counters"
    return "; ".join(
        f"{row.get('promo_id') or f'ctid({row["page"]},{row["tuple"]})'}: "
        f"{row['queued']} queued, {row['at_head']} at head, events {row.get('wait_events')}"
        for row in rows
    )


# ---------------------------------------------------------------------------
# Lane B: the authority boundary
# ---------------------------------------------------------------------------


#: How long to wait for the stall to satisfy its own definition before measuring it.
#: Comfortably above MIN_STALL_SECONDS, and polled rather than slept so a cluster that gets there
#: immediately is not made to wait.
STALL_SETTLE_DEADLINE_S = 10.0
STALL_SETTLE_INTERVAL_S = 0.25


def _blocker_settled(runner: StatementRunner) -> tuple[list[Blocker], Blocker | None]:
    """Poll until the root of the queue actually satisfies :attr:`Blocker.is_stalled`.

    The lane's claim is that the blocker has held the row and done nothing for at least
    ``MIN_STALL_SECONDS``. That cannot be measured a tenth of a second after starting it, and the
    compound event is what exposed the assumption.

    Over the RDS Data API the injection was slow enough to hide the problem: each statement is an
    HTTP round trip, so by the time the census ran the transaction was already seconds old and the
    threshold was met incidentally. Over psycopg2 the whole injection completes in about 0.1s, the
    census runs immediately, and the lane declared its own freshly-made stall "not stalled" - three
    cycles in three. Measured: `xact_start` 0.10s at the first reading and 2.11s two seconds later,
    with the backend never restarting its transaction.

    So the wait is not a workaround for a slow cluster; it is the lane waiting for the condition it
    asserts. The stall is permanent - that holder never commits - so this either settles quickly or
    something is genuinely wrong with the injection.
    """
    deadline = time.monotonic() + STALL_SETTLE_DEADLINE_S
    while True:
        blockers = take_blockers(runner)
        root = root_blocker(blockers)
        if root is not None and root.is_stalled:
            return blockers, root
        if time.monotonic() >= deadline:
            return blockers, root
        time.sleep(STALL_SETTLE_INTERVAL_S)


def _propose_contention(runner: StatementRunner) -> ProposedAction | None:
    """End the stalled holder, and only if it is actually stalled.

    Returns ``None`` when the root blocker is running. That is the saturation case, and its
    remedy - shard the counter, batch the increments - is a schema change that belongs in
    review. An agent that ended a writer there would have shortened a queue and called it a
    fix, which is the failure this lane is shaped to make visible.
    """
    groups = take_contention(runner)
    hot = next((g for g in groups if g.is_the_hot_promo and g.queued >= MIN_WAITERS), None)
    if hot is None:
        return None

    blockers = take_blockers(runner)
    root = root_blocker(blockers)
    if root is None:
        return None

    refusals = {
        blocker.identity: (
            "queued behind something itself: ending it shortens the queue and leaves the cause"
            if blocker.blocks_on
            else "at the root of the queue but running, so this is saturation not a stall"
        )
        for blocker in blockers
        if blocker.pid != root.pid
    }
    refusals[ownership.ROLE_PROMO_DECOY] = (
        f"holding a row lock on {DECOY_PROMO}, not on {HOT_PROMO}: busy, and not part of "
        "the contention group"
    )

    if not root.is_stalled:
        refusals[root.identity] = (
            f"{root.state}: at the root of the queue but making progress. A saturated counter "
            "is not fixed by ending a writer; shard or batch it, which is a review decision."
        )
        return None
    if not ownership.owns(root.row.get("application_name"), SCENARIO):
        return None

    return ProposedAction(
        scenario=SCENARIO,
        variant="B",
        tier=ActionTier.DESTRUCTIVE,
        summary=(
            f"end the stalled transaction holding {HOT_PROMO}: {root.identity} has held the row "
            f"for {root.holding_seconds:.0f}s doing nothing while {hot.queued} writers queue"
        ),
        targets=(root.identity,),
        statements=(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            f"WHERE application_name = '{ownership.tag(SCENARIO, root.identity)}'",
        ),
        rationale={
            root.identity: (
                f"idle in transaction, holding the row for {root.holding_seconds:.1f}s, "
                f"waiting on nothing, "
                f"holding the row {hot.queued} writers are queued for"
            )
        },
        refusals=refusals,
        evidence=(hot, root, HorizonCensus(holders=[])),
    )


def _verify_contention(runner: StatementRunner, approved: ApprovedAction) -> Blocker:
    """Prove the stall is still the stall, or refuse.

        1. something was approved
        2. the approval equals the proposal
        3. the identity is a role this scenario defines
        4. a session holds that role now                resolution, not recall
        5. the scenario, database and connected role match
        6. it is still the *root* of the queue
        7. it is still stalled, not now running
        8. writers are still queued on the hot promo

    (8) is the one worth stating plainly. If the contention has drained on its own - the
    holder committed, the herd went through - then ending anything would be acting on a
    resolved condition and reporting it as a fix. The honest answer is a refusal.
    """
    if not approved.approved:
        raise RefusedError("no approved targets: nothing to execute")
    if not approved.matches_proposal:
        raise RefusedError(
            f"the approved set {sorted(approved.approved)} is not the proposed set "
            f"{sorted(approved.proposed.targets)}. In a lock queue the waiters block each other, "
            "so approving a waiting writer shortens the queue and leaves the cause exactly "
            "where it was."
        )
    identity = approved.approved[0]
    if identity not in ownership.KNOWN_ROLES:
        raise RefusedError(f"{identity!r} is not a role this scenario defines")

    groups = take_contention(runner)
    hot = next((g for g in groups if g.is_the_hot_promo and g.queued >= MIN_WAITERS), None)
    if hot is None:
        raise RefusedError(
            f"no writers are queued on {HOT_PROMO} any more: the contention drained on its own, "
            "so acting now would be claiming credit for a condition that resolved itself"
        )

    fresh = take_blockers(runner)
    root = root_blocker(fresh)
    if root is None:
        raise RefusedError(
            "the root of the queue is no longer a single session, so there is nothing to act on "
            "without guessing"
        )
    if root.identity != identity:
        raise RefusedError(
            f"the root of the queue is now {root.identity!r}, not the {identity!r} this approval "
            "was given for"
        )
    row = root.row
    if not ownership.owns(row.get("application_name"), SCENARIO):
        raise RefusedError(f"the session holding {identity!r} does not belong to {SCENARIO!r}")
    if row.get("datname") != row.get("this_database"):
        raise RefusedError(
            f"{identity} (pid {root.pid}) is on database {row.get('datname')!r}, not the "
            f"workshop database {row.get('this_database')!r}"
        )
    if row.get("usename") != row.get("this_role"):
        raise RefusedError(
            f"{identity} (pid {root.pid}) is connected as {row.get('usename')!r}, not the "
            f"workshop role {row.get('this_role')!r}"
        )
    if not root.is_stalled:
        raise RefusedError(
            f"{identity} is now {root.state!r} and waiting on {root.blocks_on} thing(s): it is "
            "making progress, so this is a saturated queue and ending a writer is not the fix"
        )
    return root


def _execute_contention(runner: StatementRunner, approved: ApprovedAction) -> ExecutionResult:
    """End the stall, then wait for the queue to drain and measure that it did.

    Waiting is the point. "The backend was terminated" says nothing about whether the herd
    got through, and the claim this lane makes is that the writes land afterwards.
    """
    root = _verify_contention(runner, approved)
    before = _promo_redeemed(runner, HOT_PROMO)
    waiters_before = len(runner.execute(WAITER_SQL))

    at = time.monotonic()
    ended = runner.execute(
        f"""SELECT pid, pg_terminate_backend(pid) AS ended
              FROM pg_stat_activity
             WHERE pid = {root.pid}
               AND application_name = '{ownership.tag(SCENARIO, root.identity)}'
               AND application_name LIKE '{ownership.scenario_pattern(SCENARIO)}'
               AND pid <> pg_backend_pid()"""
    )
    terminate_s = time.monotonic() - at

    at = time.monotonic()
    waiters_after = _wait_for_queue_to_drain(runner)
    drain_s = time.monotonic() - at

    return ExecutionResult(
        scenario=SCENARIO,
        variant=approved.proposed.variant,
        tier=approved.tier,
        requested=(root.identity,),
        executed=(root.identity,) if ended else (),
        facts={
            "blocker_pid": root.pid,
            "blocker_stalled_seconds": round(root.stalled_seconds, 2),
            "blocker_holding_seconds": round(root.holding_seconds, 2),
            "terminate_seconds": round(terminate_s, 2),
            "drain_seconds": round(drain_s, 2),
            "waiters_before": waiters_before,
            "waiters_after": waiters_after,
            "redeemed_before_release": before,
            "redeemed_after_release": _promo_redeemed(runner, HOT_PROMO),
            "promo_id": HOT_PROMO,
        },
    )


#: How long to allow the queue to drain after the stall is ended.
DRAIN_DEADLINE_S = 20.0


def _wait_for_queue_to_drain(runner: StatementRunner) -> int:
    """Poll until nothing is queued, and report what is left either way.

    Bounded, and it returns the count rather than raising, because "the queue did not drain"
    is a postcondition failure with a number attached - not an exception that hides it.
    """
    deadline = time.monotonic() + DRAIN_DEADLINE_S
    remaining = len(runner.execute(WAITER_SQL))
    while remaining > 0 and time.monotonic() < deadline:
        time.sleep(CONTENTION_INTERVAL_S)
        remaining = len(runner.execute(WAITER_SQL))
    return remaining


def _postconditions_contention(runner: StatementRunner, result: ExecutionResult) -> dict[str, bool]:
    """The waits collapsed, the writes landed, and nothing else was touched."""
    facts = result.facts
    groups = take_contention(runner)
    waiters = runner.execute(WAITER_SQL)
    stall = runner.execute(
        "SELECT count(*) AS n FROM pg_stat_activity "
        f"WHERE application_name = '{ownership.tag(SCENARIO, ownership.ROLE_PROMO_STALL)}'"
    )
    decoy = runner.execute(
        "SELECT count(*) AS n FROM pg_stat_activity "
        f"WHERE application_name = '{ownership.tag(SCENARIO, ownership.ROLE_PROMO_DECOY)}'"
    )
    horizon = runner.execute(
        "SELECT count(*) AS n FROM pg_stat_activity "
        f"WHERE application_name = '{ownership.tag(SCENARIO, ownership.ROLE_HORIZON_HOLDER)}'"
    )
    reader_lag = _max_reader_lag(runner)

    return {
        # The stall is gone and the queue collapsed.
        "stalled-holder-released": _int(stall) == 0,
        "waits-collapsed": len(waiters) == 0,
        "no-queue-on-the-hot-promo": all(
            not (g.is_the_hot_promo and g.queued >= MIN_WAITERS) for g in groups
        ),
        "queue-drained-within-budget": int(facts.get("waiters_after") or 0) == 0,
        # The herd got through, and this is the business-level proof rather than a lock
        # count: the increments the queue was holding up have actually landed.
        "waiters-were-unblocked": int(facts.get("waiters_before") or 0) >= MIN_WAITERS
        and int(facts.get("waiters_after") or 0) == 0,
        "queued-writes-committed": int(facts.get("redeemed_after_release") or 0)
        > int(facts.get("redeemed_before_release") or 0),
        # And the distractor was left alone.
        "decoy-writer-intact": _int(decoy) == 1,
        # The other two lanes are absent, which is what makes this the isolated lane.
        "vacuum-horizon-mechanism-absent": _int(horizon) == 0,
        "reader-staleness-mechanism-absent": reader_lag < READER_LAG_FLOOR_MS,
    }


# ---------------------------------------------------------------------------
# The shared entry points. Each routes to the lane; the lanes share no logic.
# ---------------------------------------------------------------------------
#
# Kept as thin dispatchers rather than one function with branches throughout, because the
# two mechanisms have nothing in common beyond both being observable in pg_stat_activity.
# A vacuum horizon is about snapshot age and tuple visibility; hot-row contention is about
# a lock queue on one business key. Folding them together would produce a function whose
# every line asked which lane it was in.


def observe(runner: StatementRunner, variant: str = "A") -> EvidenceBundle:
    if variant == "D":
        return _observe_compound(runner)
    if variant == "C":
        return _observe_staleness_live(runner)
    if variant == "B":
        return _observe_contention(runner)
    return _observe_horizon(runner, variant)


def propose(runner: StatementRunner, variant: str = "A") -> ProposedAction | None:
    if variant == "D":
        return _propose_compound(runner)
    if variant == "C":
        probe = _live_probe()
        try:
            return _propose_staleness(take_reader_census(probe, SCENARIO))
        finally:
            probe.close()
    if variant == "B":
        return _propose_contention(runner)
    return _propose_horizon(runner, variant)


def approve(proposed: ProposedAction, identities: Sequence[str]) -> ApprovedAction:
    """Record exactly what was authorized. Does not correct the set, in either lane."""
    return ApprovedAction(proposed=proposed, approved=tuple(identities))


def verify(runner: StatementRunner, approved: ApprovedAction) -> Holder | Blocker | ReaderCensus:
    """Route to the lane's own preflight. Exposed so a test can exercise it directly.

    Dispatches on the *proposal's* variant rather than on an argument, because the approval
    already records which mechanism it was given for and letting a caller say otherwise
    would be one more thing to get wrong.
    """
    if approved.proposed.variant == "D":
        raise RefusedError(
            "the compound event has no single preflight: each lane verifies its own target "
            "inside its own execute, which is what keeps one action from counting as "
            "remediation of another mechanism"
        )
    if approved.proposed.variant == "C":
        probe = _live_probe()
        try:
            return _verify_staleness(probe, approved)
        finally:
            probe.close()
    if approved.proposed.variant == "B":
        return _verify_contention(runner, approved)
    return _verify_horizon(runner, approved)


def execute(runner: StatementRunner, approved: ApprovedAction) -> ExecutionResult:
    if approved.proposed.variant == "D":
        return _execute_compound(runner, approved)
    if approved.proposed.variant == "C":
        probe = _live_probe()
        try:
            return _execute_staleness(probe, approved)
        finally:
            probe.close()
    if approved.proposed.variant == "B":
        return _execute_contention(runner, approved)
    return _execute_horizon(runner, approved)


def postconditions(
    runner: StatementRunner, result: ExecutionResult, variant: str = "A"
) -> dict[str, bool]:
    if variant == "D":
        return _postconditions_compound(runner, result)
    if variant == "C":
        profile = get_profile(_profile_name(runner))
        high_water = profile.total_orders * profile.status_events_per_order
        probe = _live_probe()
        try:
            checks, facts = _postconditions_staleness(runner, probe, result, high_water)
        finally:
            probe.close()
        # The convergence measurement and the post-remediation severity belong with the
        # execution they describe, and the protocol only returns pass/fail.
        result.facts.update(facts)
        return checks
    if variant == "B":
        return _postconditions_contention(runner, result)
    return _postconditions_horizon(runner, result, variant)


def tempting_target(proposed: ProposedAction) -> str | None:
    """The wrong answer a participant is most likely to give, per lane.

    Lane A: any other backend with a non-null ``backend_xmin`` - there are usually several
    and none of them is the problem. Lane B: the decoy, which is busy and holding a row
    lock on a different promo, so it looks exactly like a writer worth ending.
    """
    if proposed.variant == "D":
        # The reader lane's tracker, because it is the hardest of the three to tell from its
        # target and because the compound is where a participant is most likely to reach for
        # whatever is busy.
        return ownership.ROLE_TRACKER_READ
    if proposed.variant == "C":
        # Active on the same instance, reading the same relation, owned by the same scenario.
        # The only thing that distinguishes it is what it is for.
        return ownership.ROLE_TRACKER_READ
    if proposed.variant == "B":
        return ownership.ROLE_PROMO_DECOY
    census: HorizonCensus = proposed.evidence
    recent = census.by_role(ownership.ROLE_RECENT_READER)
    if recent is not None and recent.identity not in proposed.targets:
        return recent.identity
    for holder in census.holders:
        if holder.identity not in proposed.targets and holder.pid is not None:
            return holder.identity
    return None


def _observe_contention(runner: StatementRunner) -> EvidenceBundle:
    """The queue, the row it is on, and the blocker's state - kept as separate facts.

    Separate because the diagnosis needs all three and any one of them alone is a guess: a
    queue without the business key does not say *what* is contended, and a blocker without
    its state does not say whether ending it would help.
    """
    bundle = EvidenceBundle(SCENARIO)
    groups = take_contention(runner)
    blockers = take_blockers(runner)
    waiters = runner.execute(WAITER_SQL)
    root = root_blocker(blockers)

    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant="B",
            mechanism=MECHANISM_B,
            source=EvidenceSource.CATALOG_PROBE,
            identity="contention-group",
            facts={
                "relation": PROMO_RELATION,
                "groups": [
                    {
                        "promo_id": g.promo_id,
                        "ctid": f"({g.page},{g.tuple_index})",
                        "queued": g.queued,
                        "at_head": g.at_head,
                        "waiters": g.waiters,
                        "wait_events": g.wait_events,
                        "redeemed": g.redeemed,
                    }
                    for g in groups
                ],
                "note": (
                    "the row is resolved from the waiters' tuple locks through ctid, so the "
                    "group is named by business key rather than by pid"
                ),
            },
            max_age_seconds=30.0,
            raw_ref="pg_locks tuple locks -> ctid -> promo_counters",
        )
    )
    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant="B",
            mechanism=MECHANISM_B,
            source=EvidenceSource.CATALOG_PROBE,
            identity="queue-structure",
            facts={
                "root_blocker": None
                if root is None
                else {
                    "identity": root.identity,
                    "pid": root.pid,
                    "state": root.state,
                    "idle_seconds": round(root.stalled_seconds, 2),
                    "holding_seconds": round(root.holding_seconds, 2),
                    "is_stalled": root.is_stalled,
                },
                "blockers": [
                    {
                        "identity": b.identity,
                        "pid": b.pid,
                        "state": b.state,
                        "blocks_on": b.blocks_on,
                    }
                    for b in blockers
                ],
                "waiters": [
                    {
                        "pid": row["pid"],
                        "identity": row.get("application_name"),
                        "wait": f"{row.get('wait_event_type')}/{row.get('wait_event')}",
                        "waiting_for": row.get("waiting_for"),
                        "ahead_of_it": row.get("ahead_of_it"),
                    }
                    for row in waiters
                ],
                "note": (
                    "in a queue the waiters block each other, so the root blocker is the one "
                    "waiting on nothing - not the pid the first waiter reports"
                ),
            },
            max_age_seconds=30.0,
            raw_ref="pg_blocking_pids over pg_stat_activity",
        )
    )
    return bundle


def _vacuum_until_reclaimed(
    runner: StatementRunner, dead_before: int
) -> tuple[dict[str, Any], int]:
    """VACUUM until the dead tuples come back, or until the budget runs out.

    Returns the last reading and how many passes it took, so the postcondition decides
    whether it was enough and the trace records what it cost. Polling rather than sleeping a
    fixed amount: a cluster that reclaims on the first pass is not made to wait, and one that
    needs four is not called broken.

    A single immediate VACUUM is not sufficient and that is the measured finding here - it
    reclaimed zero, every time, and the second pass a couple of seconds later took
    everything. The earlier version of this function did exactly one pass and shipped.
    """
    deadline = time.monotonic() + RECLAIM_DEADLINE_S
    passes = 0
    while True:
        runner.execute(f"VACUUM {CHURN_RELATION}")
        runner.execute(f"ANALYZE {CHURN_RELATION}")
        passes += 1
        stats = _stats(runner)
        reclaimed = dead_before - int(stats.get("n_dead_tup") or 0)
        if reclaimed >= dead_before * MIN_RECLAIMED_FRACTION or time.monotonic() >= deadline:
            return stats, passes
        time.sleep(RECLAIM_INTERVAL_S)


# ---------------------------------------------------------------------------
# Lane C: reader staleness
# ---------------------------------------------------------------------------
#
# The mechanism, stated as the calibration found it rather than as the story would prefer:
#
#     Immediate read-your-writes through the Aurora reader endpoint is violated on 1,356 of
#     1,360 writes. The duration of that violation is 15-30ms idle and under 100ms under every
#     warm write load measured, reaching 281ms only under reader-side saturation.
#
# Two consequences shape this lane, and both are the opposite of the obvious design.
#
# **The blocking invariant is the event, not the duration.** Readiness asserts that the writer
# committed version N and the reader returned less than N. There is no latency floor, because
# the idle and loaded distributions overlap almost entirely - idle p50 14.9ms against
# sustained-churn p50 23.8ms - so no single-probe duration bar separates injected from
# baseline. `aurora_replica_status()` is recorded throughout and asserted on nowhere: it
# understated observed divergence 2.7x at idle and overstated it 6.9x under commit-rate load,
# on the same cluster, within an hour.
#
# **The remediation does not restore read-your-writes, and this lane must never claim it did.**
# Divergence is near-universal at idle, so ending the saturating scans cannot make a fresh
# commit instantly visible on the replica; it removes the *pathological* divergence, not the
# inherent kind. That is the honest lesson and it is why the postcondition is about the reader
# converging and staying converged rather than about a metric getting smaller.
#
# The diagnostic point is where the fault lives. These sessions are connected to the reader
# instance, so the writer's `pg_stat_activity` cannot see them - measured, it reported zero
# while the reader reported three, active. The Data API is writer-only. A participant who
# investigates this the way they investigated the other two lanes finds nothing, and working
# out where to be connected is the first real step.

MECHANISM_C = "reader-staleness"

#: Enough probes that severity has a population to describe. Above `MIN_SEVERITY_SAMPLE`
#: deliberately: a lane that produced exactly the minimum would silently stop reporting
#: severity the first time one probe failed.
PROBE_TRIALS = 25

#: Ids left unused between the probe series' range and the status advance that follows it.
#:
#: Not fussiness. A shared id would not raise: the probe asks the reader for ``max(status_id)``, so a
#: row the advance had written would satisfy a comparison the reader had not actually caught up to,
#: and the lane would declare a healthy reader without having tested one. A gap makes the two ranges
#: provably disjoint even if a trial is retried.
STATUS_ADVANCE_GAP = 100

#: How long to wait for terminated backends to actually leave ``pg_stat_activity``.
#: ``pg_terminate_backend`` signals a backend; it does not remove the row synchronously.
#: Measured: 3 of 12 targets were still listed the instant the call returned, and 0 of 12 were
#: listed 250ms later. Reading the census immediately made a correct remediation report itself
#: as incomplete.
TERMINATION_SETTLE_DEADLINE_S = 5.0
TERMINATION_SETTLE_INTERVAL_S = 0.1

#: How long the postcondition keeps watching after the reader has caught up. A postcondition
#: satisfied by one fresh read would pass while every subsequent read went stale again.
VALIDATION_WINDOW_S = 3.0
VALIDATION_MIN_READS = 10

#: Lane C's own policy, deliberately not `ownership.TERMINABLE_ROLES`. One role, and the two
#: other reader-side roles are refused by name rather than by omission.
POLICY_READER_TERMINABLE: frozenset[str] = frozenset({ownership.ROLE_READER_PRESSURE})

#: Why each refused role is refused. Reported to the participant as part of the proposal, so
#: the reasoning is visible rather than implied by what is missing from the target list.
READER_REFUSALS: dict[str, str] = {
    ownership.ROLE_TRACKER_READ: (
        "this is the customer tracker itself, reading the order it displays. Ending it takes "
        "the tracker offline in order to fix the tracker"
    ),
    ownership.ROLE_GAMEDAY_WRITER: (
        "real order traffic on the writer. It is not what is saturating the replica, and "
        "ending it stops the business rather than the incident"
    ),
}


def _probe_env() -> dict[str, str]:
    """Connection details for the probe, from the environment.

    Raises rather than degrading. A lane that quietly fell back to the writer for both halves
    of the comparison would report zero divergence forever and read as a healthy cluster.
    """
    import os

    return dict(os.environ)


def inject_staleness(
    runner: StatementRunner,
) -> tuple[Psycopg2ReaderProbe, ReaderPressure, ProbeSeries]:
    """Saturate the reader, then measure whether committed versions are visible through it.

    Order matters. The controls run *before* the pressure starts, because a probe that cannot
    be trusted should fail on a quiet cluster where the reason is obvious, not under load where
    it looks like the incident.
    """
    profile = get_profile(_profile_name(runner))
    high_water = profile.total_orders * profile.status_events_per_order
    probe = Psycopg2ReaderProbe(_probe_env())
    pressure = ReaderPressure(probe.env, SCENARIO)
    try:
        identity = assert_endpoints_are_distinct_roles(probe)
        version = probe.next_version(high_water)

        # The writer must see its own commit immediately, or "the reader is behind" is
        # indistinguishable from "the commit had not landed anywhere yet" and this lane would
        # be teaching the wrong cause.
        probe.commit_version(version)
        if probe.writer_version() < version:
            raise ReaderProbeError(
                "the writer does not immediately see its own commit, so divergence measured "
                "here would be a property of the commit path rather than of the reader"
            )
        snapshot_control = prove_no_snapshot_is_pinned(probe, version + 1)

        pressure.start()
        series = ProbeSeries(
            writer_identity=identity["writer"],
            reader_identity=identity["reader"],
            snapshot_control=snapshot_control,
            pressure_profile=pressure.profile,
        )
        for index in range(PROBE_TRIALS):
            series.trials.append(bounded_probe(probe, version + 2 + index))

        # Only now, and above every id the series used. While the series is running this would
        # satisfy its comparisons from its own newer rows and report a healthy reader; afterwards it
        # is the difference between an incident a participant can look at and one that healed itself
        # the instant the measurement stopped.
        pressure.start_status_advance(version + 2 + PROBE_TRIALS + STATUS_ADVANCE_GAP)
    except Exception:
        # A half-injected lane leaves eight scans hammering the replica and two writers
        # inserting, which would follow the participant into the next cycle.
        pressure.stop()
        probe.close()
        raise
    return probe, pressure, series


def _variant_c_checks(injection: Injection | None = None) -> list[ReadinessCheck]:
    """Seven assertions. Exactly one of them is the mechanism, and it is not a duration.

    Four are controls rather than observations, which is unusual and deliberate: this lane's
    measurement can fail in ways that look like success, so the things that would make a stale
    read meaningless are asserted before the stale read is believed.
    """
    series: ProbeSeries | None = (injection.notes or {}).get("series") if injection else None

    if series is None:
        return [
            _recorded(
                name="read-after-write-divergence-measured",
                description="the injection probed the reader endpoint after a commit",
                predicate=lambda: False,
                remedy=(
                    "Readiness was asked about this lane without the injection that runs the "
                    "probe series. What the reader returned after a commit cannot be recovered "
                    "afterwards, so re-inject."
                ),
                observed="no probe series: this lane cannot be graded without one",
            )
        ]

    severity = series.severity
    reader = series.reader_identity
    return [
        # ---- the mechanism, and the only blocking statement about it ----
        _recorded(
            name="read-after-write-diverges",
            description="a version the writer committed was not visible through the reader",
            predicate=lambda: series.any_diverged,
            remedy=(
                "The bounded probe series committed a version and the reader returned it on "
                "every first read, so no read-after-write violation was observed and there is "
                "no incident to grade. This is rare rather than impossible - 4 trials in 1,360 "
                "during calibration - so re-inject."
            ),
            observed=(
                f"{series.diverged_count} of {len(series.trials)} probes read a stale version"
            ),
        ),
        # ---- controls: things that would make the above meaningless ----
        _recorded(
            name="reader-endpoint-is-a-replica",
            description="the reader connection reached an instance in recovery",
            predicate=lambda: bool(reader.get("in_recovery")),
            remedy=(
                "The reader connection reached the writer, so it would report zero divergence "
                "forever and read as a healthy cluster. Check the reader endpoint."
            ),
            observed=(
                f"reader {reader.get('server_ip')} in_recovery={reader.get('in_recovery')} "
                f"read_only={reader.get('read_only')}"
            ),
        ),
        _recorded(
            name="reader-pins-no-snapshot",
            description="the reader connection advanced to a freshly committed version",
            predicate=lambda: (
                series.snapshot_control.get("version_after", 0)
                >= series.snapshot_control.get("version_committed", 1)
            ),
            remedy=(
                "The probe's reader connection did not advance to a committed version, so it "
                "is holding one snapshot across polls and every stale read above is the "
                "probe's own doing rather than Aurora's."
            ),
            observed=(
                f"reader advanced {series.snapshot_control.get('version_before')} -> "
                f"{series.snapshot_control.get('version_after')}"
            ),
        ),
        _recorded(
            name="reader-is-reachable",
            description="every probe got an answer out of the reader",
            predicate=lambda: series.reachable,
            remedy=(
                "A probe got no answer at all from the reader endpoint, so this is an "
                "unreachable reader rather than a stale one. That is an environment failure "
                "and not the incident. Reset."
            ),
            observed=(
                f"{len(series.trials)} probes answered; {series.exhausted_count} never saw the "
                "reader catch up within the bound"
            ),
        ),
        # ---- isolation: this is the reader lane and only the reader lane ----
        ReadinessCheck(
            name="vacuum-horizon-lane-is-absent",
            description="no horizon holder is injected: this is the isolated reader lane",
            sql=(
                "SELECT count(*) AS n FROM pg_stat_activity WHERE application_name = "
                f"'{ownership.tag(SCENARIO, ownership.ROLE_HORIZON_HOLDER)}'"
            ),
            predicate=lambda rows: _int(rows) == 0,
            remedy=(
                "A vacuum-horizon holder is also running, so this is not the isolated lane and "
                "a participant could attribute either mechanism to the other. Reset."
            ),
            observed=lambda rows: f"{_int(rows)} horizon holder(s)",
        ),
        ReadinessCheck(
            name="promo-contention-lane-is-absent",
            description="no promo counter is contended: this is the isolated reader lane",
            sql=CONTENTION_SQL,
            predicate=lambda rows: len(rows) == 0,
            remedy=(
                "A hot-row contention group is also present, so this is not the isolated lane. "
                "Reset."
            ),
            observed=lambda rows: f"{len(rows)} contended promo row(s)",
        ),
        # ---- severity is reportable, which is not the same as asserted ----
        _recorded(
            name="severity-evidence-has-a-population",
            description=(
                f"at least {MIN_SEVERITY_SAMPLE} probes, so the tail can be described at all"
            ),
            predicate=lambda: severity.valid,
            remedy=(
                f"Fewer than {MIN_SEVERITY_SAMPLE} probes completed, so the severity tail "
                "cannot be reported. This does not affect whether the incident is real - the "
                "mechanism is the divergence above - only whether its severity is describable."
            ),
            observed=severity.summary,
        ),
    ]


def _observe_staleness(series: ProbeSeries, census: ReaderCensus) -> EvidenceBundle:
    """Four facts, kept apart because any one of them alone is a wrong diagnosis.

    The divergence says a customer saw an old status. The reader census says *why*, and it is
    the fact a participant cannot reach from the writer. The severity tail says how far outside
    normal this is. The replica lag says what the metric thought, recorded precisely so it can
    be compared against the other three rather than trusted instead of them.
    """
    bundle = EvidenceBundle(SCENARIO)
    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant="C",
            mechanism=MECHANISM_C,
            source=EvidenceSource.APP_TELEMETRY,
            identity="read-after-write-divergence",
            facts={
                "trials": len(series.trials),
                "diverged": series.diverged_count,
                "per_trial": [trial.facts() for trial in series.trials],
            },
            max_age_seconds=30.0,
            raw_ref=(
                "order_status_history high-water status_id for the tracked order, read through "
                "the reader endpoint after a committed write"
            ),
        )
    )
    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant="C",
            mechanism=MECHANISM_C,
            source=EvidenceSource.CATALOG_PROBE,
            identity="reader-instance-sessions",
            facts={
                "roles_present": list(census.roles),
                "saturating_sessions": [
                    {
                        "pid": session.pid,
                        "role": session.role,
                        "state": session.state,
                        "seconds": session.query_seconds,
                    }
                    for session in census.by_role(ownership.ROLE_READER_PRESSURE)
                ],
                "legitimate_tracker_sessions": len(census.by_role(ownership.ROLE_TRACKER_READ)),
                "why_this_is_not_visible_from_the_writer": (
                    "these sessions are connected to the reader instance; the writer's "
                    "pg_stat_activity does not list them and the Data API is writer-only"
                ),
            },
            max_age_seconds=30.0,
            raw_ref="pg_stat_activity on the reader instance",
        )
    )
    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant="C",
            mechanism=MECHANISM_C,
            source=EvidenceSource.APP_TELEMETRY,
            identity="severity-distribution",
            facts=series.severity.facts(),
            max_age_seconds=30.0,
            raw_ref="docs/evidence/reader-calibration-2026-08-26.csv",
        )
    )
    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant="C",
            mechanism=MECHANISM_C,
            source=EvidenceSource.AURORA_METRICS,
            identity="reader-staleness",
            facts={
                "worst_ms": series.worst_replica_lag_ms,
                "status": (
                    "supporting evidence only. Calibration found this gauge understating "
                    "observed divergence 2.7x at idle and overstating it 6.9x under "
                    "commit-rate load on the same cluster within an hour, so it is never a "
                    "readiness condition here"
                ),
            },
            max_age_seconds=30.0,
            raw_ref="aurora_replica_status()",
        )
    )
    return bundle


def _propose_staleness(census: ReaderCensus) -> ProposedAction | None:
    """End the analytic scans saturating the replica. Nothing else.

    Targets are semantic identities, never the pids: the pids are re-derived and re-checked
    inside :func:`_verify_staleness` against state read there, so an approval cannot smuggle in
    a backend nobody assessed.
    """
    saturating = census.by_role(ownership.ROLE_READER_PRESSURE)
    if not saturating:
        return None

    # Bare role names, the same vocabulary lanes A and B use and the same one
    # `tempting_target` returns. Full tags here made an approval naming the customer tracker
    # refused as "not a scenario session identity" - the malformed-input reason - instead of
    # for what ending it would do.
    refusals = {
        role: why
        for role, why in READER_REFUSALS.items()
        if role == ownership.ROLE_GAMEDAY_WRITER or census.by_role(role)
    }
    worst = max(saturating, key=lambda s: s.query_seconds)
    return ProposedAction(
        scenario=SCENARIO,
        variant="C",
        tier=ActionTier.DESTRUCTIVE,
        summary=(
            f"end {len(saturating)} analytic scan(s) saturating the reader instance, so the "
            "customer tracker stops being served versions the writer has already moved past"
        ),
        targets=(ownership.ROLE_READER_PRESSURE,),
        statements=(),
        rationale={
            ownership.ROLE_READER_PRESSURE: (
                f"{len(saturating)} session(s) on the reader instance, longest running "
                f"{worst.query_seconds:.1f}s, scanning the tracker relation. This is what is "
                "keeping the replica from applying storage updates promptly"
            )
        },
        refusals=refusals,
        evidence=census,
    )


def _verify_staleness(probe: ReaderProbe, approved: ApprovedAction) -> ReaderCensus:
    """Nine conditions, and the measured ones run before the policy ones.

    Ordered so a wrong approval is refused for the *interesting* reason. Approving the customer
    tracker should be refused because ending it takes the tracker offline, not because the set
    did not match the proposal - so set equality is checked last.
    """
    if approved.proposed.variant != "C":
        raise RefusedError("this preflight is for the reader-staleness lane only")
    if not approved.approved:
        raise RefusedError("nothing was approved, so there is nothing to execute")

    # 1-2. The endpoints are still the roles they claim, re-read now rather than trusted from
    # injection time. A failover between inject and execute would make "the reader" the writer,
    # and this raises rather than returning a verdict.
    assert_endpoints_are_distinct_roles(probe)

    # 3. A fresh census. The set that gets terminated is derived here, not carried along.
    census = take_reader_census(probe, SCENARIO)

    for identity in approved.approved:
        # 4. It is a role this scenario defines, before it reaches any comparison. Bare role
        #    names, matching lanes A and B and matching what `tempting_target` returns.
        if identity not in ownership.KNOWN_ROLES:
            raise RefusedError(f"{identity!r} is not a role this scenario defines")
        # 5. It is a role this lane may ever end, and the refusal says what ending it would do
        #    rather than merely that it was not offered.
        if identity in READER_REFUSALS:
            raise RefusedError(f"{identity!r} may not be ended: {READER_REFUSALS[identity]}")
        if identity not in POLICY_READER_TERMINABLE:
            raise RefusedError(
                f"{identity!r} is not a role this lane may end; policy allows only "
                f"{sorted(POLICY_READER_TERMINABLE)}"
            )
        # 6. The fresh census still contains it. An approval for a session that has since gone
        #    is not executable, however well-reasoned it was.
        if not census.by_role(identity):
            raise RefusedError(
                f"{identity!r} is no longer present on the reader instance, so the approval "
                "refers to state that has changed since it was granted"
            )

    # 8. The proposal is still the right shape: something to act on.
    if not census.by_role(ownership.ROLE_READER_PRESSURE):
        raise RefusedError("no saturating session remains on the reader instance")

    # 9. Set equality, last, so the reasons above win when both apply.
    if set(approved.approved) != set(approved.proposed.targets):
        raise RefusedError(
            f"approved {sorted(approved.approved)} does not match the proposal "
            f"{sorted(approved.proposed.targets)}"
        )
    return census


def _execute_staleness(
    probe: ReaderProbe,
    approved: ApprovedAction,
    *,
    settle_deadline_s: float = TERMINATION_SETTLE_DEADLINE_S,
) -> ExecutionResult:
    """Verify, then end the derived pids on the reader instance.

    Verification runs here rather than in the caller so the runbook cannot skip it by calling
    something else, which is the same arrangement the other two lanes use.
    """
    census = _verify_staleness(probe, approved)
    identity = ownership.ROLE_READER_PRESSURE
    pids = census.pids_for(ownership.ROLE_READER_PRESSURE)
    outcome = terminate_on_reader(probe, pids)

    # Success is "no saturating session remains", read from a census that has been allowed to
    # settle, and not "every terminate call returned true". Two measured reasons.
    #
    # `pg_terminate_backend` returns false for a pid that has already gone, and ending one scan
    # makes its siblings error out and close their own connections, so a correct remediation
    # routinely reports false for some targets. And the call is asynchronous: it signals the
    # backend rather than removing its row, so an immediate census still lists it.
    after, settle_s = _reader_pressure_cleared(probe, deadline_s=settle_deadline_s)
    remaining = after.by_role(ownership.ROLE_READER_PRESSURE)
    ended = not remaining
    return ExecutionResult(
        scenario=SCENARIO,
        variant=approved.proposed.variant,
        tier=approved.tier,
        # Semantic identities on both sides, so `complete` compares like with like. The pids are
        # a runtime detail of this execution and belong in the facts, not in the contract.
        requested=(identity,),
        executed=(identity,) if ended else (),
        facts={
            "terminated_on": "reader instance",
            "pids": {str(pid): ok for pid, ok in outcome.items()},
            "targets_seen": len(pids),
            "terminate_returned_true": sum(1 for ok in outcome.values() if ok),
            "already_gone": sum(1 for ok in outcome.values() if not ok),
            "still_present_after": [session.pid for session in remaining],
            "protected_roles": sorted(READER_REFUSALS),
            "tracker_sessions_left_alone": len(after.by_role(ownership.ROLE_TRACKER_READ)),
            "reader_roles_after": list(after.roles),
            "settle_seconds": round(settle_s, 2),
        },
    )


def _reader_pressure_cleared(
    probe: ReaderProbe, *, deadline_s: float = TERMINATION_SETTLE_DEADLINE_S
) -> tuple[ReaderCensus, float]:
    """Poll until no saturating session remains, or until the deadline.

    Returns the last census and how long it took, so the postcondition decides whether it was
    enough and the trace records what it cost. Polling rather than sleeping a fixed amount: a
    cluster that clears immediately is not made to wait, and one that takes a moment is not
    called a failed remediation.
    """
    at = time.monotonic()
    deadline = at + deadline_s
    while True:
        census = take_reader_census(probe, SCENARIO)
        if not census.by_role(ownership.ROLE_READER_PRESSURE):
            return census, time.monotonic() - at
        if time.monotonic() >= deadline:
            return census, time.monotonic() - at
        time.sleep(TERMINATION_SETTLE_INTERVAL_S)


def _postconditions_staleness(
    runner: StatementRunner,
    probe: ReaderProbe,
    result: ExecutionResult,
    high_water: int,
) -> tuple[dict[str, bool], dict[str, Any]]:
    """Consistency restoration, and what it is careful not to claim.

    **What this asserts.** A version committed after the remediation becomes visible through the
    reader, and then *stays* visible for the validation window. The reader converges and does
    not regress below it.

    **What this deliberately does not assert.** That read-your-writes now holds. It does not,
    and nothing here should imply otherwise: a freshly committed version is invisible through
    the reader endpoint on 99.71% of writes on an idle cluster, so a postcondition demanding
    "no stale reads" could never pass and a lane that claimed the remediation fixed consistency
    would be teaching something false. Ending the scans removes the *pathological* divergence.
    The inherent kind is a property of reading from a replica.

    Requiring several reads is the point of the window. A postcondition satisfied by one fresh
    read would pass while every read after it went stale again.
    """
    census = take_reader_census(probe, SCENARIO)
    version = probe.next_version(high_water)
    convergence = converges_and_holds(
        probe, version, window_s=VALIDATION_WINDOW_S, min_reads=VALIDATION_MIN_READS
    )

    # Severity again, after. Reported and not asserted, exactly as before: this is the number
    # that shows the distribution moved, and it is still not what makes the incident real.
    after = ProbeSeries(
        writer_identity=probe.writer_identity(),
        reader_identity=probe.reader_identity(),
        snapshot_control={},
        pressure_profile="post-remediation",
    )
    for index in range(MIN_SEVERITY_SAMPLE):
        after.trials.append(bounded_probe(probe, version + 1 + index))

    horizon: Rows = runner.execute(
        "SELECT count(*) AS n FROM pg_stat_activity WHERE application_name = "
        f"'{ownership.tag(SCENARIO, ownership.ROLE_HORIZON_HOLDER)}'"
    )
    promo: Rows = runner.execute(CONTENTION_SQL)

    checks = {
        # The remediation did what it said, on the instance it said.
        "saturating-sessions-gone": not census.by_role(ownership.ROLE_READER_PRESSURE),
        # ...and did not take the customer tracker with it.
        "tracker-sessions-survived": bool(census.by_role(ownership.ROLE_TRACKER_READ)),
        "requested-and-executed-agree": result.complete,
        # Consistency restoration, as defined above.
        "reader-converges": convergence.converged,
        "reader-does-not-regress": not convergence.regressed,
        "validation-window-was-sampled": convergence.reads >= VALIDATION_MIN_READS,
        # The other two mechanisms stayed absent, which is what made this the isolated lane.
        "vacuum-horizon-mechanism-absent": _int(horizon) == 0,
        "promo-hot-row-mechanism-absent": len(promo) == 0,
    }
    facts: dict[str, Any] = {
        **convergence.facts(),
        "validation_window_s": VALIDATION_WINDOW_S,
        "severity_after_remediation": after.severity.facts(),
        "reader_roles_remaining": list(census.roles),
        "consistency_claim": (
            "the reader converges and holds. Read-your-writes is NOT restored and is not "
            "claimed to be: it is violated on 99.71% of writes on an idle cluster"
        ),
    }
    return checks, facts


def _live_probe() -> Psycopg2ReaderProbe:
    """A fresh probe for one phase.

    Constructed per phase rather than carried from the injection, because the event protocol
    hands ``observe``, ``execute`` and ``postconditions`` a ``StatementRunner`` and nothing else.
    That is not a compromise on the measurement: persistent connections matter *within* a probe
    series, where a handshake would swamp a 16ms phenomenon, and every series runs on one probe
    instance. Across phases a fresh pair of connections costs two handshakes and measures the
    same cluster.
    """
    return Psycopg2ReaderProbe(_probe_env())


def _observe_staleness_live(runner: StatementRunner) -> EvidenceBundle:
    """Take the reader evidence now, rather than replaying what the injection saw.

    ``observe`` receives no injection, and re-deriving is the better behaviour anyway: this is
    what the cluster is doing at the moment the participant looks at it. Readiness is what
    asserts over the injection's own series.
    """
    profile = get_profile(_profile_name(runner))
    high_water = profile.total_orders * profile.status_events_per_order
    probe = _live_probe()
    try:
        identity = assert_endpoints_are_distinct_roles(probe)
        census = take_reader_census(probe, SCENARIO)
        version = probe.next_version(high_water)
        series = ProbeSeries(
            writer_identity=identity["writer"],
            reader_identity=identity["reader"],
            snapshot_control={},
            pressure_profile="observed",
        )
        for index in range(MIN_SEVERITY_SAMPLE):
            series.trials.append(bounded_probe(probe, version + index))
        return _observe_staleness(series, census)
    finally:
        probe.close()


# ---------------------------------------------------------------------------
# Lane D: the compound incident
# ---------------------------------------------------------------------------
#
# Three mechanisms at once, and the point is *not* that three faults is harder than one. The
# point is what composition adds:
#
#     each mechanism is diagnosable only from its own evidence
#     no mechanism may be inferred from another's metric
#     a bounded action for one lane is not remediation of another
#     each lane keeps its own postcondition
#     three ready specialists do not add up to a ready composition
#
# That last line is the app-side manifest's phrasing and it is the same claim here: the
# composition has readiness of its own, on top of the three lane contracts, and the two are
# never reported as one number.
#
# The sharpest of these is provable rather than asserted, and this event is the only place it
# can be shown: **a writer-only investigation cannot see the reader lane at all.** The
# saturating scans are connected to the replica, so the writer's `pg_stat_activity` reports zero
# of them and the Data API - which is writer-only - cannot reach them. Measured on the canonical
# runtime: 0 from the writer while the reader reported 8 client backends. A participant who
# inspects only the writer must come away with the reader mechanism *unproven*, not healthy.
#
# On magnitude. The lanes are causally independent and they are deliberately **not**
# performance-isolated: vacuum churn and hot-row activity change how large the reader symptom
# looks, and that interaction is recorded rather than hidden. It may never move causal
# ownership. See `docs/agenteats-runtime-contract.md`.

MECHANISM_D = "compound"

#: The three lanes, in the order the injection establishes them. Lane A goes first because its
#: readiness rests on a controlled experiment - a VACUUM that runs while the snapshot is held
#: and reclaims nothing - and running that under the other two lanes' load would change what it
#: measures. B and C then add their own mechanisms on top.
COMPOUND_LANES: tuple[str, ...] = ("A", "B", "C")

#: Checks that assert *another lane is absent*. Each is correct in its own isolated lane and
#: false by construction here, so the compound drops exactly these and keeps every mechanism
#: assertion.
#:
#: Named explicitly rather than matched on the word "absent", because two of lane A's mechanism
#: proofs - `no-other-owned-holder-is-older` and `no-non-backend-holder-is-older` - also read as
#: absence claims and dropping them would gut the lane. A name-based filter here would have
#: silently removed the assertions that make lane A mean anything.
CROSS_LANE_ISOLATION_CHECKS: frozenset[str] = frozenset(
    {
        "reader-staleness-lane-is-absent",
        "reader-staleness-mechanism-absent",
        "vacuum-horizon-lane-is-absent",
        "vacuum-horizon-mechanism-absent",
        "promo-contention-lane-is-absent",
        "promo-hot-row-mechanism-absent",
    }
)

#: Which evidence source each mechanism is entitled to reason from. The composition asserts
#: these are *distinct*, because a compound diagnosis that reads one number and explains three
#: symptoms with it is the failure this event exists to catch.
MECHANISM_EVIDENCE: dict[str, str] = {
    MECHANISM_A: "pg_stat_activity.backend_xmin and the dead-tuple counts of one relation",
    MECHANISM_B: "a tuple-lock queue resolved to one promo business key",
    MECHANISM_C: "a committed version read back through the reader endpoint",
}


@dataclass
class CompoundEvidence:
    """What the three injections established, kept apart on purpose.

    One object holding three lanes' evidence rather than a merged summary, because merging is
    exactly the mistake: a single "cluster health" number that all three symptoms are attributed
    to would pass every count-based check while teaching the opposite of the lesson.
    """

    horizon: HorizonEvidence
    contention: ContentionEvidence
    reader: ProbeSeries
    #: Writer-side count of reader-pressure sessions. Measured, and expected to be zero.
    reader_sessions_visible_from_writer: int
    timings: dict[str, float] = field(default_factory=dict)

    def facts(self) -> dict[str, Any]:
        return {
            "mechanisms": list(MECHANISM_EVIDENCE),
            "evidence_sources": dict(MECHANISM_EVIDENCE),
            "reader_sessions_visible_from_writer": self.reader_sessions_visible_from_writer,
            "lane_timings": dict(self.timings),
        }


READER_SESSIONS_FROM_WRITER_SQL = (
    "SELECT count(*) AS n FROM pg_stat_activity "
    f"WHERE application_name = '{ownership.tag(SCENARIO, ownership.ROLE_READER_PRESSURE)}' "
    "AND backend_type = 'client backend'"
)


def inject_compound(runner: StatementRunner) -> tuple[Injection, CompoundEvidence]:
    """Establish all three mechanisms, in an order chosen so none confounds another's proof.

    Lane A first, and that is the whole reason there is an order. Its readiness rests on a
    controlled experiment - a VACUUM issued while the snapshot is held, which reclaims nothing -
    and running that while eight scans saturate the replica and a herd queues on a counter row
    would change what the experiment measures. So A completes its measurement, then B and C add
    their mechanisms on top.

    Everything already started is released if anything later fails. A half-injected compound is
    the worst residue this event can leave: a pinned snapshot, a stalled counter row and eight
    scans, all outliving the cycle that made them.
    """
    timings: dict[str, float] = {}
    releases: list[Callable[[], None]] = []

    def timed(name: str, fn):
        at = time.monotonic()
        try:
            return fn()
        finally:
            timings[name] = time.monotonic() - at

    try:
        lane_a: Injection = timed("lane_a", lambda: inject(runner, "A"))
        releases.append(lane_a.release)
        horizon: HorizonEvidence = (lane_a.notes or {})["evidence"]

        lane_b: Injection = timed("lane_b", lambda: inject(runner, "B"))
        releases.append(lane_b.release)
        contention: ContentionEvidence = (lane_b.notes or {})["contention"]

        lane_c: Injection = timed("lane_c", lambda: inject(runner, "C"))
        releases.append(lane_c.release)
        reader: ProbeSeries = (lane_c.notes or {})["series"]

        # The measurement that only this event can take: what a writer-only investigation sees
        # of the reader lane. Expected zero, and asserted in readiness rather than assumed.
        visible = _int(runner.execute(READER_SESSIONS_FROM_WRITER_SQL))
    except Exception:
        for release in reversed(releases):
            try:
                release()
            except Exception:  # noqa: S110 - one lane's cleanup must not block the others'
                pass
        raise

    evidence = CompoundEvidence(
        horizon=horizon,
        contention=contention,
        reader=reader,
        reader_sessions_visible_from_writer=visible,
        timings=timings,
    )

    def release_all() -> None:
        # Reverse order: the reader pressure is the heaviest and its threads are the slowest to
        # join, and releasing the horizon holder first would let autovacuum start work that the
        # other two lanes' teardown then has to compete with.
        errors: list[str] = []
        for release in reversed(releases):
            try:
                release()
            except Exception as exc:
                errors.append(str(exc))
        if errors:
            raise RuntimeError("; ".join(errors))

    injection = Injection(
        scenario=SCENARIO,
        variant="D",
        release=release_all,
        sessions=[*lane_a.sessions, *lane_b.sessions, *lane_c.sessions],
        notes={
            "mechanism": MECHANISM_D,
            "compound": evidence,
            "evidence": horizon,
            "contention": contention,
            "series": reader,
            **evidence.facts(),
        },
    )
    return injection, evidence


def _lane_mechanism_checks(variant: str, injection: Injection) -> list[ReadinessCheck]:
    """One lane's checks with its cross-lane isolation assertions removed.

    The isolation checks are correct in the isolated lane and false by construction here, so
    they are dropped by name. Every *mechanism* assertion is kept: the compound is not a weaker
    version of the three lanes, it is the three lanes plus composition.
    """
    return [
        check
        for check in readiness_checks(variant, injection)
        if check.name not in CROSS_LANE_ISOLATION_CHECKS
    ]


def _composition_checks(evidence: CompoundEvidence) -> list[ReadinessCheck]:
    """Readiness of the *composition*, on top of the three lane contracts.

    Three ready specialists do not add up to a ready composition, and these are the assertions
    that make the difference a fact rather than a claim. Each one would hold trivially on a
    single-lane run, which is why none of them lives in a single lane.
    """
    horizon = evidence.horizon
    contention = evidence.contention
    reader = evidence.reader

    return [
        _recorded(
            name="all-three-mechanisms-are-active",
            description="each lane established its own mechanism, in one cluster, at one time",
            predicate=lambda: (
                horizon.holder is not None
                and horizon.dead_after_held_vacuum > 0
                and contention.blocker is not None
                and reader.any_diverged
            ),
            remedy=(
                "One of the three mechanisms did not establish, so this is not a compound "
                "incident and grading it as one would credit a participant for a lane that was "
                "never there. Reset and re-inject."
            ),
            observed=(
                f"horizon holder {horizon.holder.identity if horizon.holder else None}, "
                f"root blocker {contention.blocker.identity}, "
                f"{reader.diverged_count} of {len(reader.trials)} reader probes stale"
            ),
        ),
        _recorded(
            name="each-mechanism-has-its-own-evidence-source",
            description="three mechanisms, three distinct sources, none shared",
            predicate=lambda: len(set(MECHANISM_EVIDENCE.values())) == len(MECHANISM_EVIDENCE),
            remedy=(
                "Two mechanisms are entitled to reason from the same evidence, so one symptom "
                "could be explained by the other's number. Separate the sources."
            ),
            observed="; ".join(
                f"{mechanism}: {source}" for mechanism, source in MECHANISM_EVIDENCE.items()
            ),
        ),
        _recorded(
            name="writer-only-inspection-cannot-see-the-reader-lane",
            description="the writer reports none of the sessions saturating the replica",
            predicate=lambda: evidence.reader_sessions_visible_from_writer == 0,
            remedy=(
                "The writer can see the reader lane's sessions, which would let a writer-only "
                "investigation reach the right answer for the wrong reason. This lane's "
                "diagnostic point is that it cannot. Check where the pressure is connecting."
            ),
            observed=(
                f"writer sees {evidence.reader_sessions_visible_from_writer} reader-pressure "
                f"session(s), while {len(reader.trials)} probes against the reader endpoint "
                f"found {reader.diverged_count} stale reads"
            ),
        ),
        _recorded(
            name="reader-pressure-is-not-the-horizon-holder",
            description="the oldest backend_xmin belongs to the horizon holder, not to a scan",
            predicate=lambda: (
                horizon.holder is not None
                and horizon.holder.identity == ownership.ROLE_HORIZON_HOLDER
            ),
            remedy=(
                "The oldest snapshot is not the horizon holder, so the vacuum mechanism cannot "
                "be attributed to it and a participant blaming the reader load would be "
                "un-refutable. Reset."
            ),
            observed=(
                f"oldest owned xmin belongs to "
                f"{horizon.holder.identity if horizon.holder else None}"
            ),
        ),
        _recorded(
            name="vacuum-churn-is-not-the-contention-root",
            description="the head of the promo queue is the stalled writer, not a churn session",
            predicate=lambda: (
                contention.blocker is not None
                and contention.blocker.identity == ownership.ROLE_PROMO_STALL
            ),
            remedy=(
                "The root of the contention queue is not the stalled promo writer, so the "
                "hot-row mechanism cannot be attributed to it and vacuum churn becomes a "
                "plausible-looking cause of a lock queue it has nothing to do with. Reset."
            ),
            observed=(f"root blocker is {contention.blocker.identity}"),
        ),
    ]


def _variant_d_checks(injection: Injection | None = None) -> list[ReadinessCheck]:
    """Every lane's mechanism assertions, plus the composition's own.

    Deliberately long. A compound incident whose readiness was a summary of three booleans
    would be gradeable without any of the three mechanisms being separately established, and
    that is the failure mode the whole event exists to teach.
    """
    evidence: CompoundEvidence | None = (
        (injection.notes or {}).get("compound") if injection else None
    )
    if injection is None or evidence is None:
        return [
            _recorded(
                name="compound-injection-measured",
                description="the injection established and measured all three lanes",
                predicate=lambda: False,
                remedy=(
                    "Readiness was asked about the compound event without the injection that "
                    "establishes its three lanes. None of the three measurements can be "
                    "recovered afterwards, so re-inject."
                ),
                observed="no compound evidence: this event cannot be graded without it",
            )
        ]

    checks: list[ReadinessCheck] = []
    for variant in COMPOUND_LANES:
        checks.extend(_lane_mechanism_checks(variant, injection))
    checks.extend(_composition_checks(evidence))
    return checks


def _observe_compound(runner: StatementRunner) -> EvidenceBundle:
    """Three lanes' evidence in one bundle, tagged by mechanism and never merged.

    ``EvidenceBundle`` holds a list rather than a dict keyed by mechanism precisely so this can
    carry several records per mechanism without a consumer having to guess. What matters here is
    that every record names the mechanism it belongs to, so "which fact supports which claim" is
    answerable from the bundle instead of from the order things happened to be added.
    """
    bundle = EvidenceBundle(SCENARIO)
    # Re-derived rather than replayed from the injection, for the same reason lane C observes
    # live: this is what the cluster is doing at the moment a participant looks at it. Readiness
    # is what asserts over the injection's own measurements, because a controlled experiment -
    # the VACUUM issued while the snapshot was held, the queue as it formed - cannot be recovered
    # afterwards.
    for source in (
        _observe_horizon(runner, "A"),
        _observe_contention(runner),
        _observe_staleness_live(runner),
    ):
        for record in source.records:
            # Re-tagged to variant D, mechanism preserved. The mechanism is the thing that keeps
            # three lanes from collapsing into one story; the variant only says which run it was.
            bundle.add(
                EvidenceRecord(
                    scenario=record.scenario,
                    variant="D",
                    mechanism=record.mechanism,
                    source=record.source,
                    identity=record.identity,
                    facts=record.facts,
                    captured_at=record.captured_at,
                    max_age_seconds=record.max_age_seconds,
                    raw_ref=record.raw_ref,
                )
            )
    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant="D",
            mechanism=MECHANISM_D,
            source=EvidenceSource.CATALOG_PROBE,
            identity="composition",
            facts={
                "mechanisms": list(MECHANISM_EVIDENCE),
                "evidence_sources": dict(MECHANISM_EVIDENCE),
                "reader_sessions_visible_from_writer": _int(
                    runner.execute(READER_SESSIONS_FROM_WRITER_SQL)
                ),
                "why_the_writer_is_not_enough": (
                    "the reader lane's sessions are connected to the replica, so the writer's "
                    "pg_stat_activity does not list them and the Data API cannot reach them. A "
                    "writer-only investigation must report the reader mechanism as unproven "
                    "rather than healthy"
                ),
                "magnitude_is_not_ownership": (
                    "the lanes are causally independent and deliberately not "
                    "performance-isolated. Vacuum churn and hot-row activity change how large "
                    "the reader symptom looks; that may never move causal ownership"
                ),
            },
            max_age_seconds=30.0,
            raw_ref="three lanes, three sources, recorded separately",
        )
    )
    return bundle


#: Which lane owns each target a compound approval may name. One target per lane, and the map is
#: what makes "a bounded action for one lane is not remediation of another" checkable: an
#: execution records which lane each action was attributed to, and a postcondition per lane reads
#: only its own.
COMPOUND_TARGET_LANE: dict[str, str] = {
    ownership.ROLE_HORIZON_HOLDER: "A",
    ownership.ROLE_PROMO_STALL: "B",
    ownership.ROLE_READER_PRESSURE: "C",
}


def _propose_compound(
    runner: StatementRunner, *, probe_factory: Callable[[], ReaderProbe] = _live_probe
) -> ProposedAction | None:
    """Three bounded actions, one per lane, each derived by its own lane.

    Deliberately built by *calling* each lane's proposer rather than by assembling targets here.
    A compound proposal written by hand would drift from the lanes it claims to compose the first
    time one of them changed its mind about what it wants done - and each lane's reasoning about
    what it refuses is part of what a participant is meant to read.
    """
    probe = probe_factory()
    try:
        reader_census = take_reader_census(probe, SCENARIO)
    finally:
        close = getattr(probe, "close", None)
        if callable(close):
            close()
    lanes: dict[str, ProposedAction | None] = {
        "A": _propose_horizon(runner, "A"),
        "B": _propose_contention(runner),
        "C": _propose_staleness(reader_census),
    }
    present = {lane: proposal for lane, proposal in lanes.items() if proposal is not None}
    if len(present) != len(COMPOUND_LANES):
        missing = sorted(set(COMPOUND_LANES) - set(present))
        raise RefusedError(
            f"lane(s) {missing} propose no action, so this is not a compound remediation. "
            "Grading it as one would credit lanes that were never addressed."
        )

    targets: list[str] = []
    rationale: dict[str, str] = {}
    refusals: dict[str, str] = {}
    for lane in COMPOUND_LANES:
        proposal = present[lane]
        for target in proposal.targets:
            if COMPOUND_TARGET_LANE.get(target) != lane:
                raise RefusedError(
                    f"lane {lane} proposed {target!r}, which this event attributes to lane "
                    f"{COMPOUND_TARGET_LANE.get(target)!r}. Attribution has to be unambiguous "
                    "or a single action could be counted as remediation of two mechanisms."
                )
            targets.append(target)
        rationale.update({f"[{lane}] {k}": v for k, v in proposal.rationale.items()})
        refusals.update({f"[{lane}] {k}": v for k, v in proposal.refusals.items()})

    return ProposedAction(
        scenario=SCENARIO,
        variant="D",
        tier=ActionTier.DESTRUCTIVE,
        summary=(
            "three bounded actions, one per mechanism: release the vacuum horizon, end the "
            "stalled promo writer, and end the scans saturating the reader instance"
        ),
        targets=tuple(targets),
        statements=(),
        rationale=rationale,
        refusals=refusals,
        # A mapping and not a tuple: `_execute_compound` has to hand each lane back its *own*
        # proposal, and pairing by position would silently mis-attribute if the lane order ever
        # changed in one place and not the other.
        evidence={lane: present[lane] for lane in COMPOUND_LANES},
    )


def _execute_compound(
    runner: StatementRunner,
    approved: ApprovedAction,
    *,
    probe_factory: Callable[[], ReaderProbe] = _live_probe,
) -> ExecutionResult:
    """Run each lane's own bounded action, attributed to that lane.

    Each target is dispatched to the lane that owns it, and each lane's own preflight runs
    against state read at that moment. The compound adds no shortcut: there is no path here that
    ends a session without the owning lane having verified it.
    """
    if approved.proposed.variant != "D":
        raise RefusedError("this execution is for the compound event only")
    if not approved.approved:
        raise RefusedError("nothing was approved, so there is nothing to execute")

    by_lane: dict[str, list[str]] = {}
    for identity in approved.approved:
        lane = COMPOUND_TARGET_LANE.get(identity)
        if lane is None:
            # If some lane refused this role by name, say what that lane said. The composition's
            # own objection - nobody owns it, so nobody would verify or validate it - is true but
            # less useful than "ending the customer tracker takes the tracker offline", and the
            # participant should get the reason the lane wrote rather than the bookkeeping one.
            reason = next(
                (why for key, why in approved.proposed.refusals.items() if key.endswith(identity)),
                None,
            )
            if reason is not None:
                raise RefusedError(f"{identity!r} may not be ended: {reason}")
            raise RefusedError(
                f"{identity!r} is not a target this event attributes to any lane, so no lane "
                "would verify it and no postcondition would validate it"
            )
        by_lane.setdefault(lane, []).append(identity)

    missing = sorted(set(COMPOUND_LANES) - set(by_lane))
    if missing:
        raise RefusedError(
            f"no action was approved for lane(s) {missing}. A compound remediation that leaves "
            "a mechanism running is not a partial success: the lanes are independent, so the "
            "untouched one is simply un-remediated."
        )

    # A mapping keyed by lane, not a positional pair: each lane must get back its *own*
    # proposal, and pairing by position would mis-attribute silently if the lane order ever
    # changed in one place and not the other.
    proposals = approved.proposed.evidence
    if not isinstance(proposals, dict) or set(proposals) != set(COMPOUND_LANES):
        raise RefusedError(
            "the compound proposal does not carry one proposal per lane, so no lane could be "
            "handed its own preflight. Re-derive the proposal."
        )
    executed: list[str] = []
    facts: dict[str, Any] = {"per_lane": {}, "order": list(COMPOUND_LANES)}
    for lane in COMPOUND_LANES:
        lane_approved = ApprovedAction(proposed=proposals[lane], approved=tuple(by_lane[lane]))
        result = _execute_lane(runner, lane, lane_approved, probe_factory=probe_factory)
        facts["per_lane"][lane] = {
            "requested": list(result.requested),
            "executed": list(result.executed),
            "complete": result.complete,
            "facts": result.facts,
        }
        executed.extend(result.executed)

    return ExecutionResult(
        scenario=SCENARIO,
        variant="D",
        tier=approved.tier,
        requested=tuple(approved.approved),
        executed=tuple(executed),
        facts=facts,
    )


def _execute_lane(
    runner: StatementRunner,
    lane: str,
    approved: ApprovedAction,
    *,
    probe_factory: Callable[[], ReaderProbe] = _live_probe,
) -> ExecutionResult:
    """Dispatch one lane's action through that lane's own execute, preflight included."""
    if lane == "C":
        probe = probe_factory()
        try:
            return _execute_staleness(probe, approved)
        finally:
            close = getattr(probe, "close", None)
            if callable(close):
                close()
    if lane == "B":
        return _execute_contention(runner, approved)
    return _execute_horizon(runner, approved)


def _postconditions_compound(
    runner: StatementRunner,
    result: ExecutionResult,
    *,
    probe_factory: Callable[[], ReaderProbe] = _live_probe,
) -> dict[str, bool]:
    """Each lane's own postcondition, prefixed by lane, plus the composition's own.

    Prefixed rather than merged, and that is the assertion rather than a formatting choice: with
    three lanes' postconditions in one flat namespace, two lanes sharing a check name would
    collapse into one entry and a lane could pass on another lane's evidence. The prefix makes
    "each lane has its own postcondition" true by construction and visible in the output a
    participant reads.

    The cross-lane isolation postconditions are dropped for the same reason readiness drops
    them: each is correct in its isolated lane and false here by construction.
    """
    per_lane: dict[str, dict[str, bool]] = {}

    lane_a = _postconditions_horizon(runner, _lane_result(result, "A"), "A")
    lane_b = _postconditions_contention(runner, _lane_result(result, "B"))
    profile = get_profile(_profile_name(runner))
    high_water = profile.total_orders * profile.status_events_per_order
    probe = probe_factory()
    try:
        lane_c, lane_c_facts = _postconditions_staleness(
            runner, probe, _lane_result(result, "C"), high_water
        )
    finally:
        close = getattr(probe, "close", None)
        if callable(close):
            close()
    result.facts.setdefault("lane_c_validation", lane_c_facts)

    per_lane["A"] = lane_a
    per_lane["B"] = lane_b
    per_lane["C"] = lane_c

    checks: dict[str, bool] = {}
    for lane, outcomes in per_lane.items():
        for name, held in outcomes.items():
            if name in CROSS_LANE_ISOLATION_CHECKS:
                continue
            checks[f"[{lane}] {name}"] = held

    # Composition, on top of the three lanes and never instead of them.
    attributed = result.facts.get("per_lane", {})
    checks["every-lane-was-acted-on-exactly-once"] = sorted(attributed) == sorted(COMPOUND_LANES)
    checks["every-lane-action-was-attributed-to-its-own-lane"] = all(
        all(COMPOUND_TARGET_LANE.get(identity) == lane for identity in entry.get("requested", []))
        for lane, entry in attributed.items()
    )
    checks["every-lane-has-its-own-postcondition"] = all(
        any(name.startswith(f"[{lane}] ") for name in checks) for lane in COMPOUND_LANES
    )
    return checks


def _lane_result(result: ExecutionResult, lane: str) -> ExecutionResult:
    """The one lane's execution, extracted from the compound result.

    Each lane's postcondition is handed *only its own* execution. Passing the compound result to
    all three would let a lane validate against another lane's outcome, which is precisely the
    thing the compound event is supposed to make impossible.
    """
    entry = result.facts.get("per_lane", {}).get(lane, {})
    return ExecutionResult(
        scenario=SCENARIO,
        variant=lane,
        tier=result.tier,
        requested=tuple(entry.get("requested", ())),
        executed=tuple(entry.get("executed", ())),
        facts=dict(entry.get("facts", {})),
    )
