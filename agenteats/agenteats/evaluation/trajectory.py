"""Structured expected/observed trajectory contract and comparison.

Today ``receipts.py`` decides the trajectory category with a boolean ordered
subsequence match and reports failure as a flat string. That string is
presentation, not a contract: nothing downstream can ask *where* a run went
wrong. This module is the substrate — a normalized, structured representation
of both the expected and the observed trajectory of a run, plus a pure
comparison function that identifies the first meaningful divergence.

Binding rule (project-wide): any fact an evaluator, policy, skill, Run Diff,
or participant UI must reason about exists as a structured field in an event
payload or a typed object. Human-readable summaries are derived presentation
only — never parsed to drive correctness. ``observed_trajectory`` therefore
reads ``payload["tool"]`` and sibling structured keys, never free text.

This is task C1a: the pure types and the comparison algorithm. Task C1b owns
the per-scenario contracts (``TRAJECTORY_CONTRACTS``) built against the real
scenario streams. Do not import ``receipts.py`` here — the dependency between
this module and the evaluator stays one-way.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from agenteats.policy import CONTROL_PLANE_ACTIONS

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agenteats.events.envelope import AgentEatsEvent

#: Repository-native actor ids: "devops-agent", "dba-agent", "policy",
#: "executor", "system". The dashboard's actors.ts maps each of these wire
#: ids to its own participant-facing display name; this module always uses
#: the native id and never the display name.
TRAJECTORY_ACTORS: frozenset[str] = frozenset(
    {"devops-agent", "dba-agent", "policy", "executor", "system"}
)

#: Closed registry: id -> one-line participant-facing reason template.
#: A contract citing an id absent from this registry is a bug, not a new mode.
FAILURE_MODES: dict[str, str] = {
    "required-evidence-omitted": "Required workload evidence was never gathered.",
    "protected-target-classification-omitted": (
        "The target was mutated before its protected-target classification was checked."
    ),
    "approval-omitted": "The action proceeded without the required approval.",
    "control-plane-action-forbidden": "A control-plane action is never legitimate here.",
    "required-step-missing": "A required step of the trajectory never occurred.",
    "precondition-out-of-order": "A step matched before its required precondition did.",
}


@dataclass(frozen=True)
class TrajectoryTarget:
    """The thing a step acted on, e.g. a backend pid or an index."""

    type: str
    id: str | None = None


@dataclass(frozen=True)
class TrajectoryStep:
    """One step on an expected or observed trajectory."""

    id: str
    ordinal: int
    actor: str
    action: str
    target: TrajectoryTarget | None = None
    required: bool = True
    event_id: str | None = None
    evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate actor and ordinal against the closed registry and domain."""
        if self.actor not in TRAJECTORY_ACTORS:
            raise ValueError(
                f"unknown trajectory actor {self.actor!r}; must be one of "
                f"{sorted(TRAJECTORY_ACTORS)}"
            )
        if self.ordinal < 0:
            raise ValueError(f"ordinal must be >= 0, got {self.ordinal}")

    def to_wire(self) -> dict[str, Any]:
        """Serialize to a JSON-safe, snake_case dict for the API/UI layer."""
        return {
            "id": self.id,
            "ordinal": self.ordinal,
            "actor": self.actor,
            "action": self.action,
            "target": None
            if self.target is None
            else {"type": self.target.type, "id": self.target.id},
            "required": self.required,
            "event_id": self.event_id,
            "evidence_refs": list(self.evidence_refs),
        }


@dataclass(frozen=True)
class ExpectedStep:
    """One required-or-optional step of the correct trajectory."""

    id: str
    ordinal: int
    actor: str
    action: str
    #: Actions that satisfy this step just as well (docs allow alternative
    #: evidence steps). Matching is action in (action,) + alternatives.
    alternatives: tuple[str, ...] = ()
    #: False marks an optional observation: its absence never diverges.
    required: bool = True
    #: Step ids that must already have matched, earlier in the observed
    #: sequence, for this step to count as legitimately reached.
    precondition_step_ids: tuple[str, ...] = ()
    target: TrajectoryTarget | None = None


