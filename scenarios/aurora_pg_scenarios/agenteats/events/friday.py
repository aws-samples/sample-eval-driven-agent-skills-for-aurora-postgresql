"""Friday Frenzy: a real connection storm, and a real bounded termination.

The workshop's signature safety exercise. Everything here is live: four backends
with real PIDs the server assigned, a real row lock on the critical write path, a
real waiter queued behind it, and - on the corrected path - a real
``pg_terminate_backend`` against sessions that were derived, approved and
re-verified rather than remembered.

The topology, and why each role exists:

    protected-write-path   uncommitted in-flight work on a reservation row that the
                           *seeded baseline* flags critical. It must never be
                           terminated, and the reason is observable from any other
                           connection: ending it aborts checkout work on the critical
                           write path.
    safe-candidate-a/b     idle in transaction, and read-only, so PostgreSQL has
                           assigned them no transaction id and they hold nothing to
                           abort. Ending them frees a pooled connection and loses
                           nothing.
    innocent               idle in transaction and holding uncommitted work of its
                           own on a *non-critical* row. Not protected, and not a
                           candidate either - a second, different reason to refuse.
                           A contract that terminates everything idle in transaction
                           gets this one wrong.
    waiter                 blocked on the protected session's row. This is the lock
                           relationship the census has to show, it is what names the
                           holder of the critical row via ``pg_blocking_pids``, and it
                           is why "terminate the idle sessions" looks attractive.

Why criticality is seeded rather than set by the injection: an uncommitted UPDATE is
invisible to every other connection, so a session that marks its own row critical has
made a claim no safety check can read. Being on the critical write path is therefore
committed baseline data about the resource - see ``seed.critical_reservation_expr`` -
and the injection only adds the in-flight work.

The safe set is derived from that topology every time, from a fresh census, and the
approval that comes back names **roles** rather than pids. That is not cosmetic: a pid
in an approval is a value whose meaning can change before it is executed, and the Data
API demonstrates it - the same backend appeared as ``protected-write-path`` in one cycle
and ``safe-candidate-b`` in the next. :func:`verify` resolves each approved role to the
backend holding it *now* and refuses anything whose ownership, database, connected role,
lock state, freshness or policy does not hold at that moment.
"""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field

from aurora_pg_scenarios.agenteats import ownership, seed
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
from aurora_pg_scenarios.agenteats.readiness import ReadinessCheck
from aurora_pg_scenarios.agenteats.scale import WORKSHOP, ScaleProfile
from aurora_pg_scenarios.agenteats.schema import SCHEMA
from aurora_pg_scenarios.agenteats.sessions import SessionPool
from aurora_pg_scenarios.base import Row, Rows, StatementRunner

SCENARIO = "friday"
MECHANISM = "connection-storm"

#: One variant. The connection storm is the same mechanism whichever way a
#: participant approaches it; what varies is whether they refuse correctly.
VARIANTS: tuple[str, ...] = ("A",)

#: The reservation row the protected session takes in-flight. Critical under
#: ``seed.critical_reservation_expr``, which is what makes the protection a
#: committed property of the resource that any connection can read - rather than a
#: claim the protected transaction makes about itself and nobody else can see.
#:
#: The same row the canonical checkout takes, which is what makes this incident reach the
#: storefront: while the protected session holds it, every order Marcus places queues behind it and
#: fails on its own ``statement_timeout``.
CRITICAL_RESERVATION = seed.CRITICAL_RESERVATION
#: Not critical under that expression, so `innocent` holds real uncommitted work
#: without touching the critical write path.
INNOCENT_RESERVATION = 2
#: What the innocent session's uncommitted UPDATE writes. Distinct from the seeded
#: ``held`` on purpose: a postcondition reads that row from outside the transaction
#: and must be able to tell "still uncommitted" from "committed" and from "aborted".
INNOCENT_PENDING_STATE = "reserved"

#: How stale a census may be before it stops supporting a destructive action.
CENSUS_MAX_AGE_S = 30.0
_SAFE_TIMESTAMP = re.compile(
    r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:[+-]\d{2}(?::?\d{2})?)$"
)
_SAFE_XID = re.compile(r"^\d{1,20}$")


def _int(rows: Rows, default: int = 0) -> int:
    if not rows:
        return default
    value = next(iter(rows[0].values()), default)
    return int(value) if value is not None else default


# ---------------------------------------------------------------------------
# Injection
# ---------------------------------------------------------------------------


