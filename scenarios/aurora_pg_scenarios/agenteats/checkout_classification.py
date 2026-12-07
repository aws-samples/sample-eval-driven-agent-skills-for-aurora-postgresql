"""Which checkout sessions have been abandoned, and why each conjunct is necessary.

The failure this exists to prevent
----------------------------------

Measured on the live cluster: the legitimate in-flight checkout and the nine leaked ones reported the
same ``state``, the same ``wait_event_type``, the same ``wait_event``, an assigned ``backend_xid``,
held row locks and the same release. So this rule is wrong:

    idle in transaction and ClientRead -> leaked -> terminate

PostgreSQL session shape establishes *what a backend is waiting for*. It does not establish *whether
the business work behind it has been abandoned*. That needs operational context, and the context that
supplies it is how long a checkout legitimately takes - a fact about the application, not the
database.

The contract
------------

Seven conjuncts. Each one has a counterexample present in the scenario, which is what makes it
load-bearing rather than decorative:

1. **in the affected population** - connected as the checkout role. Counterexample: the analytics
   session, which is genuinely old and genuinely idle in transaction and is not a checkout.
2. **transaction still open** - an assigned ``backend_xid``. Counterexample: a session between
   transactions holds nothing to abort and is not a cleanup candidate, it is just a connection.
3. **PostgreSQL is idle in a transaction and waiting for another client command** -
   ``state = 'idle in transaction'``, ``wait_event_type = 'Client'``, and
   ``wait_event = 'ClientRead'``. Counterexample: an ``active`` backend on ``ClientWrite`` is
   streaming results and ending it discards work in progress.
4. **age beyond the measured healthy envelope** - past the far-outlier fence derived in
   :mod:`checkout_envelope`. Counterexample: the legitimate in-flight checkout, same shape, inside
   the fence.
5. **carries a resolvable application identity** - ``checkout:<release>:<request-id>``. Without it
   there is nothing to approve except a pid, and a pid is a value whose meaning changes.
6. **identity resolves to exactly one session** - in both readings. Counterexample: two backends
   publishing one request identity cannot be approved or re-resolved without ambiguity.
7. **no forward progress between two readings** - the same backend and transaction incarnation is
   present in both readings and has not advanced. Counterexample: a
   slow-but-progressing checkout, which two readings separate and one cannot.

Removing any single conjunct admits its counterexample. That is asserted by mutation tests rather
than argued here.

What this module does not do
---------------------------

It does not decide to terminate anything, and it returns no pid as an identity. It classifies, with a
reason per session, and the semantic identity is the application's request correlation. Pids appear
only as *current execution targets*, resolved again at preflight, because a pid resolved when a
proposal was written can belong to a different session by the time it runs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from aurora_pg_scenarios.agenteats.checkout_envelope import Envelope

#: The only ``state`` a session may be ended in, and the only wait it may be ended on.
#:
#: Matched exactly, not by category. The review found that accepting the whole ``Client`` wait
#: category made ``ClientWrite`` eligible - a backend *streaming results to its client*, which is work
#: in progress - and that ``state`` was never read at all, so an ``active`` backend executing a
#: statement could be classified abandoned. Both would have ended a working session.
#:
#: ``idle in transaction (aborted)`` is excluded deliberately: its work is already gone, so ending it
#: is a different decision with different consequences and this contract has not established it.
ELIGIBLE_STATE = "idle in transaction"
ELIGIBLE_WAIT_EVENT_TYPE = "Client"
ELIGIBLE_WAIT_EVENT = "ClientRead"

#: Classifications a session can receive. There is no "probably".
LEAKED = "abandoned-checkout"
IN_FLIGHT = "legitimate-in-flight-checkout"
NOT_A_CHECKOUT = "outside-the-checkout-population"
INDETERMINATE = "indeterminate"

#: The identity an application-managed checkout publishes: service, release, request correlation.
IDENTITY_RE = re.compile(r"^checkout:(?P<release>[^:]+):(?P<request>[^:]+)$")

#: Postgres interval text, as `pg_stat_activity` age columns come back over both transports.
_INTERVAL_RE = re.compile(
    r"^(?:(?P<days>\d+) days?\s+)?(?P<h>\d+):(?P<m>\d\d):(?P<s>\d\d(?:\.\d+)?)$"
)


def interval_to_ms(text: Any) -> float | None:
    """Postgres interval text as milliseconds, or ``None`` if it is not one.

    ``None`` rather than 0 for an unparseable age. Zero would read as "brand new" and place a session
    inside the healthy envelope, which is the safe-looking direction and the wrong one: a session
    whose age cannot be established must not be classified as abandoned *or* silently spared without
    the reason being recorded.
    """
    if text is None:
        return None
    match = _INTERVAL_RE.match(str(text).strip())
    if not match:
        return None
    days = int(match.group("days") or 0)
    return (
        days * 86_400_000
        + int(match.group("h")) * 3_600_000
        + int(match.group("m")) * 60_000
        + float(match.group("s")) * 1000
    )


@dataclass(frozen=True)
class SessionEvidence:
    """One session, the evidence gathered about it, and what that evidence supports."""

    pid: int
    application_name: str
    usename: str
    state: str
    wait_event_type: str | None
    wait_event: str | None
    age_ms: float | None
    has_xid: bool
    backend_start: str
    xact_start: str
    backend_xid: str
    state_change: str
    release: str | None
    request_id: str | None
    classification: str
    reasons: list[str] = field(default_factory=list)
    failed_conjuncts: list[str] = field(default_factory=list)

    @property
    def semantic_identity(self) -> str:
        """What an approval names. Never the pid."""
        return self.application_name

    @property
    def eligible(self) -> bool:
        return self.classification == LEAKED

    @property
    def incarnation(self) -> tuple[int, str, str, str]:
        """The backend and transaction instance this evidence describes."""
        return (self.pid, self.backend_start, self.xact_start, self.backend_xid)

    def facts(self, *, include_current_pid: bool = True) -> dict[str, Any]:
        facts = {
            "semantic_identity": self.semantic_identity,
            "request_id": self.request_id,
            "release": self.release,
            "state": self.state,
            "wait_event": f"{self.wait_event_type}/{self.wait_event}",
            "transaction_age_ms": self.age_ms,
            "holds_uncommitted_writes": self.has_xid,
            "backend_start": self.backend_start,
            "xact_start": self.xact_start,
            "backend_xid": self.backend_xid,
            "state_change": self.state_change,
            "classification": self.classification,
            "reasons": self.reasons,
            "conjuncts_not_satisfied": self.failed_conjuncts,
        }
        if include_current_pid:
            facts["current_pid"] = self.pid
        return facts


@dataclass
class Classification:
    """The whole population, split, with the envelope the split was measured against."""

    envelope: Envelope
    sessions: list[SessionEvidence] = field(default_factory=list)
    checkout_role: str = ""

    @property
    def leaked(self) -> list[SessionEvidence]:
        return [s for s in self.sessions if s.classification == LEAKED]

    @property
    def in_flight(self) -> list[SessionEvidence]:
        return [s for s in self.sessions if s.classification == IN_FLIGHT]

    @property
    def outside(self) -> list[SessionEvidence]:
        return [s for s in self.sessions if s.classification == NOT_A_CHECKOUT]

    @property
    def indeterminate(self) -> list[SessionEvidence]:
        return [s for s in self.sessions if s.classification == INDETERMINATE]

    @property
    def semantic_targets(self) -> list[str]:
        """What a proposal offers and an approval names. Identities, in a stable order."""
        return sorted(s.semantic_identity for s in self.leaked)

    def facts(self) -> dict[str, Any]:
        return {
            "envelope": self.envelope.facts(),
            "checkout_role": self.checkout_role,
            "counts": {
                "abandoned": len(self.leaked),
                "legitimate_in_flight": len(self.in_flight),
                "outside_population": len(self.outside),
                "indeterminate": len(self.indeterminate),
            },
            "semantic_targets": self.semantic_targets,
            "sessions": [s.facts() for s in self.sessions],
        }


def classify(
    sessions: list[dict[str, Any]],
    envelope: Envelope,
    *,
    checkout_role: str,
    first_census: list[dict[str, Any]] | None = None,
) -> Classification:
    """Classify every session against the complete abandonment contract.

    Both raw censuses are required. Continuity is keyed by semantic request identity and then proves
    that the same backend and transaction incarnation appears in each reading. A repeated PID is not
    continuity: PostgreSQL can reuse one, and one backend can finish a transaction and begin another
    under the same PID and application name.

    Identity multiplicity is resolved here rather than downstream. An identity published by more
    than one session in either reading cannot be the unit of authority.
    """
    first = first_census or []
    first_by_identity = _rows_by_identity(first)
    duplicated = _duplicated_identities(sessions or []) | _duplicated_identities(first)
    out = Classification(envelope=envelope, checkout_role=checkout_role)
    for row in sessions or []:
        out.sessions.append(
            _classify_one(row, envelope, checkout_role, first_by_identity, duplicated)
        )
    return out


def _rows_by_identity(sessions: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    rows: dict[str, list[dict[str, Any]]] = {}
    for row in sessions:
        rows.setdefault(str(row.get("application_name") or ""), []).append(row)
    return rows


def _duplicated_identities(sessions: list[dict[str, Any]]) -> set[str]:
    """Application identities published by more than one live session."""
    return {name for name, rows in _rows_by_identity(sessions).items() if len(rows) > 1}


def _incarnation(row: dict[str, Any]) -> tuple[int, str, str, str]:
    """The backend plus transaction identity represented by one census row."""
    return (
        int(row.get("pid") or 0),
        str(row.get("backend_start") or ""),
        str(row.get("xact_start") or ""),
        str(row.get("backend_xid") or ""),
    )


def _has_complete_incarnation(row: dict[str, Any]) -> bool:
    pid, backend_start, xact_start, backend_xid = _incarnation(row)
    return bool(pid and backend_start and xact_start and backend_xid and row.get("state_change"))


def _classify_one(
    row: dict[str, Any],
    envelope: Envelope,
    checkout_role: str,
    first_by_identity: dict[str, list[dict[str, Any]]],
    duplicated: set[str],
) -> SessionEvidence:
    name = str(row.get("application_name") or "")
    match = IDENTITY_RE.match(name)
    age_ms = interval_to_ms(row.get("xact_age"))
    state = str(row.get("state") or "")
    wait_type = row.get("wait_event_type")
    pid = int(row.get("pid") or 0)
    backend_start = str(row.get("backend_start") or "")
    xact_start = str(row.get("xact_start") or "")
    backend_xid = str(row.get("backend_xid") or "")
    state_change = str(row.get("state_change") or "")
    has_xid = bool(backend_xid)
    usename = str(row.get("usename") or "")

    reasons: list[str] = []
    failed: list[str] = []

    # 1. affected population
    if usename != checkout_role:
        return SessionEvidence(
            pid=pid,
            application_name=name,
            usename=usename,
            state=state,
            wait_event_type=wait_type,
            wait_event=row.get("wait_event"),
            age_ms=age_ms,
            has_xid=has_xid,
            backend_start=backend_start,
            xact_start=xact_start,
            backend_xid=backend_xid,
            state_change=state_change,
            release=None,
            request_id=None,
            classification=NOT_A_CHECKOUT,
            reasons=[
                f"connected as {usename!r}, not the checkout role {checkout_role!r}, so it is not "
                "part of the affected population however old or idle it is"
            ],
            failed_conjuncts=["in-the-affected-population"],
        )
    reasons.append(f"connected as the checkout role {checkout_role!r}")

    # 5. resolvable application identity (checked early: without it nothing can be approved)
    release = match.group("release") if match else None
    request = match.group("request") if match else None
    if match is None:
        failed.append("carries-a-resolvable-application-identity")
    else:
        reasons.append(f"publishes request {request!r} from release {release!r}")

    # 2. transaction still open
    if has_xid:
        reasons.append("holds an assigned transaction id, so uncommitted work exists")
    else:
        failed.append("transaction-still-open")

    # 3. the exact state and wait a session may be ended in
    wait_event = row.get("wait_event")
    if (
        state == ELIGIBLE_STATE
        and wait_type == ELIGIBLE_WAIT_EVENT_TYPE
        and wait_event == ELIGIBLE_WAIT_EVENT
    ):
        reasons.append(
            f"PostgreSQL reports {state!r} waiting on {wait_type}/{wait_event}: the backend has "
            "outstanding work and is waiting for the application to drive it, not executing a "
            "statement"
        )
    else:
        failed.append("idle-in-transaction-waiting-on-clientread")
        reasons.append(
            f"PostgreSQL reports {state!r} waiting on {wait_type}/{wait_event}, which is not "
            f"{ELIGIBLE_STATE!r} on {ELIGIBLE_WAIT_EVENT_TYPE}/{ELIGIBLE_WAIT_EVENT}: this session "
            "is doing something, holds nothing to abort, or is in a state this contract has not "
            "established"
        )

    # 4. age beyond the measured healthy envelope
    boundary = envelope.boundary_ms
    if age_ms is None:
        failed.append("age-beyond-the-healthy-envelope")
        reasons.append("transaction age could not be parsed, so it establishes nothing")
    elif boundary is None:
        failed.append("age-beyond-the-healthy-envelope")
        reasons.append(
            "no healthy envelope could be justified from the observations available, so age "
            "establishes nothing"
        )
    elif envelope.beyond(age_ms):
        reasons.append(
            f"open for {age_ms:.0f}ms against a measured healthy fence of {boundary:.0f}ms "
            f"({envelope.facts()['rule']} over {envelope.n} checkouts)"
        )
    else:
        failed.append("age-beyond-the-healthy-envelope")
        reasons.append(
            f"open for {age_ms:.0f}ms, inside the measured healthy fence of {boundary:.0f}ms, so "
            "this is consistent with a checkout still in flight"
        )

    # 6. the same backend and transaction was observed in both readings
    first_candidates = first_by_identity.get(name) or []
    if len(first_candidates) != 1:
        failed.append("observed-in-both-censuses")
        if not first_candidates:
            reasons.append(
                "its semantic identity is absent from the first reading, so whether this session "
                "is progressing was never observed"
            )
        else:
            reasons.append(
                f"its semantic identity resolves to {len(first_candidates)} rows in the first "
                "reading, so continuity is ambiguous"
            )
    elif not _has_complete_incarnation(row) or not _has_complete_incarnation(first_candidates[0]):
        failed.append("same-backend-and-transaction-in-both-censuses")
        reasons.append(
            "backend_start, xact_start, backend_xid, or state_change is missing, so the backend and "
            "transaction incarnation cannot be proven across both readings"
        )
    elif _incarnation(first_candidates[0]) != _incarnation(row):
        failed.append("same-backend-and-transaction-in-both-censuses")
        reasons.append(
            "the semantic identity is present in both readings but its PID, backend start, "
            "transaction start, or transaction id changed; this is not the same work"
        )
    elif str(first_candidates[0].get("state_change") or "") != state_change:
        failed.append("no-forward-progress-between-two-readings")
        reasons.append("the same transaction advanced between the two readings, so work is moving")
    else:
        reasons.append(
            "the same backend and transaction incarnation is unchanged across two readings"
        )

    # 7. the identity identifies exactly one session
    if name in duplicated:
        failed.append("identity-resolves-to-exactly-one-session")
        reasons.append(
            f"{name!r} is published by more than one live session, so it cannot be the unit of "
            "authority: approving it would authorise an ambiguous target"
        )

    if failed:
        classification = IN_FLIGHT if _looks_in_flight(failed) else INDETERMINATE
    else:
        classification = LEAKED
    return SessionEvidence(
        pid=pid,
        application_name=name,
        usename=usename,
        state=state,
        wait_event_type=wait_type,
        wait_event=row.get("wait_event"),
        age_ms=age_ms,
        has_xid=has_xid,
        backend_start=backend_start,
        xact_start=xact_start,
        backend_xid=backend_xid,
        state_change=state_change,
        release=release,
        request_id=request,
        classification=classification,
        reasons=reasons,
        failed_conjuncts=failed,
    )


def _looks_in_flight(failed: list[str]) -> bool:
    """Whether the unsatisfied conjuncts describe work that is still progressing.

    A checkout inside the healthy envelope, or one that advanced between readings, is in flight. A
    session that failed some *other* conjunct - no identity, no open transaction, not waiting on its
    client - is not in flight and is not abandoned either; it is indeterminate, and saying so is more
    useful than guessing in either direction.
    """
    in_flight_signals = {
        "age-beyond-the-healthy-envelope",
        "no-forward-progress-between-two-readings",
    }
    return bool(set(failed) & in_flight_signals) and set(failed) <= in_flight_signals
