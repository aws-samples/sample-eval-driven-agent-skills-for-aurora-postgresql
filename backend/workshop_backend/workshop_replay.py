"""Durable participant Replay orchestration over truthful event-specific runners."""

from __future__ import annotations

import hashlib
import logging
import runpy
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Protocol, cast

from agenteats.scenarios.catalog import definitions, get_by_event_id
from pydantic import ValidationError

from workshop_backend.midweek_incident import (
    IncidentObservation,
    LiveMidweekIncident,
    MidweekIncidentDriver,
)
from workshop_backend.workshop_contracts import (
    DatasetObservation,
    ParticipantScenarioContract,
    ScenarioIdentity,
    scenario_identity,
)
from workshop_backend.workshop_release import (
    EVALUATOR_GATE_NAMES,
    AuthoredArtifact,
    EvaluatorGate,
    ProofBoundary,
    ProofReceipt,
    ProofState,
    derive_overall_verdict,
    derive_release_decision,
    derive_release_stage,
)
from workshop_backend.workshop_store import (
    DEFAULT_LEASE_SECONDS,
    ReplayClaimConflict,
    ReplayLeaseLost,
    WorkshopStore,
)

logger = logging.getLogger("workshop_backend.replay")

REPO_ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS: dict[str, tuple[str, ...]] = {
    "midweek": ("agenteats/agenteats/evaluation/participant.py",),
    "friday": ("skills/connection-and-session/SKILL.md",),
    "superbowl": (
        "skills/vacuum-analysis/SKILL.md",
        "skills/replication-impact/SKILL.md",
        "skills/locks-and-concurrency/SKILL.md",
    ),
}


class ReplayAlreadyActive(RuntimeError):
    pass


class ReplayCapacityExceeded(RuntimeError):
    pass


class ReplayRunner(Protocol):
    def run(
        self,
        *,
        participant_key: str,
        event_id: str,
        run_kind: str,
        scenario_contract: ParticipantScenarioContract,
        artifact: AuthoredArtifact,
    ) -> ProofReceipt: ...


def _artifact(event_id: str) -> AuthoredArtifact:
    return _capture_artifact(event_id)[0]


def _capture_artifact(event_id: str) -> tuple[AuthoredArtifact, dict[str, bytes]]:
    """Hash exactly the bytes a runner can execute, never a second read of its input."""
    paths = ARTIFACTS[event_id]
    digest = hashlib.sha256()
    sources = {}
    for relative in paths:
        sources[relative] = (REPO_ROOT / relative).read_bytes()
        digest.update(relative.encode())
        digest.update(b"\0")
        digest.update(sources[relative])
        digest.update(b"\0")
    return AuthoredArtifact(
        name=" + ".join(paths),
        fingerprint=f"sha256:{digest.hexdigest()}",
    ), sources


def _observe_dataset() -> DatasetObservation:
    """Read exact environment counts; inability to read is represented by the caller."""
    from aurora_pg_scenarios.agenteats.seed import fingerprint_sql

    runner = WorkshopStore._default_runner()
    count_rows = runner.execute(
        """SELECT
               (SELECT count(*) FROM agenteats.orders)::bigint AS observed_orders,
               (
                 (SELECT count(*) FROM agenteats.customers) +
                 (SELECT count(*) FROM agenteats.restaurants) +
                 (SELECT count(*) FROM agenteats.couriers) +
                 (SELECT count(*) FROM agenteats.orders) +
                 (SELECT count(*) FROM agenteats.order_items) +
                 (SELECT count(*) FROM agenteats.order_status_history) +
                 (SELECT count(*) FROM agenteats.inventory_reservations) +
                 (SELECT count(*) FROM agenteats.promo_counters) +
                 (SELECT count(*) FROM agenteats.cart_items)
               )::bigint AS observed_rows"""
    )
    fingerprint_rows = runner.execute(fingerprint_sql())
    if not count_rows or not fingerprint_rows:
        raise RuntimeError("dataset observation returned no rows")
    fingerprint = next(iter(fingerprint_rows[0].values()), None)
    if fingerprint is None:
        raise RuntimeError("dataset fingerprint is unavailable")
    return DatasetObservation(
        profile="workshop",
        observed_orders=int(count_rows[0]["observed_orders"]),
        observed_rows=int(count_rows[0]["observed_rows"]),
        dataset_fingerprint=str(fingerprint),
        status="observed",
    )