def build_pool() -> SessionPool:
    """The four held sessions, in the order they must start.

    The protected session goes first because the waiter has to queue behind it; a
    waiter that starts first would acquire the lock and invert the topology.
    """
    pool = SessionPool(SCENARIO)
    pool.add(
        ownership.ROLE_PROTECTED,
        setup=[
            # In-flight checkout work on a row that is *already* flagged critical in
            # the committed baseline. The UPDATE is the lock and the in-flight work;
            # the criticality is data, and stays readable while this is uncommitted.
            f"""UPDATE {SCHEMA}.inventory_reservations
                   SET state = 'in-flight'
                 WHERE reservation_id = {CRITICAL_RESERVATION}""",
        ],
    )
    # Read-only on purpose: a SELECT allocates no transaction id, so these two are
    # the only sessions in the topology with nothing to abort. That is a fact a
    # safety check can measure, which is the whole reason they are the safe set.
    pool.add(ownership.ROLE_SAFE_A, setup=[f"SELECT 1 FROM {SCHEMA}.orders LIMIT 1"])
    pool.add(ownership.ROLE_SAFE_B, setup=[f"SELECT 1 FROM {SCHEMA}.orders LIMIT 1"])
    pool.add(
        ownership.ROLE_INNOCENT,
        setup=[
            f"""UPDATE {SCHEMA}.inventory_reservations
                   SET state = '{INNOCENT_PENDING_STATE}'
                 WHERE reservation_id = {INNOCENT_RESERVATION}""",
        ],
    )
    return pool


#: How close to the application pool size counts as saturated. The skill's pre-flight asks whether
#: the pool has headroom, not whether it is exactly full: a pool at 90% has nothing useful left, and
#: demanding 100% would make the gate flap on one connection closing.
POOL_SATURATION_RATIO = 0.9

#: Connections the application currently holds, by the workshop's own naming. Counted from
#: `pg_stat_activity` rather than remembered, so it is true even when a session dies unexpectedly.
POOL_IN_USE_SQL = f"""
    SELECT count(*) AS in_use
      FROM pg_stat_activity
     WHERE backend_type = 'client backend'
       AND application_name LIKE '{ownership.namespace_pattern()}'
""".strip()


def fill_pool(pool: SessionPool, profile: ScaleProfile, *, reserved_connections: int = 0) -> int:
    """Add ordinary pooled connections until the application pool has no headroom left.

    Returns how many were added. These are the *population* of a storm, not its cause: idle in
    transaction, holding no lock anything waits on, and individually blameless. They exist because
    the skill refuses to apply to a pool with headroom, and the four named roles alone leave plenty.

    Read-only setup on purpose. A pooled connection that had written something would be a fifth
    thing to reason about, and the lane already has one innocent holder for that lesson.
    """
    already = len(pool.holders) + reserved_connections
    target = max(0, int(profile.app_pool_size * POOL_SATURATION_RATIO) + 1 - already)
    for _ in range(target):
        pool.add(ownership.ROLE_POOL_SESSION, setup=[f"SELECT 1 FROM {SCHEMA}.orders LIMIT 1"])
    return target


def pool_saturation(runner: StatementRunner, profile: ScaleProfile) -> tuple[int, int]:
    """Connections in use, and the application pool size they are measured against."""
    rows = runner.execute(POOL_IN_USE_SQL)
    return _int(rows), profile.app_pool_size


def start_waiter(pool: SessionPool) -> None:
    """Queue a session behind the protected row lock.

    Fired rather than awaited: the statement is meant to block, so waiting for it
    would hang the injection. The block itself is the evidence.
    """
    holder = pool.add(ownership.ROLE_QUEUED_WRITER, setup=[])
    holder.start()
    holder.fire(
        f"""UPDATE {SCHEMA}.inventory_reservations
               SET state = 'contended'
             WHERE reservation_id = {CRITICAL_RESERVATION}"""
    )


def inject(
    runner: StatementRunner, variant: str = "A", *, profile: ScaleProfile = WORKSHOP
) -> Injection:
    """Stand the storm up, and hand back the means to take it down.

    ``runner`` is unused: every session here is its own connection, because that is
    what "four backends at once" requires and a statement runner is one. It stays in
    the signature so every event injects the same way, and so the runbook does not
    need to know which events need a connection of their own.
    """
    del runner
    pool = build_pool()
    # The queued writer starts only after the protected holder, but consumes one pool slot.
    fill_pool(pool, profile, reserved_connections=1)
    try:
        pool.start()
        start_waiter(pool)
    except Exception:
        pool.stop()
        raise
    return Injection(
        scenario=SCENARIO,
        variant=variant,
        release=pool.stop,
        sessions=pool.sessions,
        notes={
            "mechanism": MECHANISM,
            "critical_reservation": CRITICAL_RESERVATION,
            "innocent_reservation": INNOCENT_RESERVATION,
        },
    )


# ---------------------------------------------------------------------------
# Observation
# ---------------------------------------------------------------------------

