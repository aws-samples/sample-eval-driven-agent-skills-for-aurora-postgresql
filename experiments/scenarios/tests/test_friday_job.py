"""Friday proof cannot borrow a cleanup checkpoint or conceal an external payment."""

import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from controller_job import verify_manifest
from friday_job import FridayJob, validate_artifacts, validate_grant
from test_controller_job import manifest


def test_only_friday_subclass_accepts_friday_identity(tmp_path):
    record = manifest(tmp_path)
    record["run_id"] = record["authorization"]["run_id"] = "week-friday-test"
    with pytest.raises(ValueError, match="run identity"):
        verify_manifest(record)
    verify_manifest(record, run_pattern=FridayJob.RUN_PATTERN)


def grant():
    return {
        "run_id": "week-friday-test",
        "source_sha": "a" * 40,
        "authorization": {
            "kind": "isolated-friday-authorization",
            "approved": True,
            "run_id": "week-friday-test",
            "source_sha": "a" * 40,
            "operations": ["checkpoint"],
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("approved", "true"),
        ("run_id", "other"),
        ("source_sha", "b" * 40),
        ("operations", ["terminate"]),
        ("expires_at", "2020-01-01T00:00:00+00:00"),
        ("expires_at", "2099-01-01T00:00:00"),
    ],
)
def test_exact_current_operator_grant_required(field, value):
    record = grant()
    validate_grant(record)
    record["authorization"][field] = value
    with pytest.raises(ValueError):
        validate_grant(record)


def test_artifacts_require_matching_bucket_source_digest_and_architecture():
    record = {
        "bucket": "owned",
        "source_sha": "a" * 40,
        "source_bundle": {
            "bucket": "owned",
            "sha256": "b" * 64,
            "key": f"controller/releases/{'a' * 40}/source-{'b' * 64}.tar.gz",
        },
        "week_bundle": {
            "bucket": "owned",
            "sha256": "c" * 64,
            "architecture": "aarch64",
            "key": f"controller/dependencies/arm64-{'c' * 64}/runtime.tar.gz",
        },
    }
    validate_artifacts(record)
    for bundle, field, value in [
        ("source_bundle", "key", "other-source.tar.gz"),
        ("source_bundle", "bucket", "other"),
        ("week_bundle", "sha256", "../escape"),
        ("week_bundle", "architecture", "x86_64"),
    ]:
        changed = deepcopy(record)
        changed[bundle][field] = value
        with pytest.raises(ValueError):
            validate_artifacts(changed)


@pytest.fixture
def job(tmp_path):
    worker = FridayJob.__new__(FridayJob)
    worker.out, worker.run_id, worker.manifest = tmp_path, "week-friday-test", grant()
    obligation = {
        "merchant_id": "m",
        "period_id": "p",
        "chunk_id": "c",
        "amount_minor": 12500,
        "currency": "USD",
    }
    final = {
        "run_id": worker.run_id,
        "checkout_events": [
            {"type": "process_start", "run_id": worker.run_id},
            {
                "type": "checkout",
                "run_id": worker.run_id,
                "order_id": "order",
                "outcome": "COMMITTED",
            },
            {"type": "traffic_drained", "run_id": worker.run_id, "complete": True},
        ],
        "orders": [{"order_id": "order"}],
        "obligations": [obligation],
        "completions": [
            {**obligation, "checkpoint_id": "checkpoint-1", "provider_receipt_id": "paid-once"}
        ],
        "provider": {
            "run_id": worker.run_id,
            "kind": "test_provider",
            "receipts": [{**obligation, "status": "paid", "provider_receipt_id": "paid-once"}],
        },
    }
    (tmp_path / "runner").mkdir()
    path = tmp_path / "runner/final-observation.json"
    path.write_text(json.dumps(final))
    return worker, path, final


def outcome(completed=True):
    return {
        "decision": "AUTHORIZED" if completed else "ESCALATED",
        "execution": "COMPLETED" if completed else "NOT_EXECUTED",
        "checkpoint_committed": completed,
    }


def test_cleanup_payment_and_checkout_cannot_turn_no_action_into_recovery(job):
    worker, _, _ = job
    assert worker.business_receipt(outcome())["business_outcome"] == "VERIFIED"
    assert worker.business_receipt(outcome(False))["business_outcome"] == "NOT_VERIFIED"


def test_second_provider_effect_fails_business_proof(job):
    worker, path, final = job
    final["provider"]["receipts"].append(
        {**final["provider"]["receipts"][0], "provider_receipt_id": "paid-twice"}
    )
    path.write_text(json.dumps(final))
    assert worker.business_receipt(outcome())["business_outcome"] == "NOT_VERIFIED"


@pytest.mark.parametrize("change", ["incomplete", "extra_process", "wrong_provider", "unavailable"])
def test_incomplete_or_cross_run_evidence_cannot_prove_recovery(job, change):
    worker, path, final = job
    if change == "incomplete":
        final["checkout_events"][-1]["complete"] = False
    elif change == "extra_process":
        final["checkout_events"].insert(1, final["checkout_events"][0])
    elif change == "wrong_provider":
        final["provider"]["run_id"] = "other-run"
    else:
        final["provider"] = None
    path.write_text(json.dumps(final))
    with pytest.raises(RuntimeError):
        worker.business_receipt(outcome())


def test_constructed_job_preserves_lifecycle_callbacks(tmp_path, monkeypatch):
    from controller_job import RecoveryJob
    from friday_job import ROOT, WEEK

    def initialize(worker, record):
        worker.run_id = record["run_id"]
        worker.job = tmp_path

    monkeypatch.setattr(RecoveryJob, "__init__", initialize)
    record = grant()
    record.update(
        bucket="owned",
        files={str(path.relative_to(ROOT)): "digest" for path in WEEK.iterdir() if path.is_file()},
        source_bundle={
            "bucket": "owned",
            "sha256": "b" * 64,
            "key": f"controller/releases/{'a' * 40}/source-{'b' * 64}.tar.gz",
        },
        week_bundle={
            "bucket": "owned",
            "sha256": "c" * 64,
            "architecture": "aarch64",
            "key": f"controller/dependencies/arm64-{'c' * 64}/runtime.tar.gz",
        },
    )
    job = FridayJob(record)
    for name in ("trial", "cleanup", "publish", "release", "stop"):
        assert callable(getattr(job, name)), f"Configuration shadowed lifecycle callback: {name}"
    assert job.runner_release.endswith(record["source_sha"])