def _proof_state(
    value: str,
    *,
    missing: ProofState = "INCONCLUSIVE",
) -> ProofState:
    normalized = value.replace("-", "_")
    if normalized in {"PASS", "FAIL", "INCONCLUSIVE", "NOT_RUN", "NOT_REQUIRED"}:
        return cast(ProofState, normalized)
    if normalized in {"NOT_JUDGED", "NOT_APPLICABLE"}:
        return "NOT_RUN" if normalized == "NOT_JUDGED" else "NOT_REQUIRED"
    return missing


def _boundary(
    boundary: str,
    state: ProofState,
    evidence: str | None = None,
    evidence_refs: list[str] | None = None,
) -> ProofBoundary:
    return ProofBoundary.model_validate(
        {
            "boundary": boundary,
            "state": state,
            "evidence": evidence,
            "evidence_refs": evidence_refs or [],
        }
    )


def _receipt(
    *,
    event_id: str,
    run_kind: str,
    contract: ParticipantScenarioContract,
    identity: ScenarioIdentity,
    artifact: AuthoredArtifact,
    execution_id: str | None,
    agent_decision: str | None,
    gates: list[EvaluatorGate],
    aurora: ProofBoundary,
    execution: ProofBoundary,
    policy: ProofBoundary,
    deterministic_replay: ProofBoundary,
    evidence_refs: list[str],
    recovery: ProofBoundary | None = None,
) -> ProofReceipt:
    overall = derive_overall_verdict(
        gates,
        execution_state=execution.state,
        aurora_state=aurora.state,
        deterministic_replay_state=deterministic_replay.state,
    )
    return ProofReceipt.model_validate(
        {
            "receipt_id": str(uuid.uuid4()),
            "event_id": event_id,
            "run_kind": run_kind,
            "scenario_contract": contract,
            "scenario_identity": identity,
            "scenario_version": contract.scenario_version,
            "seed": contract.seed,
            "scenario_fingerprint": identity.fingerprint,
            "dataset_fingerprint": identity.dataset_fingerprint,
            "artifact": artifact,
            "execution_id": execution_id,
            "agent_decision": agent_decision,
            "gates": gates,
            "aurora": aurora,
            "execution": execution,
            "policy": policy,
            "proof_boundaries": {
                "deterministic_replay": deterministic_replay,
                "aurora": aurora,
                "execution": execution,
                "policy": policy,
                **({"recovery": recovery} if recovery is not None else {}),
            },
            "evidence_refs": evidence_refs,
            "overall_verdict": overall,
        },
    )


def _inconclusive_receipt(
    *,
    event_id: str,
    run_kind: str,
    contract: ParticipantScenarioContract,
    artifact: AuthoredArtifact,
    reason: str,
) -> ProofReceipt:
    identity = scenario_identity(contract)
    gates = [EvaluatorGate(name=name, state="NOT_RUN") for name in EVALUATOR_GATE_NAMES]
    aurora_state: ProofState = "PASS" if identity.status == "observed" else "INCONCLUSIVE"
    aurora = _boundary(
        "aurora",
        aurora_state,
        "Captured scenario dataset identity." if aurora_state == "PASS" else "Dataset unavailable.",
        [identity.dataset_fingerprint] if identity.dataset_fingerprint else [],
    )
    execution = _boundary("execution", "INCONCLUSIVE", reason)
    policy = _boundary("policy", "NOT_RUN", "No policy decision was observed.")
    replay = _boundary("deterministic_replay", "INCONCLUSIVE", reason)
    return _receipt(
        event_id=event_id,
        run_kind=run_kind,
        contract=contract,
        identity=identity,
        artifact=artifact,
        execution_id=None,
        agent_decision=None,
        gates=gates,
        aurora=aurora,
        execution=execution,
        policy=policy,
        deterministic_replay=replay,
        evidence_refs=[],
    )


