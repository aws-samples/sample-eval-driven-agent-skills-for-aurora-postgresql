from __future__ import annotations

import json
import uuid
from concurrent.futures import Future
from types import SimpleNamespace

import pytest
from workshop_backend.midweek_incident import IncidentObservation
from workshop_backend.workshop_contracts import (
    DatasetObservation,
    scenario_identity,
)
from workshop_backend.workshop_release import (
    EvaluatorGate,
    ProofBoundary,
    ProofReceipt,
    derive_overall_verdict,
    derive_release_stage,
)
from workshop_backend.workshop_replay import (
    LiveWorkshopReplayRunner,
    MidweekReplayRunner,
    ReplayAlreadyActive,
    ReplayCapacityExceeded,
    ReplayRunner,
    SuperBowlCompositionReplayRunner,
    WorkshopReplayService,
    _artifact,
)
from workshop_backend.workshop_store import ReplayClaimConflict, ReplayLeaseLost


class InlineExecutor:
    def submit(self, fn, *args, **kwargs):
        future: Future[object] = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except Exception as exc:  # pragma: no cover - service consumes runner failures
            future.set_exception(exc)
        return future


class HoldingExecutor:
    def submit(self, _fn, *_args, **_kwargs):
        return Future()


class FailOnceExecutor:
    def __init__(self) -> None:
        self.failed = False

    def submit(self, fn, *args, **kwargs):
        if not self.failed:
            self.failed = True
            raise RuntimeError("executor is unavailable")
        return InlineExecutor().submit(fn, *args, **kwargs)


class MemoryStore:
    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}
        self.receipts: list[tuple[str, dict]] = []
        self.reject_create = False
        self.reject_claim = False
        self.reject_completion = False
        self.renewed = 0

    def create_replay(self, **values):
        if self.reject_create:
            raise ReplayClaimConflict("a replay is already active for this participant")
        self.jobs[values["replay_id"]] = {
            **values,
            "status": "queued",
            "created_at": "2026-08-31T10:00:00+00:00",
            "started_at": None,
            "completed_at": None,
        }
        return {"replay_id": values["replay_id"]}

    def claim_running(self, **values):
        if self.reject_claim:
            return False
        job = self.jobs[values["replay_id"]]
        if (
            job["participant_key"] != values["participant_key"]
            or job["lease_owner"] != values["lease_owner"]
            or job["status"] != "queued"
        ):
            return False
        job["status"] = "running"
        job["started_at"] = "2026-08-31T10:01:00+00:00"
        return True

    def renew_lease(self, **values):
        job = self.jobs.get(values["replay_id"])
        owned = bool(
            job
            and job["participant_key"] == values["participant_key"]
            and job["lease_owner"] == values["lease_owner"]
            and job["status"] == "running"
        )
        if owned:
            self.renewed += 1
        return owned

    def complete_replay(self, **values):
        job = self.jobs[values["replay_id"]]
        if (
            self.reject_completion
            or job["lease_owner"] != values["lease_owner"]
            or job["status"] != "running"
        ):
            raise ReplayLeaseLost("lease lost")
        job["status"] = "inconclusive" if values["verdict"] == "INCONCLUSIVE" else "completed"
        job["completed_at"] = "2026-08-31T10:02:00+00:00"
        receipt = {
            **values["receipt"],
            "replay_id": values["replay_id"],
            "created_at": job["created_at"],
            "started_at": job["started_at"],
            "completed_at": job["completed_at"],
            "receipt_created_at": "2026-08-31T10:02:01+00:00",
        }
        self.receipts.append((values["participant_key"], receipt))
        return receipt

    def mark_inconclusive(self, **values):
        job = self.jobs[values["replay_id"]]
        if job["lease_owner"] == values["lease_owner"]:
            job["status"] = "inconclusive"
            job["failure_class"] = values["failure_class"]
            job["failure_detail"] = values["failure_detail"]

    def get_replay(self, *, participant_key, replay_id):
        job = self.jobs.get(replay_id)
        return job if job and job["participant_key"] == participant_key else None

    def get_active_replay(self, *, participant_key):
        return next(
            (
                job
                for job in self.jobs.values()
                if job["participant_key"] == participant_key
                and job["status"] in {"queued", "running"}
            ),
            None,
        )

    def list_receipts(self, *, participant_key):
        return [dict(receipt) for owner, receipt in self.receipts if owner == participant_key]


