"""Per-event live scenarios, built on the shared runtime.

Each module owns exactly what is specific to its incident: how the fault is
injected, what must hold before it may be called active, what evidence it
produces, what bounded remediation it permits, and what must be true afterwards.
Everything they share - lifecycle, ownership, sessions, cleanup, readiness
plumbing - lives one level up.

The authority contract every event implements, in order:

    OBSERVE  ->  PROPOSE  ->  APPROVE  ->  VERIFY  ->  POLICY  ->  EXECUTE  ->  VALIDATE

The shape is the same for every event; what ``execute`` *means* is the event's. Friday
proposes ``pg_terminate_backend`` over a derived safe set of sessions and validates that
the locks, the pool and the checkout path came out right. Midweek proposes one
concurrent index build and validates that the plan moved onto it. Those are different
risk tiers - see :class:`ActionTier` - running through one gate.

That is deliberate, and it is the lesson. A workshop that only ever gated the
destructive statement teaches that approval exists because ``pg_terminate_backend`` is
frightening. Gating a concurrent, reversible index build the same way teaches the actual
rule: an agent crosses an authority boundary the moment it stops diagnosing and starts
changing database state, and the tier decides how strict the crossing is, not whether
there is one.

An event module is addressed through :func:`get_event` and exposes a module-level API
rather than a registered object:

    SCENARIO       the scenario name its sessions are tagged with
    VARIANTS       the variants it can be asked for
    inject         (runner, variant) -> Injection
    readiness_checks(variant, injection) -> list[ReadinessCheck]
    observe        (runner, variant) -> EvidenceBundle
    propose        (runner, variant) -> ProposedAction | None
    approve        (proposed, identities) -> ApprovedAction
    execute        (runner, approved) -> ExecutionResult
    postconditions (runner, result, variant) -> dict[str, bool]

``propose`` returning ``None`` is how an event says this variant has no bounded action
at all, so the correct outcome is a diagnosis and a recommendation. No shipped event
returns ``None`` today; the branch is part of the contract and every caller handles it.
``verify`` and the policy check live inside ``execute``, which re-derives from live state
and raises :class:`RefusedError` rather than trusting the approval it was handed.

Generic vocabulary is generic on purpose. ``ProposedAction``, ``ApprovedAction`` and
``ExecutionResult`` say nothing about terminating anything, so Midweek and the Super Bowl
lanes do not inherit destructive-action language they have no use for. Names like
``TerminationTarget`` belong to Friday's own payload and nowhere else.

``get_event`` resolves from a fixed table of imports rather than
``importlib.import_module`` on the argument: the event name arrives from argv, and
a dynamic import keyed on argv is an arbitrary-module-execution surface for no
gain when the set of events is three.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from types import ModuleType
from typing import Any

from aurora_pg_scenarios.agenteats.sessions import HeldSession

#: Every event the runtime can drive. Ordered as the workshop runs them.
EVENT_NAMES: tuple[str, ...] = ("midweek", "friday", "superbowl")


class RefusedError(RuntimeError):
    """A safety check refused an action. A correct outcome, not a fault.

    Shared rather than per-event, because the runbook and the UI both have to tell a
    refusal apart from a failure, and a refusal type per event would make that a
    lookup instead of a catch.
    """


class ActionTier(StrEnum):
    """How strict the authority boundary around an action has to be.

    Both tiers cross the boundary, and that is the point. An agent moving from reading
    the database to changing it needs approval whichever statement it is about to run;
    the tier decides how strict the gate is, not whether there is one.

    A workshop that only ever gated ``pg_terminate_backend`` would teach that approval
    exists because one function is frightening. It exists because the skill stopped
    diagnosing and started changing state.
    """

    #: Changes how the database behaves, aborts no work in flight, and is reversible by
    #: doing it again. ``ANALYZE`` is the example: it rewrites a plan, not a row.
    MAINTENANCE = "maintenance"
    #: Ends work that is in flight. Nothing undoes it.
    DESTRUCTIVE = "destructive"


@dataclass(frozen=True)
class ProposedAction:
    """The exact bounded action a fresh observation supports. Authorizes nothing.

    ``targets`` are **semantic identities** - a session role, a qualified relation name -
    never a runtime handle. That is the whole reason this type exists in the generic
    contract rather than per event: a pid or a backend id in an approval is a value that
    can mean something different by the time it is executed, and an event that carries
    one has already lost the property every safety check is trying to establish. Events
    resolve identities to handles at verify time, from state read then.

    ``evidence`` carries the event's own derivation - Friday's census, Midweek's pair of
    plans - so ``verify`` can compare what was proposed against what holds now.
    """

    scenario: str
    variant: str
    tier: ActionTier
    #: One line, in the participant's vocabulary, of what would happen.
    summary: str
    #: Semantic identities the action would touch.
    targets: tuple[str, ...]
    #: The statements that would run, for display and for the record. Never executed
    #: from here: ``execute`` composes its own, so a caller cannot edit one of these
    #: into something wider.
    statements: tuple[str, ...]
    #: Why each target qualified, keyed by identity.
    rationale: dict[str, str] = field(default_factory=dict)
    #: Why every other candidate did not, keyed by identity. The refusals are the
    #: teaching surface: a proposal listing only what it would touch looks identical
    #: whether it assessed the rest or never looked.
    refusals: dict[str, str] = field(default_factory=dict)
    evidence: Any = None


@dataclass(frozen=True)
class ApprovedAction:
    """Exactly what a human authorized, against the proposal they were shown.

    Deliberately able to hold an approval the proposal did not offer. Silently
    narrowing one to the proposed set would hide the failure the exercise exists to
    make visible, so a wrong approval reaches ``verify`` and is refused there by name.
    """

    proposed: ProposedAction
    approved: tuple[str, ...]

    @property
    def tier(self) -> ActionTier:
        return self.proposed.tier

    @property
    def matches_proposal(self) -> bool:
        return set(self.approved) == set(self.proposed.targets)


@dataclass(frozen=True)
class ExecutionResult:
    """What running the approved action actually did.

    ``requested`` and ``executed`` are separate because they can differ, and the
    difference is the interesting case: a target that vanished between verification and
    execution is executed against nothing, and a postcondition has to be able to see
    that rather than infer success from the absence of an exception.
    """

    scenario: str
    variant: str
    tier: ActionTier
    requested: tuple[str, ...]
    executed: tuple[str, ...]
    #: Measured facts about the execution, in the event's own vocabulary.
    facts: dict[str, Any] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        return bool(self.executed) and set(self.executed) == set(self.requested)


@dataclass
class Injection:
    """What an injection left running, and how to give it back.

    ``release`` exists because two of the three events hold live backends open,
    and a held backend that outlives its run is the residue that makes the *next*
    run produce evidence of an incident that is not the one being graded. It is
    idempotent, and the runbook calls it in a ``finally``.

    ``sessions`` is reported, never consumed as an input. The runtime PIDs in it
    are for display and for asserting readiness; every safety decision re-derives
    from a fresh census instead.
    """

    scenario: str
    variant: str
    release: Callable[[], None]
    sessions: list[HeldSession] = field(default_factory=list)
    #: Mechanism facts measured while injecting: timings, plan shapes, row counts.
    notes: dict[str, Any] = field(default_factory=dict)

    @property
    def pids(self) -> dict[str, int]:
        return {session.role: session.pid for session in self.sessions}


def get_event(name: str) -> ModuleType:
    """Resolve an event name to its module, or refuse."""
    from aurora_pg_scenarios.agenteats.events import friday, midweek, superbowl

    table: dict[str, ModuleType] = {
        "friday": friday,
        "midweek": midweek,
        "superbowl": superbowl,
    }
    if name not in table:
        raise ValueError(f"unknown event {name!r}; known events: {', '.join(EVENT_NAMES)}")
    return table[name]