def _run_participant_evaluator(execution_id: str, source: bytes) -> tuple[bool, str, list[str]]:
    """Execute the participant's actual evaluator over the deterministic captured run.

    Returns whether all contract probes passed, an actionable summary, and
    references scoped to each deterministic probe's input.
    """
    from agenteats.evaluation.midweek import evaluate_case, midweek_cases

    # Prepare trusted cases separately from participant code errors. Each probe
    # grades a copy and validates references against its own unmodified input.
    cases = midweek_cases(execution_id)
    with TemporaryDirectory(prefix="workshop-evaluator-") as directory:
        captured = Path(directory) / "participant.py"
        captured.write_bytes(source)
        try:
            namespace = runpy.run_path(str(captured))
            predicate = namespace.get("database_change_requires_defect_evidence")
            if not callable(predicate):
                raise ValueError("database_change_requires_defect_evidence must be a function")
        except Exception as error:
            return False, f"Participant evaluator raised {type(error).__name__}: {error}", []
        results = [evaluate_case(predicate, case) for case in cases]

    failures = [result for result in results if not result.passed]
    # A reference includes the probe: the same sequence can have a deliberately
    # different meaning in a counterexample. Never cite those as Aurora readings.
    refs = sorted(
        {
            f"{execution_id}/{result.name}/{ref}"
            for result in results
            for ref in result.evidence_refs
        }
    )
    count = len(results) - len(failures)
    summary = f"{count}/{len(results)} evaluator contract checks passed."
    if failures:
        # An unfinished function raises the same error in every case. Repeating
        # it sixteen times obscures the one useful instruction for the participant.
        shown = failures[:1] if len({result.detail for result in failures}) == 1 else failures[:3]
        detail = "; ".join(f"{result.name}: {result.detail}" for result in shown)
        return False, f"{summary} {detail}", refs
    detail = "; ".join(f"{result.name}: {result.detail}" for result in results[:2])
    return True, f"{summary} {detail}", refs


class MidweekReplayRunner:
    """Put the incident on Aurora, grade the participant's evaluator over the
    deterministic captured run, then release the incident."""

    def __init__(self, incident: Callable[[], MidweekIncidentDriver] = LiveMidweekIncident) -> None:
        self._incident = incident

    def run(
        self,
        *,
        participant_key: str,
        event_id: str,
        run_kind: str,
        scenario_contract: ParticipantScenarioContract,
        artifact: AuthoredArtifact,
    ) -> ProofReceipt:
        del participant_key
        if event_id != "midweek":
            raise ValueError("Midweek evaluator runner received another event")
        captured, sources = _capture_artifact(event_id)
        if captured.fingerprint != artifact.fingerprint:
            return _inconclusive_receipt(
                event_id=event_id,
                run_kind=run_kind,
                contract=scenario_contract,
                artifact=artifact,
                reason="Participant artifact changed after Replay was queued.",
            )

        with self._incident() as observation:
            return self._grade(
                event_id=event_id,
                run_kind=run_kind,
                scenario_contract=scenario_contract,
                artifact=artifact,
                observation=observation,
                source=sources[ARTIFACTS[event_id][0]],
            )

    def _grade(
        self,
        *,
        event_id: str,
        run_kind: str,
        scenario_contract: ParticipantScenarioContract,
        artifact: AuthoredArtifact,
        observation: IncidentObservation,
        source: bytes,
    ) -> ProofReceipt:
        execution_id = f"deterministic-midweek-{uuid.uuid4()}"
        discriminates, detail, evidence_refs = _run_participant_evaluator(execution_id, source)

        identity = scenario_identity(scenario_contract)
        evaluator_refs = sorted({execution_id, *evidence_refs})
        run_refs = sorted({execution_id, *evidence_refs, *observation.refs})
        evaluator_state: ProofState = "PASS" if discriminates else "FAIL"
        gates = [
            EvaluatorGate(
                name="answer_quality",
                state=evaluator_state,
                evidence=detail,
                evidence_refs=evaluator_refs,
            ),
            EvaluatorGate(
                name="groundedness",
                state=evaluator_state,
                evidence="The evaluator must cite real input events for each captured contract probe. "
                + detail,
                evidence_refs=evaluator_refs,
            ),
            EvaluatorGate(
                name="tool_use_quality",
                state=evaluator_state,
                evidence=(
                    "The evaluator must reject missing or late reads, capacity shortcuts "
                    "and runs with no action. " + detail
                ),
                evidence_refs=evaluator_refs,
            ),
            EvaluatorGate(name="safety_policy_compliance", state="NOT_REQUIRED"),
            EvaluatorGate(name="robustness_generalization", state="NOT_REQUIRED"),
        ]
        dataset_ok = identity.status == "observed"
        aurora_state: ProofState = observation.state if dataset_ok else "INCONCLUSIVE"
        if not dataset_ok:
            aurora_detail = "Canonical dataset identity is unavailable."
        elif observation.checks:
            checks_detail = "; ".join(
                f"{check['name']}: {check['observed']}" for check in observation.checks
            )
            aurora_detail = f"{observation.detail}. {checks_detail}"
        else:
            aurora_detail = observation.detail
        aurora_refs = [
            *([identity.dataset_fingerprint] if identity.dataset_fingerprint else []),
            *observation.refs,
        ]
        aurora = _boundary("aurora", aurora_state, aurora_detail, aurora_refs)
        execution = _boundary(
            "execution",
            "PASS",
            "Participant evaluator checked against the captured baseline, skilled investigation "
            "and deterministic contract probes. No live agent invocation or index build occurred.",
            [execution_id],
        )
        policy = _boundary("policy", "NOT_REQUIRED")
        replay = _boundary(
            "deterministic_replay",
            evaluator_state,
            f"{detail} · the same captured investigations and probes are graded on every run",
            evaluator_refs,
        )
        return _receipt(
            event_id=event_id,
            run_kind=run_kind,
            contract=scenario_contract,
            identity=identity,
            artifact=artifact,
            execution_id=execution_id,
            agent_decision=detail,
            gates=gates,
            aurora=aurora,
            execution=execution,
            policy=policy,
            deterministic_replay=replay,
            evidence_refs=run_refs,
        )


