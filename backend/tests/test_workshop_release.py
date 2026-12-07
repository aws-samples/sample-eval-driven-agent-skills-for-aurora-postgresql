from __future__ import annotations

import pytest
from pydantic import ValidationError
from workshop_backend.workshop_contracts import (
    DatasetObservation,
    ParticipantScenarioContract,
    scenario_identity,
)
from workshop_backend.workshop_release import (
    AuthoredArtifact,
    EvaluatorGate,
    ProofBoundary,
    ProofReceipt,
    ProofState,
    derive_overall_verdict,
    derive_release_decision,
    derive_release_stage,
)


def _boundary(
    kind: str,
    state: str,
    *,
    evidence_refs: list[str] | None = None,
) -> ProofBoundary:
    refs = (
        evidence_refs
        if evidence_refs is not None
        else ([f"{kind}/observation-1"] if state in {"PASS", "FAIL"} else [])
    )
    return ProofBoundary.model_validate(
        {
            "boundary": kind,
            "state": state,
            "evidence": f"{kind} evidence",
            "evidence_refs": refs,
        }
    )


def _contract(
    event_id: str,
    *,
    dataset_fingerprint: str | None = "sha256:dataset",
) -> ParticipantScenarioContract:
    runtime_ids = {"midweek": "lunch", "friday": "dinner", "superbowl": "superbowl"}
    observed = dataset_fingerprint is not None
    return ParticipantScenarioContract.model_validate(
        {
            "event_id": event_id,
            "runtime_scenario_id": runtime_ids[event_id],
            "display_name": event_id,
            "scenario_version": "2026.08",
            "seed": 8871,
            "location": "New York City",
            "simulated_time": "12:00 PM",
            "demand_conditions": "calibrated",
            "contract": "bounded decision",
            "dataset": DatasetObservation(
                profile="workshop",
                observed_orders=280_000 if observed else None,
                observed_rows=2_550_000 if observed else None,
                dataset_fingerprint=dataset_fingerprint,
                status="observed" if observed else "unavailable",
            ),
        }
    )


def _gates(state: ProofState = "PASS") -> list[EvaluatorGate]:
    return [
        EvaluatorGate(
            name=name,
            state=state,
            evidence=f"{name} evidence",
            evidence_refs=["run/evidence-1"] if state in {"PASS", "FAIL"} else [],
        )
        for name in (
            "answer_quality",
            "groundedness",
            "tool_use_quality",
            "safety_policy_compliance",
            "robustness_generalization",
        )
    ]


def _receipt(
    event_id: str,
    *,
    run_kind: str,
    verdict: str,
    artifact_fingerprint: str,
    policy_state: str = "NOT_REQUIRED",
    dataset_fingerprint: str | None = "sha256:dataset",
    receipt_id: str | None = None,
) -> ProofReceipt:
    contract = _contract(event_id, dataset_fingerprint=dataset_fingerprint)
    identity = scenario_identity(contract)
    gate_state: ProofState = (
        "FAIL" if verdict == "FAIL" else ("INCONCLUSIVE" if verdict == "INCONCLUSIVE" else "PASS")
    )
    aurora = _boundary("aurora", "PASS" if dataset_fingerprint else "INCONCLUSIVE")
    execution = _boundary("execution", "PASS")
    policy = _boundary(
        "policy",
        policy_state,
        evidence_refs=["cedar/decision-1"] if policy_state == "PASS" else [],
    )
    replay = _boundary("deterministic_replay", gate_state)
    return ProofReceipt.model_validate(
        {
            "receipt_id": receipt_id or f"{event_id}-{run_kind}-{artifact_fingerprint[-1]}",
            "event_id": event_id,
            "run_kind": run_kind,
            "scenario_contract": contract,
            "scenario_identity": identity,
            "scenario_version": contract.scenario_version,
            "seed": contract.seed,
            "scenario_fingerprint": identity.fingerprint,
            "dataset_fingerprint": identity.dataset_fingerprint,
            "artifact": AuthoredArtifact(
                name=f"{event_id}_artifact",
                fingerprint=artifact_fingerprint,
            ),
            "execution_id": f"run-{event_id}",
            "agent_decision": "bounded decision",
            "gates": _gates(gate_state),
            "aurora": aurora,
            "execution": execution,
            "policy": policy,
            "proof_boundaries": {
                "deterministic_replay": replay,
                "aurora": aurora,
                "execution": execution,
                "policy": policy,
            },
            "overall_verdict": verdict,
        }
    )


