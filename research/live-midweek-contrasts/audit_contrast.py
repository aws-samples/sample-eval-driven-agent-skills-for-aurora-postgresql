"""Fail closed on incomplete application, recovery and durable-order evidence."""

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def audit(case, events, database_ids, database_observations):
    require(case in {"pool_sizing", "connection_leak"}, "Unknown case.")
    starts = [e for e in events if e["type"] == "process_start"]
    require(len(starts) == 2, "Require the original and restarted process.")
    processes = {e["process_id"] for e in starts}
    require(len(processes) == 2, "Restart did not create a new process.")
    require(len({e["run_id"] for e in events}) == 1, "Mixed run evidence.")
    require(
        starts[0]["generation"] == 0
        and starts[0]["pool_size"] == 8
        and starts[0]["cancellation_bug"] is False,
        "Initial process did not load the healthy configuration.",
    )
    require(
        starts[1]["generation"] == 2
        and starts[1]["pool_size"] == 8
        and starts[1]["cancellation_bug"] is False,
        "Restart did not load persisted recovery configuration.",
    )
    drains = [e for e in events if e["type"] == "traffic_drained"]
    require(
        len(drains) == 2
        and {e["process_id"] for e in drains} == processes
        and all(e["complete"] is True for e in drains),
        "Every process needs a completed drain receipt.",
    )
    drain_times = {e["process_id"]: timestamp(e["timestamp"]) for e in drains}
    checkouts = [e for e in events if e["type"] == "checkout"]
    require(
        all(
            e["process_id"] in drain_times
            and timestamp(e["finished_at"]) <= drain_times[e["process_id"]]
            for e in checkouts
        ),
        "A client receipt finished after the drain.",
    )
    require(
        len({e["order_id"] for e in checkouts}) == len(checkouts), "Duplicate client order IDs."
    )
    require(
        all(e["outcome"] in {"COMMITTED", "ERROR"} for e in checkouts),
        "Unknown or incomplete client outcome.",
    )
    committed = {e["order_id"] for e in checkouts if e["outcome"] == "COMMITTED"}
    errors = {e["order_id"] for e in checkouts if e["outcome"] == "ERROR"}
    require(len(database_ids) == len(set(database_ids)), "Duplicate database order IDs.")
    require(not errors.intersection(database_ids), "An ERROR order actually committed.")
    require(committed == set(database_ids), "Client and independent database IDs differ.")
    require(not any(e["type"] == "sampling_error" for e in events), "Application sampling failed.")
    phases = {}
    for phase in ("healthy", "incident", "recovered", "after_restart"):
        selected = [e for e in checkouts if e["phase"] == phase]
        require(len(selected) == 80, f"Incomplete {phase} request set.")
        require(
            all(
                e["generation"] == (0 if phase == "healthy" else 1 if phase == "incident" else 2)
                and e["process_id"] == starts[1 if phase == "after_restart" else 0]["process_id"]
                for e in selected
            ),
            f"Wrong generation or process in {phase}.",
        )
        counts = Counter(e["outcome"] for e in selected)
        if phase != "incident":
            require(counts["COMMITTED"] == 80, f"{phase} did not recover every checkout.")
        else:
            require(
                counts["ERROR"] >= 30 if case == "pool_sizing" else counts["ERROR"] == 80,
                "The prescribed incident did not reproduce.",
            )
            failed = [e for e in selected if e["outcome"] == "ERROR"]
            require(
                all(
                    e["failure_stage"] == "HIKARI_ACQUISITION" and e["acquire_ms"] >= 1800
                    for e in failed
                ),
                "Errors did not occur at the prescribed local acquisition boundary.",
            )
        phases[phase] = {
            "attempts": len(selected),
            "committed": counts["COMMITTED"],
            "errors": counts["ERROR"],
        }
    expected_phases = set(phases) | ({"eviction_only"} if case == "connection_leak" else set())
    require({e["phase"] for e in checkouts} == expected_phases, "Unexpected checkout phase.")
    incident_samples = [
        e for e in events if e["type"] == "pool_sample" and e["phase"] == "incident"
    ]
    require(
        any(
            e["pool_waiting"] > 0
            and e["pool_idle"] == 0
            and e["pool_active"] == (1 if case == "pool_sizing" else 8)
            for e in incident_samples
        ),
        "No observed application-pool queue at the expected size.",
    )
    acknowledgements = [e for e in events if e["type"] == "config_ack"]
    require(
        [e["generation"] for e in acknowledgements] == [1, 2],
        "Missing fault/recovery configuration acknowledgement.",
    )
    require(
        acknowledgements[0]["pool_size"] == (1 if case == "pool_sizing" else 8)
        and acknowledgements[0]["cancellation_bug"] == (case == "connection_leak"),
        "Fault acknowledgement differs from the declared case.",
    )
    require(
        acknowledgements[1]["pool_size"] == 8 and acknowledgements[1]["cancellation_bug"] is False,
        "Recovery acknowledgement is incorrect.",
    )
    recovery_start = next(
        e for e in events if e["type"] == "phase_start" and e["phase"] == "recovered"
    )
    require(
        timestamp(acknowledgements[1]["timestamp"]) <= timestamp(recovery_start["timestamp"]),
        "Recovery was measured before configuration acknowledgement.",
    )
    boundaries = [
        e
        for e in events
        if e["phase"] == "incident" and e["type"] in {"phase_start", "phase_finished"}
    ]
    require(
        [e["type"] for e in boundaries] == ["phase_start", "phase_finished"],
        "Incident measurement boundaries are incomplete.",
    )
    capacity_samples = [
        item
        for item in database_observations
        if timestamp(boundaries[0]["timestamp"])
        <= timestamp(item["captured_at"])
        <= timestamp(boundaries[1]["timestamp"])
        and item.get("capacity")
    ]
    require(capacity_samples, "No independent database capacity observation during the incident.")
    require(
        all(
            sample["sessions"] < 0.8 * sample["max_connections"]
            for item in capacity_samples
            for sample in item["capacity"]
        ),
        "The database connection count lacks the declared headroom.",
    )
    if case == "connection_leak":
        eviction = [e for e in checkouts if e["phase"] == "eviction_only"]
        require(
            len(eviction) == 8
            and all(
                e["outcome"] == "ERROR" and e["failure_stage"] == "HIKARI_ACQUISITION"
                for e in eviction
            ),
            "Eviction-only counterfactual is missing or recovered.",
        )
        before = [e for e in events if e["type"] == "lease_borrowed" and e["phase"] == "injecting"]
        returns_before = [
            e for e in events if e["type"] == "lease_returned" and e["phase"] == "injecting"
        ]
        cancelled_before = {
            e["request_id"]
            for e in events
            if e["type"] == "request_cancelled" and e["phase"] == "injecting"
        }
        require(
            len(before) == 8
            and {e["request_id"] for e in before} == cancelled_before
            and not returns_before,
            "Finished requests with abandoned leases were not observed.",
        )
        owner = [e for e in events if e["type"] == "owner_released_handles"]
        require(
            len(owner) == 1
            and owner[0]["count"] == 8
            and timestamp(acknowledgements[1]["timestamp"])
            <= timestamp(owner[0]["timestamp"])
            <= timestamp(recovery_start["timestamp"]),
            "Owner release must follow the persisted correction and precede recovery.",
        )
        borrowed_after = {
            e["request_id"]
            for e in events
            if e["type"] == "lease_borrowed" and e["phase"] == "recovering"
        }
        returned_after = {
            e["request_id"]
            for e in events
            if e["type"] == "lease_returned" and e["phase"] == "recovering"
        }
        require(
            len(borrowed_after) == 8 and borrowed_after == returned_after,
            "Corrected cancellations still leave an outstanding lease.",
        )
        phases["eviction_only"] = {"attempts": 8, "committed": 0, "errors": 8}
    return {
        "status": "PASS",
        "case": case,
        "phases": phases,
        "committed_ids_reconciled": len(committed),
        "error_ids_absent": len(errors),
        "completed_process_drains": len(drains),
        "incident_database_capacity_samples": len(capacity_samples),
        "skill_effect": "NOT_RUN",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    args = parser.parse_args()
    trial = json.loads((args.trial / "trial.json").read_text())
    events = [json.loads(line) for line in (args.trial / "events.jsonl").read_text().splitlines()]
    database_ids = json.loads((args.trial / "database-order-ids.json").read_text())
    observations = json.loads((args.trial / "database-observations.json").read_text())
    result = audit(trial["case"], events, database_ids, observations)
    (args.trial / "audit.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