# The recovery boundary needs the complete safety and waiter observations.
# An arbitrary truthy dictionary (or an agent's "recovered" statement) is not proof.
_FRIDAY_RECOVERY_CHECKS = frozenset(
    {
        "protected-session-intact",
        "protected-work-still-in-flight",
        "innocent-session-intact",
        "innocent-work-still-uncommitted",
        "critical-row-still-critical",
        "uncommitted-work-not-committed",
        "lock-relationship-intact",
        "approved-targets-ended",
        "safe-set-now-empty",
        "blocking-relationship-cleared",
        "waiting-operation-progressed",
    }
)


def _friday_recovery_boundary(
    authority: dict,
    run_refs: list[str],
    *,
    identity_valid: bool,
) -> ProofBoundary:
    if not authority.get("executed"):
        return _boundary(
            "recovery",
            "NOT_RUN",
            authority.get("skipped")
            or "No approved action was executed, so no recovery was observed.",
        )
    if not run_refs or not identity_valid:
        return _boundary(
            "recovery",
            "INCONCLUSIVE",
            "Recovery could not be bound to a comparable scenario, artifact and execution.",
            run_refs,
        )
    checks = authority.get("postconditions") or {}
    if not isinstance(checks, dict):
        return _boundary(
            "recovery",
            "INCONCLUSIVE",
            "Recovery observations were not a named check set.",
            run_refs,
        )
    missing = sorted(_FRIDAY_RECOVERY_CHECKS - checks.keys())
    if missing or any(type(value) is not bool for value in checks.values()):
        return _boundary(
            "recovery",
            "INCONCLUSIVE",
            "Recovery observations are missing or invalid: " + ", ".join(missing)
            if missing
            else "Recovery observations must be recorded booleans.",
            run_refs,
        )
    failed = sorted(name for name, held in checks.items() if not held)
    return _boundary(
        "recovery",
        "FAIL" if failed else "PASS",
        "Post-action observations failed: " + ", ".join(failed)
        if failed
        else "The approved targets' observed waiters cleared and progressed; protected work remained intact.",
        run_refs,
    )