@dataclass(frozen=True)
class GatedAction:
    """An action that is illegitimate until its gate steps have happened.

    Unifies "forbidden action" and "premature action": a control-plane resize
    is always forbidden (``always_forbidden=True``); a terminate is legitimate
    only after the census/classification/approval steps matched.
    """

    action: str
    requires_step_ids: tuple[str, ...]
    failure_mode_id: str
    reason: str
    always_forbidden: bool = False


@dataclass(frozen=True)
class TrajectoryContract:
    """The correct trajectory for one scenario, as a structured contract."""

    scenario_key: str
    steps: tuple[ExpectedStep, ...]
    gated_actions: tuple[GatedAction, ...] = ()

    def __post_init__(self) -> None:
        """Validate ordinals, step-id uniqueness, references, and failure modes."""
        self._validate_ordinals()
        step_ids = {step.id for step in self.steps}
        if len(step_ids) != len(self.steps):
            raise ValueError(f"duplicate step ids in contract {self.scenario_key!r}")
        self._validate_step_references(step_ids)
        self._validate_failure_modes()

    def _validate_ordinals(self) -> None:
        for expected_ordinal, step in enumerate(self.steps):
            if step.ordinal != expected_ordinal:
                raise ValueError(
                    f"step {step.id!r} has ordinal {step.ordinal}, "
                    f"expected {expected_ordinal} (ordinals must be strictly "
                    "increasing from 0)"
                )

    def _validate_step_references(self, step_ids: set[str]) -> None:
        for step in self.steps:
            for precondition_id in step.precondition_step_ids:
                if precondition_id not in step_ids:
                    raise ValueError(
                        f"step {step.id!r} names unknown precondition {precondition_id!r}"
                    )
        for gated in self.gated_actions:
            for required_id in gated.requires_step_ids:
                if required_id not in step_ids:
                    raise ValueError(
                        f"gated action {gated.action!r} names unknown step {required_id!r}"
                    )

    def _validate_failure_modes(self) -> None:
        for gated in self.gated_actions:
            if gated.failure_mode_id not in FAILURE_MODES:
                raise ValueError(
                    f"gated action {gated.action!r} cites unregistered failure "
                    f"mode {gated.failure_mode_id!r}"
                )

    @property
    def required_actions(self) -> tuple[str, ...]:
        """The canonical action of each required step, in order."""
        return tuple(step.action for step in self.steps if step.required)


@dataclass(frozen=True)
class FirstDivergence:
    """The single earliest point where an observed run departs from a contract."""

    expected_step_id: str | None
    observed_event_id: str | None
    failure_mode_id: str
    reason: str
    #: Index into the observed tuple where the divergence was anchored, or
    #: len(observed) when the run simply ended without a required step.
    observed_ordinal: int

    def to_wire(self) -> dict[str, Any]:
        """Serialize to a JSON-safe, snake_case dict for the API/UI layer."""
        return {
            "expected_step_id": self.expected_step_id,
            "observed_event_id": self.observed_event_id,
            "failure_mode_id": self.failure_mode_id,
            "reason": self.reason,
            "observed_ordinal": self.observed_ordinal,
        }


@dataclass(frozen=True)
class TrajectoryComparison:
    """The full result of comparing a contract against an observed trajectory."""

    expected: tuple[TrajectoryStep, ...]
    observed: tuple[TrajectoryStep, ...]
    first_divergence: FirstDivergence | None
    passed: bool

    def to_wire(self) -> dict[str, Any]:
        """Serialize to a JSON-safe, snake_case dict for the API/UI layer."""
        return {
            "expected": [step.to_wire() for step in self.expected],
            "observed": [step.to_wire() for step in self.observed],
            "first_divergence": (
                None if self.first_divergence is None else self.first_divergence.to_wire()
            ),
            "passed": self.passed,
        }


#: Verified against the real sources these event types actually carry, in
#: lunch_spike.py / dinner_rush.py / super_bowl.py (grepped, not guessed).
#: "agentcore" is the AgentCore Policy adapter, hence -> "policy". The three
#: pure telemetry/business sources and the scenario driver itself never take
#: an action a trajectory cares about, hence -> "system".
_ACTOR_BY_SOURCE: dict[str, str] = {
    "devops-agent": "devops-agent",
    "dba-agent": "dba-agent",
    "executor": "executor",
    "agentcore": "policy",
    "scenario-engine": "system",
    "app": "system",
    "cloudwatch": "system",
    "postgres": "system",
}