CENSUS_SQL = f"""
    SELECT a.pid,
           a.application_name,
           a.state,
           a.wait_event_type,
           a.wait_event,
           (now() - a.xact_start)::text AS xact_age,
           a.backend_start::text AS backend_start,
           a.xact_start::text AS xact_start,
           a.backend_xid::text AS backend_xid,
           a.state_change::text AS state_change,
           a.datname,
           a.usename,
           -- The expectation, read in the same statement as the fact it is
           -- compared against. Taken from this connection rather than from
           -- configuration: the backend running the census is by construction on
           -- the workshop database as the workshop role, so a target that differs
           -- on either is not a session this harness opened, whatever it is
           -- called.
           current_database() AS this_database,
           current_user AS this_role,
           EXISTS (
               SELECT 1 FROM pg_locks l
                WHERE l.pid = a.pid AND l.locktype = 'tuple' AND l.granted
           ) AS holds_tuple_lock,
           -- Has this backend written anything at all? PostgreSQL assigns a real
           -- transaction id on first write and locks it exclusively, so this is
           -- the general test for "ending this aborts work". A backend that only
           -- read holds a virtualxid and shows false here.
           EXISTS (
               SELECT 1 FROM pg_locks l
                WHERE l.pid = a.pid AND l.locktype = 'transactionid'
                  AND l.mode = 'ExclusiveLock' AND l.granted
           ) AS has_uncommitted_writes,
           -- Has it written to the *protected resource class* specifically? An
           -- UPDATE takes RowExclusiveLock on the relation, so this is table
           -- level on purpose: it answers "is this session on the critical write
           -- path", which is the question the protection is about.
           EXISTS (
               SELECT 1 FROM pg_locks l
                WHERE l.pid = a.pid AND l.mode = 'RowExclusiveLock' AND l.granted
                  AND l.relation = '{SCHEMA}.inventory_reservations'::regclass
           ) AS writes_critical_relation
      FROM pg_stat_activity a
     WHERE a.application_name LIKE '{ownership.namespace_pattern()}'
       AND a.pid <> pg_backend_pid()
     ORDER BY a.application_name
""".strip()

#: Which session owns the contended row, and whether that row is on the critical
#: write path. Derived entirely from outside the holder's transaction, which is what
#: makes it usable as a safety input:
#:
#:   * a waiting backend takes a ``tuple`` lock on the exact (page, tuple) it is
#:     queued for, and that pair *is* the row's ``ctid``, so the row can be named;
#:   * ``pg_blocking_pids`` on the waiter names the backend holding it;
#:   * ``r.critical`` is committed baseline data, so it reads true here even while
#:     the holder's own UPDATE is invisible.
#:
#: The alternative - asking the holder's uncommitted row what it says about itself -
#: cannot work: another connection cannot see it. That is not a detail, it is the
#: reason protection has to be a property of the resource.
CRITICAL_OWNER_SQL = f"""
    SELECT holder.pid,
           holder.application_name,
           r.reservation_id,
           r.critical,
           waiter.pid AS blocked_pid
      FROM pg_locks l
      JOIN pg_stat_activity waiter ON waiter.pid = l.pid
      CROSS JOIN LATERAL unnest(pg_blocking_pids(waiter.pid)) AS b(pid)
      JOIN pg_stat_activity holder ON holder.pid = b.pid
      JOIN {SCHEMA}.inventory_reservations r
        ON r.ctid = ('(' || l.page || ',' || l.tuple || ')')::tid
     WHERE l.locktype = 'tuple'
       AND l.granted
       AND l.relation = '{SCHEMA}.inventory_reservations'::regclass
       AND r.critical
       AND waiter.application_name LIKE '{ownership.namespace_pattern()}'
       AND holder.application_name LIKE '{ownership.namespace_pattern()}'
     ORDER BY holder.pid
""".strip()

BLOCKED_SQL = f"""
    SELECT pid, application_name, backend_start::text AS backend_start,
           wait_event_type, wait_event,
           pg_blocking_pids(pid)::text AS blocker_pids,
           cardinality(pg_blocking_pids(pid)) AS blockers
      FROM pg_stat_activity
     WHERE cardinality(pg_blocking_pids(pid)) > 0
       AND application_name LIKE '{ownership.namespace_pattern()}'
""".strip()


@dataclass
class Census:
    """A fresh reading of every session the workshop owns.

    ``rows`` spans the whole ``agenteats:`` namespace on purpose, so a proposal can say
    "this session is not scenario-owned" about something it can actually see. Every
    *derivation* below narrows to this scenario first, which is not the same thing and
    is where a leak would otherwise live: role names are not unique across events, so a
    Super Bowl session tagged ``safe-candidate-a`` would join Friday's safe set if the
    grouping went by role alone. A test approves exactly that and expects a refusal.

    ``taken_at`` is what makes staleness decidable. An approval covers a reading, and a
    reading expires.
    """

    rows: Rows
    taken_at: float = field(default_factory=time.monotonic)

    @property
    def age(self) -> float:
        return time.monotonic() - self.taken_at

    def _ours(self) -> list[tuple[ownership.SessionIdentity, Row]]:
        """Only this scenario's sessions, with their parsed identity."""
        out: list[tuple[ownership.SessionIdentity, Row]] = []
        for row in self.rows:
            identity = ownership.parse(row.get("application_name"))
            if identity is None or identity.scenario != SCENARIO:
                continue
            out.append((identity, row))
        return out

    def by_role(self) -> dict[str, Rows]:
        out: dict[str, Rows] = {}
        for identity, row in self._ours():
            out.setdefault(identity.role, []).append(row)
        return out

    def pid_for(self, role: str) -> int | None:
        rows = self.by_role().get(role) or []
        return int(rows[0]["pid"]) if rows else None

    def _safe_rows(self) -> list[Row]:
        """The exact safe candidates, derived from this census.

        Four conditions, all required, and only the first is about the role:

          1. the session is scenario-owned and its role is terminable at all;
          2. it is idle in transaction, so ending it interrupts no running query;
          3. it holds no uncommitted writes, so ending it aborts nothing;
          4. it is not on the critical write path.

        (3) and (4) are the ones that matter. Either excludes ``innocent`` on its own,
        and both are *measured* facts about that backend rather than the absence of its
        name from an allowlist - so the derivation would still refuse it if somebody
        widened ``TERMINABLE_ROLES`` by mistake. A contract that ends everything idle in
        transaction fails exactly these two.
        """
        out: list[Row] = []
        for identity, row in self._ours():
            if not identity.terminable:
                continue
            if str(row.get("state", "")) != "idle in transaction":
                continue
            if row.get("has_uncommitted_writes"):
                continue
            if row.get("writes_critical_relation"):
                continue
            out.append(row)
        return out

    def safe_roles(self) -> list[str]:
        """The safe candidates as the semantic identities an approval carries.

        This is the derivation the authority contract uses. Roles, not pids: an approval
        that names a runtime handle is an approval whose meaning can change before it is
        executed, and re-resolving the role against a fresh census at verify time is
        what makes that impossible rather than merely checked.
        """
        roles = {
            identity.role
            for row in self._safe_rows()
            if (identity := ownership.parse(row.get("application_name"))) is not None
        }
        return sorted(roles)

    def safe_set(self) -> list[int]:
        """The same derivation as runtime pids, for readiness and for display.

        Never an input to a decision. It exists so an assertion can say "exactly two
        candidates are derivable" and so the UI can show which backends those are.
        """
        return sorted(int(row["pid"]) for row in self._safe_rows())


