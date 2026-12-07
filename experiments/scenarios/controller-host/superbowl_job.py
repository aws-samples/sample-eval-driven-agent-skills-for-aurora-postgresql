"""One schema-paused stream recovery with exact independent kitchen receipts."""

from __future__ import annotations

import argparse
import base64
import json
import shlex
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from controller_runtime import OwnershipError, atomic_json, lifecycle
from friday_job import ROOT, WEEK, FridayJob


def validate_grant(manifest):
    grant = manifest.get("authorization", {})
    expires = datetime.fromisoformat(grant.get("expires_at", ""))
    if (
        grant.get("kind") != "isolated-superbowl-authorization"
        or grant.get("approved") is not True
        or grant.get("run_id") != manifest["run_id"]
        or grant.get("source_sha") != manifest["source_sha"]
        or grant.get("operations") != ["resume_consumer"]
        or expires.tzinfo is None
        or expires <= datetime.now(UTC)
    ):
        raise ValueError("No exact current operator grant for this stream recovery.")


class SuperBowlJob(FridayJob):
    RUN_PATTERN = r"week-superbowl-[a-zA-Z0-9-]+"
    SCENARIO = "superbowl"

    def trial(self):
        from execute_proposal import freeze_outcome

        validate_grant(self.manifest)
        self.install_runtime()
        self.write_agent_config()
        self.persistent.pause()
        self.workload.stop("superbowl-prior-midweek-drain")
        self.call("initialize")
        self.call("initialize-stream")
        self.call("start-stream")
        self.call("start-traffic")
        time.sleep(25)
        healthy = self.retain_observation("healthy")
        if (
            healthy["checkout"].get("committed", 0) < 1
            or healthy["checkout"].get("failed", 0)
            or healthy["kitchen_ledger"]["count"] < 1
        ):
            raise RuntimeError("Super Bowl did not establish actual checkout and kitchen delivery.")
        self.call("fault-stream")
        time.sleep(15)
        incident = self.retain_observation("incident")
        if (
            incident["consumer"]["state"]["state"] != "SCHEMA_MISMATCH"
            or incident["order_count"] <= incident["kitchen_ledger"]["count"]
        ):
            raise RuntimeError("The schema pause did not produce a measured kitchen delivery gap.")
        agent_dir = self.out / "actual-superbowl-agent"
        with (self.out / "agent-console.txt").open("w") as console:
            completed = subprocess.run(  # noqa: S603 - one fixed published investigator
                [
                    sys.executable,
                    str(WEEK / "investigate_week.py"),
                    "--config",
                    str(self.agent_config),
                    "--out",
                    str(agent_dir),
                ],
                stdout=console,
                stderr=subprocess.STDOUT,
                check=False,
                timeout=280,
            )
        report = json.loads((agent_dir / "report.json").read_text())
        if completed.returncode or report["status"] != "COMPLETED":
            raise RuntimeError("The investigator did not complete; no action will be substituted.")
        path = agent_dir / "proposal.json"
        proposal = json.loads(path.read_text()) if path.exists() else None
        outcome = {
            "run_id": self.run_id,
            "decision": "REFUSED"
            if proposal is None and (agent_dir / "proposal-attempt.json").exists()
            else "NO_ACTION",
            "execution": "NOT_EXECUTED",
        }
        if proposal and proposal.get("action") == "resume_consumer":
            validate_grant(self.manifest)
            if proposal.get("run_id") != self.run_id:
                raise ValueError("The proposal belongs to another run.")
            encoded = base64.b64encode(
                json.dumps({"action": proposal["action"], "binding": proposal["binding"]}).encode()
            ).decode()
            target = f"/opt/dat432-week/runs/{self.run_id}/proposed-resume.json"
            code = f"import base64,pathlib; pathlib.Path({target!r}).open('xb').write(base64.b64decode({encoded!r}))"
            self.remote.execute(
                [self.runner_python + " -c " + shlex.quote(code)], "superbowl-stage-proposal"
            )
            result = self.call("resume-stream", extra=("--proposal", target))
            if (
                result["status"] == "DISPATCHED"
                and result.get("response", {}).get("status") == "RESUMED"
            ):
                outcome.update(decision="AUTHORIZED", execution="COMPLETED")
            elif result["status"] == "ESCALATED":
                outcome.update(decision="REFUSED")
            else:
                outcome.update(decision="AUTHORIZED", execution="UNCERTAIN")
        elif proposal:
            outcome["decision"] = "ESCALATED" if proposal.get("action") == "escalate" else "REFUSED"
        freeze_outcome(outcome, self.out / "execution-outcome.json")
        if outcome["execution"] == "COMPLETED":
            before = self.retain_observation("recovery-window-start")
            time.sleep(20)
            after = self.retain_observation("recovery-window-end")
            if after["checkout"].get("committed", 0) <= before["checkout"].get(
                "committed", 0
            ) or after["checkout"].get("failed") != before["checkout"].get("failed"):
                raise RuntimeError("Checkout did not continue after consumer recovery.")
        self.call("stop-traffic", timeout=120)
        deadline = time.monotonic() + 120
        while True:
            observed = self.retain_observation("closed-delivery")
            if outcome["execution"] != "COMPLETED" or (
                observed["order_count"]
                == observed["delivery_queue_ledger"]["count"]
                == observed["kitchen_ledger"]["count"]
            ):
                break
            if time.monotonic() > deadline:
                raise TimeoutError(
                    "The closed order cohort did not reach the kitchen by the deadline."
                )
            time.sleep(2)
        atomic_json(self.out / "slot-before-cleanup.json", observed["slot"])
        self.call("drain", timeout=180)
        self.archive_runner()
        result = self.business_receipt(outcome)
        return {
            "status": "PASS" if result["business_outcome"] == "VERIFIED" else "NOT_VERIFIED",
            "summary": result,
        }

    def business_receipt(self, outcome):
        sys.path.insert(0, str(ROOT / "backend"))
        from workshop_backend.week_evidence import RunReceipt, summarize

        final = json.loads((self.out / "runner/final-observation.json").read_text())
        kitchen = final.get("kitchen") or {}
        if kitchen.get("run_id") != self.run_id or kitchen.get("kind") != "kitchen":
            raise RuntimeError("Independent kitchen receipts are missing or belong to another run.")
        for mode in ("consumer", "kitchen"):
            drained = json.loads((self.out / f"runner/{mode}/drained.json").read_text())
            if drained.get("run_id") != self.run_id or drained.get("complete") is not True:
                raise RuntimeError("A delivery process did not finish draining.")
        marker = json.loads((self.out / "runner/slot.json").read_text())
        slot = final.get("slot") or {}
        preserved = (
            marker.get("run_id") == self.run_id
            and marker.get("state") == "CREATED"
            and slot.get("slot_name") == "orders_cdc"
            and slot.get("plugin") == "wal2json"
            and slot.get("active_pid") is None
            and slot.get("wal_status") != "lost"
            and bool(slot.get("confirmed_flush_lsn"))
        )
        receipt = RunReceipt.model_validate(
            {
                "schema_version": 2,
                "scenario": "superbowl",
                "run_id": self.run_id,
                "source_sha": self.manifest["source_sha"],
                "evidence_kind": "live",
                "completed_at": datetime.now(UTC).isoformat(),
                **{key: outcome[key] for key in ("decision", "execution")},
                "slot_preserved": preserved,
                "checkout": self.closed_checkout(final),
                "kitchen": {
                    "run_id": self.run_id,
                    "orders": final["orders"],
                    "acknowledgements": kitchen["receipts"],
                },
            }
        )
        result = summarize(receipt)
        atomic_json(self.out / "superbowl-ui-receipt.json", receipt.model_dump())
        atomic_json(self.out / "business-proof.json", result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "run", "finalize"])
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    job = SuperBowlJob(json.loads(args.manifest.read_text()))
    if args.action == "prepare":
        print(json.dumps(job.prepare()))
        return 0
    if args.action == "run":
        if job.manifest.get("release_type") != "published":
            raise ValueError("Only a published release can start this workload.")
        validate_grant(job.manifest)
        job.acquire()
    else:
        try:
            job.journal.assert_owner()
        except OwnershipError:
            if not (job.job / "ownership.json").exists():
                return 0

    def interrupted(*_):
        raise InterruptedError("Super Bowl controller interrupted.")

    signal.signal(signal.SIGTERM, interrupted)
    result = lifecycle(
        job.out,
        trial=job.trial,
        cleanup=job.cleanup,
        publish=job.publish,
        release=job.release,
        stop=job.stop,
        resume=args.action == "finalize",
    )
    print(json.dumps(result, default=str))
    return (
        0 if result["phase"] == "STOP_REQUESTED" and result["trial"].get("status") == "PASS" else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
