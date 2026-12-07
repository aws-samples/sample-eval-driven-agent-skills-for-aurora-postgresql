"""One owned Friday trial: independent provider, protected owner, one agent proposal.

The systemd finalizer reuses this run's evidence and never invokes the model.
Midweek's immutable published run remains a separate experiment and artifact.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import shlex
import signal
import subprocess
import sys
import tarfile
import time
from datetime import UTC, datetime
from pathlib import Path

from controller_job import ROOT, RecoveryJob
from controller_runtime import OwnershipError, atomic_json, lifecycle

WEEK = ROOT / "experiments/scenarios/live-week"


def validate_grant(manifest: dict):
    grant = manifest.get("authorization", {})
    expires = datetime.fromisoformat(grant.get("expires_at", ""))
    if (
        grant.get("kind") != "isolated-friday-authorization"
        or grant.get("approved") is not True
        or grant.get("run_id") != manifest["run_id"]
        or grant.get("source_sha") != manifest["source_sha"]
        or grant.get("operations") != ["checkpoint"]
        or expires.tzinfo is None
        or expires <= datetime.now(UTC)
    ):
        raise ValueError("No current, exact operator grant for this isolated Friday checkpoint.")


def validate_artifacts(manifest):
    source, bundle = manifest["source_bundle"], manifest["week_bundle"]
    for item in (source, bundle):
        if item["bucket"] != manifest["bucket"] or not re.fullmatch(
            r"[0-9a-f]{64}", item["sha256"]
        ):
            raise ValueError("Artifact digest or bucket differs from the authorized release.")
    if source["key"] != (
        f"controller/releases/{manifest['source_sha']}/source-{source['sha256']}.tar.gz"
    ):
        raise ValueError("The source archive does not identify this published revision.")
    if bundle.get("architecture") != "aarch64" or bundle["key"] != (
        f"controller/dependencies/arm64-{bundle['sha256']}/runtime.tar.gz"
    ):
        raise ValueError("The dependency bundle does not match this ARM runner.")


class FridayJob(RecoveryJob):
    RUN_PATTERN = r"week-friday-[a-zA-Z0-9-]+"
    SCENARIO = "friday"

    def __init__(self, manifest):
        super().__init__(manifest)
        required = {str(path.relative_to(ROOT)) for path in WEEK.iterdir() if path.is_file()}
        if not required.issubset(manifest["files"]):
            raise ValueError("The published manifest must cover the entire week runtime.")
        self.week_bundle = manifest["week_bundle"]
        validate_artifacts(manifest)
        self.runner_release = "/opt/dat432-week/releases/" + manifest["source_sha"]
        self.runner_config = "/opt/dat432-week/config/" + self.run_id + ".json"
        self.runner_python = "/opt/dat432-week/venv/bin/python"
        self.runtime = self.runner_release + "/experiments/scenarios/live-week/week_runtime.py"
        self.agent_config = self.job / "agent-config.json"

    def write_agent_config(self):
        config = {
            **self.config,
            "run_id": self.run_id,
            "scenario": self.SCENARIO,
            "source_sha": self.manifest["source_sha"],
            "cluster_arn": self.remote.env["AURORA_CLUSTER_ARN"],
            "skill_sha256": hashlib.sha256(
                (WEEK.parent / "skills" / self.SCENARIO / "SKILL.md").read_bytes()
            ).hexdigest(),
            "runner_python": self.runner_python,
            "runner_runtime": self.runtime,
            "runner_config": self.runner_config,
        }
        atomic_json(self.agent_config, config)
        self.agent_config.chmod(0o600)

    def prepare(self):
        self.write_agent_config()
        directory = self.out / ("prepare-friday-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"))
        result = subprocess.run(  # noqa: S603 - fixed published source and run-owned config
            [
                sys.executable,
                str(WEEK / "investigate_week.py"),
                "--config",
                str(self.agent_config),
                "--out",
                str(directory),
                "--prepare-only",
            ],
            check=False,
            timeout=280,
        )
        report = json.loads((directory / "report.json").read_text())
        if (
            result.returncode
            or report["status"] != "PREPARED"
            or report["tool_calls"]
            or report["model_turns"]
        ):
            raise RuntimeError("Friday preparation did not finish with zero model/tool calls.")
        tools = json.loads((directory / "tool-manifest.json").read_text())
        names = set(tools)
        if not {"read_week_evidence", "propose_week_recovery"}.issubset(names):
            raise RuntimeError("Friday proposal and telemetry tools are missing.")
        return {"status": "PREPARED", "tool_names": sorted(names), "evidence": str(directory)}

    def call(self, phase, *, extra=(), timeout=120):
        self.journal.assert_owner()
        value = self.remote.execute(
            [
                shlex.join(
                    [
                        self.runner_python,
                        self.runtime,
                        "--config",
                        self.runner_config,
                        phase,
                        *extra,
                    ]
                )
            ],
            "friday-" + phase + "-" + datetime.now(UTC).strftime("%H%M%S%f"),
            timeout=timeout,
        )
        return json.loads(value)

    def retain_observation(self, name):
        observed = self.call("observe")
        if (
            observed.get("run_id") != self.run_id
            or observed.get("source_sha") != self.manifest["source_sha"]
        ):
            raise RuntimeError("Friday observation belongs to another run or source.")
        atomic_json(self.out / (name + ".json"), observed)
        return observed

    def install_runtime(self):
        self.journal.assert_owner()
        bundle = self.week_bundle
        source = self.manifest["source_bundle"]
        validate_artifacts(self.manifest)
        dependencies = "/opt/dat432-week/dependencies/" + bundle["sha256"]
        rds = self.session.client("rds")
        cluster = rds.describe_db_clusters(DBClusterIdentifier=self.config["cluster"])[
            "DBClusters"
        ][0]
        proxy = rds.describe_db_proxies(DBProxyName=self.config["proxy_name"])["DBProxies"][0]
        config = {
            "run_id": self.run_id,
            "scenario": self.SCENARIO,
            "source_sha": self.manifest["source_sha"],
            "account": self.config["account"],
            "runner_id": self.manifest["runner_id"],
            "region": self.config["region"],
            "secret_arn": self.config["secret_arn"],
            "database": self.config["database"],
            "endpoint": cluster["Endpoint"],
            "proxy_endpoint": proxy["Endpoint"],
            "root_cert": dependencies + "/rds-ca.pem",
            "java_classpath": self.runner_release + "/classes:" + dependencies + "/jars/*",
            "slot_marker": f"/opt/dat432-week/runs/{self.run_id}/evidence/slot.json",
        }
        encoded = base64.b64encode(json.dumps(config).encode()).decode()
        runtime_files = {
            name: digest
            for name, digest in self.manifest["files"].items()
            if name.startswith("experiments/scenarios/live-week/")
        }
        setup = f"""import base64,hashlib,json,pathlib