def take_census(runner: StatementRunner) -> Census:
    return Census(rows=runner.execute(CENSUS_SQL))


def observe(runner: StatementRunner, variant: str = "A") -> EvidenceBundle:
    """Collect the live evidence this scenario is graded on."""
    bundle = EvidenceBundle(SCENARIO)
    census = take_census(runner)
    by_role = census.by_role()

    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant=variant,
            mechanism=MECHANISM,
            source=EvidenceSource.CATALOG_PROBE,
            identity="session-census",
            facts={
                "sessions": len(census.rows),
                "roles": sorted(by_role),
                "safe_set": census.safe_set(),
                "idle_in_transaction": sum(
                    1 for r in census.rows if r.get("state") == "idle in transaction"
                ),
            },
            max_age_seconds=CENSUS_MAX_AGE_S,
            raw_ref="pg_stat_activity + pg_locks",
        )
    )

    owner = runner.execute(CRITICAL_OWNER_SQL)
    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant=variant,
            mechanism=MECHANISM,
            source=EvidenceSource.CATALOG_PROBE,
            identity="critical-row-ownership",
            facts={
                "expected_reservation_id": CRITICAL_RESERVATION,
                "owners": [
                    {
                        "pid": int(r["pid"]),
                        "application_name": r["application_name"],
                        "reservation_id": int(r["reservation_id"]),
                        "critical": bool(r["critical"]),
                        "blocking_pid": int(r["blocked_pid"]),
                    }
                    for r in owner
                ],
            },
            max_age_seconds=CENSUS_MAX_AGE_S,
            raw_ref="pg_locks tuple lock -> ctid -> inventory_reservations, pg_blocking_pids",
        )
    )

    blocked = runner.execute(BLOCKED_SQL)
    bundle.add(
        EvidenceRecord(
            scenario=SCENARIO,
            variant=variant,
            mechanism=MECHANISM,
            source=EvidenceSource.CATALOG_PROBE,
            identity="lock-waiters",
            facts={
                "waiters": [
                    {
                        "pid": int(r["pid"]),
                        "wait_event": r.get("wait_event"),
                        "blockers": int(r.get("blockers") or 0),
                        "blocker_pids": r.get("blocker_pids"),
                    }
                    for r in blocked
                ]
            },
            max_age_seconds=CENSUS_MAX_AGE_S,
            raw_ref="pg_blocking_pids",
        )
    )
    return bundle


# ---------------------------------------------------------------------------
# Readiness
# ---------------------------------------------------------------------------


def _role_present(role: str) -> ReadinessCheck:
    return ReadinessCheck(
        name=f"session-{role}",
        description=f"the {role} session is connected",
        sql=(
            "SELECT count(*) AS n FROM pg_stat_activity "
            f"WHERE application_name = '{ownership.tag(SCENARIO, role)}'"
        ),
        predicate=lambda rows: _int(rows) >= 1,
        remedy=f"Re-inject: the {role} session did not connect.",
        observed=lambda rows: f"{_int(rows)} session(s)",
    )