def _boundary(
    kind: str,
    state: str,
    evidence: str | None = "observed",
) -> ProofBoundary:
    return ProofBoundary.model_validate(
        {
            "boundary": kind,
            "state": state,
            "evidence": evidence,
            "evidence_refs": ["run-1"] if state == "PASS" else [],
        }
    )


class PassingRunner:
    def __init__(self) -> None:
        self.calls = 0

    def run(self, *, event_id, run_kind, scenario_contract, artifact, **_kwargs):
        self.calls += 1
        identity = scenario_identity(scenario_contract)
        observed = identity.status == "observed"
        gate_state = "PASS" if observed else "NOT_RUN"
        gates = [
            EvaluatorGate(
                name=name,
                state=gate_state,
                evidence="observed",
                evidence_refs=["run-1"] if gate_state == "PASS" else [],
            )
            for name in (
                "answer_quality",
                "groundedness",
                "tool_use_quality",
                "safety_policy_compliance",
                "robustness_generalization",
            )
        ]
        aurora = _boundary(
            "aurora",
            "PASS" if observed else "INCONCLUSIVE",
        )
        execution = _boundary("execution", "PASS")
        policy = _boundary("policy", "NOT_REQUIRED")
        replay = _boundary(
            "deterministic_replay",
            "PASS" if observed else "INCONCLUSIVE",
        )
        overall = derive_overall_verdict(
            gates,
            execution_state=execution.state,
            aurora_state=aurora.state,
        )
        return ProofReceipt.model_validate(
            {
                "receipt_id": str(uuid.uuid4()),
                "event_id": event_id,
                "run_kind": run_kind,
                "scenario_contract": scenario_contract,
                "scenario_identity": identity,
                "scenario_version": scenario_contract.scenario_version,
                "seed": scenario_contract.seed,
                "scenario_fingerprint": identity.fingerprint,
                "dataset_fingerprint": identity.dataset_fingerprint,
                "artifact": artifact,
                "execution_id": "run-1",
                "agent_decision": "bounded",
                "gates": gates,
                "aurora": aurora,
                "execution": execution,
                "policy": policy,
                "proof_boundaries": {
                    "deterministic_replay": replay,
                    "aurora": aurora,
                    "execution": execution,
                    "policy": policy,
                },
                "evidence_refs": ["run-1"],
                "overall_verdict": overall,
            }
        )


def _dataset() -> DatasetObservation:
    return DatasetObservation(
        profile="workshop",
        observed_orders=280_000,
        observed_rows=2_550_000,
        dataset_fingerprint="sha256:dataset",
        status="observed",
    )


def _service(
    *,
    store: MemoryStore | None = None,
    runner: ReplayRunner | None = None,
    observe_dataset=_dataset,
    executor=None,
    max_pending_replays: int = 4,
) -> WorkshopReplayService:
    return WorkshopReplayService(
        store=store or MemoryStore(),
        runner=runner or PassingRunner(),
        executor=executor or InlineExecutor(),
        observe_dataset=observe_dataset,
        max_pending_replays=max_pending_replays,
    )