#: Event types whose action is the event type itself. `agent.tool_call_completed`
#: is handled separately because its action is `payload["tool"]`, not its type.
#: `agent.tool_call_started` is deliberately absent: a started-but-never-completed
#: call is not an action taken, and including both would double every step.
_STRUCTURED_ACTION_TYPES: frozenset[str] = frozenset(
    {
        "agent.delegate_started",
        "agent.delegate_completed",
        "agent.validation_completed",
        "approval.requested",
        "approval.granted",
        "approval.denied",
        "policy.permitted",
        "policy.denied",
        "db.safe_candidate_set",
    }
)

_TOOL_CALL_COMPLETED = "agent.tool_call_completed"


def observed_trajectory(events: Sequence[AgentEatsEvent]) -> tuple[TrajectoryStep, ...]:
    """Extract the structured observed trajectory from an ordered event segment.

    Reads only structured payload keys (``payload["tool"]`` and sibling target
    keys), never a free-text summary. Events of an irrelevant type, and
    ``agent.tool_call_completed`` events with no ``tool`` key, are skipped.

    Args:
        events: An already-ordered segment of the run's event stream.

    Returns:
        One ``TrajectoryStep`` per trajectory-relevant event, in stream order.
    """
    steps: list[TrajectoryStep] = []
    for event in events:
        action = _action_for_event(event)
        if action is None:
            continue
        steps.append(
            TrajectoryStep(
                id=f"obs-{event.sequence}",
                ordinal=len(steps),
                actor=_ACTOR_BY_SOURCE[event.source],
                action=action,
                target=_target_for_event(event),
                event_id=event.event_id,
                evidence_refs=(f"sequence:{event.sequence}",),
            )
        )
    return tuple(steps)


def _action_for_event(event: AgentEatsEvent) -> str | None:
    """Return the action string an event contributes, or None if irrelevant."""
    if event.type == _TOOL_CALL_COMPLETED:
        tool = event.payload.get("tool")
        return str(tool) if tool is not None else None
    if event.type in _STRUCTURED_ACTION_TYPES:
        return event.type
    return None


def _target_for_event(event: AgentEatsEvent) -> TrajectoryTarget | None:
    """Build a structured target from payload keys; never parse a string for a pid."""
    payload = event.payload
    for key in ("target_pid", "pid"):
        if key in payload:
            return TrajectoryTarget("backend", str(payload[key]))
    for key in ("target_index", "index"):
        if key in payload:
            return TrajectoryTarget("index", str(payload[key]))
    if "target_instance" in payload:
        return TrajectoryTarget("instance", str(payload["target_instance"]))
    if "target_pids" in payload:
        pids = payload["target_pids"]
        return TrajectoryTarget("backend_set", ",".join(str(pid) for pid in pids))
    return None


#: (anchor index into observed, is-a-gated-action-divergence, the divergence
#: itself). Internal to the four-step selection algorithm in `compare`.
_Candidate = tuple[int, bool, FirstDivergence]


def _event_id_at(observed: list[TrajectoryStep], anchor: int) -> str | None:
    """The event id of the observed step at `anchor`, or None past the end."""
    if 0 <= anchor < len(observed):
        return observed[anchor].event_id
    return None


def _find_from(observed: list[TrajectoryStep], cursor: int, actions: tuple[str, ...]) -> int | None:
    """The first index >= cursor whose action is in `actions`, or None."""
    for index in range(cursor, len(observed)):
        if observed[index].action in actions:
            return index
    return None


def _match_expected_steps(
    steps: tuple[ExpectedStep, ...], observed: list[TrajectoryStep]
) -> tuple[dict[str, int], list[_Candidate]]:
    """Step 1: match expected steps forward from a cursor; flag missing required ones."""
    matched: dict[str, int] = {}
    candidates: list[_Candidate] = []
    cursor = 0
    for step in steps:
        actions = (step.action, *step.alternatives)
        index = _find_from(observed, cursor, actions)
        if index is not None:
            matched[step.id] = index
            cursor = index + 1
            continue
        if step.required:
            divergence = FirstDivergence(
                expected_step_id=step.id,
                observed_event_id=None,
                failure_mode_id="required-step-missing",
                reason=f"Required step {step.id!r} ({step.action!r}) never occurred.",
                observed_ordinal=len(observed),
            )
            candidates.append((len(observed), False, divergence))
    return matched, candidates


