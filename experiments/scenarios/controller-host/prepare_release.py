"""Read-only verification of legacy batch ownership before issuing its release receipt.

The old comparison controller predates the lease protocol. This adapter requires
its process to have exited, its summary to be terminal, its later standby receipt
to match a fresh service read, and every frozen source file to retain its hash.
It never stops a process, repairs the environment, or forces a release.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from guard_clean_state import SERVICES, may_start


def release_reasons(marker, states, previous_batch, current_batch):
    """Require explicit owner release plus a fresh match to its standby receipt."""
    verdict = may_start(states, marker, current_batch)
    reasons = verdict["environment_reasons"] + verdict["previous_run_reasons"]
    if not marker:
        return reasons
    if marker.get("batch") != previous_batch:
        reasons.append("release is not from the expected previous batch")
    if marker.get("owner_process_exited") is not True or marker.get("batch_terminal") is not True:
        reasons.append("previous controller exit and terminal batch are not verified")
    try:
        finished = datetime.fromisoformat(marker["finished_at"])
        standby = datetime.fromisoformat(marker["standby_checked_at"])
        if not finished.tzinfo or not standby.tzinfo or standby <= finished:
            raise ValueError("standby must be observed after the batch finished")
    except (KeyError, TypeError, ValueError) as exc:
        reasons.append(f"release timestamps invalid: {exc}")
    if {s.get("service") for s in states} != set(SERVICES):
        reasons.append("standby does not identify both registered services")
    if not marker.get("standby_run_id") or any(
        s.get("run_id") != marker["standby_run_id"] for s in states
    ):
        reasons.append("live standby differs from the released standby run")
    return reasons


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    summary_path = args.batch / "summary.json"
    summary = json.loads(summary_path.read_text())
    if summary.get("status") not in ("PASS", "FAIL", "STOPPED"):
        print("WAITING: previous batch is not terminal")
        return 2
    ps = shutil.which("ps")
    if not ps:
        raise RuntimeError("cannot verify local controller process ownership")
    processes = subprocess.check_output([ps, "-axo", "pid=,args="], text=True)  # noqa: S603 - fixed read-only process listing
    # Exclude shell/tool orchestration wrappers whose text embeds a read command.
    active = [line for line in processes.splitlines() if "Python" in line or "python" in line]
    active = [
        line
        for line in active
        if " -c " not in line
        and " -lc " not in line
        and any(
            name in line
            for name in ("compare_live_midweek.py", "run_recovery_demo.py", "controller_job.py run")
        )
    ]
    if active:
        print("WAITING: an experiment controller process is still present")
        return 2
    freeze = json.loads((args.batch / "freeze.json").read_text())
    for name, expected in freeze["source_files"].items():
        if hashlib.sha256((args.source / name).read_bytes()).hexdigest() != expected:
            raise RuntimeError("previous batch frozen source changed: " + name)
    ready_path = args.batch.parent / "persistent-ready.json"
    ready = json.loads(ready_path.read_text())
    if ready.get("status") != "READY":
        raise RuntimeError("previous batch has no completed standby receipt")
    marker = {
        "batch": args.batch.name,
        "cleanup": "COMPLETED",
        "batch_terminal": True,
        "owner_process_exited": True,
        "finished_at": summary["finished_at"],
        "standby_checked_at": ready["checked_at"],
        "standby_run_id": ready["services"][0]["run_id"],
        "previous_summary_sha256": hashlib.sha256(summary_path.read_bytes()).hexdigest(),
        "standby_receipt_sha256": hashlib.sha256(ready_path.read_bytes()).hexdigest(),
        "verified_at": datetime.now(UTC).isoformat(),
        "previous_batch_result": summary["status"],
        "retained_failed_cycles": [c["number"] for c in summary["cycles"] if c["status"] != "PASS"],
        # An explicitly failed/stopped batch can leave unattempted cycles. Keep
        # them visible; process exit and later standby still have to be proved.
        "retained_incomplete_cycles": [
            {"number": c["number"], "status": c["status"]}
            for c in summary["cycles"]
            if c["status"] in ("PENDING", "RUNNING")
        ],
    }
    sys.path.insert(0, str(args.source))
    from remote_midweek import status

    states = status("legacy-release-fresh-read")
    reasons = release_reasons(marker, states, args.batch.name, "next-agent-recovery-demo")
    if reasons:
        raise RuntimeError("release refused: " + "; ".join(reasons))
    marker["fresh_states"] = states
    args.out.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.out.with_suffix(".tmp")
    temporary.write_text(json.dumps(marker, indent=2))
    temporary.replace(args.out)
    print(json.dumps({"release": "VERIFIED", "marker": str(args.out), "batch": args.batch.name}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