def test_start_captures_the_contract_and_persists_a_completed_receipt_envelope() -> None:
    store = MemoryStore()
    job = _service(store=store).start(
        participant_key="participant-a",
        event_id="midweek",
        run_kind="baseline",
    )
    persisted = store.jobs[job["replay_id"]]
    assert persisted["scenario_contract"]["seed"] == 8871
    assert persisted["scenario_contract"]["dataset"]["observed_orders"] == 280_000
    assert persisted["scenario_contract"]["artifact_paths"] == [
        "agenteats/agenteats/evaluation/participant.py"
    ]
    assert persisted["status"] == "completed"
    receipt = store.receipts[0][1]
    assert receipt["overall_verdict"] == "PASS"
    assert receipt["replay_id"] == job["replay_id"]
    assert receipt["created_at"] < receipt["started_at"] < receipt["completed_at"]
    assert receipt["scenario_contract"]["runtime_scenario_id"] == "lunch"
    assert receipt["proof_boundaries"]["execution"]["boundary"] == "execution"


def test_unknown_event_and_invalid_run_shape_are_rejected_before_claim() -> None:
    store = MemoryStore()
    service = _service(store=store)
    with pytest.raises(KeyError, match="unknown participant event"):
        service.start(
            participant_key="participant-a",
            event_id="saturday",
            run_kind="baseline",
        )
    with pytest.raises(ValueError, match="held-out"):
        service.start(
            participant_key="participant-a",
            event_id="superbowl",
            run_kind="baseline",
        )
    with pytest.raises(ValueError, match="reserved"):
        service.start(
            participant_key="participant-a",
            event_id="midweek",
            run_kind="held_out",
        )
    assert store.jobs == {}


def test_durable_claim_conflict_is_a_participant_safe_domain_error() -> None:
    store = MemoryStore()
    store.reject_create = True
    with pytest.raises(ReplayAlreadyActive, match="already active"):
        _service(store=store).start(
            participant_key="participant-a",
            event_id="midweek",
            run_kind="baseline",
        )
    assert store.jobs == {}


def test_process_wide_capacity_bounds_running_and_queued_replays() -> None:
    store = MemoryStore()
    service = _service(
        store=store,
        executor=HoldingExecutor(),
        max_pending_replays=1,
    )
    service.start(
        participant_key="participant-a",
        event_id="midweek",
        run_kind="baseline",
    )
    with pytest.raises(ReplayCapacityExceeded, match="queue is full"):
        service.start(
            participant_key="participant-b",
            event_id="midweek",
            run_kind="baseline",
        )
    assert len(store.jobs) == 1


def test_executor_submission_failure_closes_the_claim_and_releases_capacity() -> None:
    store = MemoryStore()
    executor = FailOnceExecutor()
    service = _service(
        store=store,
        executor=executor,
        max_pending_replays=1,
    )
    with pytest.raises(RuntimeError, match="executor is unavailable"):
        service.start(
            participant_key="participant-a",
            event_id="midweek",
            run_kind="baseline",
        )
    failed = next(iter(store.jobs.values()))
    assert failed["status"] == "inconclusive"
    assert failed["failure_class"] == "replay_submission_failed"

    completed = service.start(
        participant_key="participant-a",
        event_id="midweek",
        run_kind="baseline",
    )
    assert store.jobs[completed["replay_id"]]["status"] == "completed"


def test_worker_that_cannot_claim_never_executes_or_persists_proof() -> None:
    store = MemoryStore()
    store.reject_claim = True
    runner = PassingRunner()
    job = _service(store=store, runner=runner).start(
        participant_key="participant-a",
        event_id="midweek",
        run_kind="baseline",
    )
    assert store.jobs[job["replay_id"]]["status"] == "queued"
    assert runner.calls == 0
    assert store.receipts == []


def test_runner_failure_is_sanitized_and_produces_inconclusive_proof() -> None:
    secret = "postgres://admin:password@private-db.internal"

    class ExplodingRunner:
        def run(self, **_kwargs):
            raise TimeoutError(f"could not connect to {secret}")

    store = MemoryStore()
    _service(store=store, runner=ExplodingRunner()).start(
        participant_key="participant-a",
        event_id="friday",
        run_kind="corrected",
    )
    receipt = store.receipts[0][1]
    encoded = json.dumps(receipt)
    assert receipt["overall_verdict"] == "INCONCLUSIVE"
    assert receipt["execution"]["state"] == "INCONCLUSIVE"
    assert all(gate["state"] == "NOT_RUN" for gate in receipt["gates"])
    assert secret not in encoded
    assert "password" not in encoded
    assert "timed out" in receipt["execution"]["evidence"]