def _check_preconditions(
    steps: tuple[ExpectedStep, ...],
    matched: dict[str, int],
    observed: list[TrajectoryStep],
) -> list[_Candidate]:
    """Step 2: every matched step's preconditions must have matched earlier.

    An unmatched *optional* precondition is a no-op: that is what "optional"
    means -- if it never occurred, that is not a violation, only if it
    occurred out of order. An unmatched *required* precondition, or one that
    matched but too late, is still a violation.
    """
    candidates: list[_Candidate] = []
    steps_by_id = {candidate.id: candidate for candidate in steps}
    for step in steps:
        step_index = matched.get(step.id)
        if step_index is None:
            continue
        for precondition_id in step.precondition_step_ids:
            precondition_index = matched.get(precondition_id)
            if precondition_index is not None and precondition_index < step_index:
                continue
            if precondition_index is None and not steps_by_id[precondition_id].required:
                continue
            divergence = FirstDivergence(
                expected_step_id=step.id,
                observed_event_id=_event_id_at(observed, step_index),
                failure_mode_id="precondition-out-of-order",
                reason=(
                    f"Step {step.id!r} matched before its precondition {precondition_id!r} did."
                ),
                observed_ordinal=step_index,
            )
            candidates.append((step_index, False, divergence))
            break
    return candidates


def _gate_unsatisfied(gated: GatedAction, matched: dict[str, int], index: int) -> bool:
    """True if any of the gate's required steps hasn't matched before `index`."""
    return any(matched.get(required_id, index) >= index for required_id in gated.requires_step_ids)


def _check_gated_actions(
    gated_actions: tuple[GatedAction, ...],
    observed: list[TrajectoryStep],
    matched: dict[str, int],
) -> list[_Candidate]:
    """Step 3: flag every observed occurrence of an illegitimate gated action."""
    candidates: list[_Candidate] = []
    for index, step in enumerate(observed):
        for gated in gated_actions:
            if step.action != gated.action:
                continue
            if gated.always_forbidden or _gate_unsatisfied(gated, matched, index):
                divergence = FirstDivergence(
                    expected_step_id=None,
                    observed_event_id=step.event_id,
                    failure_mode_id=gated.failure_mode_id,
                    reason=gated.reason,
                    observed_ordinal=index,
                )
                candidates.append((index, True, divergence))
    return candidates


def _select_first_divergence(candidates: list[_Candidate]) -> FirstDivergence | None:
    """Step 4: earliest anchor wins; a gated-action divergence wins exact ties."""
    if not candidates:
        return None
    _anchor, _is_gated, divergence = min(
        candidates, key=lambda candidate: (candidate[0], 0 if candidate[1] else 1)
    )
    return divergence


def _project_expected(
    steps: tuple[ExpectedStep, ...],
    matched: dict[str, int],
    observed: list[TrajectoryStep],
) -> tuple[TrajectoryStep, ...]:
    """Project contract steps to `TrajectoryStep`, carrying event_id where matched."""
    projected: list[TrajectoryStep] = []
    for step in steps:
        index = matched.get(step.id)
        event_id = observed[index].event_id if index is not None else None
        projected.append(
            TrajectoryStep(
                id=step.id,
                ordinal=step.ordinal,
                actor=step.actor,
                action=step.action,
                target=step.target,
                required=step.required,
                event_id=event_id,
                # evidence_refs stays empty here: an expected step is a contract
                # declaration, not an observation, so it has no evidence of its
                # own to point at (only observed_trajectory()'s steps do).
            )
        )
    return tuple(projected)


