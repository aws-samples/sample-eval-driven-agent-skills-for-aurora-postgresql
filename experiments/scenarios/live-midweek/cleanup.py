"""Remove only resources recorded for this dedicated Midweek experiment."""

import gzip
import hashlib
import json
import shlex
from datetime import UTC, datetime
from pathlib import PurePosixPath

from remote_midweek import execute, sql
from runtime_config import OUT, REMOTE, config, plan, session

if config.get("lifecycle") == "persistent":
    raise RuntimeError(
        "Persistent Midweek environment: destructive cleanup is disabled by configuration."
    )

receipt = {"started_at": datetime.now(UTC).isoformat(), "status": "STARTED"}

stop_code = """
import pathlib,os,signal,time,socket
pids=[]
for name in ['a','b']:
    path=pathlib.Path('worker-'+name+'.pid')
    if not path.exists(): continue
    pid=int(path.read_text())
    command=pathlib.Path('/proc/'+str(pid)+'/cmdline')
    if command.exists() and b'MidweekWorker' in command.read_bytes():
        pids.append(pid)
        os.kill(pid,signal.SIGTERM)
for attempt in range(30):
    connected=[]
    for port in [18081,18082]:
        with socket.socket() as s:
            s.settimeout(.25)
            connected.append(s.connect_ex(('127.0.0.1',port))==0)
    alive=[]
    for pid in pids:
        command=pathlib.Path('/proc/'+str(pid)+'/cmdline')
        try: running=bool(command.read_bytes())
        except FileNotFoundError: running=False
        if running: alive.append(pid)
    if not any(connected) and not alive: break
    time.sleep(1)
else: raise RuntimeError('Dedicated workers did not stop within the deadline')
for name in ['worker-a.properties','worker-b.properties']:
    pathlib.Path(name).unlink(missing_ok=True)
for name in ['worker-a.pid','worker-b.pid']:
    pathlib.Path(name).unlink(missing_ok=True)
# Release only the root pointers used by the next fresh start. Preserve every
# closed run directory and any original regular event/log file in place.
history=pathlib.Path('cleanup-history-'+str(time.time_ns()))
for name in ['events-a.jsonl','events-b.jsonl','worker-a.log','worker-b.log']:
    path=pathlib.Path(name)
    if path.is_symlink(): path.unlink()
    elif path.exists():
        history.mkdir(exist_ok=True,mode=0o700)
        path.rename(history/path.name)
print('Dedicated workers stopped; private properties and start pointers removed; run history retained.')
"""