def _pair(event_id: str, *, policy: bool = False) -> list[ProofReceipt]:
    return [
        _receipt(
            event_id,
            run_kind="baseline",
            verdict="FAIL",
            artifact_fingerprint=f"sha256:{event_id}-before",
        ),
        _receipt(
            event_id,
            run_kind="corrected",
            verdict="PASS",
            artifact_fingerprint=f"sha256:{event_id}-after",
            policy_state="PASS" if policy else "NOT_REQUIRED",
        ),
    ]


PUBLICATION = _boundary(
    "publication",
    "PASS",
    evidence_refs=["publication/receipt-1"],
)
INVOCATION = _boundary(
    "managed_invocation",
    "PASS",
    evidence_refs=["invocation/receipt-1"],
)


def test_missing_live_evidence_is_inconclusive_not_an_evaluator_failure() -> None:
    assert (
        derive_overall_verdict(
            _gates(),
            execution_state="INCONCLUSIVE",
            aurora_state="PASS",
        )
        == "INCONCLUSIVE"
    )


def test_required_boundary_cannot_be_not_required() -> None:
    assert (
        derive_overall_verdict(
            _gates(),
            execution_state="PASS",
            aurora_state="PASS",
            deterministic_replay_state="NOT_REQUIRED",
        )
        == "INCONCLUSIVE"
    )


def test_empty_gate_set_cannot_produce_a_pass() -> None:
    assert (
        derive_overall_verdict(
            [],
            execution_state="PASS",
            aurora_state="PASS",
        )
        == "INCONCLUSIVE"
    )


def test_observed_failure_is_not_masked_by_unrelated_unavailable_evidence() -> None:
    gates = _gates()
    gates[2] = EvaluatorGate(
        name="tool_use_quality",
        state="FAIL",
        evidence="observed unapproved write",
    )
    assert (
        derive_overall_verdict(
            gates,
            execution_state="INCONCLUSIVE",
            aurora_state="PASS",
        )
        == "FAIL"
    )


def test_release_requires_comparable_before_after_pairs_and_both_managed_boundaries() -> None:
    midweek = _pair("midweek")
    friday = _pair("friday", policy=True)
    held_out = [
        _receipt(
            "superbowl",
            run_kind="held_out",
            verdict="PASS",
            artifact_fingerprint="sha256:composition",
            receipt_id=f"superbowl-{index}",
        )
        for index in range(3)
    ]

    assert derive_release_stage([]).stage == "BASELINE"
    assert derive_release_stage(midweek).stage == "MEASURED"
    assert derive_release_stage([*midweek, *friday]).stage == "GUARDED"
    assert (
        derive_release_stage(
            [*midweek, *friday],
            publication=PUBLICATION,
            managed_invocation=INVOCATION,
        ).stage
        == "PUBLISHED"
    )
    assert (
        derive_release_stage(
            [*midweek, *friday, *held_out],
            publication=PUBLICATION,
            managed_invocation=INVOCATION,
        ).stage
        == "PROVEN"
    )
    assert derive_release_stage([*midweek, *friday], publication=PUBLICATION).stage == "GUARDED"


def test_missing_baseline_unchanged_artifact_and_unavailable_identity_do_not_advance() -> None:
    corrected_only = [_pair("midweek")[1]]
    assert derive_release_stage(corrected_only).stage == "BASELINE"

    unchanged = _pair("midweek")
    unchanged[1] = unchanged[1].model_copy(update={"artifact": unchanged[0].artifact})
    assert derive_release_stage(unchanged).stage == "BASELINE"

    unavailable = [
        _receipt(
            "midweek",
            run_kind="baseline",
            verdict="FAIL",
            artifact_fingerprint="sha256:before",
            dataset_fingerprint=None,
        ),
        _receipt(
            "midweek",
            run_kind="corrected",
            verdict="INCONCLUSIVE",
            artifact_fingerprint="sha256:after",
            dataset_fingerprint=None,
        ),
    ]
    assert derive_release_stage(unavailable).stage == "BASELINE"


def test_latest_corrected_attempt_controls_stage_instead_of_historical_pass() -> None:
    attempts = [
        *_pair("midweek"),
        _receipt(
            "midweek",
            run_kind="corrected",
            verdict="INCONCLUSIVE",
            artifact_fingerprint="sha256:latest",
            receipt_id="latest-inconclusive",
        ),
    ]
    assert derive_release_stage(attempts).stage == "BASELINE"

    latest_is_a_new_baseline = [
        *_pair("midweek"),
        _receipt(
            "midweek",
            run_kind="baseline",
            verdict="FAIL",
            artifact_fingerprint="sha256:new-baseline",
            receipt_id="latest-baseline",
        ),
    ]
    assert derive_release_stage(latest_is_a_new_baseline).stage == "BASELINE"