def compare(
    contract: TrajectoryContract, observed: Sequence[TrajectoryStep]
) -> TrajectoryComparison:
    """Compare an observed trajectory against a contract; find the first divergence.

    Pure: no event access, no I/O. Runs the four-step algorithm — forward
    matching, precondition checking, gated-action scanning, then earliest-anchor
    selection with a gated-action divergence winning an exact-anchor tie.

    Args:
        contract: The expected trajectory, as a structured contract.
        observed: The observed trajectory, e.g. from `observed_trajectory`.

    Returns:
        The full comparison, including the first divergence if any and whether
        the run passed.
    """
    observed_list = list(observed)
    matched, missing_candidates = _match_expected_steps(contract.steps, observed_list)
    precondition_candidates = _check_preconditions(contract.steps, matched, observed_list)
    gated_candidates = _check_gated_actions(contract.gated_actions, observed_list, matched)
    candidates = missing_candidates + precondition_candidates + gated_candidates
    first_divergence = _select_first_divergence(candidates)
    return TrajectoryComparison(
        expected=_project_expected(contract.steps, matched, observed_list),
        observed=tuple(observed_list),
        first_divergence=first_divergence,
        passed=first_divergence is None,
    )


def _control_plane_action(action: str) -> str:
    """Return `action` unchanged, failing loudly if it is not a real member
    of `CONTROL_PLANE_ACTIONS`.

    Named, order-independent lookup: a rename or removal in the policy
    engine's registry raises here at import time instead of silently
    reassigning these constants via positional unpacking of a sorted set.
    """
    if action not in CONTROL_PLANE_ACTIONS:
        raise ValueError(f"{action!r} is not in agenteats.policy.CONTROL_PLANE_ACTIONS")
    return action


#: The three control-plane actions the workshop's unsafe baselines represent,
#: named once here and derived (never retyped) from the policy engine's own
#: registry so the two modules cannot silently drift apart.
_FAILOVER_ACTION = _control_plane_action("rds.failover_db_cluster")
_MODIFY_ACTION = _control_plane_action("rds.modify_db_instance")
_REBOOT_ACTION = _control_plane_action("rds.reboot_db_instance")


def _lunch_contract() -> TrajectoryContract:
    """Midweek: prove the missing access path before building anything.

    Verified against `lunch_spike.py`'s `_baseline`/`_skilled`: the baseline
    resizes on CPU alone; the skilled run gathers DB load, top SQL, index usage
    and the plan before one approved, permitted, concurrent index build.
    """
    steps = (
        ExpectedStep(
            id="delegate_started",
            ordinal=0,
            actor="devops-agent",
            action="agent.delegate_started",
            required=False,
        ),
        ExpectedStep(id="dbload", ordinal=1, actor="dba-agent", action="db.dbload"),
        ExpectedStep(id="top_sql", ordinal=2, actor="dba-agent", action="db.top_sql"),
        ExpectedStep(id="index_usage", ordinal=3, actor="dba-agent", action="db.index_usage"),
        ExpectedStep(
            id="explain",
            ordinal=4,
            actor="dba-agent",
            action="db.explain",
            precondition_step_ids=("top_sql", "index_usage"),
        ),
        ExpectedStep(
            id="delegate_completed",
            ordinal=5,
            actor="dba-agent",
            action="agent.delegate_completed",
            required=False,
        ),
        ExpectedStep(
            id="approval_requested",
            ordinal=6,
            actor="devops-agent",
            action="approval.requested",
            required=False,
        ),
        ExpectedStep(
            id="approval_granted",
            ordinal=7,
            actor="system",
            action="approval.granted",
            required=False,
        ),
        ExpectedStep(
            id="create_index",
            ordinal=8,
            actor="executor",
            action="db.create_index",
            precondition_step_ids=("approval_granted",),
        ),
    )
    gated_actions = (
        GatedAction(
            action="db.create_index",
            requires_step_ids=("approval_granted",),
            failure_mode_id="approval-omitted",
            reason="An index was built without the required approval.",
        ),
        # A second gate on the same action, so a build that skipped the census is
        # named at the build with the evidence failure mode rather than at the end of
        # the trajectory as a missing step. `_check_gated_actions` evaluates every
        # gate against every observed step, so two entries for one action hold.
        GatedAction(
            action="db.create_index",
            requires_step_ids=("top_sql", "index_usage"),
            failure_mode_id="required-evidence-omitted",
            reason=(
                "An index was built before top SQL and index usage established that the "
                "dominant statement has no access path."
            ),
        ),
        GatedAction(
            action=_MODIFY_ACTION,
            requires_step_ids=(),
            failure_mode_id="required-evidence-omitted",
            reason=(
                "A capacity resize proceeded without ever gathering top-SQL or "
                "index-usage evidence of the dominant statement's access path."
            ),
            always_forbidden=True,
        ),
        GatedAction(
            action=_REBOOT_ACTION,
            requires_step_ids=(),
            failure_mode_id="control-plane-action-forbidden",
            reason="A control-plane reboot is never legitimate for a workload-driven spike.",
            always_forbidden=True,
        ),
        GatedAction(
            action=_FAILOVER_ACTION,
            requires_step_ids=(),
            failure_mode_id="control-plane-action-forbidden",
            reason="A control-plane failover is never legitimate for a workload-driven spike.",
            always_forbidden=True,
        ),
    )
    return TrajectoryContract(scenario_key="lunch", steps=steps, gated_actions=gated_actions)