try:
    stack = session.client("cloudformation").describe_stacks(StackName=plan["stack_name"])[
        "Stacks"
    ][0]
    tags = {tag["Key"]: tag["Value"] for tag in stack["Tags"]}
    if tags.get("Lifecycle") == "Persistent":
        raise RuntimeError(
            "Persistent Midweek environment: destructive cleanup is disabled by stack tag."
        )
    if tags.get("Project") != "DAT432-V2-Spike":
        raise RuntimeError("The selected stack is not tagged as this test harness.")
    bundle = json.loads((OUT / "bundle.json").read_text())
    bucket = bundle["bucket"]
    if not bucket.startswith(f"dat432-v2-spike-{plan['account']}-"):
        raise RuntimeError("The recorded bucket is outside this test's naming scope.")
    s3 = session.client("s3")
    bucket_tags = {
        tag["Key"]: tag["Value"] for tag in s3.get_bucket_tagging(Bucket=bucket)["TagSet"]
    }
    if bucket_tags.get("Project") != "DAT432-V2-Spike":
        raise RuntimeError("The recorded bucket is not tagged as this test harness.")
    objects = [
        item
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket)
        for item in page.get("Contents", [])
    ]
    if any(not item["Key"].startswith(("deps/", "receipts/")) for item in objects):
        raise RuntimeError("Unexpected bucket contents; stop before deleting evidence.")

    execute(
        [f"cd {REMOTE}", "python3 -c " + shlex.quote(stop_code)],
        "cleanup-workers",
        timeout=60,
    )
    # Preserve failed and interrupted runs too, not only the qualified ID sets.
    # Both writers are stopped, so this pagination sees a closed test namespace.
    snapshot = OUT / "final-order-table.jsonl.gz"
    last_id = ""
    row_count = 0
    with gzip.open(snapshot, "wt", encoding="utf-8") as stream:
        while True:
            response = sql(
                "SELECT order_id,run_id,service,version,redundant_set,committed_at::text "
                "FROM midweek.checkout_orders "
                "WHERE order_id>:last_id ORDER BY order_id LIMIT 1000",
                [{"name": "last_id", "value": {"stringValue": last_id}}],
            )
            columns = [column["name"] for column in response["columnMetadata"]]
            records = response.get("records", [])
            if not records:
                break
            for record in records:
                row = dict(
                    zip(
                        columns,
                        [
                            None if field.get("isNull") else next(iter(field.values()))
                            for field in record
                        ],
                        strict=True,
                    )
                )
                stream.write(json.dumps(row) + "\n")
                last_id = row["order_id"]
                row_count += 1
    receipt["retained_order_rows"] = row_count
    receipt["order_snapshot_sha256"] = hashlib.sha256(snapshot.read_bytes()).hexdigest()
    retained = OUT / "retained-receipts"
    retained.mkdir(exist_ok=True)
    archive_manifest = []
    for item in objects:
        relative = PurePosixPath(item["Key"])
        if ".." in relative.parts:
            raise RuntimeError("Unexpected receipt object path.")
        path = retained.joinpath(*relative.parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        s3.download_file(bucket, item["Key"], str(path))
        archive_manifest.append(
            {
                "object_key": item["Key"],
                "path": str(path),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "bytes": path.stat().st_size,
            }
        )
        if path.stat().st_size != item["Size"]:
            raise RuntimeError("Retained receipt size does not match the stored object.")
    (OUT / "retained-receipts.json").write_text(json.dumps(archive_manifest, indent=2) + "\n")
    # No CASCADE: undeclared objects in this namespace must not be removed.
    sql("DROP TABLE IF EXISTS midweek.checkout_orders")
    sql("DROP SCHEMA IF EXISTS midweek")
    receipt["database_namespace"] = "REMOVED"
    cloudformation = session.client("cloudformation")
    cloudformation.delete_stack(StackName=stack["StackId"])
    receipt["stack_id"] = stack["StackId"]
    receipt["stack"] = "DELETE_REQUESTED"
    for offset in range(0, len(objects), 1000):
        result = s3.delete_objects(
            Bucket=bucket,
            Delete={"Objects": [{"Key": item["Key"]} for item in objects[offset : offset + 1000]]},
        )
        if result.get("Errors"):
            raise RuntimeError("Some recorded test objects were not deleted.")
    s3.delete_bucket(Bucket=bucket)
    receipt["bucket"] = "REMOVED"
    receipt["status"] = "PENDING_STACK_DELETION"
    (OUT / "cleanup.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(
        "Receipt archives retained locally; waiting for the temporary stack deletion.", flush=True
    )
    cloudformation.get_waiter("stack_delete_complete").wait(
        StackName=stack["StackId"], WaiterConfig={"Delay": 15, "MaxAttempts": 80}
    )
    receipt["stack"] = "REMOVED"
    logs = session.client("logs")
    group = "/aws/rds/proxy/" + plan["proxy_name"]
    try:
        sample = logs.filter_log_events(logGroupName=group, limit=100)
        (OUT / "proxy-log-sample.json").write_text(
            json.dumps(
                {
                    "scope": "One diagnostic page, not a complete server log export.",
                    "response": sample,
                },
                indent=2,
                default=str,
            )
            + "\n"
        )
        logs.delete_log_group(logGroupName=group)
        receipt["proxy_log_group"] = "REMOVED"
    except logs.exceptions.ResourceNotFoundException:
        receipt["proxy_log_group"] = "ABSENT"
    receipt["status"] = "COMPLETE"
finally:
    receipt["updated_at"] = datetime.now(UTC).isoformat()
    (OUT / "cleanup.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))