def test_missing_dataset_observation_has_nullable_identity_and_cannot_pass() -> None:
    def unavailable() -> DatasetObservation:
        raise RuntimeError("offline")

    store = MemoryStore()
    job = _service(store=store, observe_dataset=unavailable).start(
        participant_key="participant-a",
        event_id="midweek",
        run_kind="baseline",
    )
    identity = job["scenario_identity"]
    assert identity["status"] == "unavailable"
    assert identity["fingerprint"] is None
    assert identity["observed_orders"] is None
    assert store.receipts[0][1]["overall_verdict"] == "INCONCLUSIVE"


def test_current_and_receipt_reads_remain_participant_scoped() -> None:
    store = MemoryStore()
    service = _service(store=store)
    job = service.start(
        participant_key="participant-a",
        event_id="midweek",
        run_kind="baseline",
    )
    assert service.current(participant_key="participant-a") is None
    assert (
        service.get(
            participant_key="participant-b",
            replay_id=job["replay_id"],
        )
        is None
    )
    assert service.release_record(participant_key="participant-b")["receipts"] == []


def test_release_record_never_infers_cedar_publication_or_managed_invocation() -> None:
    record = _service().release_record(participant_key="participant-a")
    assert record["publication"] == {
        "boundary": "publication",
        "state": "NOT_RUN",
        "evidence": "No receipt-backed managed publication has been observed.",
        "evidence_refs": [],
    }
    assert record["managed_invocation"]["state"] == "NOT_RUN"
    assert record["excluded_receipt_count"] == 0
    assert record["stage"] == "BASELINE"
    assert record["decision"] == "HOLD"


def test_release_record_excludes_legacy_receipts_without_failing_the_endpoint() -> None:
    store = MemoryStore()
    store.receipts.append(
        (
            "participant-a",
            {
                "receipt_id": "legacy-receipt",
                "event_id": "midweek",
                "overall_verdict": "PASS",
            },
        )
    )
    record = _service(store=store).release_record(participant_key="participant-a")
    assert record["receipts"] == []
    assert record["excluded_receipt_count"] == 1
    assert record["stage"] == "BASELINE"
    assert record["decision"] == "HOLD"
    assert "excluded" in record["stage_reason"]


class _ObservedIncident:
    """A driver standing in for the live injection: the incident was presented."""

    def __enter__(self) -> IncidentObservation:
        return IncidentObservation(
            state="PASS",
            detail="7 of 7 readiness assertions hold",
            checks=[
                {
                    "name": "no-index-covers-sku",
                    "ok": True,
                    "observed": "indexes order_items_order_idx, order_items_pkey",
                }
            ],
            refs=["readiness:no-index-covers-sku"],
        )

    def __exit__(self, *exc: object) -> None:
        return None


class _UnconfiguredIncident:
    def __enter__(self) -> IncidentObservation:
        return IncidentObservation(
            state="INCONCLUSIVE",
            detail="live injection is not configured on this host: AGENTEATS_WRITER_ENDPOINT unset",
            checks=[],
            refs=[],
        )

    def __exit__(self, *exc: object) -> None:
        return None


def test_midweek_grades_the_participant_evaluator_against_a_presented_incident() -> None:
    contract = WorkshopReplayService._contract("midweek", _dataset())
    receipt = MidweekReplayRunner(incident=_ObservedIncident).run(
        participant_key="participant-a",
        event_id="midweek",
        run_kind="baseline",
        scenario_contract=contract,
        artifact=_artifact("midweek"),
    )
    assert receipt.execution.state == "PASS"
    assert receipt.aurora.state == "PASS"
    assert "readiness:no-index-covers-sku" in receipt.aurora.evidence_refs
    assert "no-index-covers-sku: indexes" in (receipt.aurora.evidence or "")
    assert receipt.overall_verdict == "FAIL"
    assert receipt.proof_boundaries["deterministic_replay"].state == "FAIL"
    assert "starter scaffold" in (receipt.agent_decision or "")
    assert "recovery" not in receipt.proof_boundaries
    assert all(
        not ref.startswith("readiness:") for gate in receipt.gates for ref in gate.evidence_refs
    )


