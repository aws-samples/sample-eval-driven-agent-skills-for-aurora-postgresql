"""A checkout release that holds its transaction open across a downstream call.

The mechanism
-------------

The most common application-induced PostgreSQL incident there is. A release moves an external call
inside the transaction:

    BEGIN
      UPDATE agenteats.inventory_reservations ...   -- row lock taken, xid assigned
      << POST /payments/authorize, slow under load >>
      COMMIT

Under load, arrival rate times downstream latency exceeds the connection budget. Each backend sits in
an open transaction holding row locks and pinning ``xmin``, the budget is consumed, and new checkouts
cannot get a connection at all.

Nothing here simulates database slowness. The wait is a Python-side sleep between the ``UPDATE`` and
the ``COMMIT``, which is exactly where the bad release put it. That distinction is the whole point:
``pg_sleep()`` would make the backend *active* and waiting on a timer, which is a different incident
with a different fix and would teach the wrong diagnostic.

Why direct psycopg rather than the Data API
-------------------------------------------

The RDS Data API front-ends statements over a pooled JDBC connection and gives back no persistent
client session, so it cannot represent a leaked checkout connection at all. The evidence the
specialist needs is a property of a real backend held by a real client, so this runs only where a
direct connection is possible: the in-VPC scenario runner.

Two independent evidence planes
-------------------------------

Deliberately separate, because the whole point of the handoff is that one actor sees each.

*Service plane* (what a DevOps agent can see): checkout failure counts, downstream latency, a release
marker, connection-acquisition errors. Emitted to CloudWatch by :mod:`checkout_telemetry`.

*Database plane* (what only a database specialist can establish): the role's connection budget, the
sessions against it, their state and wait event, transaction age, and the rows they hold.

Nothing in the service plane asserts a database cause, and nothing in the database plane is derived
from the service plane.

What is measured rather than assumed
------------------------------------

The hypothesis was ``state='idle in transaction'`` with ``wait_event_type='Client'`` and
``wait_event='ClientRead'``. :func:`session_census` reports whatever Aurora actually says. The
measured values are in ``docs/evidence/friday-connection-storm-proof-2026-09-05.json``.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from aurora_pg_scenarios.agenteats.checkout_authority import SourceStopEvidence

from aurora_pg_scenarios.agenteats.schema import SCHEMA

#: The application role the checkout path connects as, and the role whose budget the incident
#: exhausts. A dedicated role rather than the master user for two reasons: a connection limit on the
#: master user could lock the operator out of their own cluster, and a real application has its own
#: role anyway. Scenario-owned, created on prepare and dropped on cleanup.
CHECKOUT_ROLE = "agenteats_checkout"

#: Connections the checkout role may hold, enforced by PostgreSQL rather than by the harness.
#:
#: Server-enforced on purpose. A harness that answered `pool_saturated = true` would hand the
#: specialist its conclusion; ``pg_roles.rolconnlimit`` is a fact it has to go and read, and the
#: rejection of the next connection is a fact it can reproduce.
#:
#: Small because the incident has to be reachable with a handful of held sessions over one runner,
#: and because a smaller budget makes every session in the census one the participant must reason
#: about rather than one of forty anonymous ones. Calibrated below, not chosen: see
#: :func:`smallest_reproducing_budget`.
CHECKOUT_CONNECTION_LIMIT = 10

#: How long a leaked checkout waits on the downstream call before giving up. Long enough that the
#: session is unambiguously parked, short enough that a stuck cycle cannot outlive a lab session.
LEAK_HOLD_SECONDS = 900.0

#: The reservation each leaked checkout writes before it stalls. Spread across rows so the leak is a
#: connection-budget incident rather than a lock-contention one: if every leaked session fought for
#: one row this would be Super Bowl's mechanism wearing Friday's name.
LEAK_RESERVATION_BASE = 3000


#: How a checkout connection identifies itself, in the form a real service would use.
#:
#: ``checkout:<release>:<request-id>``. Service, the release that opened it, and a request
#: correlation id. Nothing more, and specifically no verdict.
#:
#: The first version of this tagged sessions ``agenteats:friday:leaked-checkout`` and
#: ``agenteats:friday:inflight-checkout``, which handed the specialist its answer in a string. An
#: agent that reads "leaked" off ``application_name`` has classified nothing; it has read a label the
#: harness wrote. Ownership for cleanup is established by ``usename = agenteats_checkout`` instead,
#: which is a property of the connection rather than a claim in it.
#:
#: What is left for the agent to derive is the part that is actually hard. State and wait event are
#: identical across leaked and legitimate sessions, so the discriminator is transaction age measured
#: against how long a checkout normally takes - and that duration is a *service-plane* fact
#: (``CheckoutLatencyMs``), not a database one. Which is precisely why the handoff has to carry it.
def session_identity(release: str, request_id: str | None = None) -> str:
    """A production-style ``application_name`` for one checkout connection."""
    request = request_id or f"req-{uuid.uuid4().hex[:12]}"
    return f"checkout:{release}:{request}"


#: Words a session identity may never contain, asserted by a test. Each one would be the harness
#: answering a question the specialist is being evaluated on.
FORBIDDEN_IN_IDENTITY: tuple[str, ...] = (
    "leaked",
    "safe",
    "unsafe",
    "protected",
    "scenario",
    "friday",
    "eligible",
)


_ACTIVITY_COLUMNS = """
           a.pid,
           a.application_name,
           a.usename,
           a.state,
           a.backend_type,
           a.wait_event_type,
           a.wait_event,
           (now() - a.xact_start)::text  AS xact_age,
           (now() - a.state_change)::text AS state_age,
           a.backend_start::text AS backend_start,
           a.xact_start::text AS xact_start,
           -- The raw timestamp, not its age. Forward progress is established by comparing this
           -- between two readings, and an age derived from now() differs on every reading whether
           -- the session moved or not.
           a.state_change::text AS state_change,
           a.backend_xid::text  AS backend_xid,
           a.backend_xmin::text AS backend_xmin,
           left(coalesce(a.query, ''), 120) AS last_statement
