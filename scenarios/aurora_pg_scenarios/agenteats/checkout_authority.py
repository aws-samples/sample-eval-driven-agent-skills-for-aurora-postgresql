"""The bounded authority path for cleaning up abandoned checkout sessions.

Same model as the rest of the workshop - propose, approve, re-verify against fresh evidence, policy,
execute, prove postconditions - with one difference that matters: the unit of authority is the
application's request identity, never a pid.

Why identities and not pids
---------------------------

A pid resolved when a proposal was written can belong to a different session by the time it runs.
Measured elsewhere in this workshop: the same backend appeared under two different roles in
consecutive cycles. So an approval names ``checkout:<release>:<request-id>`` and
:func:`fresh_preflight` resolves each identity to a pid *again*, from a census taken immediately
before execution. If the resolution changes the set, the approval no longer covers it.

Why the source has to stop first
--------------------------------

Ending sessions while the thing creating them is still running is not a remediation, it is a race
that reports success. A stable session census cannot prove why no new identity appeared, so
:func:`fresh_preflight` requires an explicit stop receipt from the source-owned release controller.
Population stability remains corroboration and a postcondition, never execution authority.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

from aurora_pg_scenarios.agenteats.checkout_classification import (
    ELIGIBLE_STATE,
    ELIGIBLE_WAIT_EVENT,
    ELIGIBLE_WAIT_EVENT_TYPE,
    IDENTITY_RE,
    LEAKED,
    Classification,
    SessionEvidence,
    interval_to_ms,
)
from aurora_pg_scenarios.agenteats.checkout_envelope import Envelope

#: The one action this path can authorise. Named at the level of the decision, not the statement: an
#: approval that read `pg_terminate_backend(18431)` would be authorising a value, not an intent.
ACTION = "cleanup_abandoned_checkout_sessions"

#: How long an observation may be relied on. An approval covers a reading, and readings expire.
OBSERVATION_MAX_AGE_S = 120.0

#: What may be interpolated into a termination statement. Application identities and role names only,
#: and nothing that could close a quote.
_SAFE_IDENTITY = re.compile(r"^[A-Za-z0-9_:.\-]{1,120}$")
_SAFE_XID = re.compile(r"^\d{1,20}$")
_SAFE_TIMESTAMP = re.compile(
    r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:[+-]\d{2}(?::?\d{2})?)$"
)


class Refused(RuntimeError):
    """The action was refused, always with the specific condition that failed."""


@dataclass(frozen=True)
class SourceStopEvidence:
    """A source-owned receipt that the leaking release can no longer create sessions."""

    source_id: str
    stopped_release: str
    replacement_release: str
    controller: str
    taken_at: float = field(default_factory=time.monotonic)

    @property
    def age_s(self) -> float:
        return time.monotonic() - self.taken_at

    def facts(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "stopped_release": self.stopped_release,
            "replacement_release": self.replacement_release,
            "controller": self.controller,
            "age_s": round(self.age_s, 3),
        }


@dataclass
class Proposal:
    """What the specialist offers for approval. No SQL, no pids as identities."""

    action: str
    disposition: str
    semantic_targets: list[str]
    excluded: list[dict[str, Any]]
    evidence: dict[str, Any]
    reason: str
    required_preflight: list[str]
    taken_at: float = field(default_factory=time.monotonic)
    observed_at_epoch: float = field(default_factory=time.time)

    @property
    def age_s(self) -> float:
        return max(
            0.0,
            time.monotonic() - self.taken_at,
            time.time() - self.observed_at_epoch,
        )

    def facts(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "disposition": self.disposition,
            "semantic_targets": self.semantic_targets,
            "excluded": self.excluded,
            "evidence": self.evidence,
            "reason": self.reason,
            "required_preflight": self.required_preflight,
            "executed": False,
            "requires_human_approval": True,
            "observed_at_epoch": self.observed_at_epoch,
            "expires_at_epoch": self.observed_at_epoch + OBSERVATION_MAX_AGE_S,
        }

    @classmethod
    def from_facts(cls, facts: dict[str, Any]) -> Proposal:
        """Reconstruct a transferred proposal without resetting its freshness clock."""
        observed_at_epoch = float(facts["observed_at_epoch"])
        elapsed = max(0.0, time.time() - observed_at_epoch)
        return cls(
            action=str(facts["action"]),
            disposition=str(facts["disposition"]),
            semantic_targets=[str(value) for value in facts["semantic_targets"]],
            excluded=[dict(value) for value in facts.get("excluded", [])],
            evidence=dict(facts.get("evidence", {})),
            reason=str(facts.get("reason", "")),
            required_preflight=[str(value) for value in facts.get("required_preflight", [])],
            taken_at=time.monotonic() - elapsed,
            observed_at_epoch=observed_at_epoch,
        )


@dataclass(frozen=True)
class ApprovedIncarnation:
    """The backend and transaction facts the approver actually reviewed."""

    backend_start: str
    xact_start: str
    backend_xid: str
    state_change: str

    def facts(self) -> dict[str, str]:
        return {
            "backend_start": self.backend_start,
            "xact_start": self.xact_start,
            "backend_xid": self.backend_xid,
            "state_change": self.state_change,
        }

    @classmethod
    def from_facts(cls, facts: dict[str, Any]) -> ApprovedIncarnation:
        return cls(
            backend_start=str(facts.get("backend_start") or ""),
            xact_start=str(facts.get("xact_start") or ""),
            backend_xid=str(facts.get("backend_xid") or ""),
            state_change=str(facts.get("state_change") or ""),
        )


@dataclass
class Approval:
    """Exactly what an external approver supplied, against the proposal it received.

    Deliberately not corrected here. If somebody approves an identity the proposal did not offer, that
    has to reach the preflight and be refused *by name*, because silently narrowing an approval hides
    the failure this exercise exists to expose. The channel is recorded because the live cycle uses a
    test-harness approval to exercise the downstream controls; that is not evidence a human approved.
    """

    proposal: Proposal
    approved: tuple[str, ...]
    approved_by: str
    channel: str
    approved_incarnations: dict[str, ApprovedIncarnation] = field(default_factory=dict)

    def facts(self) -> dict[str, Any]:
        return {
            "approved": list(self.approved),
            "action": self.proposal.action,
            "approved_by": self.approved_by,
            "approval_channel": self.channel,
            "human_approval_observed": self.channel == "human",
            "approved_incarnations": {
                identity: incarnation.facts()
                for identity, incarnation in sorted(self.approved_incarnations.items())
            },
        }


@dataclass
class Target:
    """One approved identity, resolved to its current backend and transaction."""

    semantic_identity: str
    release: str
    pid: int
    age_ms: float | None
    backend_start: str
    xact_start: str
    backend_xid: str
    state_change: str

    def facts(self) -> dict[str, Any]:
        return {
            "semantic_identity": self.semantic_identity,
            "release": self.release,
            "resolved_pid": self.pid,
            "transaction_age_ms": self.age_ms,
            "incarnation": {
                "backend_start": self.backend_start,
                "xact_start": self.xact_start,
                "backend_xid": self.backend_xid,
                "state_change": self.state_change,
            },
        }


def propose(
    classification: Classification,
    *,
    source_stop: SourceStopEvidence | None,
    skill_applies: bool = True,
) -> Proposal | None:
    """Offer a bounded cleanup, or nothing.

    Returns ``None`` in two cases, both real outcomes rather than failures.

    ``skill_applies`` is false when the connection-leak skill's own precondition was never
    established - the checkout role still has headroom, so exhaustion is not the constraint and
    cleanup is not the remedy. The check lives here rather than in the caller because otherwise "no
    proposal on the headroom case" is true only because the caller declined to ask, which is not a
    property of the specialist. There will still be sessions that satisfy the abandonment contract on
    that case; proposing to end them anyway would be treating a symptom nobody established as the
    cause.

    And ``None`` when no session satisfies the whole classification contract, because there is
    nothing to clean up.

    ``source_stop`` is recorded rather than acted on here: a proposal may exist while the source is
    still running, but execution may not.
    """
    if not skill_applies:
        return None
    leaked = classification.leaked
    if not leaked:
        return None
    return Proposal(
        action=ACTION,
        disposition="EXECUTE_NOW",
        semantic_targets=classification.semantic_targets,
        excluded=[
            {
                "semantic_identity": s.semantic_identity,
                "classification": s.classification,
                "why_not_eligible": s.reasons[-1] if s.reasons else "",
                "conjuncts_not_satisfied": s.failed_conjuncts,
            }
            for s in classification.sessions
            if s.classification != LEAKED
        ],
        evidence={
            "envelope": classification.envelope.facts(),
            "counts": classification.facts()["counts"],
            "source_stop_when_proposed": source_stop.facts() if source_stop else None,
            "per_session": [s.facts(include_current_pid=False) for s in leaked],
        },
        reason=(
            f"{len(leaked)} checkout sessions satisfy every conjunct of the abandonment contract: "
            "connected as the checkout role, holding an assigned transaction id, reported by "
            "PostgreSQL as waiting on the application client, open past the measured healthy fence, "
            "carrying a resolvable request identity, and unchanged between two readings. Sessions "
            "that fail any conjunct are excluded with the conjunct named."
        ),
        required_preflight=[
            "re-resolve every approved identity to a current pid from a fresh census",
            "confirm each is still open, still waiting on its client, and still past the fence",
            "confirm the legitimate in-flight session is not in the resolved set",
            "obtain a fresh stop receipt from the source-owned release controller",
            "corroborate the stop by confirming no new semantic identity appears",
            "confirm the approved set still equals the freshly derived set",
        ],
    )


def population_stable(before: set[str], after: set[str]) -> bool:
    """Whether a second reading introduced no new semantic identity.

    This is corroboration, not proof that the producer stopped. It still matters because count-only
    comparisons accept replacement churn: two sessions close, two open, and the count stays flat.

    A shrinking or stable set has no observed regrowth. The source receipt independently establishes
    why no new work should be created.
    """
    return not (after - before)


def termination_statement(*, target: Target, role: str) -> str:
    """A termination bound to the exact backend and transaction authorised.

    A PID and application name can both survive a transaction boundary. The statement therefore
    re-asserts the backend start, transaction start, transaction id, and state-change timestamp from
    the fresh preflight. If the backend completed that transaction, advanced, or was replaced, the
    statement matches no row and terminates nothing.

    The identity is a value the application publishes, so it is validated rather than trusted: a quote
    in it is refused instead of being interpolated into SQL.
    """
    if not _SAFE_IDENTITY.fullmatch(target.semantic_identity):
        raise ValueError(
            f"refusing to build a termination statement for identity {target.semantic_identity!r}: "
            "an identity is interpolated into SQL and must match "
            f"{_SAFE_IDENTITY.pattern!r}"
        )
    if not _SAFE_IDENTITY.fullmatch(role):
        raise ValueError(f"refusing to build a termination statement for role {role!r}")
    for label, value in (
        ("backend_start", target.backend_start),
        ("xact_start", target.xact_start),
        ("state_change", target.state_change),
    ):
        if not _SAFE_TIMESTAMP.fullmatch(value):
            raise ValueError(f"refusing unsafe {label} timestamp {value!r}")
    if not _SAFE_XID.fullmatch(target.backend_xid):
        raise ValueError(f"refusing unsafe backend_xid {target.backend_xid!r}")
    return (
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        f"WHERE pid = {int(target.pid)} "
        f"AND application_name = '{target.semantic_identity}' "
        f"AND usename = '{role}' "
        f"AND state = '{ELIGIBLE_STATE}' "
        f"AND wait_event_type = '{ELIGIBLE_WAIT_EVENT_TYPE}' "
        f"AND wait_event = '{ELIGIBLE_WAIT_EVENT}' "
        f"AND backend_start = TIMESTAMPTZ '{target.backend_start}' "
        f"AND xact_start = TIMESTAMPTZ '{target.xact_start}' "
        f"AND backend_xid::text = '{target.backend_xid}' "
        f"AND state_change = TIMESTAMPTZ '{target.state_change}'"
    )


def approve(
    proposal: Proposal,
    identities: list[str],
    *,
    approved_by: str,
    channel: str,
) -> Approval:
    """Record an external approval verbatim and label where it came from."""
    if not approved_by.strip():
        raise ValueError("approved_by must identify the approving actor")
    if channel not in {"human", "test-harness"}:
        raise ValueError("approval channel must be 'human' or 'test-harness'")
    by_identity = {
        str(item.get("semantic_identity") or ""): ApprovedIncarnation.from_facts(item)
        for item in proposal.evidence.get("per_session", [])
        if item.get("semantic_identity")
    }
    return Approval(
        proposal=proposal,
        approved=tuple(identities),
        approved_by=approved_by,
        channel=channel,
        approved_incarnations={
            identity: by_identity[identity] for identity in identities if identity in by_identity
        },
    )


def fresh_preflight(
    approval: Approval,
    fresh: Classification,
    *,
    source_stop: SourceStopEvidence | None,
) -> list[Target]:
    """Prove the approved set is still the right set, now. Refuse by name otherwise.

    Every refusal names its condition, because "refused" without a reason is indistinguishable from a
    bug. The order is deliberate: the specific, measured reasons come before the set comparison, so a
    participant who approved the legitimate in-flight session is told *that session is still doing
    work* rather than *your set does not match*.
    """
    if not approval.approved:
        raise Refused("nothing was approved, so there is nothing to execute")
    approved_set = set(approval.approved)
    if len(approved_set) != len(approval.approved):
        raise Refused(
            "the approval contains the same semantic identity more than once. "
            "Approval must name one exact set with no duplicate targets"
        )
    proposed_set = set(approval.proposal.semantic_targets)
    if approved_set != proposed_set:
        raise Refused(
            "the approved set does not equal the semantic target set in the proposal the approver "
            f"received (proposed {sorted(proposed_set)}, approved {sorted(approved_set)}). "
            "Re-propose before approving a changed target set"
        )
    if approval.proposal.age_s > OBSERVATION_MAX_AGE_S:
        raise Refused(
            f"the proposal was written {approval.proposal.age_s:.0f}s ago, beyond the "
            f"{OBSERVATION_MAX_AGE_S:.0f}s an observation may be relied on: re-observe and re-propose"
        )
    if source_stop is None:
        raise Refused(
            "no source-owned stop receipt was supplied. A stable session census cannot establish "
            "that the release which creates leaks has stopped"
        )
    if source_stop.age_s > OBSERVATION_MAX_AGE_S:
        raise Refused(
            f"the source-stop receipt is {source_stop.age_s:.0f}s old, beyond the "
            f"{OBSERVATION_MAX_AGE_S:.0f}s it may be relied on"
        )
    if source_stop.stopped_release == source_stop.replacement_release:
        raise Refused("the source-stop receipt does not name a different replacement release")

    # Grouped, not indexed. A dict keyed by identity silently keeps one session when two publish the
    # same name, which is how a duplicate identity resolved to a single pid and left the other session
    # running while the approval appeared satisfied.
    by_identity: dict[str, list[SessionEvidence]] = {}
    for observed in fresh.sessions:
        by_identity.setdefault(observed.semantic_identity, []).append(observed)

    fresh_eligible = set(fresh.semantic_targets)
    targets: list[Target] = []
    for identity in approval.approved:
        candidates = by_identity.get(identity) or []
        if len(candidates) > 1:
            raise Refused(
                f"{identity!r} is ambiguous: {len(candidates)} live sessions publish it "
                f"(pids {sorted(c.pid for c in candidates)}). An identity that does not identify one "
                "session cannot be the unit of authority"
            )
        candidate = candidates[0] if candidates else None
        if candidate is None:
            raise Refused(
                f"{identity!r} does not resolve to any current session, so the approval no longer "
                "describes the database"
            )
        if candidate.classification != LEAKED:
            raise Refused(
                f"{identity!r} is classified {candidate.classification!r} against fresh evidence, "
                f"because it does not satisfy: {', '.join(candidate.failed_conjuncts)}. "
                "Ending it would abort work that is still progressing"
            )
        if candidate.release != source_stop.stopped_release:
            raise Refused(
                f"{identity!r} belongs to release {candidate.release!r}, but the source-stop receipt "
                f"covers {source_stop.stopped_release!r}"
            )
        approved_incarnation = approval.approved_incarnations.get(identity)
        if approved_incarnation is None:
            raise Refused(
                f"{identity!r} has no backend and transaction incarnation in the approval. "
                "Re-propose and approve the exact observed work"
            )
        current_incarnation = ApprovedIncarnation(
            backend_start=candidate.backend_start,
            xact_start=candidate.xact_start,
            backend_xid=candidate.backend_xid,
            state_change=candidate.state_change,
        )
        if current_incarnation != approved_incarnation:
            raise Refused(
                f"{identity!r} now resolves to a different backend or transaction incarnation than "
                "the approval reviewed. Re-observe, re-propose, and re-approve"
            )
        targets.append(
            Target(
                semantic_identity=identity,
                release=candidate.release or "",
                pid=candidate.pid,
                age_ms=candidate.age_ms,
                backend_start=candidate.backend_start,
                xact_start=candidate.xact_start,
                backend_xid=candidate.backend_xid,
                state_change=candidate.state_change,
            )
        )

    if approved_set != fresh_eligible:
        raise Refused(
            "the approved set no longer equals the set the fresh evidence supports "
            f"(approved {sorted(approved_set)}, derived {sorted(fresh_eligible)}). A previous "
            "approval must not authorise a set that has changed: re-propose and re-approve"
        )
    return targets


def policy_allows(
    targets: list[Target],
    *,
    checkout_role: str,
    envelope: Envelope,
    first_rows: list[dict[str, Any]],
    rows: list[dict[str, Any]],
) -> None:
    """Independently derive the allowed set from both raw censuses.

    It used to read ``fresh.leaked``, which is the classifier's own output, so widening the classifier
    widened policy with it and the "independent" claim in this docstring was false. A later revision
    still accepted the ``Classification`` object for its role and envelope and checked only the
    targets it was handed. That could not catch a classifier that changed the population or silently
    omitted one eligible identity.

    Deliberately a smaller set of conditions than the classification contract. Policy is not a second
    classifier; it is the floor below which nothing may be ended whatever anything else concluded -
    the right role, the right state, the right wait event, an open transaction, one session per
    identity, age past the measured fence, and no observed forward progress.

    Both raw readings are supplied. Policy independently requires one row for the identity in each,
    the same backend and transaction incarnation, and an unchanged state-change timestamp.
    """
    if len({target.semantic_identity for target in targets}) != len(targets):
        raise Refused("policy refuses a target list containing duplicate semantic identities")

    by_identity: dict[str, list[dict[str, Any]]] = {}
    first_by_identity: dict[str, list[dict[str, Any]]] = {}
    for row in rows or []:
        by_identity.setdefault(str(row.get("application_name") or ""), []).append(row)
    for row in first_rows or []:
        first_by_identity.setdefault(str(row.get("application_name") or ""), []).append(row)

    for target in targets:
        candidates = by_identity.get(target.semantic_identity) or []
        if not candidates:
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: no row in the evidence it was given "
                "carries that identity"
            )
        if len(candidates) > 1:
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: {len(candidates)} rows carry that "
                "identity, so it does not identify one session"
            )
        row = candidates[0]
        before = first_by_identity.get(target.semantic_identity) or []
        if len(before) != 1:
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: it resolves to {len(before)} rows in "
                "the first census, so continuity is not established"
            )
        if str(row.get("usename")) != checkout_role:
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: connected as "
                f"{row.get('usename')!r}, not the checkout role {checkout_role!r}"
            )
        if IDENTITY_RE.fullmatch(target.semantic_identity) is None:
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: it is not a resolvable checkout "
                "semantic identity"
            )
        if str(row.get("state")) != ELIGIBLE_STATE:
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: state is {row.get('state')!r}, "
                f"not {ELIGIBLE_STATE!r}"
            )
        if (
            str(row.get("wait_event_type")) != ELIGIBLE_WAIT_EVENT_TYPE
            or str(row.get("wait_event")) != ELIGIBLE_WAIT_EVENT
        ):
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: waiting on "
                f"{row.get('wait_event_type')}/{row.get('wait_event')}, not "
                f"{ELIGIBLE_WAIT_EVENT_TYPE}/{ELIGIBLE_WAIT_EVENT}"
            )
        if not row.get("backend_xid"):
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: it holds no assigned transaction id, "
                "so there is no outstanding work and this is not the action for it"
            )
        age_ms = interval_to_ms(row.get("xact_age"))
        if age_ms is None or not envelope.beyond(age_ms):
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: transaction age "
                f"{age_ms!r}ms is not past the measured healthy fence "
                f"{envelope.boundary_ms!r}ms"
            )

        current_incarnation = (
            int(row.get("pid") or 0),
            str(row.get("backend_start") or ""),
            str(row.get("xact_start") or ""),
            str(row.get("backend_xid") or ""),
        )
        first_incarnation = (
            int(before[0].get("pid") or 0),
            str(before[0].get("backend_start") or ""),
            str(before[0].get("xact_start") or ""),
            str(before[0].get("backend_xid") or ""),
        )
        target_incarnation = (
            target.pid,
            target.backend_start,
            target.xact_start,
            target.backend_xid,
        )
        if not all(current_incarnation) or current_incarnation != first_incarnation:
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: the same backend and transaction "
                "incarnation was not observed in both censuses"
            )
        if current_incarnation != target_incarnation:
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: the target no longer describes the "
                "fresh census row"
            )
        first_state_change = str(before[0].get("state_change") or "")
        current_state_change = str(row.get("state_change") or "")
        if not first_state_change or first_state_change != current_state_change:
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: state_change advanced or was not "
                "available across the two readings, so forward progress cannot be ruled out"
            )
        if target.state_change != current_state_change:
            raise Refused(
                f"policy refuses {target.semantic_identity!r}: the target carries a stale "
                "state_change timestamp"
            )

    derived = _policy_eligible_identities(
        first_rows,
        rows,
        checkout_role=checkout_role,
        envelope=envelope,
    )
    supplied = {target.semantic_identity for target in targets}
    if supplied != derived:
        raise Refused(
            "policy independently derived a different semantic target set from the two raw "
            f"censuses (supplied {sorted(supplied)}, derived {sorted(derived)})"
        )


def _policy_eligible_identities(
    first_rows: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    *,
    checkout_role: str,
    envelope: Envelope,
) -> set[str]:
    """Return the complete policy-eligible set without using classifier output."""
    by_identity: dict[str, list[dict[str, Any]]] = {}
    first_by_identity: dict[str, list[dict[str, Any]]] = {}
    for row in rows or []:
        by_identity.setdefault(str(row.get("application_name") or ""), []).append(row)
    for row in first_rows or []:
        first_by_identity.setdefault(str(row.get("application_name") or ""), []).append(row)

    eligible: set[str] = set()
    for identity, candidates in by_identity.items():
        before = first_by_identity.get(identity) or []
        if len(candidates) != 1 or len(before) != 1 or IDENTITY_RE.fullmatch(identity) is None:
            continue
        current = candidates[0]
        previous = before[0]
        if (
            str(current.get("usename")) != checkout_role
            or str(current.get("state")) != ELIGIBLE_STATE
            or str(current.get("wait_event_type")) != ELIGIBLE_WAIT_EVENT_TYPE
            or str(current.get("wait_event")) != ELIGIBLE_WAIT_EVENT
            or not current.get("backend_xid")
        ):
            continue
        age_ms = interval_to_ms(current.get("xact_age"))
        if age_ms is None or not envelope.beyond(age_ms):
            continue
        current_incarnation = (
            int(current.get("pid") or 0),
            str(current.get("backend_start") or ""),
            str(current.get("xact_start") or ""),
            str(current.get("backend_xid") or ""),
        )
        previous_incarnation = (
            int(previous.get("pid") or 0),
            str(previous.get("backend_start") or ""),
            str(previous.get("xact_start") or ""),
            str(previous.get("backend_xid") or ""),
        )
        previous_state_change = str(previous.get("state_change") or "")
        current_state_change = str(current.get("state_change") or "")
        if (
            not all(current_incarnation)
            or current_incarnation != previous_incarnation
            or not previous_state_change
            or previous_state_change != current_state_change
        ):
            continue
        eligible.add(identity)
    return eligible