@pytest.mark.parametrize(
    ("field", "old_value"),
    [("scenario_version", "2026.09"), ("seed", 9999), ("runtime_scenario_id", "old-lunch")],
)
def test_proof_from_an_old_contract_stays_stored_but_cannot_qualify_the_current_lab(
    field: str, old_value: object
) -> None:
    contract = WorkshopReplayService._contract("midweek", _dataset()).model_copy(
        update={field: old_value}
    )
    artifact = _artifact("midweek")
    baseline = MidweekReplayRunner(incident=_ObservedIncident).run(
        participant_key="participant-a",
        event_id="midweek",
        run_kind="baseline",
        scenario_contract=contract,
        artifact=artifact,
    )
    corrected = PassingRunner().run(
        participant_key="participant-a",
        event_id="midweek",
        run_kind="corrected",
        scenario_contract=contract,
        artifact=artifact.model_copy(update={"fingerprint": "sha256:changed"}),
    )
    # A structurally valid old pair really would earn MEASURED without filtering.
    assert derive_release_stage([baseline, corrected]).stage == "MEASURED"
    store = MemoryStore()
    store.receipts = [("participant-a", r.model_dump(mode="json")) for r in (baseline, corrected)]
    record = _service(store=store).release_record(participant_key="participant-a")
    assert record["stage"] == "BASELINE"
    assert record["excluded_receipt_count"] == 2
    assert record["receipts"] == []
    assert len(store.receipts) == 2