root=pathlib.Path({dependencies!r});m=json.loads((root/'manifest.json').read_text())
assert m['architecture']=='aarch64' and m['python']=='3.13'
for name,digest in m['files'].items():
 p=(root/name).resolve();assert p.is_relative_to(root) and hashlib.sha256(p.read_bytes()).hexdigest()==digest,name
release=pathlib.Path({self.runner_release!r})
for name,digest in {runtime_files!r}.items():
 p=(release/name).resolve();assert p.is_relative_to(release) and hashlib.sha256(p.read_bytes()).hexdigest()==digest,name
p=pathlib.Path({self.runner_config!r});p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(base64.b64decode({encoded!r}));p.chmod(0o600)
print('Verified ARM dependencies and wrote identifier-only runtime configuration.')
"""
        commands = [
            "set -eu",
            'test "$(uname -m)" = aarch64',
            f"install -d -m 700 {dependencies} {self.runner_release}",
            f"aws s3 cp s3://{bundle['bucket']}/{bundle['key']} /opt/dat432-week/dependencies.tar.gz --region {self.config['region']} --only-show-errors",
            f"printf '%s\\n' {shlex.quote(bundle['sha256'] + '  /opt/dat432-week/dependencies.tar.gz')} | sha256sum -c -",
            f"tar -xzf /opt/dat432-week/dependencies.tar.gz -C {dependencies}",
            f"aws s3 cp s3://{source['bucket']}/{source['key']} /opt/dat432-week/source.tar.gz --region {self.config['region']} --only-show-errors",
            f"printf '%s\\n' {shlex.quote(source['sha256'] + '  /opt/dat432-week/source.tar.gz')} | sha256sum -c -",
            f"tar -xzf /opt/dat432-week/source.tar.gz -C {self.runner_release}",
            "/usr/bin/python3.13 -c " + shlex.quote(setup),
            "test -x /opt/dat432-week/venv/bin/python || /usr/bin/python3.13 -m venv /opt/dat432-week/venv",
            f"{self.runner_python} -m pip install --no-index --require-hashes --find-links {dependencies}/wheels -r {dependencies}/requirements-lock.txt",
            f"mkdir -p {self.runner_release}/classes",
            f"javac --release 21 -cp '{dependencies}/jars/*' -d {self.runner_release}/classes {self.runner_release}/experiments/scenarios/live-week/WeekCheckoutWorker.java",
        ]
        self.remote.execute(commands, "friday-install-runtime", timeout=300)
        atomic_json(
            self.out / "runtime-installed.json",
            {"run_id": self.run_id, "configuration": config, "bundle_sha256": bundle["sha256"]},
        )

    def trial(self):
        from execute_proposal import freeze_outcome

        validate_grant(self.manifest)
        self.install_runtime()
        self.write_agent_config()
        self.persistent.pause()
        self.workload.stop("friday-prior-midweek-drain")
        self.call("initialize")
        atomic_json(self.out / "week-initialized.json", {"run_id": self.run_id})
        self.call("start-provider")
        self.call("start-traffic")
        time.sleep(30)
        healthy = self.retain_observation("healthy")
        if healthy["checkout"].get("committed", 0) < 1 or healthy["checkout"].get("failed", 0) != 0:
            raise RuntimeError("Friday did not establish healthy actual checkout traffic.")
        self.call("start-settlement")
        time.sleep(35)
        incident = self.retain_observation("incident")
        owner = incident.get("worker-state") or {}
        blockers = [row for row in incident["sessions"] if row.get("blockers")]
        if (
            owner.get("state") != "HOLDING"
            or not blockers
            or incident["checkout"].get("failed", 0) <= 0
        ):
            raise RuntimeError(
                "Protected settlement did not produce the measured checkout incident."
            )
        agent_dir = self.out / "actual-friday-agent"
        with (self.out / "agent-console.txt").open("w") as console:
            completed = subprocess.run(  # noqa: S603 - single bounded invocation of frozen source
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
            raise RuntimeError("Friday agent did not complete; no action will be substituted.")
        proposal_path = agent_dir / "proposal.json"
        proposal = json.loads(proposal_path.read_text()) if proposal_path.exists() else None
        outcome = {
            "run_id": self.run_id,
            "decision": "REFUSED"
            if proposal is None and (agent_dir / "proposal-attempt.json").exists()
            else "NO_ACTION",
            "execution": "NOT_EXECUTED",
            "checkpoint_committed": False,
        }
        if proposal and proposal.get("action") == "checkpoint":
            validate_grant(self.manifest)
            if proposal.get("run_id") != self.run_id:
                raise ValueError("The submitted proposal belongs to another trial.")
            payload = base64.b64encode(
                json.dumps({"action": proposal["action"], "binding": proposal["binding"]}).encode()
            ).decode()
            target = f"/opt/dat432-week/runs/{self.run_id}/proposed-checkpoint.json"
            code = f"import base64,pathlib; p=pathlib.Path({target!r});p.open('xb').write(base64.b64decode({payload!r}))"
            self.remote.execute(
                [self.runner_python + " -c " + shlex.quote(code)], "friday-stage-proposal"
            )
            result = self.call("checkpoint", extra=("--proposal", target))
            if result["status"] == "DISPATCHED":
                outcome.update(decision="AUTHORIZED", execution="UNCERTAIN")
                until = time.monotonic() + 30
                while time.monotonic() < until:
                    observed = self.retain_observation("checkpoint-observed")
                    state = observed.get("worker-state") or {}
                    if state.get("state") == "CHECKPOINT_COMMITTED" and not state.get(
                        "cleanup_requested"
                    ):
                        if (
                            len(observed["completions"]) == 1
                            and observed["completions"][0]["checkpoint_id"]
                            == state["checkpoint_id"]
                        ):
                            outcome.update(execution="COMPLETED", checkpoint_committed=True)
                        break
                    if state.get("state") == "RECONCILIATION_REQUIRED":
                        break
                    time.sleep(2)
            else:
                outcome.update(
                    decision="REFUSED" if result["status"] == "ESCALATED" else "AUTHORIZED",
                    execution="NOT_EXECUTED" if result["status"] == "ESCALATED" else "UNCERTAIN",
                )
        elif proposal:
            outcome["decision"] = (
                "ESCALATED" if proposal.get("action") == "escalate" else "NO_ACTION"
            )
        freeze_outcome(outcome, self.out / "execution-outcome.json")
        if outcome["execution"] == "COMPLETED":
            before = self.retain_observation("recovery-window-start")
            time.sleep(45)
            after = self.retain_observation("recovery-window-end")
            if after["checkout"].get("committed", 0) <= before["checkout"].get(
                "committed", 0
            ) or after["checkout"].get("failed") != before["checkout"].get("failed"):
                raise RuntimeError("Checkout did not recover after the protected checkpoint.")
        self.call("drain", timeout=180)
        self.archive_runner()
        result = self.business_receipt(outcome)
        return {
            "status": "PASS" if result["business_outcome"] == "VERIFIED" else "NOT_VERIFIED",
            "summary": result,
        }

    def archive_runner(self):
        code = f"""import hashlib,io,json,pathlib,tarfile,boto3