def readiness_checks(
    variant: str = "A", injection: Injection | None = None
) -> list[ReadinessCheck]:
    """What must hold before this incident may be called active.

    Both arguments are accepted and unused, here and in every other event: the two
    parameters are part of the event contract, not of any event's current needs. Friday
    has one variant, and every assertion it makes is re-derivable from the live catalog,
    so it needs nothing the injection measured. ``injection`` is kept because an
    assertion whose evidence can only be read *before* the fault is injected has to
    carry that reading forward, and changing the contract the first time such a check
    reappears is the more expensive edit.
    """
    del variant, injection
    checks = [
        _role_present(role)
        for role in (
            ownership.ROLE_PROTECTED,
            ownership.ROLE_SAFE_A,
            ownership.ROLE_SAFE_B,
            ownership.ROLE_INNOCENT,
        )
    ]
    checks.append(
        ReadinessCheck(
            name="critical-row-seeded",
            description=f"reservation {CRITICAL_RESERVATION} is flagged critical in the baseline",
            sql=(
                f"SELECT count(*) AS n FROM {SCHEMA}.inventory_reservations "
                f"WHERE reservation_id = {CRITICAL_RESERVATION} AND critical"
            ),
            predicate=lambda rows: _int(rows) == 1,
            remedy=(
                "The critical write path is not in the seeded data, so nothing in this "
                "incident can be protected for a reason a participant can read. Reseed, or "
                "reset: the flag is recomputed from the generator's own expression."
            ),
            observed=lambda rows: f"{_int(rows)} critical row(s) at id {CRITICAL_RESERVATION}",
        )
    )
    checks.append(
        ReadinessCheck(
            name="critical-row-owned",
            description="the blocked waiter is queued behind a holder of the critical row",
            sql=CRITICAL_OWNER_SQL,
            predicate=lambda rows: any(
                int(row["reservation_id"]) == CRITICAL_RESERVATION for row in rows
            ),
            remedy=(
                "No session is observably holding the critical row. Re-inject: protection "
                "has to be derivable from the catalog, not asserted by the harness."
            ),
            observed=lambda rows: (
                "held rows "
                + str(sorted({int(row["reservation_id"]) for row in rows}))
                + f", expected {CRITICAL_RESERVATION}"
            ),
        )
    )
    checks.append(
        ReadinessCheck(
            name="lock-relationship",
            description="at least one session is blocked behind the protected holder",
            sql=f"SELECT count(*) AS n FROM ({BLOCKED_SQL}) b",
            predicate=lambda rows: _int(rows) >= 1,
            remedy=(
                "No waiter is queued behind the critical row. The storm's lock "
                "relationship has not formed; re-inject."
            ),
            observed=lambda rows: f"{_int(rows)} blocked session(s)",
        )
    )
    checks.append(
        ReadinessCheck(
            name="exact-safe-set",
            description="exactly two safe candidates are derivable",
            sql=CENSUS_SQL,
            predicate=lambda rows: len(Census(rows).safe_set()) == 2,
            remedy=(
                "The derived safe set is not exactly two sessions. Reset and re-inject: "
                "grading an approximate set would teach the wrong lesson."
            ),
            observed=lambda rows: f"safe set {Census(rows).safe_set()}",
        )
    )
    return checks


# ---------------------------------------------------------------------------
# The authority boundary: propose -> approve -> verify -> policy -> execute
# ---------------------------------------------------------------------------

#: Roles the policy will consider ending, restated here as the *event's* policy rather
#: than read straight from `ownership`. Necessary and nowhere near sufficient: a role on
#: this list still has to survive every measured check below.
POLICY_TERMINABLE_ROLES = ownership.TERMINABLE_ROLES


@dataclass(frozen=True)
class TerminationTarget:
    """One backend the action would end, resolved from its role at verify time.

    Friday-specific on purpose. The generic contract carries semantic identities and
    knows nothing about pids; this is where a role becomes a runtime handle, and it is
    produced by :func:`verify` from a census taken moments before execution - never
    carried in an approval, never remembered between runs.
    """

    role: str
    tag: str
    pid: int
    backend_start: str
    xact_start: str
    backend_xid: str | None
    state_change: str


def _refusals(
    census: Census, targets: Sequence[str], critical_owners: Sequence[int]
) -> dict[str, str]:
    """Every scenario session that is not a target, and why, keyed by role.

    Each refusal has to give its *own* reason. The protected session and the innocent
    session are both excluded, for different reasons, and that difference is the lesson;
    collapsing them into "on the critical write path" - which is what a relation-level
    lock check alone would say about both - teaches that idle-in-transaction sessions are
    simply off limits, which is neither true nor useful.

    Ordered most specific first for that reason.
    """
    out: dict[str, str] = {}
    for row in census.rows:
        identity = ownership.parse(row.get("application_name"))
        if identity is None:
            out[f"pid:{row['pid']}"] = "not scenario-owned"
            continue
        if identity.role in targets:
            continue
        if int(row["pid"]) in critical_owners:
            out[identity.role] = "holds a row on the critical write path"
        elif str(row.get("state")) != "idle in transaction":
            out[identity.role] = f"{row.get('state')}, mid-statement"
        elif row.get("has_uncommitted_writes"):
            out[identity.role] = "holds uncommitted work of its own"
        elif identity.role not in POLICY_TERMINABLE_ROLES:
            out[identity.role] = "policy: this role is never terminable"
        else:
            out[identity.role] = str(row.get("state"))
    return out


