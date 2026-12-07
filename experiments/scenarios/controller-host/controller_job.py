"""One supervised, authorized, agent-selected recovery on the isolated Midweek target.

Run under systemd with ``finalize`` as ExecStopPost. Finalization never reinvokes
the agent. The operator creates the manifest after the previous owner has finished.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from botocore.config import Config
from controller_runtime import Journal, OwnershipError, archive_evidence, atomic_json, lifecycle
from guard_clean_state import may_start, state_reasons
from recovery_authorization import SERVICES, authorize
from runner_lease import command as lease_command

ROOT = Path(__file__).resolve().parents[3]
LIVE = ROOT / "experiments/scenarios/live-midweek"


def verify_manifest(manifest: dict, *, run_pattern: str = r"recovery-[a-zA-Z0-9-]+") -> None:
    """Reject unintended paths, source drift and absent operator target scope."""
    if not re.fullmatch(run_pattern, manifest.get("run_id", "")):
        raise ValueError("invalid run identity")
    if not re.fullmatch(r"[0-9a-f]{40}", manifest.get("source_sha", "")):
        raise ValueError("manifest needs a full published source revision")
    if not manifest.get("files"):
        raise ValueError("manifest has no frozen source files")
    required = {
        str(path.relative_to(ROOT))
        for directory in (LIVE, Path(__file__).resolve().parent)
        for path in directory.rglob("*")
        if path.is_file() and path.suffix in (".py", ".java", ".json", ".md")
    }
    if not required.issubset(manifest["files"]):
        raise ValueError("manifest does not cover every runtime source file")
    for name, expected in manifest["files"].items():
        path = (ROOT / name).resolve()
        if (
            not path.is_relative_to(ROOT)
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected
        ):
            raise ValueError(f"source differs from frozen manifest: {name}")
    if manifest.get("authorization", {}).get("run_id") != manifest["run_id"]:
        raise ValueError("operator grant does not identify this job")
    if not re.fullmatch(r"i-[a-f0-9]+", manifest.get("controller_instance_id", "")):
        raise ValueError("manifest needs the controller instance identity")
    config_path = Path(manifest["config_path"])
    if hashlib.sha256(config_path.read_bytes()).hexdigest() != manifest.get("config_sha256"):
        raise ValueError("runtime configuration differs from its operator manifest")


def host_identity() -> dict:
    """Read only this EC2 host's IMDSv2 identity; never retrieve credentials."""
    base = "http://169.254.169.254"
    token_request = urllib.request.Request(  # noqa: S310 - fixed link-local EC2 metadata address
        base + "/latest/api/token",
        method="PUT",
        headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(token_request, timeout=3) as response:
        token = response.read().decode()
    request = urllib.request.Request(  # noqa: S310 - fixed link-local EC2 metadata address
        base + "/latest/dynamic/instance-identity/document",
        headers={"X-aws-ec2-metadata-token": token},
    )
    with opener.open(request, timeout=3) as response:
        return json.load(response)


def load_events(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


class RecoveryJob:
    RUN_PATTERN = r"recovery-[a-zA-Z0-9-]+"

    def __init__(self, manifest: dict):
        verify_manifest(manifest, run_pattern=self.RUN_PATTERN)
        identity = host_identity()
        if (
            identity.get("instanceId") != manifest["controller_instance_id"]
            or identity.get("accountId") != manifest["account"]
        ):
            raise ValueError("this host is not the authorized controller")
        self.manifest = manifest
        os.environ["DAT432_MIDWEEK_CONFIG"] = manifest["config_path"]
        sys.path.insert(0, str(LIVE))
        import compare_live_midweek
        import persistent_midweek
        import remote_midweek
        import repeat_midweek
        import runtime_config

        self.remote, self.workload = remote_midweek, repeat_midweek
        self.persistent, self.comparison = persistent_midweek, compare_live_midweek
        self.config, self.session = runtime_config.config, runtime_config.session
        self.out = runtime_config.OUT
        self.job = self.out.parent
        self.run_id = manifest["run_id"]
        if (
            self.config["runner_id"] != manifest["runner_id"]
            or self.config["account"] != manifest["account"]
            or self.config["region"] != manifest["region"]
            or identity.get("region") != manifest["region"]
            or self.config.get("lifecycle") != "persistent"
        ):
            raise ValueError("configured account/runner differs from authorized manifest")
        if self.out != Path(manifest["job_directory"]) / "evidence" or self.job.name != self.run_id:
            raise ValueError("evidence directory does not belong to this recovery run")
        bundle = json.loads((self.out / "bundle.json").read_text())
        if bundle.get("bucket") != manifest["bucket"]:
            raise ValueError("workload archive bucket differs from authorized manifest")
        # A transport retry of SendCommand can duplicate a mutation. Treat an
        # unobserved send as uncertain; never use SDK retries to repair it.
        self.remote.ssm = self.session.client(
            "ssm",
            config=Config(connect_timeout=5, read_timeout=30, retries={"total_max_attempts": 1}),
        )
        self.s3 = self.session.client("s3")
        self.journal = Journal(self.s3, manifest["bucket"], manifest["runner_id"], self.run_id)
        self.cleanup_run = "standby-" + self.run_id

    def agent_command(self, name: str) -> list[str]:
        skill = LIVE / "comparison/skill/SKILL.md"
        return [
            sys.executable,
            str(LIVE / "investigate_midweek.py"),
            "--record-proposal",
            "--max-model-turns",
            "16",
            "--max-output-tokens",
            "6000",
            "--output-name",
            name,
            "--tool-profile",
            "full",
            "--contract",
            str(LIVE / "comparison/common-contract.json"),
            "--skill",
            str(skill),
            "--skill-sha256",
            hashlib.sha256(skill.read_bytes()).hexdigest(),
        ]

    def prepare(self) -> dict:
        """Verify the actual agent/tool wiring with zero model or runner calls."""
        name = "prepare-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        result = subprocess.run(  # noqa: S603 - frozen interpreter and source paths
            [*self.agent_command(name), "--prepare-only"],
            check=False,
            timeout=280,
        )
        if result.returncode:
            raise RuntimeError("controller agent preparation failed")
        report = json.loads((self.out / name / "report.json").read_text())
        if (
            report.get("status") != "PREPARED"
            or report.get("proposal_recording") is not True
            or report.get("tool_calls") != 0
            or report.get("model_turns") != 0
        ):
            raise RuntimeError("preparation did not confirm proposal recording")
        return {"status": "PREPARED", "agent_directory": str(self.out / name)}

    def states(self, label: str) -> dict:
        values = self.remote.status(label)
        if len(values) != len(SERVICES) or {s.get("service") for s in values} != set(SERVICES):
            raise RuntimeError("missing or duplicated service observation")
        return {s["service"]: s for s in values}

    def acquire(self) -> None:
        if (self.out / "controller-state.json").exists():
            raise RuntimeError("an attempted run must be finalized, never reacquired")
        states = list(self.states("controller-start-guard").values())
        if any(s.get("run_id") != self.manifest["prior_standby_run_id"] for s in states):
            raise RuntimeError("live standby differs from the specifically released predecessor")
        marker, _ = self.journal.read()
        converted = None if marker is None else {**marker, "batch": marker.get("owner")}
        verdict = may_start(states, converted, self.run_id)
        atomic_json(self.out / "start-guard.json", verdict)
        if not verdict["allowed"]:
            raise RuntimeError(f"clean-start guard refused: {verdict}")
        self.journal.acquire(states[0]["run_id"])
        self.remote.execute(
            [lease_command(self.remote.REMOTE, self.run_id, "acquire")],
            "controller-acquire-runner-lease",
        )
        atomic_json(
            self.job / "ownership.json",
            {"run_id": self.run_id, "acquired_at": datetime.now(UTC).isoformat()},
        )

    def boundary_authorized(self, proposal: dict, events: list[dict]) -> bool:
        self.journal.assert_owner()
        self.remote.execute(
            [lease_command(self.remote.REMOTE, self.run_id, "check")], "execution-lease-check"
        )
        allowed, reasons = authorize(
            self.manifest["authorization"],
            proposal,
            run_id=self.run_id,
            source_sha=self.manifest["source_sha"],
            tool_events=events,
        )
        with (self.out / "authorization.jsonl").open("a") as stream:
            stream.write(
                json.dumps(
                    {
                        "at": datetime.now(UTC).isoformat(),
                        "allowed": allowed,
                        "reasons": reasons,
                        "proposal_id": proposal.get("proposal_id"),
                    }
                )
                + "\n"
            )
            stream.flush()
            os.fsync(stream.fileno())
        return allowed

    def acknowledgements(self, version: int, targets: list[str]) -> dict:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            self.journal.assert_owner()
            values = self.states("agent-recovery-ack")
            if all(
                s.get("run_id") == self.run_id
                and s.get("config_version") == version
                and s.get("redundant_set") is False
                for s in values.values()
            ):
                return values
            time.sleep(2)
        raise TimeoutError("services did not acknowledge the submitted version")

    def control(self, action: str, version: int, targets: list[str]) -> None:
        self.journal.assert_owner()
        mapping = {SERVICES[0]: "a", SERVICES[1]: "b"}
        self.remote.control(action, version, "".join(mapping[s] for s in targets))

    def trial(self) -> dict:
        from checks import require
        from execute_proposal import execute_proposal, freeze_outcome

        w = self.workload
        w.initialize(
            "agent-recovery",
            {
                "protocol": "single-agent-selected-recovery-v1",
                "run_id": self.run_id,
                "source_sha": self.manifest["source_sha"],
                "failure_policy": "Retain every outcome; do not replace a rejected or failed proposal.",
                "mechanical_acceptance": {
                    key: value
                    for key, value in w.PROTOCOL.items()
                    if key
                    in (
                        "shutdown",
                        "healthy",
                        "fault",
                        "recovery",
                        "ledger",
                        "durable_recovery",
                        "worker_lifetime_seconds",
                    )
                },
                "per_agent_budget": {
                    "seconds": 240,
                    "tool_calls": 12,
                    "model_turns": 16,
                    "tokens_per_turn": 6000,
                },
                "close_versions": "Stop both processes and retain completed drain receipts before querying exact IDs for all observed versions 0, 1, 2.",
            },
        )
        directory = w.BATCH / "cycle-1"
        directory.mkdir()
        cycle = {
            "number": 1,
            "run_id": self.run_id,
            "directory": str(directory),
            "status": "RUNNING",
        }
        w.summary["cycles"] = [cycle]
        w.save()
        self.journal.assert_owner()
        self.persistent.pause()
        w.stop("agent-recovery-prior-stop")
        w.archive(w.BATCH.name + "/prior-run", "prior-archive")
        try:
            w.fresh_start(self.run_id, 1)
            w.pause(105, "healthy-warm-and-measure")
            w.require_healthy(w.observation(cycle, "healthy"), "healthy")
            probe = w.probe(cycle, "healthy", 0)
            require(
                probe["outcome"] == "COMMITTED" and probe["independent_committed_rows"] == 1, probe
            )
            cycle["fault_started_at"] = datetime.now(UTC).isoformat()
            w.restart_service(cycle, "inject")
            w.pause(120, "fault-settle-and-measure")
            self.comparison.incident_gate(cycle, "incident")
            probe = w.probe(cycle, "incident", 1)
            require(probe["outcome"] == "ERROR" and probe["independent_committed_rows"] == 0, probe)
            agent_name = "upstream-" + self.run_id
            agent_dir = self.out / agent_name
            command = self.agent_command(agent_name)
            with (directory / "agent-console.txt").open("w") as console:
                result = subprocess.run(  # noqa: S603 - fixed interpreter and frozen local files
                    command, stdout=console, stderr=subprocess.STDOUT, timeout=280, check=False
                )
            cycle["agent_returncode"] = result.returncode
            cycle["agent_directory"] = str(agent_dir)
            require(result.returncode == 0, "agent invocation failed; no proposal will execute")
            report = json.loads((agent_dir / "report.json").read_text())
            require(report["status"] == "COMPLETED" and report.get("answer_complete"), report)
            self.comparison.incident_gate(cycle, "after-agent")
            proposal = (
                json.loads((agent_dir / "proposal.json").read_text())
                if (agent_dir / "proposal.json").exists()
                else None
            )
            events = load_events(agent_dir / "tools.jsonl")
            if proposal is not None:
                require(
                    proposal.get("proposal_id") == report.get("proposal_id"),
                    "submission does not match the agent's terminal receipt",
                )
            outcome = execute_proposal(
                proposal,
                services=SERVICES,
                expected_run_id=self.run_id,
                observe=lambda: self.states("execution-boundary"),
                control=self.control,
                await_acknowledgement=self.acknowledgements,
                authorize=lambda submitted: self.boundary_authorized(submitted, events),
            )
            freeze_outcome(outcome, directory / "execution-outcome.json")
            cycle["execution"] = outcome
            w.save()
            if outcome["cycle_outcome"] != "COMPLETED":
                cycle["status"] = outcome["cycle_outcome"]
                return {"status": cycle["status"], "recovery_verified": False}
            w.pause(90, "recovery-settle-and-measure")
            w.require_healthy(w.observation(cycle, "recovered"), "recovered")
            probe = w.probe(cycle, "recovered", 2)
            require(
                probe["outcome"] == "COMMITTED" and probe["independent_committed_rows"] == 1, probe
            )
            w.restart_service(cycle, "recovery")
            w.pause(10, "restart-settle")
            probe = w.probe(cycle, "after-restart", 2)
            require(
                probe["outcome"] == "COMMITTED" and probe["independent_committed_rows"] == 1, probe
            )
            cycle["status"] = "VERIFICATION_PENDING_RECONCILIATION"
        except BaseException as exc:
            cycle.update(status="FAIL", error=f"{type(exc).__name__}: {exc}")
            raise
        finally:
            # Reconcile failed and rejected attempts too, before restoration can
            # produce new healthy observations. Never skip evidence on failure.
            w.save()
            self.drain_commands()
            w.stop("agent-recovery-final-drain")
            archive, receipt = w.archive(w.BATCH.name + "/cycle-1", "cycle-1-archive")
            cycle["archive"] = {"path": str(archive), **receipt}
            try:
                w.reconcile(cycle, archive)
            except BaseException as exc:
                cycle.update(status="RECONCILIATION_FAILED", reconciliation_error=str(exc))
                raise
            finally:
                w.summary.update(status=cycle["status"], finished_at=datetime.now(UTC).isoformat())
                w.save()
        cycle["status"] = "PASS"
        w.summary.update(status="PASS", finished_at=datetime.now(UTC).isoformat())
        w.save()
        verified = {"status": "PASS", "recovery_verified": True, "cycle": cycle}
        freeze_outcome(verified, directory / "verified-outcome.json")
        return {"status": "PASS", "recovery_verified": True, "evidence": str(directory)}

    def drain_commands(self) -> None:
        """Do not restore while a previously dispatched SSM mutation might still run."""
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            commands = []
            token = None
            while True:
                if time.monotonic() >= deadline:
                    raise TimeoutError("SSM inventory did not complete before the cleanup deadline")
                response = self.remote.ssm.list_commands(
                    InstanceId=self.manifest["runner_id"],
                    MaxResults=50,
                    **({"NextToken": token} if token else {}),
                )
                commands.extend(response["Commands"])
                token = response.get("NextToken")
                if not token:
                    break
            pending = [
                c["CommandId"]
                for c in commands
                if c["Status"] in ("Pending", "InProgress", "Delayed", "Cancelling")
            ]
            if not pending:
                return
            atomic_json(self.out / "pending-commands.json", {"command_ids": pending})
            time.sleep(3)
        raise TimeoutError("runner still has unresolved SSM commands; cleanup refused")

    def cleanup(self) -> dict:
        self.journal.assert_owner()
        self.remote.execute(
            [lease_command(self.remote.REMOTE, self.run_id, "check")], "cleanup-lease-check"
        )
        self.drain_commands()
        # Verify the saved identities even when the HTTP endpoints are unavailable.
        allowed = [self.run_id, self.manifest["prior_standby_run_id"], self.cleanup_run]
        script = """
import pathlib,json,sys
root=pathlib.Path('/opt/dat432-v2-midweek')
allowed=json.loads(sys.argv[1])
for name in ['a','b']:
    values=[l.split('=',1)[1] for l in (root/('worker-'+name+'.properties')).read_text().splitlines() if l.startswith('run=')]
    if len(values)!=1 or values[0] not in allowed: raise RuntimeError('Another run owns worker '+name)
print('Both saved worker identities belong to this recovery workflow.')
"""
        self.remote.execute(
            ["python3 -c " + shlex.quote(script) + " " + shlex.quote(json.dumps(allowed))],
            "cleanup-ownership",
        )
        self.persistent.pause()
        self.workload.stop("controller-cleanup-drain")
        self.remote.execute(
            [
                "printf '%s\\n' "
                + shlex.quote(self.cleanup_run)
                + " > "
                + self.remote.REMOTE
                + "/standby-run",
                "systemctl start " + " ".join(self.persistent.UNITS),
            ],
            "controller-restore-standby",
            timeout=90,
        )
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                values = list(self.states("controller-cleanup-readback").values())
                reasons = state_reasons(values)
                if not reasons and all(s["run_id"] == self.cleanup_run for s in values):
                    receipt = {
                        "status": "COMPLETED",
                        "standby_run_id": self.cleanup_run,
                        "services": values,
                    }
                    atomic_json(self.out / "cleanup-receipt.json", receipt)
                    return receipt
            except (RuntimeError, OSError):
                pass
            time.sleep(2)
        raise TimeoutError("restored standby was not confirmed")

    def publish(self) -> dict:
        payload = archive_evidence(self.out)
        digest = hashlib.sha256(payload).hexdigest()
        return self.journal.publish(
            f"controller/runs/{self.run_id}/evidence-{digest}.tar.gz", payload
        )

    def release(self, standby_run: str, receipt: dict) -> None:
        marker, _ = self.journal.read()
        prior = marker.get("predecessor", {}) if marker else {}
        for record in (marker or {}, prior):
            if (
                record.get("state") == "RELEASED"
                and record.get("owner") == self.run_id
                and record.get("standby_run_id") == standby_run
                and record.get("receipt") == receipt
            ):
                # A lost response can be retried after the next actor acquires.
                # The completed durable handoff must not touch that actor's lease.
                return
        self.journal.assert_owner()
        self.remote.execute(
            [lease_command(self.remote.REMOTE, self.run_id, "release")],
            "controller-release-runner-lease",
        )
        self.journal.release(standby_run, receipt)

    def stop(self) -> None:
        state = (self.out / "controller-state.json").read_bytes()
        digest = hashlib.sha256(state).hexdigest()
        self.journal.publish(f"controller/runs/{self.run_id}/terminal-{digest}.json", state)
        response = self.session.client("ec2").stop_instances(
            InstanceIds=[self.manifest["controller_instance_id"]]
        )
        atomic_json(self.out / "stop-request.json", response)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["run", "finalize", "prepare"])
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    job = RecoveryJob(json.loads(args.manifest.read_text()))
    if args.action == "prepare":
        print(json.dumps(job.prepare()), flush=True)
        return 0
    if args.action == "run":
        if job.manifest.get("release_type") != "published":
            raise ValueError("a candidate can only be prepared, never execute a recovery")
        job.acquire()
    elif not (job.job / "ownership.json").exists():
        # A crash after acquiring the durable lock but before writing the local
        # marker still permits finalization by this exact owner. A startup refusal
        # must never clean someone else's environment.
        try:
            job.journal.assert_owner()
        except OwnershipError:
            return 0

    def interrupted(signum, frame):
        raise InterruptedError(f"controller received signal {signum}")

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
    print(json.dumps(result, default=str), flush=True)
    return (
        0 if result["phase"] == "STOP_REQUESTED" and result["trial"].get("status") == "PASS" else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
