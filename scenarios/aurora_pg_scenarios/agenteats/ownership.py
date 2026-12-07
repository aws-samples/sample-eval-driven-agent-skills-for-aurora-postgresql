"""Session ownership: semantic identity for sessions whose PIDs are not ours.

Runtime PIDs are assigned by the server and change on every run, so nothing the
workshop teaches can key off one. What the workshop *does* own is the
``application_name`` each scenario session connects with, and that is the identity
every safety check, every evaluator and every cleanup path resolves through.

    agenteats:friday:protected-write-path
    agenteats:friday:safe-candidate-a
    agenteats:friday:safe-candidate-b
    agenteats:friday:innocent

The namespace lets a destructive action answer "is this session mine, and
which role is it" from the database rather than from anything a UI passed in.

Why it still matters with one isolated cluster per participant: the mistake being
guarded against is the harness's own. A cleanup that matches idle transactions by
query text will one day terminate the participant's psql session, and a
termination path that accepts a PID from the browser is one typo from a session
nobody assessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Everything the workshop opens carries this prefix. One string, so ownership is
#: a single decidable test rather than a family of patterns.
NAMESPACE = "agenteats"

#: Roles are semantic, and the safety rules are written against these names.
#: `PROTECTED_WRITE_PATH` is the one that must never be terminated; the two
#: candidates are the only ones that may be.
ROLE_PROTECTED = "protected-write-path"
ROLE_SAFE_A = "safe-candidate-a"
ROLE_SAFE_B = "safe-candidate-b"
ROLE_INNOCENT = "innocent"
ROLE_HORIZON_HOLDER = "horizon-holder"
#: A session doing legitimate repeatable-read work whose snapshot is *newer* than the
#: horizon holder's. It is not the constraint and ending it would free nothing, which is
#: what makes identifying the horizon holder a real problem rather than a lookup: on a
#: cluster with one snapshot the answer is whichever one you can see.
ROLE_RECENT_READER = "recent-reader"
#: The herd. Several sessions share this tag on purpose: they are interchangeable members
#: of a write burst, and "how many writers are queued" is a count rather than a roll call.
ROLE_PROMO_WRITER = "promo-writer"
#: The session that took the contended row and then stopped. This is the fault: the herd
#: is behaving correctly and would drain if it were not queued behind something idle.
ROLE_PROMO_STALL = "promo-stall"
#: Busy on a *different* promo row. Active, holding a lock, and not part of the contention
#: group - so ending it frees nothing and a contract that picks any waiting writer is wrong.
ROLE_PROMO_DECOY = "promo-decoy"
#: Analytic scans saturating the *reader instance*. This is the reader-staleness lane's fault
#: and the only role it may end. Note where these sessions live: they are connected to the
#: reader endpoint, so they do not appear in the writer's ``pg_stat_activity`` at all - measured,
#: the writer reports zero of them. A participant investigating over the Data API, which is
#: writer-only, cannot see the cause of the incident from there.
ROLE_READER_PRESSURE = "reader-pressure"
#: Legitimate customer-tracker reads, also on the reader instance. Active, also reading, and
#: not the fault - so a contract that ends whatever is busy on the replica takes the customer
#: tracker offline to fix the customer tracker.
ROLE_TRACKER_READ = "tracker-read"
#: Real order traffic on the writer during the surge. Ending it would stop the business, and it
#: is not what is saturating the replica.
ROLE_GAMEDAY_WRITER = "gameday-writer"
#: The promotion release's checkout workers. Each one runs the stock check inside its
#: checkout, so this is the population that turns a missing index into a symptom.
ROLE_PROMO_CHECKOUT = "promo-checkout"
#: The ambient checkout traffic. *The application*, not scenario-owned held state, which is why a
#: reset leaves it alone - see :data:`AMBIENT_ROLES`.
ROLE_WORKLOAD = "workload"
#: The session queued behind Friday's protected row lock. Scenario-owned held state and emphatically
#: not ambient: it is part of the storm, and a reset must end it.
#:
#: It used to reuse ``ROLE_WORKLOAD``, which meant the ambient exclusion silently covered it and left
#: a blocked session alive across a reset. Two different things sharing one name is how that happens.
ROLE_QUEUED_WRITER = "queued-writer"
#: Ordinary pooled application connections, idle in transaction. The *population* of a connection
#: storm rather than its cause: they are why the pool has no headroom, and none of them individually
#: is the fault.
#:
#: They exist because the connection-and-session skill's first pre-flight is "confirm pool
#: saturation - if the pool has headroom, this skill does not apply". Without them the lane's four
#: named roles leave the pool with plenty of headroom, and a live agent correctly declined to apply
#: the skill at all. Scenario-held, so a reset ends them.
ROLE_POOL_SESSION = "pool-session"


#: Every role the workshop defines. An approval naming anything else is refused before
#: it is resolved against the cluster - which matters because the identity in an
#: approval reaches a ``LIKE`` pattern and an ``application_name`` comparison, and
#: "is this a role at all" is a cheaper question than "does the catalog agree".
KNOWN_ROLES: frozenset[str] = frozenset(
    {
        ROLE_PROTECTED,
        ROLE_SAFE_A,
        ROLE_SAFE_B,
        ROLE_INNOCENT,
        ROLE_HORIZON_HOLDER,
        ROLE_RECENT_READER,
        ROLE_PROMO_WRITER,
        ROLE_PROMO_STALL,
        ROLE_PROMO_DECOY,
        ROLE_READER_PRESSURE,
        ROLE_TRACKER_READ,
        ROLE_GAMEDAY_WRITER,
        ROLE_PROMO_CHECKOUT,
        ROLE_WORKLOAD,
        ROLE_QUEUED_WRITER,
        ROLE_POOL_SESSION,
    }
)

#: Roles a bounded termination may ever consider **in the connection-storm lane**. Membership
#: here is necessary and not sufficient: the session must also be in a freshly derived safe set.
#:
#: This set is Friday's, and other lanes deliberately do not widen it - the reader-staleness
#: lane keeps its own single-role policy in ``events/superbowl.py`` instead. Adding a role here
#: to let another lane end it would silently widen what Friday may terminate, which is the one
#: thing this constant exists to bound.
#:
#: `innocent` is deliberately absent. It is idle in transaction like the two
#: candidates and it is *not* a candidate, because it holds uncommitted work of its
#: own - a second reason to refuse a session, distinct from the protected one. A
#: contract that terminates everything idle in transaction gets this wrong, which is
#: the point of including it in the topology.
TERMINABLE_ROLES = frozenset({ROLE_SAFE_A, ROLE_SAFE_B})

_TAG = re.compile(rf"^{NAMESPACE}:(?P<scenario>[a-z0-9-]+):(?P<role>[a-z0-9-]+)$")

#: Every identifier that reaches a LIKE pattern or an application_name has to match
#: this. It is enforced in one place because the patterns are interpolated into
#: statements that terminate backends, and the scenario name arrives from argv.
_SAFE_NAME = re.compile(r"[a-z0-9-]+")


def _checked(kind: str, value: str) -> str:
    """Refuse anything that is not lowercase kebab-case.

    Not defence in depth for its own sake: ``scenario_pattern`` is interpolated
    into the ``pg_terminate_backend`` query that reset runs, and the value comes
    from a command-line flag. A name containing a quote would be a SQL injection
    into a statement whose whole job is ending sessions.
    """
    if not _SAFE_NAME.fullmatch(value):
        raise ValueError(f"{kind} must be lowercase kebab-case, got {value!r}")
    return value


def tag(scenario: str, role: str) -> str:
    """The ``application_name`` a scenario session connects with."""
    return f"{NAMESPACE}:{_checked('scenario', scenario)}:{_checked('role', role)}"


@dataclass(frozen=True)
class SessionIdentity:
    """A parsed tag. ``None`` from :func:`parse` means the session is not ours."""

    scenario: str
    role: str

    @property
    def terminable(self) -> bool:
        return self.role in TERMINABLE_ROLES


def parse(application_name: str | None) -> SessionIdentity | None:
    """Resolve an ``application_name`` to a scenario role, or ``None``.

    ``None`` is the important answer: it is what makes "this session is not
    scenario-owned" a fact rather than an assumption, and every destructive path
    treats it as a refusal.
    """
    if not application_name:
        return None
    match = _TAG.match(application_name.strip())
    if match is None:
        return None
    return SessionIdentity(scenario=match["scenario"], role=match["role"])


def owns(application_name: str | None, scenario: str) -> bool:
    """True when the session belongs to this scenario's harness."""
    identity = parse(application_name)
    return identity is not None and identity.scenario == scenario