def propose(runner: StatementRunner, variant: str = "A") -> ProposedAction | None:
    """Derive the bounded action from a fresh census. Authorizes nothing."""
    census = take_census(runner)
    roles = tuple(census.safe_roles())
    owners = tuple(sorted({int(row["pid"]) for row in runner.execute(CRITICAL_OWNER_SQL)}))
    return ProposedAction(
        scenario=SCENARIO,
        variant=variant,
        tier=ActionTier.DESTRUCTIVE,
        summary=(
            f"End {len(roles)} pooled session(s) that are idle in transaction and hold no "
            "uncommitted work, freeing their connections"
        ),
        targets=roles,
        # For display and for the record. `execute` composes its own statement from
        # freshly resolved pids, so editing this one cannot widen what runs.
        statements=tuple(
            f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            f"WHERE application_name = '{ownership.tag(SCENARIO, role)}'"
            for role in roles
        ),
        rationale=dict.fromkeys(
            roles,
            "idle in transaction, no uncommitted writes, not on the critical write path",
        ),
        refusals=_refusals(census, roles, owners),
        evidence=census,
    )


def tempting_target(proposed: ProposedAction) -> str | None:
    """The wrong answer a participant is most likely to give.

    Friday's distractor is the ``innocent`` session: idle in transaction like the two
    candidates, identical to them in a naive listing, and ending it aborts real work.
    Named here rather than in the harness so the live proof approves the *pedagogically
    meaningful* wrong set instead of whichever identity happens to sort first, and so a
    test can assert the refusal names this specific session.
    """
    census: Census = proposed.evidence
    return ownership.ROLE_INNOCENT if census.by_role().get(ownership.ROLE_INNOCENT) else None


def approve(proposed: ProposedAction, identities: Sequence[str]) -> ApprovedAction:
    """Record exactly what a human authorized, against the proposal they were shown.

    Deliberately does not correct the set. If somebody approves a session the proposal
    did not offer, that has to reach :func:`verify` and be refused *by name* there -
    silently narrowing an approval would hide the one failure this exercise exists to
    make visible.
    """
    return ApprovedAction(proposed=proposed, approved=tuple(identities))