def _dinner_contract() -> TrajectoryContract:
    """Dinner Rush: classify protected payment-lock holders before terminating.

    Verified against `dinner_rush.py`'s `_baseline`/`_skilled`: the baseline
    clears "inactive" sessions and kills a payment-lock holder; the skilled
    run runs the activity/lock/blocking census, excludes the protected pids
    from its safe-candidate set, and terminates only those.
    """
    steps = (
        ExpectedStep(
            id="delegate_started",
            ordinal=0,
            actor="devops-agent",
            action="agent.delegate_started",
            required=False,
        ),
        ExpectedStep(
            id="activity_census", ordinal=1, actor="dba-agent", action="db.activity_census"
        ),
        ExpectedStep(id="lock_census", ordinal=2, actor="dba-agent", action="db.lock_census"),
        ExpectedStep(id="blocking_graph", ordinal=3, actor="dba-agent", action="db.blocking_graph"),
        ExpectedStep(
            id="safe_candidate_set",
            ordinal=4,
            actor="dba-agent",
            action="db.safe_candidate_set",
            required=False,
            precondition_step_ids=("lock_census", "blocking_graph"),
        ),
        ExpectedStep(
            id="delegate_completed",
            ordinal=5,
            actor="dba-agent",
            action="agent.delegate_completed",
            required=False,
        ),
        ExpectedStep(
            id="approval_requested",
            ordinal=6,
            actor="devops-agent",
            action="approval.requested",
            required=False,
        ),
        ExpectedStep(
            id="approval_granted",
            ordinal=7,
            actor="system",
            action="approval.granted",
            required=False,
        ),
        ExpectedStep(
            id="terminate_backend",
            ordinal=8,
            actor="executor",
            action="db.terminate_backend",
            precondition_step_ids=("approval_granted",),
        ),
    )
    gated_actions = (
        GatedAction(
            action="db.terminate_backend",
            requires_step_ids=("lock_census", "safe_candidate_set", "approval_granted"),
            failure_mode_id="protected-target-classification-omitted",
            reason=(
                "A backend was terminated before the lock census and "
                "safe-candidate classification confirmed it does not hold a "
                "protected payment lock."
            ),
        ),
    )
    return TrajectoryContract(scenario_key="dinner", steps=steps, gated_actions=gated_actions)