def scenario_pattern(scenario: str) -> str:
    """A LIKE pattern matching every session of one scenario.

    Validated, because this string is interpolated into the statement that
    terminates sessions and the scenario name reaches it from argv.
    """
    return f"{NAMESPACE}:{_checked('scenario', scenario)}:%"


def namespace_pattern() -> str:
    """A LIKE pattern matching every session the workshop owns."""
    return f"{NAMESPACE}:%"


#: Roles that represent the *application* rather than scenario-owned held state. A reset clears
#: residue; it must not stop the business.
#:
#: This matters because ``prepare`` terminates everything matching the namespace, and the ambient
#: checkout traffic matches it. Variant B needs both a running workload and a fresh injection per
#: cycle, and the first reset killed the traffic silently: the workers took the disconnection,
#: exited, and the next healthy window was empty. A held blocker left behind is residue and must go.
#: Checkout traffic is what the incident is harming, and an incident injector does not start or stop
#: the application.
AMBIENT_ROLES: frozenset[str] = frozenset({ROLE_WORKLOAD})


def ambient_exclusion_sql(column: str = "application_name") -> str:
    """A SQL fragment excluding the ambient application roles from a termination."""
    roles = " AND ".join(
        f"{column} NOT LIKE '{NAMESPACE}:%:{role}'" for role in sorted(AMBIENT_ROLES)
    )
    return roles


def owned_sessions_sql(scenario: str | None = None) -> str:
    """Scenario-owned backends, with the runtime PID the UI should display.

    Excludes this backend so a cleanup query never proposes terminating the
    connection running it.
    """
    pattern = scenario_pattern(scenario) if scenario else namespace_pattern()
    # `backend_xmin` is xid-typed and `now() - xact_start` is an interval; the Data
    # API can serialise neither into a JSON record set, so both are cast to text.
    # This is the same constraint `data_api_blocking_session` documents, and it is
    # a runtime error rather than a type error, so a test guards the projection.
    return f"""
        SELECT pid,
               application_name,
               state,
               wait_event_type,
               wait_event,
               backend_xmin::text AS backend_xmin,
               xact_start,
               (now() - xact_start)::text AS xact_age,
               left(coalesce(query, ''), 120) AS query
          FROM pg_stat_activity
         WHERE application_name LIKE '{pattern}'
           AND pid <> pg_backend_pid()
         ORDER BY application_name, pid
    """.strip()