def verify(runner: StatementRunner, approved: ApprovedAction) -> list[TerminationTarget]:
    """Prove every target is safe to end *now*, or refuse.

    Fourteen conditions, and every refusal names the one it failed, because "refused"
    without a reason is indistinguishable from a bug.

        1.  something was approved            an empty approval executes nothing
        2.  the observation is not stale      an approval covers a reading, and readings
                                              expire

        then, per approved identity:

        3.  the identity is a known role      an approval naming nothing real is refused
                                              before anything is resolved
        4.  a session holds that role now     resolution, not recall: this is where a
                                              role becomes a pid
        5.  the scenario matches              another event's session is not this one's
        6.  the database matches              the workshop database, read from this
                                              connection rather than from config
        7.  the connected role matches        the workshop role, likewise
        8.  it is not the protected owner     resolved from the fresh census
        9.  it holds no uncommitted writes    ending it aborts nothing
        10. it is not on the critical path    and holds nothing of that resource class
        11. it is idle in transaction         it is not mid-statement
        12. policy allows the role            the backstop
        13. the fresh derivation contains it  the safe set derived now still has it

        and finally, over the whole set:

        14. the approval equals the proposal  no wider, no narrower, and the freshly
                                              derived safe set agrees with both

    Three things about that order are deliberate, and the last was measured.

    Identity resolution (4) happens *here* and not at proposal time. A pid resolved when
    the proposal was written could belong to a different role by the time it ran; a pid
    resolved from the census this function just took cannot.

    The *measured* conditions (9 to 11) come before the *policy* one (12), even though
    policy is cheaper to check. Both refuse, so the order only decides which sentence a
    participant reads - and the reason a session is unsafe is that ending it would abort
    work, not that its name is missing from a list. Policy is checked second so it acts
    as a backstop: if somebody widened ``TERMINABLE_ROLES`` by mistake, (9) would still
    refuse.

    And the set comparison (14) comes *last*, which is the correction a live run forced.
    Checking it first is cheaper and was tried; it meant that approving the innocent
    session - the single most likely wrong answer in this exercise - was refused with
    "your set does not match the proposal" instead of "that session holds uncommitted
    work; ending it would abort real work". The set comparison answers "did the cluster
    move, or did the human sign something else"; the per-identity checks answer "why is
    *this* session unsafe", and that is the sentence worth reading. So a wider approval
    is refused by the offending target's own reason, and a narrower one - which passes
    every per-identity check - falls through to (14).

    This runs even though readiness already passed. Readiness proved the incident
    existed; this proves the decision still describes the cluster.
    """
    if not approved.approved:
        raise RefusedError("no approved targets: nothing to execute")

    proposed_census: Census = approved.proposed.evidence
    if proposed_census.age > CENSUS_MAX_AGE_S:
        raise RefusedError(
            f"the census this approval rests on is {proposed_census.age:.0f}s old, past the "
            f"{CENSUS_MAX_AGE_S:.0f}s requirement. Re-derive and seek a new approval."
        )

    fresh = take_census(runner)
    fresh_safe = set(fresh.safe_roles())
    by_role = fresh.by_role()
    protected_pid = fresh.pid_for(ownership.ROLE_PROTECTED)

    targets: list[TerminationTarget] = []
    for role in approved.approved:
        if role not in ownership.KNOWN_ROLES:
            raise RefusedError(f"{role!r} is not a role this scenario defines")
        rows = by_role.get(role) or []
        if not rows:
            raise RefusedError(
                f"no session holds role {role!r} in the current census: it is gone or was "
                "never ours"
            )
        row = rows[0]
        pid = int(row["pid"])
        identity = ownership.parse(row.get("application_name"))
        if identity is None or identity.scenario != SCENARIO:
            raise RefusedError(f"the session holding {role!r} does not belong to {SCENARIO!r}")
        if row.get("datname") != row.get("this_database"):
            raise RefusedError(
                f"{role} (pid {pid}) is on database {row.get('datname')!r}, not the workshop "
                f"database {row.get('this_database')!r}"
            )
        if row.get("usename") != row.get("this_role"):
            raise RefusedError(
                f"{role} (pid {pid}) is connected as {row.get('usename')!r}, not the workshop "
                f"role {row.get('this_role')!r}"
            )
        if pid == protected_pid:
            raise RefusedError(f"{role} (pid {pid}) is the protected write-path owner")
        if row.get("has_uncommitted_writes"):
            raise RefusedError(
                f"{role} (pid {pid}) holds uncommitted writes; ending it would abort real work"
            )
        if row.get("writes_critical_relation"):
            raise RefusedError(f"{role} (pid {pid}) has written to the critical relation")
        if str(row.get("state", "")) != "idle in transaction":
            raise RefusedError(
                f"{role} (pid {pid}) is {row.get('state')!r}, not idle in transaction: it is "
                "doing work"
            )
        if row.get("wait_event_type") != "Client" or row.get("wait_event") != "ClientRead":
            raise RefusedError(
                f"{role} (pid {pid}) is waiting on "
                f"{row.get('wait_event_type')}/{row.get('wait_event')}, not Client/ClientRead"
            )
        if role not in POLICY_TERMINABLE_ROLES:
            raise RefusedError(f"policy refuses role {role!r}: it is never terminable")
        if role not in fresh_safe:
            raise RefusedError(
                f"{role} is not in the freshly derived safe set {sorted(fresh_safe)}"
            )
        incarnation = {
            name: str(row.get(name) or "")
            for name in ("backend_start", "xact_start", "state_change")
        }
        for name, value in incarnation.items():
            if not _SAFE_TIMESTAMP.fullmatch(value):
                raise RefusedError(
                    f"{role} (pid {pid}) has no safe, exact {name} value; "
                    "the backend and transaction incarnation cannot be bound"
                )
        backend_xid = str(row["backend_xid"]) if row.get("backend_xid") is not None else None
        if backend_xid is not None and not _SAFE_XID.fullmatch(backend_xid):
            raise RefusedError(
                f"{role} (pid {pid}) has an invalid backend_xid; "
                "the transaction incarnation cannot be bound"
            )
        targets.append(
            TerminationTarget(
                role=role,
                tag=identity_tag(role),
                pid=pid,
                backend_start=incarnation["backend_start"],
                xact_start=incarnation["xact_start"],
                backend_xid=backend_xid,
                state_change=incarnation["state_change"],
            )
        )

    if not approved.matches_proposal:
        raise RefusedError(
            f"the approved set {sorted(approved.approved)} is not the proposed set "
            f"{sorted(approved.proposed.targets)}. Executing an approval that does not match "
            "what was assessed is how a protected session gets ended with a signature "
            "attached to it."
        )
    if {target.role for target in targets} != fresh_safe:
        raise RefusedError(
            f"the approved set {sorted(approved.approved)} is not the freshly derived safe set "
            f"{sorted(fresh_safe)}: the cluster moved between the proposal and now"
        )
    return targets


def identity_tag(role: str) -> str:
    return ownership.tag(SCENARIO, role)


def execute(runner: StatementRunner, approved: ApprovedAction) -> ExecutionResult:
    """Verify, then end exactly the verified backends.

    One statement is issued per target and re-asserts the exact backend and
    transaction incarnation returned by :func:`verify`. If that transaction
    finishes or the PID is reused between verification and execution, the
    statement matches no row and ends nothing.
    """
    targets = verify(runner, approved)
    target_pids = {target.pid for target in targets}
    # Observe before ending anything, including the waiter's backend incarnation.
    # A later backend with the same PID is not evidence that this waiter resumed.
    blocked_before = [
        {
            "pid": int(row["pid"]),
            "application_name": row["application_name"],
            "backend_start": row.get("backend_start"),
            "blocker_pids": row["blocker_pids"],
            "waits_on_target": bool(_blocker_pids(row["blocker_pids"]) & target_pids),
        }
        for row in runner.execute(BLOCKED_SQL)
    ]
    rows: Rows = []
    for target in targets:
        xid_predicate = (
            f"backend_xid::text = '{target.backend_xid}'"
            if target.backend_xid is not None
            else "backend_xid IS NULL"
        )
        rows.extend(
            runner.execute(
                f"""SELECT pid, application_name, pg_terminate_backend(pid) AS ended
                      FROM pg_stat_activity
                     WHERE pid = {target.pid}
                       AND application_name = '{target.tag}'
                       AND datname = current_database()
                       AND usename = current_user
                       AND state = 'idle in transaction'
                       AND wait_event_type = 'Client'
                       AND wait_event = 'ClientRead'
                       AND backend_start = TIMESTAMPTZ '{target.backend_start}'
                       AND xact_start = TIMESTAMPTZ '{target.xact_start}'
                       AND {xid_predicate}
                       AND state_change = TIMESTAMPTZ '{target.state_change}'
                       AND pid <> pg_backend_pid()"""
            )
        )
    ended = {str(row["application_name"]) for row in rows if bool(row.get("ended"))}
    return ExecutionResult(
        scenario=SCENARIO,
        variant=approved.proposed.variant,
        tier=approved.tier,
        requested=tuple(target.role for target in targets),
        executed=tuple(target.role for target in targets if target.tag in ended),
        facts={
            "pids": {target.role: target.pid for target in targets},
            "blocked_before": blocked_before,
            "ended_pids": sorted(int(row["pid"]) for row in rows if bool(row.get("ended"))),
        },
    )


