"""A progressing slot cannot replace a closed, exactly delivered order cohort."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from superbowl_job import SuperBowlJob, validate_grant


@pytest.fixture
def job(tmp_path):
    worker = SuperBowlJob.__new__(SuperBowlJob)
    worker.out, worker.run_id = tmp_path, "week-superbowl-test"
    worker.manifest = {"source_sha": "a" * 40}
    root = tmp_path / "runner"
    root.mkdir()
    for mode in ("consumer", "kitchen"):
        (root / mode).mkdir()
        (root / mode / "drained.json").write_text(
            json.dumps({"run_id": worker.run_id, "complete": True})
        )
    (root / "slot.json").write_text(json.dumps({"run_id": worker.run_id, "state": "CREATED"}))
    final = {
        "run_id": worker.run_id,
        "orders": [{"order_id": "order", "event_id": "event"}],
        "checkout_events": [
            {"run_id": worker.run_id, "type": "process_start"},
            {
                "run_id": worker.run_id,
                "type": "checkout",
                "order_id": "order",
                "outcome": "COMMITTED",
            },
            {"run_id": worker.run_id, "type": "traffic_drained", "complete": True},
        ],
        "slot": {
            "slot_name": "orders_cdc",
            "plugin": "wal2json",
            "wal_status": "reserved",
            "active_pid": None,
            "confirmed_flush_lsn": "0/200",
        },
        "kitchen": {
            "run_id": worker.run_id,
            "kind": "kitchen",
            "receipts": [
                {"order_id": "order", "event_id": "event", "kitchen_receipt_id": "ticket"}
            ],
        },
    }
    path = root / "final-observation.json"
    path.write_text(json.dumps(final))
    return worker, path, final


def statuses(summary):
    return {check["id"]: check["status"] for check in summary["checks"]}


def test_slot_and_exact_kitchen_receipts_are_independent(job):
    worker, path, final = job
    outcome = {"decision": "AUTHORIZED", "execution": "COMPLETED"}
    assert statuses(worker.business_receipt(outcome))["kitchen"] == "PASS"
    final["kitchen"]["receipts"] = []
    path.write_text(json.dumps(final))
    assert statuses(worker.business_receipt(outcome))["kitchen"] == "FAIL"
    assert worker.business_receipt(outcome)["business_outcome"] == "NOT_VERIFIED"


def test_the_delivery_only_job_cannot_verify_the_compound_sunday(job):
    worker, _, _ = job
    summary = worker.business_receipt({"decision": "AUTHORIZED", "execution": "COMPLETED"})
    assert statuses(summary) == {
        "checkout": "PASS",
        "kitchen": "PASS",
        "slot": "PASS",
        "horizon": "NOT_OBSERVED",
        "reclaimed": "NOT_OBSERVED",
    }
    assert summary["business_outcome"] == "NOT_VERIFIED"


def test_missing_slot_cannot_be_hidden_by_successful_kitchen(job):
    worker, path, final = job
    final["slot"] = {"state": "UNAVAILABLE"}
    path.write_text(json.dumps(final))
    assert (
        worker.business_receipt({"decision": "AUTHORIZED", "execution": "COMPLETED"})[
            "business_outcome"
        ]
        == "NOT_VERIFIED"
    )


def test_cleanup_delivery_cannot_credit_an_unexecuted_agent_proposal(job):
    worker, _, _ = job
    assert (
        worker.business_receipt({"decision": "ESCALATED", "execution": "NOT_EXECUTED"})[
            "business_outcome"
        ]
        == "NOT_VERIFIED"
    )


def test_retirement_and_expired_scope_never_authorize_resume():
    grant = {
        "kind": "isolated-superbowl-authorization",
        "approved": True,
        "run_id": "week-superbowl-test",
        "source_sha": "a" * 40,
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "operations": ["resume_consumer"],
    }
    manifest = {
        "run_id": grant["run_id"],
        "source_sha": grant["source_sha"],
        "authorization": grant,
    }
    validate_grant(manifest)
    grant["operations"] = ["drop_slot"]
    with pytest.raises(ValueError):
        validate_grant(manifest)
