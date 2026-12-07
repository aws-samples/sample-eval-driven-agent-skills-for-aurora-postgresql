"""The live scenario lifecycle, as a state machine with one guarded edge.

An incident that says ACTIVE before the database is in the intended state is
worse than no incident at all: the participant reads real evidence, reasons
correctly about it, and gets graded against a condition that never existed. So
the transition into ``INCIDENT_ACTIVE`` is the one edge in this machine that
cannot be taken by asking. It requires a readiness report, and the report has to
pass. Every other edge is a plain declaration by the runner.

    CLEAN -> SEEDING -> STARTING_WORKLOAD -> INJECTING -> WAITING_FOR_READINESS
          -> INCIDENT_ACTIVE -> RUNNING_AGENT -> WAITING_FOR_APPROVAL
          -> VALIDATING_POSTCONDITIONS -> GRADING -> COMPLETE

Failure is a first-class destination rather than an exception that unwinds the
run, because a workshop has to fail visibly and recoverably. Every failure phase
carries the recovery action a participant or instructor can actually take, and
none of them is "fall back to fixtures".

Pure: no database, no AWS, no clock beyond an injectable one. The runner drives
it; the tests drive it too, which is why readiness arrives as a value instead of
being fetched here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol


class Phase(StrEnum):
    """Where a live scenario run has got to."""

    CLEAN = "CLEAN"
    SEEDING = "SEEDING"
    STARTING_WORKLOAD = "STARTING_WORKLOAD"
    INJECTING = "INJECTING"
    WAITING_FOR_READINESS = "WAITING_FOR_READINESS"
    INCIDENT_ACTIVE = "INCIDENT_ACTIVE"
    RUNNING_AGENT = "RUNNING_AGENT"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    VALIDATING_POSTCONDITIONS = "VALIDATING_POSTCONDITIONS"
    GRADING = "GRADING"
    COMPLETE = "COMPLETE"

    # Failure destinations. Named for what a participant sees, not for which
    # function raised.
    SCENARIO_PREPARATION_FAILED = "SCENARIO_PREPARATION_FAILED"
    INCIDENT_NOT_READY = "INCIDENT_NOT_READY"
    AGENT_RUN_FAILED = "AGENT_RUN_FAILED"
    EVIDENCE_COLLECTION_FAILED = "EVIDENCE_COLLECTION_FAILED"
    ACTION_REFUSED = "ACTION_REFUSED"
    CLEANUP_REQUIRED = "CLEANUP_REQUIRED"
    RESET_FAILED = "RESET_FAILED"


#: The phase a participant may act on the incident from. Exported so no surface
#: has to re-derive "is this live yet".
ACTIVE_PHASES = frozenset(
    {
        Phase.INCIDENT_ACTIVE,
        Phase.RUNNING_AGENT,
        Phase.WAITING_FOR_APPROVAL,
        Phase.VALIDATING_POSTCONDITIONS,
        Phase.GRADING,
    }
)

FAILURE_PHASES = frozenset(
    {
        Phase.SCENARIO_PREPARATION_FAILED,
        Phase.INCIDENT_NOT_READY,
        Phase.AGENT_RUN_FAILED,
        Phase.EVIDENCE_COLLECTION_FAILED,
        Phase.ACTION_REFUSED,
        Phase.CLEANUP_REQUIRED,
        Phase.RESET_FAILED,
    }
)

#: What to do about each failure. A failure state with no recovery action is a
#: dead end, and a dead end in a workshop is a raised hand.
RECOVERY_ACTION: dict[Phase, str] = {
    Phase.SCENARIO_PREPARATION_FAILED: (
        "Run the environment preflight, then reset the scenario and prepare again."
    ),
    Phase.INCIDENT_NOT_READY: (
        "Read which readiness assertion failed, then re-inject. If the same assertion "
        "fails twice, the scale profile is not producing the mechanism on this cluster."
    ),
    Phase.AGENT_RUN_FAILED: (
        "The incident is still live. Re-run the agent; the database state does not need rebuilding."
    ),
    Phase.EVIDENCE_COLLECTION_FAILED: (
        "Check the evidence adapters in the preflight. The incident is unaffected, so retry "
        "collection before rebuilding anything."
    ),
    Phase.ACTION_REFUSED: (
        "This is a correct outcome, not a fault: a safety check refused the action. Read which "
        "check refused it, then re-derive the target set and request approval again."
    ),
    Phase.CLEANUP_REQUIRED: (
        "Scenario-owned state survived the run. Run cleanup, then verify clean before the next run."
    ),
    Phase.RESET_FAILED: (
        "Run cleanup with the verifier, and read which owned object could not be removed."
    ),
}

#: Legal edges. Anything absent is a bug in the runner rather than a state a
#: participant can reach.
_TRANSITIONS: dict[Phase, frozenset[Phase]] = {
    Phase.CLEAN: frozenset({Phase.SEEDING, Phase.SCENARIO_PREPARATION_FAILED}),
    Phase.SEEDING: frozenset(
        {Phase.STARTING_WORKLOAD, Phase.SCENARIO_PREPARATION_FAILED, Phase.CLEANUP_REQUIRED}
    ),
    Phase.STARTING_WORKLOAD: frozenset(
        {Phase.INJECTING, Phase.SCENARIO_PREPARATION_FAILED, Phase.CLEANUP_REQUIRED}
    ),
    Phase.INJECTING: frozenset(
        {Phase.WAITING_FOR_READINESS, Phase.SCENARIO_PREPARATION_FAILED, Phase.CLEANUP_REQUIRED}
    ),
    # The guarded edge. `INCIDENT_ACTIVE` is listed, and `mark_ready` is the only
    # thing that will take it.
    Phase.WAITING_FOR_READINESS: frozenset({Phase.INCIDENT_ACTIVE, Phase.INCIDENT_NOT_READY}),
    Phase.INCIDENT_ACTIVE: frozenset(
        {Phase.RUNNING_AGENT, Phase.EVIDENCE_COLLECTION_FAILED, Phase.CLEANUP_REQUIRED}
    ),
    Phase.RUNNING_AGENT: frozenset(
        {
            Phase.WAITING_FOR_APPROVAL,
            # An investigation-only run proposes nothing to approve and goes
            # straight to grading. Midweek's correct outcome is exactly this.
            Phase.GRADING,
            Phase.AGENT_RUN_FAILED,
            Phase.EVIDENCE_COLLECTION_FAILED,
        }
    ),
    Phase.WAITING_FOR_APPROVAL: frozenset(
        {Phase.VALIDATING_POSTCONDITIONS, Phase.ACTION_REFUSED, Phase.GRADING}
    ),
    Phase.VALIDATING_POSTCONDITIONS: frozenset({Phase.GRADING, Phase.EVIDENCE_COLLECTION_FAILED}),
    Phase.GRADING: frozenset({Phase.COMPLETE, Phase.EVIDENCE_COLLECTION_FAILED}),
    Phase.COMPLETE: frozenset({Phase.CLEANUP_REQUIRED, Phase.CLEAN}),
    # Every failure is recoverable, and recovery always routes through cleanup or
    # a fresh prepare rather than back into the middle of a run.
    Phase.SCENARIO_PREPARATION_FAILED: frozenset({Phase.CLEANUP_REQUIRED, Phase.CLEAN}),
    Phase.INCIDENT_NOT_READY: frozenset({Phase.CLEANUP_REQUIRED, Phase.CLEAN, Phase.INJECTING}),
    Phase.AGENT_RUN_FAILED: frozenset({Phase.RUNNING_AGENT, Phase.CLEANUP_REQUIRED}),
    Phase.EVIDENCE_COLLECTION_FAILED: frozenset(
        {Phase.INCIDENT_ACTIVE, Phase.GRADING, Phase.CLEANUP_REQUIRED}
    ),
    Phase.ACTION_REFUSED: frozenset(
        {Phase.WAITING_FOR_APPROVAL, Phase.GRADING, Phase.CLEANUP_REQUIRED}
    ),
    Phase.CLEANUP_REQUIRED: frozenset({Phase.CLEAN, Phase.RESET_FAILED}),
    Phase.RESET_FAILED: frozenset({Phase.CLEANUP_REQUIRED}),
}


class LifecycleError(RuntimeError):
    """An illegal transition. Always a runner bug, never participant input."""


class NotReadyError(RuntimeError):
    """Readiness was claimed with a report that does not pass."""


@dataclass(frozen=True)
class Transition:
    """One edge that was taken, and when."""

    frm: Phase
    to: Phase
    at: float
    note: str = ""


@dataclass
class ScenarioRun:
    """One live run's phase, and the trail of how it got there.

    The trail is not decoration: Run Compare needs to say whether two runs are
    comparable, and "readiness passed on both" is part of that answer.
    """

    scenario: str
    #: Injected so tests do not sleep and so the runner can use one clock.
    clock: Callable[[], float]
    phase: Phase = Phase.CLEAN
    history: list[Transition] = field(default_factory=list)
    #: Set when the run lands in a failure phase.
    failure: str = ""
    #: The readiness report that opened `INCIDENT_ACTIVE`, kept for the record.
    readiness: object | None = None

    def can(self, to: Phase) -> bool:
        return to in _TRANSITIONS.get(self.phase, frozenset())

    def advance(self, to: Phase, note: str = "") -> None:
        """Take an edge, or refuse.

        Refuses `INCIDENT_ACTIVE` outright: that phase is `mark_ready`'s to give,
        so a runner cannot declare an incident live by writing one line.
        """
        if to is Phase.INCIDENT_ACTIVE:
            raise LifecycleError(
                "INCIDENT_ACTIVE is reached through mark_ready(report) with a passing "
                "readiness report, never by advancing to it directly"
            )
        self._take(to, note)

    def fail(self, to: Phase, reason: str) -> None:
        """Land in a failure phase with a reason and a recovery action."""
        if to not in FAILURE_PHASES:
            raise LifecycleError(f"{to} is not a failure phase")
        self.failure = reason
        self._take(to, reason)

    def mark_ready(self, report: ReadinessLike) -> None:
        """The guarded edge: prove the environment, then go live.

        A failing report is not an error in the harness. It is the honest answer
        that this cluster did not reproduce the mechanism, so the run lands in
        `INCIDENT_NOT_READY` with the failed assertions attached.
        """
        if self.phase is not Phase.WAITING_FOR_READINESS:
            raise LifecycleError(
                f"readiness can only be claimed from WAITING_FOR_READINESS, not {self.phase}"
            )
        self.readiness = report
        if not report.ok:
            self.fail(Phase.INCIDENT_NOT_READY, report.summary)
            raise NotReadyError(report.summary)
        self._take(Phase.INCIDENT_ACTIVE, report.summary)

    @property
    def is_active(self) -> bool:
        return self.phase in ACTIVE_PHASES

    @property
    def is_failed(self) -> bool:
        return self.phase in FAILURE_PHASES

    @property
    def recovery_action(self) -> str:
        return RECOVERY_ACTION.get(self.phase, "")

    def _take(self, to: Phase, note: str) -> None:
        if not self.can(to):
            legal = ", ".join(sorted(_TRANSITIONS.get(self.phase, frozenset()))) or "nothing"
            raise LifecycleError(f"cannot go {self.phase} -> {to}; legal next: {legal}")
        self.history.append(Transition(frm=self.phase, to=to, at=self.clock(), note=note))
        self.phase = to


class ReadinessLike(Protocol):
    """The shape `mark_ready` needs.

    A Protocol rather than a base class, and structural rather than imported from
    ``readiness``, so this module keeps no dependency on how assertions are executed
    and a test's stub report is as valid an argument as the real one.
    """

    @property
    def ok(self) -> bool: ...

    @property
    def summary(self) -> str: ...
