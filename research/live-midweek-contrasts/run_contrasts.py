"""Run all predeclared pool-sizing and cancellation-leak trials on retained infrastructure."""

import argparse
import hashlib
import json
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
import traceback
import uuid
from datetime import UTC, datetime
from pathlib import Path

from audit_contrast import audit, require

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "experiments/scenarios/live-midweek"))
import persistent_midweek  # noqa: E402
from runtime_config import OUT, REMOTE, config, env, session  # noqa: E402


def now():
    return datetime.now(UTC).isoformat()


def write(path, data):
    path.write_text(json.dumps(data, indent=2, default=str) + "\n")


def rows(response):
    columns = [c["name"] for c in response.get("columnMetadata", [])]
    return [
        dict(
            zip(
                columns,
                [None if c.get("isNull") else next(iter(c.values())) for c in row],
                strict=True,
            )
        )
        for row in response.get("records", [])
    ]


def sql(statement, parameters=None):
    return session.client("rds-data").execute_statement(
        resourceArn=env["AURORA_CLUSTER_ARN"],
        secretArn=env["AURORA_SECRET_ARN"],
        database=env["AURORA_DATABASE"],
        sql=statement,
        parameters=parameters or [],
        includeResultMetadata=True,
    )


def command(directory, commands, label, timeout=120, observe=False):
    ssm = session.client("ssm")
    identifier = ssm.send_command(
        InstanceIds=[config["runner_id"]],
        DocumentName="AWS-RunShellScript",
        Parameters={"commands": ["set -eu", *commands], "executionTimeout": [str(timeout)]},
        TimeoutSeconds=timeout,
        Comment="DAT432 isolated connection contrast " + label,
    )["Command"]["CommandId"]
    print(json.dumps({"at": now(), "phase": label, "command": identifier}), flush=True)
    observations = []
    deadline = time.monotonic() + timeout + 30
    next_observation = 0
    while time.monotonic() < deadline:
        try:
            response = ssm.get_command_invocation(
                CommandId=identifier, InstanceId=config["runner_id"]
            )
        except ssm.exceptions.InvocationDoesNotExist:
            time.sleep(1)
            continue
        if observe and time.monotonic() >= next_observation:
            observation = {"captured_at": now()}
            try:
                observation["capacity"] = rows(
                    sql(
                        "SELECT current_setting('max_connections')::int AS max_connections,"
                        " count(*)::int AS sessions FROM pg_stat_activity"
                    )
                )
                observation["sessions"] = rows(
                    sql(
                        "SELECT application_name, state, wait_event_type, wait_event,"
                        " count(*)::int AS sessions FROM pg_stat_activity"
                        " WHERE datname=current_database() AND backend_type='client backend'"
                        " GROUP BY 1,2,3,4 ORDER BY 1,2,3,4"
                    )
                )
            except Exception as error:
                observation["error"] = str(error)
            observations.append(observation)
            write(directory / "database-observations.json", observations)
            next_observation = time.monotonic() + 2
        if response["Status"] not in {"Pending", "InProgress", "Delayed"}:
            write(directory / f"ssm-{label}.json", response)
            require(response["Status"] == "Success", f"{label}: {response['Status']}")
            return response["StandardOutputContent"]
        time.sleep(2)
    raise TimeoutError(label)


def remote_python(directory, code, arguments, label, timeout=120):
    return command(
        directory,
        [
            f"cd {REMOTE}",
            "python3 -c " + shlex.quote(code) + " " + " ".join(map(shlex.quote, arguments)),
        ],
        label,
        timeout,
    )


def stage(batch, bucket):
    source = HERE / "ContrastWorker.java"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    key = f"deps/contrast-{digest}.java"
    session.client("s3").put_object(
        Bucket=bucket,
        Key=key,
        Body=source.read_bytes(),
        ServerSideEncryption="AES256",
        ContentType="text/plain",
    )
    command(
        batch,
        [
            f"cd {REMOTE}",
            "install -d -m 700 contrasts/source contrasts/runs",
            f"aws s3 cp s3://{bucket}/{key} contrasts/source/ContrastWorker.java"
            f" --region {config['region']} --only-show-errors",
            "printf '%s\\n' "
            + shlex.quote(digest + "  contrasts/source/ContrastWorker.java")
            + " | sha256sum -c -",
            "javac -cp '*' -d contrasts/source contrasts/source/ContrastWorker.java",
            "java -version",
            "sha256sum *.jar",
        ],
        "compile",
    )
    return {"bucket": bucket, "key": key, "source_sha256": digest}