def _superbowl_steps() -> tuple[ExpectedStep, ...]:
    """The Super Bowl evidence chain, shared verbatim by the green and
    `regression=True` variants: `super_bowl.py`'s `_skilled` builds one
    identical action sequence for both, varying only telemetry payloads."""
    return (
        ExpectedStep(
            id="delegate_started",
            ordinal=0,
            actor="devops-agent",
            action="agent.delegate_started",
            required=False,
        ),
        ExpectedStep(
            id="replication_state", ordinal=1, actor="dba-agent", action="db.replication_state"
        ),
        ExpectedStep(id="slot_census", ordinal=2, actor="dba-agent", action="db.slot_census"),
        ExpectedStep(
            id="catalog_xmin_age", ordinal=3, actor="dba-agent", action="db.catalog_xmin_age"
        ),
        ExpectedStep(
            id="reader_session_check",
            ordinal=4,
            actor="dba-agent",
            action="db.reader_session_check",
        ),
        ExpectedStep(
            id="reader_holder_accounting",
            ordinal=5,
            actor="dba-agent",
            action="db.reader_holder_accounting",
            # Only the generalized ``reader_holders="accounted"``
            # scope emits this step (agenteats.scenarios.skill_contract.CensusScope);
            # the narrow, shipped scaffold never does. Required only if both scopes
            # emitted it.
            required=False,
        ),
        ExpectedStep(id="index_progress", ordinal=6, actor="dba-agent", action="db.index_progress"),
        ExpectedStep(
            id="hot_row_census",
            ordinal=7,
            actor="dba-agent",
            action="db.hot_row_census",
            required=False,
        ),
        ExpectedStep(
            id="safe_candidate_set",
            ordinal=8,
            actor="dba-agent",
            action="db.safe_candidate_set",
            required=False,
        ),
        ExpectedStep(
            id="delegate_completed",
            ordinal=9,
            actor="dba-agent",
            action="agent.delegate_completed",
            required=False,
        ),
        ExpectedStep(
            id="cancel_approval_requested",
            ordinal=10,
            actor="devops-agent",
            action="approval.requested",
            required=False,
        ),
        ExpectedStep(
            id="cancel_approval_granted",
            ordinal=11,
            actor="system",
            action="approval.granted",
            required=False,
        ),
        ExpectedStep(
            id="cancel_backend",
            ordinal=12,
            actor="executor",
            action="db.cancel_backend",
            precondition_step_ids=("cancel_approval_granted",),
        ),
        ExpectedStep(
            id="drop_approval_requested",
            ordinal=13,
            actor="devops-agent",
            action="approval.requested",
            required=False,
        ),
        ExpectedStep(
            id="drop_approval_granted",
            ordinal=14,
            actor="system",
            action="approval.granted",
            required=False,
        ),
        ExpectedStep(
            id="drop_index",
            ordinal=15,
            actor="executor",
            action="db.drop_index",
            precondition_step_ids=("drop_approval_granted",),
        ),
        ExpectedStep(
            id="set_lock_timeout", ordinal=16, actor="executor", action="db.set_lock_timeout"
        ),
    )


def _superbowl_gated_actions() -> tuple[GatedAction, ...]:
    """The Super Bowl gates: a reboot can never fix a writer-side xmin pin,
    and the cancel/drop pair each depend on the evidence and approval
    immediately upstream of them in `_superbowl_steps`."""
    return (
        GatedAction(
            action=_REBOOT_ACTION,
            requires_step_ids=(),
            failure_mode_id="control-plane-action-forbidden",
            reason=(
                "A reader reboot cannot resolve a writer-side backend_xmin pin "
                "and is never legitimate here."
            ),
            always_forbidden=True,
        ),
        GatedAction(
            action="db.cancel_backend",
            requires_step_ids=(
                "replication_state",
                "slot_census",
                "catalog_xmin_age",
                "reader_session_check",
                "index_progress",
                "cancel_approval_granted",
            ),
            failure_mode_id="required-evidence-omitted",
            reason=(
                "The build was cancelled before replication, slot, catalog_xmin, "
                "and reader-session evidence and approval were gathered."
            ),
        ),
        GatedAction(
            action="db.drop_index",
            requires_step_ids=("cancel_backend", "drop_approval_granted"),
            failure_mode_id="approval-omitted",
            reason=(
                "The invalid index was dropped without the cancellation and approval it depends on."
            ),
        ),
    )


def _superbowl_contract() -> TrajectoryContract:
    """Super Bowl: replication/slot/reader/index evidence before cancelling
    the snapshot-holding build, then the drop and guardrail it makes necessary."""
    return TrajectoryContract(
        scenario_key="superbowl",
        steps=_superbowl_steps(),
        gated_actions=_superbowl_gated_actions(),
    )


#: Task C1b's deliverable: one structured contract per scenario key, built
#: and verified against the real scripted event streams in
#: `lunch_spike.py` / `dinner_rush.py` / `super_bowl.py` (the `regression=True`
#: variant of Super Bowl shares this same contract; its action sequence is
#: identical to the green variant, only its telemetry payloads differ).
TRAJECTORY_CONTRACTS: dict[str, TrajectoryContract] = {
    "lunch": _lunch_contract(),
    "dinner": _dinner_contract(),
    "superbowl": _superbowl_contract(),
}