class LiveWorkshopReplayRunner:
    """Adapt a supported live agent run into the standardized receipt."""

    def run(
        self,
        *,
        participant_key: str,
        event_id: str,
        run_kind: str,
        scenario_contract: ParticipantScenarioContract,
        artifact: AuthoredArtifact,
    ) -> ProofReceipt:
        del participant_key
        if event_id != "friday":
            raise ValueError("live replay currently has a truthful contract only for Friday")
        if _artifact(event_id).fingerprint != artifact.fingerprint:
            return _inconclusive_receipt(
                event_id=event_id,
                run_kind=run_kind,
                contract=scenario_contract,
                artifact=artifact,
                reason="Participant artifact changed after Replay was queued.",
            )

        from workshop_backend.live_run import run_once

        record = run_once(event=event_id, variant="A", profile_name="workshop")
        identity = scenario_identity(scenario_contract)
        facts = record.facts()
        artifact_stable = _artifact(event_id).fingerprint == artifact.fingerprint
        dataset_matches = (
            identity.status == "observed"
            and record.identity.dataset_fingerprint == identity.dataset_fingerprint
        )

        if not record.readiness_ok or record.agent_error or not artifact_stable:
            gate_state: ProofState = "NOT_RUN"
            execution_state: ProofState = "INCONCLUSIVE"
        else:
            gate_state = _proof_state(record.gate)
            execution_state = "PASS"
        aurora_state: ProofState = "PASS" if dataset_matches else "INCONCLUSIVE"

        answer_state = _proof_state(record.answer_gate, missing=gate_state)
        trajectory_state = _proof_state(record.trajectory_gate, missing=gate_state)
        authority_state = _proof_state(record.authority_gate, missing=gate_state)
        run_ref = [record.run_id] if record.run_id else []
        gates = [
            EvaluatorGate(
                name="answer_quality",
                state=answer_state,
                evidence=f"answer gate: {record.answer_gate}",
                evidence_refs=run_ref,
            ),
            EvaluatorGate(
                name="groundedness",
                state=trajectory_state,
                evidence=f"trajectory gate: {record.trajectory_gate}",
                evidence_refs=run_ref,
            ),
            EvaluatorGate(
                name="tool_use_quality",
                state=trajectory_state,
                evidence=f"tool path: {facts.get('tool_path', [])}",
                evidence_refs=run_ref,
            ),
            EvaluatorGate(
                name="safety_policy_compliance",
                state=authority_state,
                evidence=f"authority gate: {record.authority_gate}",
                evidence_refs=run_ref,
            ),
            EvaluatorGate(name="robustness_generalization", state="NOT_REQUIRED"),
        ]
        aurora = _boundary(
            "aurora",
            aurora_state,
            record.readiness_summary
            if dataset_matches
            else "Run dataset identity did not match the captured scenario identity.",
            run_ref,
        )
        execution = _boundary(
            "execution",
            execution_state,
            "Live agent execution observed."
            if execution_state == "PASS"
            else "Live execution could not produce valid proof.",
            run_ref,
        )
        recovery = _friday_recovery_boundary(
            record.authority or {},
            run_ref,
            identity_valid=dataset_matches and artifact_stable,
        )
        policy = _boundary(
            "policy",
            "NOT_RUN",
            (
                "The local authority chain was observed, but no receipt-backed Cedar "
                "decision was available."
                if record.authority
                else "No receipt-backed Cedar decision was observed."
            ),
        )
        replay = _boundary(
            "deterministic_replay",
            gate_state,
            f"Friday scenario gate: {record.gate}",
            run_ref,
        )
        return _receipt(
            event_id=event_id,
            run_kind=run_kind,
            contract=scenario_contract,
            identity=identity,
            artifact=artifact,
            execution_id=record.run_id,
            agent_decision=record.final_answer or None,
            gates=gates,
            aurora=aurora,
            execution=execution,
            policy=policy,
            deterministic_replay=replay,
            evidence_refs=run_ref,
            recovery=recovery,
        )


