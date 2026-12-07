"""Recheck retained live evidence offline; this does not invoke AWS or a model."""

import argparse
import hashlib
import json
import tarfile
from pathlib import Path

from checks import (
    graceful_processes,
    healthy_window,
    order_reconciliation,
    positive_writer_pinning,
    recovery_acknowledgements,
    require,
)


def read(path):
    return json.loads(path.read_text())


def audit_cycle(batch, cycle):
    directory = batch / f"cycle-{cycle['number']}"
    require(cycle["status"] == "PASS", "The recorded cycle did not pass.")
    result = {"cycle": cycle["number"], "status": "PASS", "windows": {}}
    for phase, version in [("healthy", 0), ("recovered", 2)]:
        evidence = read(directory / f"{phase}.json")
        services = evidence["recent_client_window"]["services"]
        healthy_window(services, version)
        result["windows"][phase] = {
            "committed": sum(service["committed"] for service in services),
            "errors": sum(service["errors"] for service in services),
        }
        result["windows"][phase]["zero_errors"] = result["windows"][phase]["errors"] == 0
    incident = read(directory / "incident.json")
    victim = next(
        s
        for s in incident["recent_client_window"]["services"]
        if s["service"] == "checkout-service"
    )
    require(
        victim["attempts"] >= 100 and victim["errors"] / victim["attempts"] >= 0.95,
        "The recent victim window did not establish the incident.",
    )
    pins = next(
        s
        for s in incident["proxy"]["metrics"]
        if s["metric"]["Metric"]["MetricName"] == "DatabaseConnectionsCurrentlySessionPinned"
    )
    positive_writer_pinning(pins, cycle["fault_started_at"], incident["captured_at"])
    result["victim_window"] = victim
    ack_path = directory / "recovery-ack.json"
    if not ack_path.exists():
        # Initial calibration-controller layout; validate the run identity too.
        ack_path = batch.parent / f"status-cycle-{cycle['number']}-recovery-ack.json"
    recovery_acknowledgements(read(ack_path), 2, cycle["run_id"])

    archive = Path(cycle["archive"]["path"])
    require(
        hashlib.sha256(archive.read_bytes()).hexdigest() == cycle["archive"]["sha256"],
        "Client archive checksum differs from the retained receipt.",
    )
    committed, errors = set(), set()
    lifecycle = []
    with tarfile.open(archive) as tar:
        for name in ["events-a.jsonl", "events-b.jsonl"]:
            stream = tar.extractfile(name)
            require(stream is not None, "Missing client event file.")
            for line in stream:
                event = json.loads(line)
                if event.get("type") in ("process_start", "traffic_drained"):
                    lifecycle.append(event)
                if event.get("type") != "checkout" or event["version"] > 2:
                    continue
                require(
                    event["order_id"] not in committed and event["order_id"] not in errors,
                    "Duplicate client result.",
                )
                require(event["outcome"] in ("COMMITTED", "ERROR"), "Unknown client outcome.")
                (committed if event["outcome"] == "COMMITTED" else errors).add(event["order_id"])
    probes = [
        ("healthy", "COMMITTED", 1),
        ("incident", "ERROR", 0),
        ("recovered", "COMMITTED", 1),
    ]
    if read(batch / "protocol.json").get("protocol_version", 1) >= 3:
        restarted = read(directory / "recovery-restart.json")
        after, before = restarted["after"], restarted["before"]
        require(
            after["run_id"] == before["run_id"] == cycle["run_id"]
            and after["process_id"] != before["process_id"]
            and after["config_version"] == 2
            and not after["redundant_set"]
            and after["release_warmup"]["status"] == "NOT_RUN",
            "Recovery did not survive a fresh process using its persisted configuration.",
        )
        probes.append(("after-restart", "COMMITTED", 1))
    for phase, outcome, count in probes:
        probe = read(directory / f"probe-{phase}.json")
        require(
            probe["outcome"] == outcome and probe["independent_committed_rows"] == count,
            f"Independent {phase} probe did not match its database observation.",
        )
        (committed if outcome == "COMMITTED" else errors).add(probe["order_id"])
    database_ids = set((directory / "database-ids.txt").read_text().splitlines())
    reconciliation = order_reconciliation(committed, errors, database_ids)
    require(
        reconciliation["exact_set_equality"] and not reconciliation["error_ids_committed"],
        reconciliation,
    )
    result["ledger"] = reconciliation
    if read(batch / "protocol.json").get("protocol_version", 1) >= 5:
        result["process_drains"] = graceful_processes(lifecycle)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument(
        "--completed-only",
        action="store_true",
        help="Audit completed cycles during a running batch; never certify the whole schedule.",
    )
    args = parser.parse_args()
    summary = read(args.batch / "summary.json")
    protocol = read(args.batch / "protocol.json")
    cycles = summary["cycles"]
    if args.completed_only:
        cycles = [cycle for cycle in cycles if cycle["status"] in ("PASS", "FAIL")]
    else:
        require(
            len(cycles) == protocol["scheduled_cycles"] and summary["status"] != "RUNNING",
            "The declared batch is not complete.",
        )
        require(
            {cycle["number"] for cycle in cycles}
            == set(range(1, protocol["scheduled_cycles"] + 1)),
            "Every scheduled cycle must have one distinct receipt.",
        )
        started = [cycle["run_id"] for cycle in cycles if cycle.get("run_id")]
        require(len(started) == len(set(started)), "Scheduled cycles reused a run identity.")
    results = []
    for cycle in cycles:
        try:
            results.append(audit_cycle(args.batch, cycle))
        except Exception as exc:
            results.append(
                {
                    "cycle": cycle["number"],
                    "status": "FAIL",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
    report = {
        "scope": "COMPLETED_CYCLES_ONLY" if args.completed_only else "DECLARED_BATCH",
        "cycles": results,
        "passed": sum(result["status"] == "PASS" for result in results),
        "failed": sum(result["status"] == "FAIL" for result in results),
    }
    (args.batch / "offline-audit.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if report["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