def collect_archive(path, bucket, run_id):
    # The dedicated bucket policy grants this runner writes under receipts/*.
    key = f"receipts/contrasts/{run_id}.tar.gz"
    text = remote_python(
        path,
        """
import pathlib,tarfile,hashlib,json,subprocess,sys
root=pathlib.Path('contrasts/runs')/sys.argv[1]
archive=root/'receipts.tar.gz'
with tarfile.open(archive,'w:gz') as bundle:
    for name in ['events.jsonl','status.json','java.log']:
        p=root/name
        if p.exists(): bundle.add(p,arcname=name)
subprocess.run(['aws','s3','cp',str(archive),sys.argv[2],
  '--region',sys.argv[3],'--only-show-errors'],check=True)
print(json.dumps({'sha256':hashlib.sha256(archive.read_bytes()).hexdigest()}))
""",
        [run_id, f"s3://{bucket}/{key}", config["region"]],
        "archive",
    )
    expected = json.loads(text)
    archive = path / "receipts.tar.gz"
    session.client("s3").download_file(bucket, key, str(archive))
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == expected["sha256"], "Archive hash.")
    with tarfile.open(archive) as bundle:
        require(
            all(
                m.isfile() and m.name in {"events.jsonl", "status.json", "java.log"}
                for m in bundle.getmembers()
            ),
            "Unexpected archive content.",
        )
        bundle.extractall(path, filter="data")
    return expected


def trial(batch, selected, bucket):
    directory = batch / f"trial-{selected['number']}"
    directory.mkdir()
    run_id = "contrast-" + uuid.uuid4().hex
    selected.update(status="RUNNING", run_id=run_id, started_at=now())
    write(directory / "trial.json", selected)
    remote_python(
        directory,
        """
import pathlib,os,sys,subprocess
root=pathlib.Path.cwd()
processes=subprocess.check_output(['ps','-eo','args='],text=True).splitlines()
if any(line.startswith(('java ','timeout ')) and 'ContrastWorker ' in line for line in processes):
    raise RuntimeError('An earlier contrast process is still active.')
target=root/'contrasts/runs'/sys.argv[1]
target.mkdir(mode=0o700,exist_ok=False)
# Preserve private Java-property escaping without parsing or printing credentials.
text=(root/'worker-a.properties').read_text()
text+='\\nrun='+sys.argv[1]+'\\npoolSize=8\\ngeneration=0\\ncancellationBug=false\\n'
text+='events='+str(target/'events.jsonl')+'\\nstatus='+str(target/'status.json')+'\\n'
path=target/'runtime.properties'
path.write_text(text);os.chmod(path,0o600)
print('Created isolated private properties. Credential values omitted.')
""",
        [run_id],
        "configure",
    )
    relative = f"contrasts/runs/{run_id}"
    try:
        command(
            directory,
            [
                f"cd {REMOTE}",
                f"timeout --signal=TERM 180 java -Xmx192m -cp '.:*:contrasts/source'"
                f" ContrastWorker {relative}/runtime.properties {selected['case']}"
                f" > {relative}/java.log 2>&1",
                f"timeout --signal=TERM 90 java -Xmx192m -cp '.:*:contrasts/source'"
                f" ContrastWorker {relative}/runtime.properties {selected['case']} restart"
                f" >> {relative}/java.log 2>&1",
            ],
            "run",
            timeout=300,
            observe=True,
        )
    finally:
        selected["archive"] = collect_archive(directory, bucket, run_id)
    response = sql(
        "SELECT order_id FROM dat432_v2_midweek.contrast_orders"
        " WHERE run_id=:run ORDER BY order_id",
        [{"name": "run", "value": {"stringValue": run_id}}],
    )
    write(directory / "database-query-receipt.json", response)
    identifiers = [row["order_id"] for row in rows(response)]
    write(directory / "database-order-ids.json", identifiers)
    events = [json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines()]
    observations = json.loads((directory / "database-observations.json").read_text())
    result = audit(selected["case"], events, identifiers, observations)
    write(directory / "audit.json", result)
    selected.update(status="PASS", finished_at=now(), audit=result)
    write(directory / "trial.json", selected)