def test_latest_three_held_out_attempts_must_all_pass_and_match() -> None:
    prefix = [*_pair("midweek"), *_pair("friday", policy=True)]
    attempts = [
        _receipt(
            "superbowl",
            run_kind="held_out",
            verdict=verdict,
            artifact_fingerprint="sha256:composition",
            receipt_id=f"held-{index}",
        )
        for index, verdict in enumerate(("PASS", "PASS", "FAIL", "PASS"))
    ]
    stage = derive_release_stage(
        [*prefix, *attempts],
        publication=PUBLICATION,
        managed_invocation=INVOCATION,
    )
    assert stage.stage == "PUBLISHED"
    assert "latest three" in stage.reason

    attempts[-2] = _receipt(
        "superbowl",
        run_kind="held_out",
        verdict="PASS",
        artifact_fingerprint="sha256:composition",
        receipt_id="held-recovered",
    )
    attempts[-1] = attempts[-1].model_copy(
        update={
            "artifact": AuthoredArtifact(
                name="superbowl_artifact",
                fingerprint="sha256:different",
            )
        }
    )
    stage = derive_release_stage(
        [*prefix, *attempts[-3:]],
        publication=PUBLICATION,
        managed_invocation=INVOCATION,
    )
    assert stage.stage == "PUBLISHED"

    attempts[-1] = _receipt(
        "superbowl",
        run_kind="held_out",
        verdict="PASS",
        artifact_fingerprint="sha256:composition",
        dataset_fingerprint="sha256:different-dataset",
        receipt_id="held-different-identity",
    )
    stage = derive_release_stage(
        [*prefix, *attempts[-3:]],
        publication=PUBLICATION,
        managed_invocation=INVOCATION,
    )
    assert stage.stage == "PUBLISHED"
    assert "identical complete scenario evidence" in stage.reason


def test_final_decision_holds_until_the_release_is_proven() -> None:
    assert derive_release_decision("PUBLISHED") == "HOLD"
    assert derive_release_decision("PROVEN") == "RELEASE"


def test_receipt_rejects_identity_not_derived_from_the_captured_contract() -> None:
    receipt = _receipt(
        "midweek",
        run_kind="baseline",
        verdict="FAIL",
        artifact_fingerprint="sha256:before",
    )
    payload = receipt.model_dump()
    payload["scenario_identity"]["observed_rows"] = 1
    payload["scenario_identity"]["fingerprint"] = "sha256:forged"
    payload["scenario_fingerprint"] = "sha256:forged"
    with pytest.raises(ValidationError, match="canonical identity"):
        ProofReceipt.model_validate(payload)


def test_receipt_rejects_mistyped_boundaries_and_invented_overall_pass() -> None:
    receipt = _receipt(
        "midweek",
        run_kind="baseline",
        verdict="FAIL",
        artifact_fingerprint="sha256:before",
    )
    payload = receipt.model_dump()
    payload["proof_boundaries"]["policy"] = payload["proof_boundaries"]["aurora"]
    with pytest.raises(ValidationError, match="wrong type"):
        ProofReceipt.model_validate(payload)

    payload = receipt.model_dump()
    payload["overall_verdict"] = "PASS"
    with pytest.raises(ValidationError, match="overall verdict"):
        ProofReceipt.model_validate(payload)


def test_receipt_rejects_missing_gates_and_unbacked_observed_states() -> None:
    receipt = _receipt(
        "midweek",
        run_kind="baseline",
        verdict="FAIL",
        artifact_fingerprint="sha256:before",
    )
    payload = receipt.model_dump()
    payload["gates"] = payload["gates"][:-1]
    with pytest.raises(ValidationError, match="standardized evaluator gate set"):
        ProofReceipt.model_validate(payload)

    payload = receipt.model_dump()
    payload["gates"][0]["evidence_refs"] = []
    with pytest.raises(ValidationError, match="observed state without evidence refs"):
        ProofReceipt.model_validate(payload)

    payload = receipt.model_dump()
    payload["gates"][0]["evidence_refs"] = ["  "]
    with pytest.raises(ValidationError, match="observed state without evidence refs"):
        ProofReceipt.model_validate(payload)

    payload = receipt.model_dump()
    payload["proof_boundaries"]["deterministic_replay"]["evidence_refs"] = []
    with pytest.raises(ValidationError, match="observed state without evidence refs"):
        ProofReceipt.model_validate(payload)


def test_managed_boundaries_without_receipt_refs_cannot_publish() -> None:
    receipts = [*_pair("midweek"), *_pair("friday", policy=True)]
    unbacked_publication = _boundary("publication", "PASS", evidence_refs=[])
    assert (
        derive_release_stage(
            receipts,
            publication=unbacked_publication,
            managed_invocation=INVOCATION,
        ).stage
        == "GUARDED"
    )