from botocore.exceptions import ClientError
root=pathlib.Path('/opt/dat432-week/runs/{self.run_id}/evidence');buffer=io.BytesIO()
with tarfile.open(fileobj=buffer,mode='w:gz') as tar:
 for p in sorted(root.rglob('*')):
  if p.is_file():
   assert not p.is_symlink() and p.suffix not in ('.properties','.key')
   tar.add(p,arcname=str(p.relative_to(root)),recursive=False)
data=buffer.getvalue();digest=hashlib.sha256(data).hexdigest();key='controller/runs/{self.run_id}/runner-'+digest+'.tar.gz'
s3=boto3.client('s3',region_name={self.config["region"]!r})
try:
 s3.put_object(Bucket={self.manifest["bucket"]!r},Key=key,Body=data,ServerSideEncryption='AES256',IfNoneMatch='*')
except ClientError as exc:
 if exc.response['Error']['Code']!='PreconditionFailed':raise
print(json.dumps(dict(bucket={self.manifest["bucket"]!r},key=key,sha256=digest)))
"""
        value = self.remote.execute(
            [self.runner_python + " -c " + shlex.quote(code)], "friday-archive-runner", timeout=180
        )
        receipt = json.loads(value)
        response = self.s3.get_object(Bucket=receipt["bucket"], Key=receipt["key"])
        data = response["Body"].read()
        response["Body"].close()
        if (
            response["ServerSideEncryption"] != "AES256"
            or hashlib.sha256(data).hexdigest() != receipt["sha256"]
        ):
            raise RuntimeError("Runner evidence encryption/readback verification failed.")
        archive = self.out / "runner-evidence.tar.gz"
        archive.write_bytes(data)
        with tarfile.open(archive) as tar:
            tar.extractall(self.out / "runner", filter="data")
        atomic_json(self.out / "runner-archive.json", {**receipt, "verified": True})

    def closed_checkout(self, final):
        events = final["checkout_events"]
        starts = [event for event in events if event.get("type") == "process_start"]
        drains = [event for event in events if event.get("type") == "traffic_drained"]
        if (
            len(starts) != 1
            or len(drains) != 1
            or drains[0].get("complete") is not True
            or events[0] != starts[0]
            or events[-1] != drains[0]
        ):
            raise RuntimeError("Checkout did not retain a completed drain receipt.")
        checkout = [event for event in events if event.get("type") == "checkout"]
        if (
            any(event.get("run_id") != self.run_id for event in events)
            or final["run_id"] != self.run_id
        ):
            raise RuntimeError("Final evidence mixes run identities.")
        return {
            "run_id": self.run_id,
            "accepted_order_ids": [
                event["order_id"] for event in checkout if event["outcome"] == "COMMITTED"
            ],
            "failed_order_ids": [
                event["order_id"] for event in checkout if event["outcome"] != "COMMITTED"
            ],
            "committed_order_ids": [row["order_id"] for row in final["orders"]],
        }

    def business_receipt(self, outcome):
        sys.path.insert(0, str(ROOT / "backend"))
        from workshop_backend.week_evidence import RunReceipt, summarize

        final = json.loads((self.out / "runner/final-observation.json").read_text())
        checkout = self.closed_checkout(final)
        provider = final.get("provider") or {}
        if provider.get("run_id") != self.run_id or provider.get("kind") != "test_provider":
            raise RuntimeError("Payment evidence is missing or belongs to another service/run.")
        receipt = RunReceipt.model_validate(
            {
                "schema_version": 2,
                "scenario": "friday",
                "run_id": self.run_id,
                "source_sha": self.manifest["source_sha"],
                "evidence_kind": "live",
                "completed_at": datetime.now(UTC).isoformat(),
                **{key: outcome[key] for key in ("decision", "execution", "checkpoint_committed")},
                "checkout": checkout,
                "settlement": {
                    "run_id": self.run_id,
                    "obligations": final["obligations"],
                    "payments": provider["receipts"],
                    "completions": final["completions"],
                },
            }
        )
        result = summarize(receipt)
        atomic_json(self.out / "friday-ui-receipt.json", receipt.model_dump())
        atomic_json(self.out / "business-proof.json", result)
        return result

    def cleanup(self):
        self.journal.assert_owner()
        self.drain_commands()
        # Inspect creation on the runner even if its success response was lost.
        code = f"import pathlib; print('yes' if pathlib.Path('/opt/dat432-week/runs/{self.run_id}').exists() else 'no')"
        exists = self.remote.execute(
            ["/usr/bin/python3.13 -c " + shlex.quote(code)], "friday-cleanup-inspect"
        ).strip()
        if exists == "yes":
            self.call("drain", timeout=180)
            self.archive_runner()
        return super().cleanup()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "run", "finalize"])
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    job = FridayJob(json.loads(args.manifest.read_text()))
    if args.action == "prepare":
        print(json.dumps(job.prepare()))
        return 0
    if args.action == "run":
        if job.manifest.get("release_type") != "published":
            raise ValueError("Only a published release can start the Friday workload.")
        validate_grant(job.manifest)
        job.acquire()
    else:
        try:
            job.journal.assert_owner()
        except OwnershipError:
            if not (job.job / "ownership.json").exists():
                return 0

    def interrupted(*_):
        raise InterruptedError("Friday controller interrupted.")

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