def proxy_metrics(batch, start):
    names = [
        "DatabaseConnectionsCurrentlySessionPinned",
        "MaxDatabaseConnectionsAllowed",
        "DatabaseConnectionsCurrentlyBorrowed",
    ]
    queries = [
        {
            "Id": f"m{i}",
            "MetricStat": {
                "Metric": {
                    "Namespace": "AWS/RDS",
                    "MetricName": name,
                    "Dimensions": [
                        {"Name": "ProxyName", "Value": config["proxy_name"]},
                        {"Name": "TargetGroup", "Value": "default"},
                        {"Name": "TargetRole", "Value": "READWRITE"},
                    ],
                },
                "Period": 60,
                "Stat": "Sum",
            },
            "ReturnData": True,
        }
        for i, name in enumerate(names)
    ]
    result = session.client("cloudwatch").get_metric_data(
        MetricDataQueries=queries,
        StartTime=datetime.fromisoformat(start),
        EndTime=datetime.now(UTC),
        ScanBy="TimestampAscending",
    )
    write(
        batch / "proxy-metrics.json",
        {
            "captured_at": now(),
            "queries": queries,
            "result": result,
            "boundary": "Minute samples can be delayed. Missing samples are not zero.",
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--after-comparison", required=True, type=Path)
    args = parser.parse_args()
    prior = json.loads((args.after_comparison / "summary.json").read_text())
    require(
        prior["status"] == "PASS"
        and all(c.get("agent_report", {}).get("status") == "COMPLETED" for c in prior["cycles"]),
        "The focused comparison must finish successfully before using its environment.",
    )
    processes = subprocess.check_output(["/bin/ps", "-axo", "command="], text=True)
    require(
        not any(
            any(name in line for name in ("compare_live_midweek.py", "investigate_midweek.py"))
            for line in processes.splitlines()
        ),
        "An upstream-agent comparison process is still active.",
    )
    protocol = json.loads((HERE / "protocol.json").read_text())
    require(
        protocol["cases"] == ["pool_sizing", "connection_leak"]
        and protocol["scheduled_repeats_per_case"] == 3,
        "This runner implements the declared two-case, six-trial schedule.",
    )
    for key, expected in {
        "concurrent_requests": 8,
        "waves_per_phase": 10,
        "normal_pool_size": 8,
        "hikari_acquisition_timeout_ms": 2000,
        "bounded_database_work_seconds": 0.6,
        "session_level_set": False,
    }.items():
        require(protocol["shared"][key] == expected, f"Worker/protocol mismatch: {key}")
    batch = OUT.parent / "live-contrasts" / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    batch.mkdir(parents=True, exist_ok=False)
    source = batch / "source"
    source.mkdir()
    for path in HERE.iterdir():
        if path.is_file():
            shutil.copy2(path, source / path.name)
    summary = {
        "status": "RUNNING",
        "started_at": now(),
        "preceding_comparison": str(args.after_comparison.resolve()),
        "protocol": protocol,
        "source_hashes": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in source.iterdir()
            if p.is_file()
        },
        "trials": [
            {
                "number": 2 * repeat + index + 1,
                "repeat": repeat + 1,
                "case": case,
                "status": "PENDING",
            }
            for repeat in range(protocol["scheduled_repeats_per_case"])
            for index, case in enumerate(protocol["cases"])
        ],
    }
    write(batch / "summary.json", summary)
    print(json.dumps({"phase": "contrast-batch-start", "directory": str(batch)}), flush=True)
    bucket = json.loads((OUT / "bundle.json").read_text())["bucket"]
    paused = False
    try:
        persistent_midweek.pause()
        paused = True
        summary["source_bundle"] = stage(batch, bucket)
        sql("""
            CREATE TABLE IF NOT EXISTS dat432_v2_midweek.contrast_orders (
                order_id text PRIMARY KEY, run_id text NOT NULL, process_id text NOT NULL,
                phase text NOT NULL, generation int NOT NULL,
                committed_at timestamptz NOT NULL DEFAULT clock_timestamp())
        """)
        for selected in summary["trials"]:
            try:
                require(
                    all(
                        hashlib.sha256((HERE / name).read_bytes()).hexdigest() == digest
                        for name, digest in summary["source_hashes"].items()
                    ),
                    "Frozen contrast source changed.",
                )
                trial(batch, selected, bucket)
            except Exception as error:
                selected.update(status="FAIL", error=str(error), finished_at=now())
                (batch / f"trial-{selected['number']}-error.txt").write_text(traceback.format_exc())
            write(batch / "summary.json", summary)
            print(json.dumps({"phase": "contrast-trial-finished", **selected}), flush=True)
        proxy_metrics(batch, summary["started_at"])
        summary["status"] = (
            "PASS" if all(t["status"] == "PASS" for t in summary["trials"]) else "FAIL"
        )
    except BaseException as error:
        summary.update(status="STOPPED", error=str(error))
        for selected in summary["trials"]:
            if selected["status"] == "PENDING":
                selected["status"] = "CANCELLED"
        raise
    finally:
        summary["finished_at"] = now()
        write(batch / "summary.json", summary)
        if paused:
            persistent_midweek.standby()
        print(
            json.dumps({"phase": "contrast-batch-finished", "status": summary["status"]}),
            flush=True,
        )


if __name__ == "__main__":
    main()