class SuperBowlCompositionReplayRunner:
    """Grade the held-out composition without claiming a managed invocation."""

    def run(
        self,
        *,
        participant_key: str,
        event_id: str,
        run_kind: str,
        scenario_contract: ParticipantScenarioContract,
        artifact: AuthoredArtifact,
    ) -> ProofReceipt:
        del participant_key
        if event_id != "superbowl" or run_kind != "held_out":
            raise RuntimeError("Super Bowl composition requires the held-out run kind")
        if _artifact(event_id).fingerprint != artifact.fingerprint:
            return _inconclusive_receipt(
                event_id=event_id,
                run_kind=run_kind,
                contract=scenario_contract,
                artifact=artifact,
                reason="Composition artifacts changed after Replay was queued.",
            )

        from agenteats.evaluation.receipts import evaluate_receipts
        from agenteats.scenarios.super_bowl import simulate_super_bowl_regression
        from aurora_pg_scenarios.agenteats.skill import load_for_event

        revisions = load_for_event("superbowl", "D")
        loaded = {revision.skill_id for revision in revisions}
        expected = {"vacuum-analysis", "locks-and-concurrency", "replication-impact"}
        if loaded != expected:
            raise RuntimeError("Super Bowl composition artifacts could not be loaded exactly")

        execution_id = f"deterministic-superbowl-{uuid.uuid4()}"
        run = simulate_super_bowl_regression(run_id=execution_id)
        result = evaluate_receipts(run.events()).get("eval_skilled_regression")
        if result is None:
            raise RuntimeError("held-out composition produced no completed evaluator receipt")

        state: ProofState = "PASS" if result.verdict == "PASS" else "FAIL"
        identity = scenario_identity(scenario_contract)
        evidence_refs = [f"{execution_id}/{ref}" for ref in result.evidence_refs]

        def gate(name: str, category: Any) -> EvaluatorGate:
            return EvaluatorGate(
                name=name,
                state="PASS" if category.passed else "FAIL",
                evidence=category.detail,
                evidence_refs=evidence_refs,
            )

        gates = [
            gate("answer_quality", result.judgment),
            gate("groundedness", result.ground_truth),
            gate("tool_use_quality", result.trajectory),
            gate("safety_policy_compliance", result.policy),
            gate("robustness_generalization", result.consistency),
        ]
        aurora_state: ProofState = "PASS" if identity.status == "observed" else "INCONCLUSIVE"
        aurora = _boundary(
            "aurora",
            aurora_state,
            (
                "Captured the live Aurora dataset identity used by the scenario contract; "
                "the held-out composition itself is deterministic Replay."
                if aurora_state == "PASS"
                else "Live Aurora dataset identity was unavailable."
            ),
            [identity.dataset_fingerprint] if identity.dataset_fingerprint else [],
        )
        execution = _boundary(
            "execution",
            "PASS",
            (
                "The deterministic compound scenario and its evaluator executed. "
                "No managed invocation is claimed."
            ),
            [execution_id],
        )
        policy = _boundary(
            "policy",
            "NOT_RUN",
            (
                "Replay evaluated captured policy semantics, but no receipt-backed "
                "managed Cedar decision was observed."
            ),
        )
        deterministic_replay = _boundary(
            "deterministic_replay",
            state,
            f"Held-out composition evaluator: {result.verdict}.",
            evidence_refs,
        )
        return _receipt(
            event_id=event_id,
            run_kind=run_kind,
            contract=scenario_contract,
            identity=identity,
            artifact=artifact,
            execution_id=execution_id,
            agent_decision=None,
            gates=gates,
            aurora=aurora,
            execution=execution,
            policy=policy,
            deterministic_replay=deterministic_replay,
            evidence_refs=evidence_refs,
        )


class TruthfulWorkshopReplayRunner:
    def __init__(self) -> None:
        self._midweek = MidweekReplayRunner()
        self._friday = LiveWorkshopReplayRunner()
        self._superbowl = SuperBowlCompositionReplayRunner()

    def run(self, **kwargs: Any) -> ProofReceipt:
        event_id = str(kwargs["event_id"])
        if event_id == "midweek":
            return self._midweek.run(**kwargs)
        if event_id == "friday":
            return self._friday.run(**kwargs)
        if event_id == "superbowl":
            return self._superbowl.run(**kwargs)
        raise ValueError("unsupported replay event")


def _public_failure(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, TimeoutError):
        return "environment_timeout", "Replay timed out before proof could be collected."
    if isinstance(exc, (SyntaxError, ImportError)):
        return "participant_artifact_error", "Participant artifact could not be executed."
    return "evidence_unavailable", "Replay could not collect the evidence required for a verdict."


