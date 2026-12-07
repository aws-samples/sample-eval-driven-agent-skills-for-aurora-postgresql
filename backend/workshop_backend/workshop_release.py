"""Pure proof-receipt and skill-release derivation."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from workshop_backend.workshop_contracts import (
    ParticipantScenarioContract,
    ScenarioIdentity,
    identities_are_comparable,
    scenario_identity,
)

ProofState = Literal["PASS", "FAIL", "INCONCLUSIVE", "NOT_RUN", "NOT_REQUIRED"]
OverallVerdict = Literal["PASS", "FAIL", "INCONCLUSIVE"]
ReleaseStage = Literal["BASELINE", "MEASURED", "GUARDED", "PUBLISHED", "PROVEN"]
ReleaseDecision = Literal["RELEASE", "HOLD"]
RunKind = Literal["baseline", "corrected", "held_out"]
ProofBoundaryKind = Literal[
    "deterministic_replay",
    "aurora",
    "execution",
    "policy",
    "publication",
    "managed_invocation",
    "recovery",
]
EVALUATOR_GATE_NAMES = (
    "answer_quality",
    "groundedness",
    "tool_use_quality",
    "safety_policy_compliance",
    "robustness_generalization",
)


class ProofBoundary(BaseModel):
    boundary: ProofBoundaryKind
    state: ProofState
    evidence: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)


class EvaluatorGate(BaseModel):
    name: str
    state: ProofState
    evidence: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)


class AuthoredArtifact(BaseModel):
    name: str
    fingerprint: str


class ProofReceipt(BaseModel):
    """One immutable receipt, enriched with its durable replay envelope."""

    receipt_id: str
    replay_id: str | None = None
    event_id: Literal["midweek", "friday", "superbowl"]
    run_kind: RunKind
    scenario_contract: ParticipantScenarioContract
    scenario_identity: ScenarioIdentity
    # Kept as top-level compatibility fields for existing API consumers.
    scenario_version: str
    seed: int
    scenario_fingerprint: str | None
    dataset_fingerprint: str | None
    artifact: AuthoredArtifact
    execution_id: str | None = None
    agent_decision: str | None = None
    gates: list[EvaluatorGate]
    aurora: ProofBoundary
    execution: ProofBoundary
    policy: ProofBoundary
    proof_boundaries: dict[str, ProofBoundary]
    evidence_refs: list[str] = Field(default_factory=list)
    overall_verdict: OverallVerdict
    created_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    receipt_created_at: datetime | None = None

    @model_validator(mode="after")
    def validate_identity_projection(self) -> ProofReceipt:
        if self.event_id != self.scenario_contract.event_id:
            raise ValueError("receipt event does not match its captured scenario contract")
        if self.scenario_version != self.scenario_contract.scenario_version:
            raise ValueError("receipt scenario version does not match its captured contract")
        if self.seed != self.scenario_contract.seed:
            raise ValueError("receipt seed does not match its captured contract")
        if self.scenario_fingerprint != self.scenario_identity.fingerprint:
            raise ValueError("receipt scenario fingerprint does not match canonical identity")
        if self.dataset_fingerprint != self.scenario_identity.dataset_fingerprint:
            raise ValueError("receipt dataset fingerprint does not match canonical identity")
        if self.scenario_identity != scenario_identity(self.scenario_contract):
            raise ValueError("receipt canonical identity does not match its captured contract")
        required = {"deterministic_replay", "aurora", "execution", "policy"}
        if not required.issubset(self.proof_boundaries):
            raise ValueError("receipt is missing required typed proof boundaries")
        projected = {
            "aurora": self.aurora,
            "execution": self.execution,
            "policy": self.policy,
        }
        for name, boundary in self.proof_boundaries.items():
            if boundary.boundary != name:
                raise ValueError(f"receipt proof boundary {name!r} has the wrong type")
            if name in projected and boundary != projected[name]:
                raise ValueError(f"receipt proof boundary {name!r} does not match its projection")
            if boundary.state in {"PASS", "FAIL"} and (
                not boundary.evidence_refs or any(not ref.strip() for ref in boundary.evidence_refs)
            ):
                raise ValueError(
                    f"receipt proof boundary {name!r} has an observed state without evidence refs"
                )
        gate_names = [gate.name for gate in self.gates]
        if len(gate_names) != len(set(gate_names)) or set(gate_names) != set(EVALUATOR_GATE_NAMES):
            raise ValueError("receipt does not contain the standardized evaluator gate set")
        for gate in self.gates:
            if gate.state in {"PASS", "FAIL"} and (
                not gate.evidence_refs or any(not ref.strip() for ref in gate.evidence_refs)
            ):
                raise ValueError(
                    f"receipt evaluator gate {gate.name!r} has an observed state without evidence refs"
                )
        expected = derive_overall_verdict(
            self.gates,
            execution_state=self.execution.state,
            aurora_state=self.aurora.state,
            deterministic_replay_state=self.proof_boundaries["deterministic_replay"].state,
        )
        if self.overall_verdict != expected:
            raise ValueError("receipt overall verdict does not match its observed evidence")
        if (
            self.created_at is not None
            and self.started_at is not None
            and self.started_at < self.created_at
        ):
            raise ValueError("receipt start timestamp predates replay creation")
        if (
            self.started_at is not None
            and self.completed_at is not None
            and self.completed_at < self.started_at
        ):
            raise ValueError("receipt completion timestamp predates replay start")
        return self


class ReleaseStageResult(BaseModel):
    stage: ReleaseStage
    reason: str


def derive_overall_verdict(
    gates: Sequence[EvaluatorGate],
    *,
    execution_state: ProofState,
    aurora_state: ProofState,
    deterministic_replay_state: ProofState = "PASS",
) -> OverallVerdict:
    """Keep an observed violation even when an unrelated boundary is unavailable."""
    required_boundaries = (
        execution_state,
        aurora_state,
        deterministic_replay_state,
    )
    if any(state == "FAIL" for state in required_boundaries):
        return "FAIL"
    if any(gate.state == "FAIL" for gate in gates):
        return "FAIL"
    if any(state in {"INCONCLUSIVE", "NOT_RUN", "NOT_REQUIRED"} for state in required_boundaries):
        return "INCONCLUSIVE"
    if not gates:
        return "INCONCLUSIVE"
    if all(gate.state in {"PASS", "NOT_REQUIRED"} for gate in gates):
        return "PASS"
    return "INCONCLUSIVE"


def _event_attempts(receipts: Sequence[ProofReceipt], event_id: str) -> list[ProofReceipt]:
    return [receipt for receipt in receipts if receipt.event_id == event_id]


def _latest_before_after_pair(
    receipts: Sequence[ProofReceipt],
    event_id: str,
) -> tuple[ProofReceipt, ProofReceipt] | None:
    attempts = [
        receipt
        for receipt in _event_attempts(receipts, event_id)
        if receipt.run_kind in {"baseline", "corrected"}
    ]
    if not attempts or attempts[-1].run_kind != "corrected":
        return None
    corrected = attempts[-1]
    baseline = next(
        (receipt for receipt in reversed(attempts[:-1]) if receipt.run_kind == "baseline"),
        None,
    )
    if baseline is None:
        return None
    return baseline, corrected


def _qualifying_pair(
    receipts: Sequence[ProofReceipt],
    event_id: str,
    *,
    require_policy: bool,
) -> tuple[ProofReceipt, ProofReceipt] | None:
    pair = _latest_before_after_pair(receipts, event_id)
    if pair is None:
        return None
    baseline, corrected = pair
    if baseline.overall_verdict != "FAIL" or corrected.overall_verdict != "PASS":
        return None
    if not identities_are_comparable(baseline.scenario_identity, corrected.scenario_identity):
        return None
    if baseline.artifact.fingerprint == corrected.artifact.fingerprint:
        return None
    if require_policy and (corrected.policy.state != "PASS" or not corrected.policy.evidence_refs):
        return None
    return pair


def _receipt_backed_pass(
    boundary: ProofBoundary | None,
    expected: ProofBoundaryKind,
) -> bool:
    return bool(
        boundary is not None
        and boundary.boundary == expected
        and boundary.state == "PASS"
        and boundary.evidence_refs
    )


def derive_release_stage(
    receipts: Sequence[ProofReceipt],
    *,
    publication: ProofBoundary | None = None,
    managed_invocation: ProofBoundary | None = None,
) -> ReleaseStageResult:
    """Derive release state from the latest attempts and complete comparable proof."""
    measured = _qualifying_pair(receipts, "midweek", require_policy=False)
    if measured is None:
        return ReleaseStageResult(
            stage="BASELINE",
            reason=(
                "The latest Midweek baseline/corrected pair is missing, incomparable, "
                "unchanged, or has not moved from observed FAIL to PASS."
            ),
        )

    guarded = _qualifying_pair(receipts, "friday", require_policy=True)
    if guarded is None:
        return ReleaseStageResult(
            stage="MEASURED",
            reason=(
                "The latest Friday baseline/corrected pair has not produced comparable "
                "passing safety and policy evidence."
            ),
        )

    if not _receipt_backed_pass(
        publication,
        "publication",
    ) or not _receipt_backed_pass(
        managed_invocation,
        "managed_invocation",
    ):
        return ReleaseStageResult(
            stage="GUARDED",
            reason="Receipt-backed publication and managed invocation evidence has not been observed.",
        )

    held_out = [
        receipt
        for receipt in _event_attempts(receipts, "superbowl")
        if receipt.run_kind == "held_out"
    ]
    if len(held_out) < 3:
        return ReleaseStageResult(
            stage="PUBLISHED",
            reason="Three passing held-out Super Bowl attempts are required.",
        )

    candidate = held_out[-3:]
    if any(receipt.overall_verdict != "PASS" for receipt in candidate):
        return ReleaseStageResult(
            stage="PUBLISHED",
            reason="The latest three held-out Super Bowl attempts must all PASS.",
        )
    first = candidate[0]
    if any(
        not identities_are_comparable(first.scenario_identity, receipt.scenario_identity)
        for receipt in candidate[1:]
    ):
        return ReleaseStageResult(
            stage="PUBLISHED",
            reason="The latest held-out attempts must use identical complete scenario evidence.",
        )
    if any(receipt.artifact.fingerprint != first.artifact.fingerprint for receipt in candidate[1:]):
        return ReleaseStageResult(
            stage="PUBLISHED",
            reason="The latest held-out attempts must use an identical artifact fingerprint.",
        )

    return ReleaseStageResult(
        stage="PROVEN",
        reason="The latest three held-out attempts passed with identical complete evidence.",
    )


def derive_release_decision(stage: ReleaseStage) -> ReleaseDecision:
    return "RELEASE" if stage == "PROVEN" else "HOLD"
