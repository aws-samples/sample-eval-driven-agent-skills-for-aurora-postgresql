"""Labelled controller fault injection using real S3, never the scenario runner.

These fixtures test controller lifecycle, not agent quality or live recovery.
``interrupt`` waits for an actual SIGTERM; optional self-stop targets this host.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import signal
import time
from pathlib import Path

import boto3
from controller_runtime import Journal, archive_evidence, lifecycle


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--case", choices=["success", "trial", "cleanup", "upload", "interrupt"], required=True
    )
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--instance-id", required=True)
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--stop-host", action="store_true")
    parser.add_argument(
        "--resume", action="store_true", help="Finalize a killed fixture without replay"
    )
    args = parser.parse_args()
    if args.resume:
        if not (args.directory / "controller-state.json").exists():
            raise RuntimeError("no interrupted fixture checkpoint")
    else:
        args.directory.mkdir(parents=True, exist_ok=False)
    session = boto3.Session(region_name=args.region)
    run = args.directory.name
    journal = Journal(session.client("s3"), args.bucket, "probe-" + run, run)
    if not args.resume:
        journal.adopt("standby-probe", {"fixture": "no scenario runner access"})
        journal.acquire("standby-probe")

    def interrupt(signum, frame):
        raise InterruptedError("injected actual SIGTERM")

    signal.signal(signal.SIGTERM, interrupt)

    def trial():
        if args.case == "trial":
            raise ConnectionError("injected trial response loss")
        if args.case == "interrupt":
            print("PROBE_READY_FOR_SIGTERM", flush=True)
            while True:
                time.sleep(1)
        return {"status": "PASS", "fixture": True}

    def cleanup():
        if args.case == "cleanup":
            raise ConnectionError("injected cleanup failure")
        return {"status": "COMPLETED", "standby_run_id": "standby-probe-finished"}

    def publish():
        if args.case == "upload":
            raise ConnectionError("injected receipt upload failure")
        payload = archive_evidence(args.directory)
        digest = hashlib.sha256(payload).hexdigest()
        return journal.publish(f"controller/probes/{run}/{digest}.tar.gz", payload)

    def stop():
        payload = (args.directory / "controller-state.json").read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        journal.publish(f"controller/probes/{run}/terminal-{digest}.json", payload)

    state = lifecycle(
        args.directory,
        trial=trial,
        cleanup=cleanup,
        publish=publish,
        release=journal.release,
        stop=stop,
        resume=args.resume,
    )
    lock, _ = journal.read()
    expected_phase = "PUBLICATION_FAILED" if args.case == "upload" else "STOP_REQUESTED"
    expected_lock = "HELD" if args.case in ("cleanup", "upload") else "RELEASED"
    expected_trial = "UNCERTAIN" if args.case in ("trial", "interrupt") else "PASS"
    expected_cleanup = "FAILED" if args.case == "cleanup" else "COMPLETED"
    passed = (
        state["phase"] == expected_phase
        and lock["state"] == expected_lock
        and state["trial"]["status"] == expected_trial
        and state["cleanup"]["status"] == expected_cleanup
    )
    receipt = {
        "fixture": True,
        "case": args.case,
        "passed": passed,
        "phase": state["phase"],
        "lock": lock["state"],
        "stop_host_requested": args.stop_host,
        "resumed": args.resume,
    }
    # The upload-failure fixture's state must still be externally inspectable.
    # This is a separate diagnostic receipt, never a fabricated successful upload.
    journal.publish(f"controller/probes/{run}/fixture-result.json", json.dumps(receipt).encode())
    if args.stop_host and passed and state["phase"] == "STOP_REQUESTED":
        session.client("ec2").stop_instances(InstanceIds=[args.instance_id])
    print(json.dumps(receipt), flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