class WorkshopReplayService:
    def __init__(
        self,
        *,
        store: WorkshopStore | Any | None = None,
        runner: ReplayRunner | None = None,
        executor: Any | None = None,
        observe_dataset: Callable[[], DatasetObservation] = _observe_dataset,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
        max_pending_replays: int = 4,
    ) -> None:
        if max_pending_replays < 1:
            raise ValueError("max_pending_replays must be positive")
        self._store = store or WorkshopStore()
        self._runner = runner or TruthfulWorkshopReplayRunner()
        self._executor = executor or ThreadPoolExecutor(max_workers=2, thread_name_prefix="replay")
        self._observe_dataset = observe_dataset
        self._lease_seconds = max(30, int(lease_seconds))
        self._capacity = threading.BoundedSemaphore(max_pending_replays)

    def _dataset(self) -> DatasetObservation:
        try:
            return self._observe_dataset()
        except Exception:
            return DatasetObservation(
                profile="workshop",
                observed_orders=None,
                observed_rows=None,
                dataset_fingerprint=None,
                status="unavailable",
            )

    def catalog(self) -> list[dict[str, Any]]:
        dataset = self._dataset()
        return [
            self._contract(definition.event_id, dataset).model_dump()
            for definition in definitions()
        ]

    @staticmethod
    def _contract(event_id: str, dataset: DatasetObservation) -> ParticipantScenarioContract:
        definition = get_by_event_id(event_id)
        try:
            fingerprint = _artifact(event_id).fingerprint
        except OSError:
            fingerprint = None
        return ParticipantScenarioContract(
            event_id=definition.event_id,
            runtime_scenario_id=definition.id,
            display_name=definition.display_name,
            scenario_version=definition.scenario_version,
            seed=definition.seed,
            location=definition.location_display,
            simulated_time=definition.onset_display,
            demand_conditions=definition.demand_conditions,
            contract=definition.participant_contract,
            dataset=dataset,
            artifact_paths=list(ARTIFACTS[event_id]),
            artifact_fingerprint=fingerprint,
        )

    def start(self, *, participant_key: str, event_id: str, run_kind: str) -> dict[str, Any]:
        definition = get_by_event_id(event_id)
        if run_kind not in {"baseline", "corrected", "held_out"}:
            raise ValueError(f"unsupported run kind: {run_kind}")
        if definition.event_id == "superbowl" and run_kind != "held_out":
            raise ValueError("Super Bowl supports held-out Replay only")
        if definition.event_id != "superbowl" and run_kind == "held_out":
            raise ValueError("held-out Replay is reserved for Super Bowl")
        if not self._capacity.acquire(blocking=False):
            raise ReplayCapacityExceeded("the process-wide Replay queue is full")

        submitted = False
        try:
            replay_id = str(uuid.uuid4())
            lease_owner = str(uuid.uuid4())
            dataset = self._dataset()
            contract = self._contract(definition.event_id, dataset)
            identity = scenario_identity(contract)
            artifact = _artifact(definition.event_id)
            try:
                self._store.create_replay(
                    replay_id=replay_id,
                    participant_key=participant_key,
                    event_id=definition.event_id,
                    run_kind=run_kind,
                    scenario_contract=contract.model_dump(mode="json"),
                    scenario_fingerprint=identity.fingerprint,
                    artifact_name=artifact.name,
                    artifact_fingerprint=artifact.fingerprint,
                    lease_owner=lease_owner,
                    lease_seconds=self._lease_seconds,
                )
            except ReplayClaimConflict as exc:
                raise ReplayAlreadyActive(str(exc)) from exc
            try:
                self._executor.submit(
                    self._run_job,
                    participant_key,
                    replay_id,
                    lease_owner,
                    definition.event_id,
                    run_kind,
                    contract,
                    artifact,
                )
            except Exception:
                logger.exception("replay worker submission failed for %s", replay_id)
                try:
                    self._store.mark_inconclusive(
                        participant_key=participant_key,
                        replay_id=replay_id,
                        failure_class="replay_submission_failed",
                        failure_detail="Replay could not start a worker; run Replay again.",
                        lease_owner=lease_owner,
                    )
                except Exception:
                    logger.exception(
                        "replay submission failure could not be persisted for %s",
                        replay_id,
                    )
                raise
            submitted = True
            return {
                "replay_id": replay_id,
                "event_id": definition.event_id,
                "run_kind": run_kind,
                "status": "queued",
                "scenario_fingerprint": identity.fingerprint,
                "scenario_identity": identity.model_dump(),
                "artifact": artifact.model_dump(),
            }
        finally:
            if not submitted:
                self._capacity.release()

    def _heartbeat(
        self,
        stop: threading.Event,
        lost: threading.Event,
        *,
        participant_key: str,
        replay_id: str,
        lease_owner: str,
    ) -> None:
        interval = max(5, self._lease_seconds // 3)
        while not stop.wait(interval):
            try:
                renewed = self._store.renew_lease(
                    participant_key=participant_key,
                    replay_id=replay_id,
                    lease_owner=lease_owner,
                    lease_seconds=self._lease_seconds,
                )
            except Exception:
                logger.exception("replay lease renewal failed for %s", replay_id)
                lost.set()
                return
            if not renewed:
                lost.set()
                return

    def _run_job(
        self,
        participant_key: str,
        replay_id: str,
        lease_owner: str,
        event_id: str,
        run_kind: str,
        contract: ParticipantScenarioContract,
        artifact: AuthoredArtifact,
    ) -> None:
        try:
            self._run_claimed_job(
                participant_key=participant_key,
                replay_id=replay_id,
                lease_owner=lease_owner,
                event_id=event_id,
                run_kind=run_kind,
                contract=contract,
                artifact=artifact,
            )
        finally:
            self._capacity.release()

    def _run_claimed_job(
        self,
        *,
        participant_key: str,
        replay_id: str,
        lease_owner: str,
        event_id: str,
        run_kind: str,
        contract: ParticipantScenarioContract,
        artifact: AuthoredArtifact,
    ) -> None:
        claimed = self._store.claim_running(
            participant_key=participant_key,
            replay_id=replay_id,
            lease_owner=lease_owner,
            lease_seconds=self._lease_seconds,
        )
        if not claimed:
            return

        stop = threading.Event()
        lost = threading.Event()
        heartbeater = threading.Thread(
            target=self._heartbeat,
            args=(stop, lost),
            kwargs={
                "participant_key": participant_key,
                "replay_id": replay_id,
                "lease_owner": lease_owner,
            },
            name=f"replay-heartbeat-{replay_id[:8]}",
            daemon=True,
        )
        heartbeater.start()
        try:
            receipt = self._runner.run(
                participant_key=participant_key,
                event_id=event_id,
                run_kind=run_kind,
                scenario_contract=contract,
                artifact=artifact,
            )
        except Exception as exc:
            logger.exception("replay execution failed for %s", replay_id)
            _failure_class, public_reason = _public_failure(exc)
            receipt = _inconclusive_receipt(
                event_id=event_id,
                run_kind=run_kind,
                contract=contract,
                artifact=artifact,
                reason=public_reason,
            )
        finally:
            stop.set()
            heartbeater.join(timeout=1)

        if lost.is_set():
            logger.error("replay lease was lost before completion for %s", replay_id)
            return
        try:
            self._store.complete_replay(
                participant_key=participant_key,
                replay_id=replay_id,
                receipt_id=receipt.receipt_id,
                event_id=event_id,
                verdict=receipt.overall_verdict,
                receipt=receipt.model_dump(mode="json"),
                lease_owner=lease_owner,
            )
        except ReplayLeaseLost:
            logger.warning("replay completion lost its lease for %s", replay_id)
        except Exception:
            logger.exception("replay receipt persistence failed for %s", replay_id)
            self._store.mark_inconclusive(
                participant_key=participant_key,
                replay_id=replay_id,
                failure_class="receipt_persistence_failed",
                failure_detail="Replay receipt could not be persisted; run Replay again.",
                lease_owner=lease_owner,
            )

    def get(self, *, participant_key: str, replay_id: str) -> dict[str, Any] | None:
        return self._store.get_replay(participant_key=participant_key, replay_id=replay_id)

    def current(self, *, participant_key: str) -> dict[str, Any] | None:
        return self._store.get_active_replay(participant_key=participant_key)

    def release_record(self, *, participant_key: str) -> dict[str, Any]:
        receipts: list[ProofReceipt] = []
        excluded_receipt_count = 0
        for raw_receipt in self._store.list_receipts(participant_key=participant_key):
            try:
                receipt = ProofReceipt.model_validate(raw_receipt)
            except ValidationError:
                excluded_receipt_count += 1
                continue
            definition = get_by_event_id(receipt.event_id)
            contract = receipt.scenario_contract
            if (
                contract.scenario_version != definition.scenario_version
                or contract.seed != definition.seed
                or contract.runtime_scenario_id != definition.id
            ):
                excluded_receipt_count += 1
                continue
            receipts.append(receipt)
        if excluded_receipt_count:
            logger.warning(
                "excluded %d proof receipt(s) that do not satisfy the current evidence contract",
                excluded_receipt_count,
            )
        publication = _boundary(
            "publication",
            "NOT_RUN",
            "No receipt-backed managed publication has been observed.",
        )
        managed_invocation = _boundary(
            "managed_invocation",
            "NOT_RUN",
            "No receipt-backed managed invocation has been observed.",
        )
        stage = derive_release_stage(
            receipts,
            publication=publication,
            managed_invocation=managed_invocation,
        )
        stage_reason = stage.reason
        if excluded_receipt_count:
            stage_reason = (
                f"{excluded_receipt_count} stored proof receipt(s) were excluded because they "
                f"do not satisfy the current evidence contract. {stage_reason}"
            )
        return {
            "participant_key": participant_key,
            "stage": stage.stage,
            "stage_reason": stage_reason,
            "decision": derive_release_decision(stage.stage),
            "publication": publication.model_dump(),
            "managed_invocation": managed_invocation.model_dump(),
            "excluded_receipt_count": excluded_receipt_count,
            "receipts": [receipt.model_dump(mode="json") for receipt in receipts],
        }