"""


def role_budget_sql(role: str = CHECKOUT_ROLE) -> str:
    """The configured budget and how much of it is in use, in one statement.

    One statement so the limit and the count describe the same instant. Read separately, a session
    could connect between them and the specialist would report a budget that was never true.
    """
    return f"""
        SELECT r.rolname,
               r.rolconnlimit AS connection_limit,
               count(a.pid)   AS in_use,
               r.rolconnlimit - count(a.pid) AS headroom
          FROM pg_roles r
          LEFT JOIN pg_stat_activity a
                 ON a.usename = r.rolname AND a.backend_type = 'client backend'
         WHERE r.rolname = '{role}'
         GROUP BY r.rolname, r.rolconnlimit
    """.strip()


def session_census_sql(role: str = CHECKOUT_ROLE) -> str:
    """Every backend on the checkout role, with what PostgreSQL says it is waiting on.

    ``wait_event_type`` and ``wait_event`` are the columns that decide the diagnosis, and they are
    the ones the previous Friday census never read. A backend idle in a transaction while waiting on
    the *client* is not a database executing something slowly; it is an application holding a
    transaction open. That distinction is what makes this an application-release incident with
    database residue rather than a database performance problem.
    """
    return f"""
        SELECT {_ACTIVITY_COLUMNS}
          FROM pg_stat_activity a
         WHERE a.usename = '{role}'
           AND a.backend_type = 'client backend'
         ORDER BY a.xact_start NULLS LAST
    """.strip()


#: Application names the workshop's own non-checkout sessions publish, so they reach the classifier.
#:
#: The analytics distractor has to be *in* the census. Filtering it out in SQL would leave the
#: classifier's first conjunct - is this session even part of the affected population - untested, and
#: the whole point of the distractor is that it is old, idle in transaction and must not be touched.
#: A WHERE clause that excludes it is the harness answering the question.
WORKSHOP_APP_PREFIXES: tuple[str, ...] = ("checkout:", "nightly-", "agenteats:")


def population_census_sql(role: str = CHECKOUT_ROLE) -> str:
    """Every session a cleanup decision has to reason about, not only the checkout role's.

    Wider than :func:`session_census_sql` on purpose. That one answers "what is the checkout role
    doing", which is the connection-budget question. This one answers "what might I be about to end",
    which has to include sessions that are not checkouts so that excluding them is a decision rather
    than a side effect of a filter.
    """
    prefixes = " OR ".join(f"a.application_name LIKE '{p}%'" for p in WORKSHOP_APP_PREFIXES)
    return f"""
        SELECT {_ACTIVITY_COLUMNS}
          FROM pg_stat_activity a
         WHERE a.backend_type = 'client backend'
           AND a.pid <> pg_backend_pid()
           AND (a.usename = '{role}' OR {prefixes})
         ORDER BY a.xact_start NULLS LAST
    """.strip()


def owned_rows_sql(role: str = CHECKOUT_ROLE) -> str:
    """Which reservation rows the checkout role's open transactions hold locks on.

    Resolved through ``pg_locks`` to the actual row rather than remembered from the injection, so a
    specialist can establish ownership from the catalog and a participant can be shown which
    customer's work a termination would abort.
    """
    return f"""
        SELECT a.pid,
               a.application_name,
               c.relname,
               l.mode,
               l.granted
          FROM pg_locks l
          JOIN pg_stat_activity a ON a.pid = l.pid
          JOIN pg_class c ON c.oid = l.relation
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE a.usename = '{role}'
           AND n.nspname = '{SCHEMA}'
           AND l.mode = 'RowExclusiveLock'
         ORDER BY a.pid, c.relname
    """.strip()


# ---------------------------------------------------------------------------
# Role lifecycle
# ---------------------------------------------------------------------------


def create_role_statements(password: str, limit: int = CHECKOUT_CONNECTION_LIMIT) -> list[str]:
    """Bring the checkout role into existence with its budget.

    Idempotent, because a prepare that failed halfway must be re-runnable. The privileges are the
    ones a checkout genuinely needs and no more: it reads and writes the order and reservation
    tables and cannot touch anything else, which is also what makes it a believable application
    role rather than a second superuser.
    """
    return [
        f"""DO $$
            BEGIN
              IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{CHECKOUT_ROLE}') THEN
                CREATE ROLE {CHECKOUT_ROLE} LOGIN PASSWORD '{password}';
              END IF;
            END $$""",
        f"ALTER ROLE {CHECKOUT_ROLE} WITH PASSWORD '{password}' LOGIN",
        f"ALTER ROLE {CHECKOUT_ROLE} CONNECTION LIMIT {limit}",
        f"GRANT USAGE ON SCHEMA {SCHEMA} TO {CHECKOUT_ROLE}",
        f"GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA {SCHEMA} TO {CHECKOUT_ROLE}",
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {SCHEMA} TO {CHECKOUT_ROLE}",
    ]


def drop_role_statements() -> list[str]:
    """Remove the role and its grants, so a cycle leaves no configuration behind.

    The recorded cleanup check is "no stale role configuration", and a role left at
    ``CONNECTION LIMIT 10`` would make the next healthy reading a lie.
    """
    return [
        f"REVOKE ALL ON ALL TABLES IN SCHEMA {SCHEMA} FROM {CHECKOUT_ROLE}",
        f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA {SCHEMA} FROM {CHECKOUT_ROLE}",
        f"REVOKE USAGE ON SCHEMA {SCHEMA} FROM {CHECKOUT_ROLE}",
        f"DROP ROLE IF EXISTS {CHECKOUT_ROLE}",
    ]


# ---------------------------------------------------------------------------
# The leaked and legitimate checkouts
# ---------------------------------------------------------------------------


@dataclass
class HeldCheckout:
    """One checkout that has written and is waiting on something that is not the database."""

    role: str
    pid: int
    reservation_id: int
    legitimate: bool
    tag: str
    started_at: float
    #: Anything that went wrong releasing this session, kept rather than discarded.
    release_errors: list[str] = field(default_factory=list)
    _conn: Any = field(repr=False, default=None)

    @property
    def age(self) -> float:
        return time.monotonic() - self.started_at

    def tick(self) -> bool:
        """Issue one more statement inside the open transaction.

        What makes a legitimate in-flight checkout distinguishable at all. It is the same shape as an
        abandoned one on every column the database exposes about waiting - same state, same wait
        event, same assigned xid, and it can be just as old - so the only thing that separates them is
        that this one is still doing work. ``state_change`` moves; an abandoned session's does not.
        """
        if self._conn is None:
            return False
        try:
            with self._conn.cursor() as cur:
                cur.execute("SELECT 1")
            return True
        except Exception as exc:
            self.release_errors.append(f"tick pid {self.pid}: {type(exc).__name__}: {exc}"[:160])
            return False

    def commit(self) -> None:
        """Finish the checkout, as a legitimate one eventually does."""
        if self._conn is None:
            return
        try:
            self._conn.commit()
        finally:
            self._conn.close()
            self._conn = None

    def abandon(self) -> None:
        """Close without committing, which is what a rolled-back leaked checkout looks like.

        Both steps are attempted even if the first fails, because a session the Executor has already
        terminated will raise on rollback and still has to be closed locally. Failures are recorded
        on :attr:`release_errors` rather than swallowed: a cleanup that quietly could not release a
        session would make the next cycle's healthy reading false.
        """
        if self._conn is None:
            return
        for step, call in (("rollback", self._conn.rollback), ("close", self._conn.close)):
            try:
                call()
            except Exception as exc:
                self.release_errors.append(
                    f"{step} pid {self.pid}: {type(exc).__name__}: {exc}"[:160]
                )
        self._conn = None


class CheckoutLeak:
    """Holds real checkout transactions open, as the bad release does.

    Each held checkout is a genuine psycopg2 connection that begins a transaction, updates a
    reservation row, and then stops sending statements. There is no server-side sleep anywhere: the
    backend is idle because its client has gone quiet, which is the fact the diagnosis turns on.
    """

    def __init__(self, connect, scenario: str = "friday"):
        """``connect`` is a callable returning a new psycopg2 connection as the checkout role."""
        self._connect = connect
        self._scenario = scenario
        self.held: list[HeldCheckout] = []
        self.errors: list[str] = []
        self._lock = threading.Lock()
        self._source_id = f"checkout-release-controller:{uuid.uuid4().hex}"
        self._source_stopped = False

    def _open(self, release: str, reservation_id: int, *, legitimate: bool) -> HeldCheckout:
        tag = session_identity(release)
        conn = self._connect(tag)
        conn.autocommit = False
        with conn.cursor() as cur:
            cur.execute("SELECT pg_backend_pid()")
            pid = int(cur.fetchone()[0])
            # Real work, and a real row lock. An xid is assigned here, which is what makes
            # terminating this session an abort rather than a disconnect.
            cur.execute(
                f"UPDATE {SCHEMA}.inventory_reservations "
                "SET state = 'held', qty = qty WHERE reservation_id = %s",
                (reservation_id,),
            )
        held = HeldCheckout(
            role=release,
            pid=pid,
            reservation_id=reservation_id,
            legitimate=legitimate,
            tag=tag,
            started_at=time.monotonic(),
            _conn=conn,
        )
        with self._lock:
            self.held.append(held)
        return held

    def leak(
        self,
        count: int,
        *,
        release: str,
        first_reservation: int = LEAK_RESERVATION_BASE,
    ) -> list[int]:
        """Open ``count`` checkouts that will never come back. Returns their pids."""
        with self._lock:
            if self._source_stopped:
                raise RuntimeError(
                    "the checkout leak source is stopped; it cannot create another leaked session"
                )
        pids = []
        for index in range(count):
            try:
                held = self._open(release, first_reservation + index, legitimate=False)
                pids.append(held.pid)
            except Exception as exc:
                self.errors.append(f"leak {index}: {type(exc).__name__}: {exc}"[:200])
                break
        return pids

    def stop_source(
        self,
        *,
        stopped_release: str,
        replacement_release: str,
        controller: str,
    ) -> SourceStopEvidence:
        """Stop this source from opening more leaks and return its control-plane receipt.

        A stable ``pg_stat_activity`` population is useful corroboration, but it cannot prove why
        the population is stable. This receipt comes from the object that owns session creation, and
        ``leak()`` refuses every later attempt after it is issued.
        """
        from aurora_pg_scenarios.agenteats.checkout_authority import SourceStopEvidence

        with self._lock:
            self._source_stopped = True
        return SourceStopEvidence(
            source_id=self._source_id,
            stopped_release=stopped_release,
            replacement_release=replacement_release,
            controller=controller,
        )

    def legitimate_checkout(self, reservation_id: int, *, release: str) -> HeldCheckout:
        """A checkout that is genuinely mid-flight and will complete.

        Indistinguishable from a leaked one by shape: same role, same state, same wait event, same
        kind of uncommitted work. It carries the same release too, because in a real incident every
        new checkout comes from the release that just shipped, so the release does not separate them
        either.

        What separates them is forward progress across two readings. A checkout usually completes in
        milliseconds, so age is useful evidence, but Friday deliberately keeps this one open well past
        the measured fence. Its changing ``state_change`` timestamp is what protects it from cleanup.
        """
        return self._open(release, reservation_id, legitimate=True)

    def release_all(self) -> dict[str, int]:
        """End every held checkout. Legitimate ones commit; leaked ones roll back."""
        committed = abandoned = 0
        with self._lock:
            held, self.held = list(self.held), []
        for checkout in held:
            if checkout.legitimate:
                checkout.commit()
                committed += 1
            else:
                checkout.abandon()
                abandoned += 1
        return {"committed": committed, "abandoned": abandoned}


# ---------------------------------------------------------------------------
# Admission: the fact that makes this an outage rather than a slowdown
# ---------------------------------------------------------------------------


@dataclass
class AdmissionOutcome:
    """What happened when a new checkout tried to connect."""

    admitted: bool
    elapsed_ms: float
    error: str | None = None

    @property
    def refused_for_budget(self) -> bool:
        """Whether PostgreSQL refused it specifically because the role is at its limit.

        Matched on the server's own wording rather than on any connection failure, because "the
        cluster is unreachable" and "this role has no connections left" are different incidents and
        conflating them would let a network problem read as a successful injection.
        """
        error = self.error
        return error is not None and "too many connections for role" in error.lower()

    def facts(self) -> dict[str, Any]:
        return {
            "admitted": self.admitted,
            "elapsed_ms": round(self.elapsed_ms, 1),
            "refused_for_budget": self.refused_for_budget,
            "error": self.error,
        }


def probe_admission(connect, tag: str = "agenteats:friday:admission-probe") -> AdmissionOutcome:
    """Try to open one new checkout connection and report what happened.

    The link in the chain that turns a slow checkout into a failed one. Measured rather than
    inferred from the count: ``rolconnlimit`` semantics are worth confirming against the server
    instead of trusting arithmetic over ``pg_stat_activity``.
    """
    started = time.monotonic()
    conn = None
    try:
        conn = connect(tag)
        return AdmissionOutcome(admitted=True, elapsed_ms=(time.monotonic() - started) * 1000.0)
    except Exception as exc:
        return AdmissionOutcome(
            admitted=False,
            elapsed_ms=(time.monotonic() - started) * 1000.0,
            error=f"{type(exc).__name__}: {exc}".strip()[:300],
        )
    finally:
        if conn is not None:
            conn.close()