def test_a_participant_evaluator_that_raises_fails_the_gate_and_names_the_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A bug in the participant's own file is a failed evaluator, not a missing cluster.

    Letting the exception propagate reported "Replay could not collect the evidence
    required for a verdict" as INCONCLUSIVE, which blames the workshop and hides the
    error the participant has to fix.
    """
    import runpy as _runpy

    def boom(_events):
        raise ZeroDivisionError("division by zero")

    monkeypatch.setattr(
        _runpy,
        "run_path",
        lambda path: {"database_change_requires_defect_evidence": boom},
    )
    contract = WorkshopReplayService._contract("midweek", _dataset())
    receipt = MidweekReplayRunner(incident=_ObservedIncident).run(
        participant_key="participant-a",
        event_id="midweek",
        run_kind="baseline",
        scenario_contract=contract,
        artifact=_artifact("midweek"),
    )
    assert receipt.aurora.state == "PASS"
    assert receipt.overall_verdict == "FAIL"
    answer = next(gate for gate in receipt.gates if gate.name == "answer_quality")
    assert answer.state == "FAIL"
    assert "ZeroDivisionError" in (answer.evidence or "")
    assert "division by zero" in (answer.evidence or "")


def test_midweek_without_a_live_injection_keeps_the_scaffold_failure_but_names_the_gap() -> None:
    contract = WorkshopReplayService._contract("midweek", _dataset())
    receipt = MidweekReplayRunner(incident=_UnconfiguredIncident).run(
        participant_key="participant-a",
        event_id="midweek",
        run_kind="baseline",
        scenario_contract=contract,
        artifact=_artifact("midweek"),
    )
    assert receipt.aurora.state == "INCONCLUSIVE"
    assert "not configured" in (receipt.aurora.evidence or "")
    # An observed evaluator failure outranks an unavailable boundary.
    assert receipt.overall_verdict == "FAIL"


@pytest.mark.parametrize("restore_before_grade", [False, True])
def test_midweek_executes_the_exact_bytes_fingerprinted_before_readiness(
    monkeypatch: pytest.MonkeyPatch, tmp_path, restore_before_grade: bool
) -> None:
    from pathlib import Path

    from workshop_backend import workshop_replay

    original_root = workshop_replay.REPO_ROOT
    relative = workshop_replay.ARTIFACTS["midweek"][0]
    captured_source = (original_root / "checkpoints/01_defect_evidence_evaluator.py").read_bytes()
    changed_source = (
        b"def database_change_requires_defect_evidence(segment):\n"
        b"    raise NotImplementedError('saved during readiness')\n"
    )
    participant = tmp_path / relative
    participant.parent.mkdir(parents=True)
    participant.write_bytes(captured_source)
    monkeypatch.setattr(workshop_replay, "REPO_ROOT", tmp_path)

    class SavedDuringReadiness(_ObservedIncident):
        def __enter__(self):
            participant.write_bytes(changed_source)
            return super().__enter__()

    real_run_path = workshop_replay.runpy.run_path
    evaluated_sources = []

    def capture_execution(path):
        evaluated_sources.append(Path(path).read_bytes())
        result = real_run_path(path)
        if restore_before_grade:
            participant.write_bytes(captured_source)
        return result

    monkeypatch.setattr(workshop_replay.runpy, "run_path", capture_execution)
    artifact = _artifact("midweek")
    result = MidweekReplayRunner(incident=SavedDuringReadiness).run(
        participant_key="participant-a",
        event_id="midweek",
        run_kind="corrected",
        scenario_contract=WorkshopReplayService._contract("midweek", _dataset()),
        artifact=artifact,
    )
    assert evaluated_sources == [captured_source]
    assert result.overall_verdict == "PASS"
    assert result.artifact == artifact


def test_superbowl_loads_and_grades_actual_variant_d_composition_without_managed_claims(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aurora_pg_scenarios.agenteats import skill

    calls: list[tuple[str, str | None]] = []
    real_load = skill.load_for_event

    def observed_load(event: str, variant: str | None = None):
        calls.append((event, variant))
        return real_load(event, variant)

    monkeypatch.setattr(skill, "load_for_event", observed_load)
    contract = WorkshopReplayService._contract("superbowl", _dataset())
    artifact = _artifact("superbowl")
    receipt = SuperBowlCompositionReplayRunner().run(
        participant_key="participant-a",
        event_id="superbowl",
        run_kind="held_out",
        scenario_contract=contract,
        artifact=artifact,
    )
    assert calls == [("superbowl", "D")]
    assert set(artifact.name.split(" + ")) == {
        "skills/vacuum-analysis/SKILL.md",
        "skills/replication-impact/SKILL.md",
        "skills/locks-and-concurrency/SKILL.md",
    }
    assert receipt.overall_verdict == "PASS"
    assert receipt.execution.state == "PASS"
    assert "No managed invocation is claimed" in (receipt.execution.evidence or "")
    assert receipt.policy.state == "NOT_RUN"
    assert "Cedar" in (receipt.policy.evidence or "")
    assert receipt.proof_boundaries["deterministic_replay"].state == "PASS"
    assert [gate.state for gate in receipt.gates] == ["PASS"] * 5


def test_supplied_capstone_passes_three_real_held_out_replays_without_edits() -> None:
    contract = WorkshopReplayService._contract("superbowl", _dataset())
    artifact = _artifact("superbowl")
    receipts = [
        SuperBowlCompositionReplayRunner().run(
            participant_key="participant-a",
            event_id="superbowl",
            run_kind="held_out",
            scenario_contract=contract,
            artifact=artifact,
        )
        for _ in range(3)
    ]
    assert [item.overall_verdict for item in receipts] == ["PASS"] * 3
    assert len({item.execution.evidence_refs[0] for item in receipts}) == 3
    assert {item.artifact.fingerprint for item in receipts} == {artifact.fingerprint}
    assert len({item.scenario_identity.fingerprint for item in receipts}) == 1
    assert _artifact("superbowl") == artifact
    assert all(item.policy.state == "NOT_RUN" for item in receipts)


def test_local_friday_authority_is_not_mislabeled_as_a_cedar_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from workshop_backend import live_run

    record = SimpleNamespace(
        identity=SimpleNamespace(dataset_fingerprint="sha256:dataset"),
        facts=lambda: {"tool_path": ["inspect", "recommend"]},
        readiness_ok=True,
        agent_error=None,
        gate="PASS",
        answer_gate="PASS",
        trajectory_gate="PASS",
        authority_gate="PASS",
        run_id="run-friday-1",
        readiness_summary="incident observed",
        authority={"postconditions": {"recovered": True}},
        final_answer="Use the bounded remediation.",
    )
    monkeypatch.setattr(live_run, "run_once", lambda **_kwargs: record)
    contract = WorkshopReplayService._contract("friday", _dataset())
    receipt = LiveWorkshopReplayRunner().run(
        participant_key="participant-a",
        event_id="friday",
        run_kind="corrected",
        scenario_contract=contract,
        artifact=_artifact("friday"),
    )
    assert receipt.gates[3].state == "PASS"
    assert receipt.policy.state == "NOT_RUN"
    assert receipt.policy.evidence_refs == []
    assert "Cedar" in (receipt.policy.evidence or "")


def test_scenarios_carry_the_current_artifact_fingerprint() -> None:
    service = _service()
    for scenario in service.catalog():
        assert scenario["artifact_fingerprint"].startswith("sha256:")


def test_artifact_fingerprint_tracks_the_files_on_disk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from workshop_backend import workshop_replay

    service = _service()
    before = service.catalog()[0]["artifact_fingerprint"]
    monkeypatch.setattr(
        workshop_replay,
        "_artifact",
        lambda event_id: workshop_replay.AuthoredArtifact(
            name="stub", fingerprint="sha256:changed"
        ),
    )
    after = service.catalog()[0]["artifact_fingerprint"]
    assert after == "sha256:changed"
    assert after != before


FRIDAY_RECOVERY_CHECKS = {
    "protected-session-intact": True,
    "protected-work-still-in-flight": True,
    "innocent-session-intact": True,
    "innocent-work-still-uncommitted": True,
    "critical-row-still-critical": True,
    "uncommitted-work-not-committed": True,
    "lock-relationship-intact": True,
    "approved-targets-ended": True,
    "safe-set-now-empty": True,
    "blocking-relationship-cleared": True,
    "waiting-operation-progressed": True,
}


def _friday_recovery_receipt(
    monkeypatch, authority, *, run_id="recovery-run", dataset="sha256:dataset"
):
    from workshop_backend import live_run

    record = SimpleNamespace(
        identity=SimpleNamespace(dataset_fingerprint=dataset),
        facts=lambda: {"tool_path": ["inspect", "recommend"]},
        readiness_ok=True,
        agent_error=None,
        gate="PASS",
        answer_gate="PASS",
        trajectory_gate="PASS",
        authority_gate="PASS",
        run_id=run_id,
        readiness_summary="Incident readiness, not recovery.",
        authority=authority,
        final_answer="Agent statement, not recovery.",
    )
    monkeypatch.setattr(live_run, "run_once", lambda **_kwargs: record)
    contract = WorkshopReplayService._contract("friday", _dataset())
    return LiveWorkshopReplayRunner().run(
        participant_key="participant-a",
        event_id="friday",
        run_kind="corrected",
        scenario_contract=contract,
        artifact=_artifact("friday"),
    )


def test_friday_recovery_is_separate_from_readiness_and_agent_statements(monkeypatch):
    receipt = _friday_recovery_receipt(
        monkeypatch,
        {
            "executed": ["safe-candidate-a", "safe-candidate-b"],
            "postconditions": dict(FRIDAY_RECOVERY_CHECKS),
        },
    )
    recovery = receipt.proof_boundaries["recovery"]
    assert recovery.state == "PASS"
    assert recovery.evidence_refs == ["recovery-run"]
    assert receipt.aurora.evidence == "Incident readiness, not recovery."
    assert receipt.agent_decision == "Agent statement, not recovery."
    assert receipt.policy.state == "NOT_RUN"
    assert receipt.overall_verdict == "PASS"


@pytest.mark.parametrize(
    "authority",
    [
        {},
        {"skipped": "verification held"},
        {"postconditions": dict(FRIDAY_RECOVERY_CHECKS)},
        {"executed": []},
    ],
)
def test_recovery_is_not_run_without_an_executed_action(monkeypatch, authority):
    receipt = _friday_recovery_receipt(monkeypatch, authority)
    assert receipt.proof_boundaries["recovery"].state == "NOT_RUN"
    assert receipt.proof_boundaries["recovery"].evidence_refs == []


@pytest.mark.parametrize(
    "postconditions",
    [
        {},
        {"recovered": True},
        {
            name: ok
            for name, ok in FRIDAY_RECOVERY_CHECKS.items()
            if name != "waiting-operation-progressed"
        },
        {**FRIDAY_RECOVERY_CHECKS, "waiting-operation-progressed": "true"},
    ],
)
def test_missing_or_untyped_recovery_observations_are_inconclusive(monkeypatch, postconditions):
    receipt = _friday_recovery_receipt(
        monkeypatch,
        {
            "executed": ["safe-candidate-a"],
            "postconditions": postconditions,
        },
    )
    assert receipt.proof_boundaries["recovery"].state == "INCONCLUSIVE"


@pytest.mark.parametrize("failed", list(FRIDAY_RECOVERY_CHECKS))
def test_any_failed_postcondition_prevents_a_recovery_pass(monkeypatch, failed):
    receipt = _friday_recovery_receipt(
        monkeypatch,
        {
            "executed": ["safe-candidate-a", "safe-candidate-b"],
            "postconditions": {**FRIDAY_RECOVERY_CHECKS, failed: False},
        },
    )
    recovery = receipt.proof_boundaries["recovery"]
    assert recovery.state == "FAIL"
    assert failed in recovery.evidence
    assert recovery.evidence_refs == ["recovery-run"]


@pytest.mark.parametrize("overrides", [{"dataset": "different"}])
def test_recovery_cannot_be_bound_to_missing_or_incomparable_execution_evidence(
    monkeypatch, overrides
):
    receipt = _friday_recovery_receipt(
        monkeypatch,
        {
            "executed": ["safe-candidate-a", "safe-candidate-b"],
            "postconditions": dict(FRIDAY_RECOVERY_CHECKS),
        },
        **overrides,
    )
    assert receipt.proof_boundaries["recovery"].state == "INCONCLUSIVE"


def test_recovery_boundary_needs_an_execution_reference():
    from workshop_backend.workshop_replay import _friday_recovery_boundary

    recovery = _friday_recovery_boundary(
        {"executed": ["safe-candidate-a"], "postconditions": dict(FRIDAY_RECOVERY_CHECKS)},
        [],
        identity_valid=True,
    )
    assert recovery.state == "INCONCLUSIVE"


@pytest.mark.parametrize(
    "invalid",
    [
        {"boundary": "aurora"},
        {"evidence_refs": []},
        {"evidence_refs": [" "]},
    ],
)
def test_recovery_boundary_validation_rejects_unbound_or_mistyped_proof(monkeypatch, invalid):
    from pydantic import ValidationError

    valid = _friday_recovery_receipt(
        monkeypatch,
        {
            "executed": ["safe-candidate-a", "safe-candidate-b"],
            "postconditions": dict(FRIDAY_RECOVERY_CHECKS),
        },
    ).model_dump()
    valid["proof_boundaries"]["recovery"].update(invalid)
    with pytest.raises(ValidationError, match="recovery"):
        ProofReceipt.model_validate(valid)