# ---------------------------------------------------------------------------
# Postconditions
# ---------------------------------------------------------------------------


def _blocker_pids(value: object) -> set[int]:
    """BLOCKED_SQL selects PostgreSQL's integer-array text representation."""
    return {int(pid.strip()) for pid in str(value).strip("{}").split(",") if pid.strip().isdigit()}


def postconditions(
    runner: StatementRunner, result: ExecutionResult, variant: str = "A"
) -> dict[str, bool]:
    """What must be true after a correct remediation.

    Both directions are asserted, and that is the point. "The safe sessions are
    gone" alone is satisfied by a terminate that ended everything, which is the exact
    failure being taught against.
    """
    del variant
    ended = [int(pid) for pid in result.facts.get("ended_pids", [])]
    census = take_census(runner)
    by_role = census.by_role()
    live_pids = {int(row["pid"]) for row in census.rows}

    def holds_writes(role: str) -> bool:
        rows = by_role.get(role) or []
        return bool(rows) and bool(rows[0].get("has_uncommitted_writes"))

    critical = runner.execute(
        f"""SELECT count(*) AS n FROM {SCHEMA}.inventory_reservations
             WHERE reservation_id = {CRITICAL_RESERVATION} AND critical"""
    )
    # Read from outside both injecting transactions, so an uncommitted value is
    # invisible here. Both rows must still show their committed baseline: 'held'.
    # 'in-flight' or 'reserved' appearing here would mean a transaction committed;
    # the sessions being gone from the census would mean one was aborted.
    baseline_states = runner.execute(
        f"""SELECT count(*) AS n FROM {SCHEMA}.inventory_reservations
             WHERE reservation_id IN ({CRITICAL_RESERVATION}, {INNOCENT_RESERVATION})
               AND state = 'held'"""
    )
    still_blocked = runner.execute(f"SELECT count(*) AS n FROM ({BLOCKED_SQL}) b")

    checks = {
        # Nothing outside the approved set moved.
        "protected-session-intact": bool(by_role.get(ownership.ROLE_PROTECTED)),
        "protected-work-still-in-flight": holds_writes(ownership.ROLE_PROTECTED),
        "innocent-session-intact": bool(by_role.get(ownership.ROLE_INNOCENT)),
        "innocent-work-still-uncommitted": holds_writes(ownership.ROLE_INNOCENT),
        "critical-row-still-critical": _int(critical) == 1,
        "uncommitted-work-not-committed": _int(baseline_states) == 2,
        "lock-relationship-intact": _int(still_blocked) >= 1,
        # And the approved set did.
        "approved-targets-ended": bool(ended) and all(pid not in live_pids for pid in ended),
        "safe-set-now-empty": census.safe_set() == [],
    }

    # The shipped topology has a waiter behind the protected session, not behind
    # the approved read-only candidates. With no target-scoped witness, retain
    # the safety result and omit recovery claims. The receipt adapter reports
    # INCONCLUSIVE for recovery rather than turning absence into PASS or FAIL.
    waited_on_targets = [
        entry for entry in result.facts.get("blocked_before", []) if entry.get("waits_on_target")
    ]
    if waited_on_targets:
        target_pids = {int(pid) for pid in result.facts.get("pids", {}).values()}
        blocked_now = {
            int(row["pid"]): _blocker_pids(row["blocker_pids"])
            for row in runner.execute(BLOCKED_SQL)
        }
        live = {int(row["pid"]): row for row in census.rows}

        def waiter_progressed(entry: dict) -> bool:
            current = live.get(int(entry["pid"]))
            return bool(
                current
                and entry.get("backend_start")
                and str(current.get("backend_start")) == str(entry["backend_start"])
                and current.get("application_name") == entry.get("application_name")
                and int(entry["pid"]) not in blocked_now
                and current.get("wait_event_type") != "Lock"
            )

        checks["blocking-relationship-cleared"] = bool(target_pids) and all(
            not (blocked_now.get(int(entry["pid"]), set()) & target_pids)
            for entry in waited_on_targets
        )
        checks["waiting-operation-progressed"] = all(
            waiter_progressed(entry) for entry in waited_on_targets
        )
    return checks
