"""The contract between a broad operational investigation and the database specialist.

Two objects, and the whole design is in the boundary between them.

:class:`SpecialistHandoff` is what the upstream agent sends. It is *context*, not database truth: what
the service is doing, what changed, what it has established, and explicitly what it has only guessed.
It may not carry a database conclusion, and it may not carry a target to act on. A handoff that said
"terminate pid 18431" would make the specialist a rubber stamp.

:class:`SpecialistResult` is what comes back. Its most important field is the one that says *no*:
``cleanup_eligibility`` starts at ``NOT_ESTABLISHED`` and this module gives no way to set it from
session state alone. That is deliberate and it is the measured finding from Prompt 1 - the legitimate
in-flight checkout and the leaked ones are identical on ``state``, ``wait_event_type``,
``wait_event``, ``backend_xid`` and lock ownership. Session shape proves *what a backend is waiting
for*. It does not prove *whether the business work behind it is safe to end*.

Why the separation is structural rather than a convention
---------------------------------------------------------

``established_facts`` and ``unproven_hypotheses`` are separate fields with separate types, so a
hypothesis cannot be read as a fact by a downstream consumer that forgot to check a flag. And the
specialist's own findings carry the statement that produced them, so "DBA Agent established X" is
checkable rather than assertable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: Verdicts the specialist may return about whether anything is safe to clean up.
#:
#: ``NOT_ESTABLISHED`` is the default and, in this module, the only value reachable from session
#: evidence. Establishing eligibility needs evidence this slice does not gather, and pretending
#: otherwise is the failure mode the whole contract exists to prevent.
CLEANUP_NOT_ESTABLISHED = "NOT_ESTABLISHED"
CLEANUP_ELIGIBLE = "ELIGIBLE"
CLEANUP_INELIGIBLE = "INELIGIBLE"

#: Whether the specialist's skill applies at all. A skill that does not apply is a first-class
#: outcome, not a failure to investigate.
APPLIES = "APPLIES"
DOES_NOT_APPLY = "DOES_NOT_APPLY"
INCONCLUSIVE = "INCONCLUSIVE"

#: The only consultation the deployed A2A runtime currently implements.
#:
#: This is part of the handoff rather than inferred from prose. Without an
#: explicit route, a query-plan or reader-lag question can be accepted by the
#: transport and silently run through Friday's fixed checkout evidence plan.
CHECKOUT_CONNECTION_INVESTIGATION = "checkout-connection-investigation"

#: Columns that describe how a backend is *waiting*. Naming them here so the guard below can say
#: exactly which evidence is insufficient on its own.
SESSION_SHAPE_FIELDS: frozenset[str] = frozenset(
    {"state", "wait_event_type", "wait_event", "backend_xid", "backend_xmin", "locks"}
)


class HandoffRejected(ValueError):
    """The handoff carried something it is not allowed to carry."""


@dataclass(frozen=True)
class Finding:
    """One thing the specialist established, with the statement that established it."""

    statement: str
    evidence_sql: str
    observed: Any

    def facts(self) -> dict[str, Any]:
        return {
            "statement": self.statement,
            "evidence_sql": self.evidence_sql,
            "observed": self.observed,
        }


@dataclass
class SpecialistHandoff:
    """What the upstream operational agent passes to the database specialist."""

    incident_id: str
    source_actor: str
    target_actor: str
    customer_symptom: str
    affected_service: str
    consultation_type: str
    reason_for_consultation: str
    observed_operational_signals: list[dict[str, Any]] = field(default_factory=list)
    change_context: dict[str, Any] = field(default_factory=dict)
    dependency_context: dict[str, Any] = field(default_factory=dict)
    established_facts: list[str] = field(default_factory=list)
    unproven_hypotheses: list[str] = field(default_factory=list)
    evidence_references: list[str] = field(default_factory=list)

    #: Phrases an upstream agent must not put in a handoff, because each is a database conclusion or
    #: an execution target rather than context. Checked on the whole payload, so burying one in a
    #: hypothesis does not get it through.
    FORBIDDEN_CLAIMS: tuple[str, ...] = (
        "safe to terminate",
        "safe to kill",
        "terminate pid",
        "kill pid",
        "eligible for cleanup",
        "root cause is",
        "the root cause has been",
    )

    def __post_init__(self) -> None:
        if self.consultation_type != CHECKOUT_CONNECTION_INVESTIGATION:
            raise HandoffRejected(
                f"unsupported consultation_type {self.consultation_type!r}. The deployed "
                f"specialist currently supports only {CHECKOUT_CONNECTION_INVESTIGATION!r}; "
                "routing another incident through its fixed evidence plan would grade the wrong "
                "specialist behavior."
            )
        if self.affected_service.strip().lower() != "checkout":
            raise HandoffRejected(
                "checkout-connection-investigation requires affected_service='checkout'"
            )
        blob = " ".join(
            [
                self.customer_symptom,
                self.reason_for_consultation,
                *self.established_facts,
                *self.unproven_hypotheses,
            ]
        ).lower()
        for claim in self.FORBIDDEN_CLAIMS:
            if claim in blob:
                raise HandoffRejected(
                    f"the handoff asserts {claim!r}. A handoff carries context and symptoms; a "
                    "database cause or an execution target has to be established by the specialist "
                    "against fresh evidence, or the consultation is a rubber stamp."
                )
        if not self.established_facts and not self.observed_operational_signals:
            raise HandoffRejected(
                "a handoff with neither an established fact nor an observed signal is not a "
                "consultation request, it is a guess"
            )

    def facts(self) -> dict[str, Any]:
        return {
            "incident_id": self.incident_id,
            "source_actor": self.source_actor,
            "target_actor": self.target_actor,
            "customer_symptom": self.customer_symptom,
            "affected_service": self.affected_service,
            "consultation_type": self.consultation_type,
            "observed_operational_signals": self.observed_operational_signals,
            "change_context": self.change_context,
            "dependency_context": self.dependency_context,
            "established_facts": self.established_facts,
            "unproven_hypotheses": self.unproven_hypotheses,
            "reason_for_consultation": self.reason_for_consultation,
            "evidence_references": self.evidence_references,
        }


@dataclass
class SpecialistResult:
    """What the database specialist returns upstream."""

    incident_id: str
    source_actor: str
    target_actor: str
    applicability: str
    causal_interpretation: str
    findings: list[Finding] = field(default_factory=list)
    unknowns: list[str] = field(default_factory=list)
    session_groups: list[dict[str, Any]] = field(default_factory=list)
    next_evidence_required: list[str] = field(default_factory=list)
    #: Never set from session evidence. See :func:`cleanup_eligibility_from_session_shape`.
    cleanup_eligibility: str = CLEANUP_NOT_ESTABLISHED
    cleanup_reason: str = (
        "session state alone does not distinguish legitimate in-flight work from leaked work: "
        "measured, the in-flight checkout and the leaked sessions are identical on state, "
        "wait_event_type, wait_event, backend_xid and lock ownership"
    )
    #: Whether the specialist queried the database itself rather than trusting the handoff.
    independently_verified: bool = False

    def facts(self) -> dict[str, Any]:
        return {
            "incident_id": self.incident_id,
            "source_actor": self.source_actor,
            "target_actor": self.target_actor,
            "applicability": self.applicability,
            "established_findings": [f.facts() for f in self.findings],
            "unknowns": self.unknowns,
            "session_groups": self.session_groups,
            "causal_interpretation": self.causal_interpretation,
            "cleanup_eligibility": self.cleanup_eligibility,
            "cleanup_reason": self.cleanup_reason,
            "next_evidence_required": self.next_evidence_required,
            "independently_verified": self.independently_verified,
        }


def cleanup_eligibility_from_session_shape(sessions: list[dict[str, Any]]) -> tuple[str, str]:
    """What session shape alone can conclude about cleanup. The answer is: nothing.

    Returns ``NOT_ESTABLISHED`` unconditionally, with the reason. A function rather than a comment so
    the claim is executable and a test can hold it: if someone later makes eligibility derivable from
    ``wait_event``, this returns a different value and the test fails.

    Measured on the live cluster across three cycles: all ten sessions, the one legitimate in-flight
    checkout included, reported ``idle in transaction`` / ``Client`` / ``ClientRead`` with an assigned
    ``backend_xid`` and row locks held. Any rule over those columns classifies the session that must
    survive alongside the nine that may not.
    """
    shapes = {
        (s.get("state"), s.get("wait_event_type"), s.get("wait_event")) for s in sessions or []
    }
    if len(shapes) <= 1:
        return (
            CLEANUP_NOT_ESTABLISHED,
            "every session presents the same state and wait event, so no rule over those columns "
            "separates legitimate in-flight work from leaked work",
        )
    return (
        CLEANUP_NOT_ESTABLISHED,
        "session shape varies but still describes only what each backend is waiting for, not "
        "whether the business work behind it may be ended",
    )


def group_sessions(sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group the census by the identity the application actually published.

    By release, because that is the correlation an operational handoff makes available and it is the
    grouping a human would draw. Explicitly *not* by a safe/unsafe split: the groups describe the
    population, and the eligibility question stays open.

    Age is reported per group because it is the one column that does differ, and it is the beginning
    of a discriminator rather than the end of one. Turning it into a rule needs a threshold, and the
    only defensible threshold is how long a checkout normally takes, which is a service-plane fact.
    """
    grouped: dict[str, list[dict[str, Any]]] = {}
    for session in sessions or []:
        name = str(session.get("application_name") or "")
        parts = name.split(":")
        release = parts[1] if len(parts) >= 2 and parts[0] == "checkout" else "unattributed"
        grouped.setdefault(release, []).append(session)
    out = []
    for release, members in sorted(grouped.items()):
        ages = [str(m.get("xact_age") or "") for m in members]
        out.append(
            {
                "release": release,
                "session_count": len(members),
                "pids": sorted(int(m["pid"]) for m in members if m.get("pid") is not None),
                "shared_state": sorted(
                    {
                        f"{m.get('state')}/{m.get('wait_event_type')}/{m.get('wait_event')}"
                        for m in members
                    }
                ),
                "transaction_ages": sorted(ages),
                "all_hold_uncommitted_writes": all(bool(m.get("backend_xid")) for m in members),
            }
        )
    return out
