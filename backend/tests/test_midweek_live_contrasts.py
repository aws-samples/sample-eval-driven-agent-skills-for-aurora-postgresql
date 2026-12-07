"""Reject false recovery claims at the client, owner and durable-order boundaries."""

import copy
import runpy
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "research/live-midweek-contrasts/audit_contrast.py"
audit = runpy.run_path(str(SOURCE))["audit"]


def evidence(case="pool_sizing"):
    events = []
    ids = []

    def add(kind, phase="healthy", process="original", **fields):
        row = {
            "type": kind,
            "phase": phase,
            "process_id": process,
            "run_id": "one-run",
            "timestamp": "2026-09-16T12:00:00+00:00",
            **fields,
        }
        events.append(row)

    add("process_start", generation=0, pool_size=8, cancellation_bug=False)
    add(
        "config_ack",
        generation=1,
        pool_size=1 if case == "pool_sizing" else 8,
        cancellation_bug=case == "connection_leak",
    )
    add("config_ack", phase="recovering", generation=2, pool_size=8, cancellation_bug=False)
    for phase in ("healthy", "incident", "recovered", "after_restart"):
        process = "restarted" if phase == "after_restart" else "original"
        if phase == "after_restart":
            add("process_start", phase, process, generation=2, pool_size=8, cancellation_bug=False)
        add("phase_start", phase, process)
        for index in range(80):
            failed = phase == "incident" and (case == "connection_leak" or index < 40)
            order = f"{phase}-{index}"
            add(
                "checkout",
                phase,
                process,
                order_id=order,
                generation=0 if phase == "healthy" else 1 if phase == "incident" else 2,
                outcome="ERROR" if failed else "COMMITTED",
                failure_stage="HIKARI_ACQUISITION" if failed else None,
                acquire_ms=2000 if failed else 0,
                finished_at="2026-09-16T12:00:00+00:00",
            )
            if not failed:
                ids.append(order)
        add("phase_finished", phase, process)
    add(
        "pool_sample",
        "incident",
        pool_active=1 if case == "pool_sizing" else 8,
        pool_idle=0,
        pool_waiting=4,
    )
    if case == "connection_leak":
        for index in range(8):
            add("lease_borrowed", "injecting", request_id=f"before-{index}")
            add("request_cancelled", "injecting", request_id=f"before-{index}")
            add("lease_borrowed", "recovering", request_id=f"after-{index}")
            add("request_cancelled", "recovering", request_id=f"after-{index}")
            add("lease_returned", "recovering", request_id=f"after-{index}")
            add(
                "checkout",
                "eviction_only",
                order_id=f"evict-{index}",
                outcome="ERROR",
                failure_stage="HIKARI_ACQUISITION",
                acquire_ms=2000,
                generation=1,
                finished_at="2026-09-16T12:00:00+00:00",
            )
        add("owner_released_handles", "recovering", count=8)
    for process in ("original", "restarted"):
        add("traffic_drained", process=process, complete=True)
    observations = [
        {
            "captured_at": "2026-09-16T12:00:00+00:00",
            "capacity": [{"sessions": 30, "max_connections": 844}],
        }
    ]
    return events, ids, observations


@pytest.mark.parametrize("case", ["pool_sizing", "connection_leak"])
def test_complete_client_owner_restart_and_database_evidence_passes(case):
    assert audit(case, *evidence(case))["status"] == "PASS"


@pytest.mark.parametrize("defect", ["missing_order", "extra_order", "error_committed", "duplicate"])
def test_durable_order_mismatch_cannot_pass(defect):
    events, ids, observations = evidence()
    if defect == "missing_order":
        ids.pop()
    elif defect == "extra_order":
        ids.append("unobserved-order")
    elif defect == "error_committed":
        ids.append("incident-0")
    else:
        ids.append(ids[0])
    with pytest.raises(ValueError):
        audit("pool_sizing", events, ids, observations)


@pytest.mark.parametrize("defect", ["missing", "incomplete", "late_receipt", "same_process"])
def test_incomplete_drain_or_fake_restart_cannot_pass(defect):
    events, ids, observations = evidence()
    if defect == "missing":
        events.pop()
    elif defect == "incomplete":
        events[-1]["complete"] = False
    elif defect == "late_receipt":
        next(e for e in events if e["type"] == "checkout")["finished_at"] = (
            "2026-09-16T12:00:01+00:00"
        )
    else:
        for row in events:
            row["process_id"] = "original"
    with pytest.raises(ValueError):
        audit("pool_sizing", events, ids, observations)


@pytest.mark.parametrize(
    "defect", ["database_timeout", "missing_queue", "changed_restart_config", "duplicate_receipt"]
)
def test_wrong_cause_or_incomplete_evidence_cannot_pass(defect):
    events, ids, observations = evidence()
    if defect == "database_timeout":
        next(e for e in events if e.get("outcome") == "ERROR")["failure_stage"] = "DATABASE"
    elif defect == "missing_queue":
        next(e for e in events if e["type"] == "pool_sample")["pool_waiting"] = 0
    elif defect == "changed_restart_config":
        [e for e in events if e["type"] == "process_start"][1]["pool_size"] = 1
    else:
        events.append(copy.deepcopy(next(e for e in events if e["type"] == "checkout")))
    with pytest.raises(ValueError):
        audit("pool_sizing", events, ids, observations)


@pytest.mark.parametrize("defect", ["missing_owner", "still_leaking", "missing_counterfactual"])
def test_leak_recovery_requires_owner_release_and_corrected_path(defect):
    events, ids, observations = evidence("connection_leak")
    if defect == "missing_owner":
        events = [e for e in events if e["type"] != "owner_released_handles"]
    elif defect == "still_leaking":
        events.remove(next(e for e in events if e["type"] == "lease_returned"))
    else:
        events = [e for e in events if e["phase"] != "eviction_only"]
    with pytest.raises(ValueError):
        audit("connection_leak", events, ids, observations)


@pytest.mark.parametrize("defect", ["missing", "stale", "no_headroom"])
def test_missing_or_contradictory_capacity_evidence_cannot_pass(defect):
    events, ids, observations = evidence()
    if defect == "missing":
        observations = []
    elif defect == "stale":
        observations[0]["captured_at"] = "2026-09-15T12:00:00+00:00"
    else:
        observations[0]["capacity"][0]["sessions"] = 800
    with pytest.raises(ValueError):
        audit("pool_sizing", events, ids, observations)
